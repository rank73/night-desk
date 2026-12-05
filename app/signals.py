"""Off-hours, typo, bid-count and ending-soon signals for Night Desk."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from app.models import Item, ItemSignals, SignalFlag, TypoMatch

LONDON = ZoneInfo("Europe/London")

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_CAMERA_CATEGORIES = frozenset({"625", "31388", "69323"})
_CAMERA_WORDS = frozenset({"camera", "eos", "lens", "dslr", "mirrorless", "photography"})
_TOKEN_RE = re.compile(r"[A-Za-z0-9]+")
_MODEL_RE = re.compile(r"[A-Za-z]{0,3}\d{2,}")
_BRANDS_PATH = Path(__file__).resolve().parent / "data" / "brands.json"

_TYPO_HIGH = 22
_TYPO_MEDIUM = 12
_TYPO_EXTRA = 4
_TYPO_CAP = 30


def uk_now(now: datetime | None = None) -> datetime:
    """Aware datetime in Europe/London."""
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(LONDON)


def annotate_times(end_utc: datetime, now: datetime | None = None) -> dict:
    """Return end_time_utc, end_time_uk (ISO), uk_hour, uk_weekday (Mon/Tue/...), seconds_remaining."""
    now_uk = uk_now(now)
    end_utc_aware = _as_utc(end_utc)
    end_uk = end_utc_aware.astimezone(LONDON)
    seconds_remaining = int(
        (end_utc_aware - now_uk.astimezone(timezone.utc)).total_seconds()
    )
    return {
        "end_time_utc": _iso_utc(end_utc_aware),
        "end_time_uk": end_uk.isoformat(),
        "uk_hour": end_uk.hour,
        "uk_weekday": _WEEKDAYS[end_uk.weekday()],
        "seconds_remaining": seconds_remaining,
    }


def score_off_hours(end_uk: datetime) -> SignalFlag:
    if end_uk.tzinfo is None:
        end_uk = end_uk.replace(tzinfo=LONDON)
    else:
        end_uk = end_uk.astimezone(LONDON)

    hour = end_uk.hour
    weekday = end_uk.weekday()  # Mon=0 … Sun=6
    clock = end_uk.strftime("%H:%M")
    is_sunday = weekday == 6
    is_weekday = weekday < 5

    if 0 <= hour <= 5:
        day = "Sunday" if is_sunday else "Saturday" if weekday == 5 else "a weekday"
        return SignalFlag(
            flag=True,
            severity="high",
            score=28,
            reason=f"Ends {clock} UK on {day} — most bidders are asleep",
        )
    if hour in (6, 7, 22, 23):
        if hour >= 22:
            reason = f"Ends {clock} UK — late evening, thinner bidder pool"
        else:
            reason = f"Ends {clock} UK — early morning, most bidders are asleep"
        return SignalFlag(flag=True, severity="medium", score=16, reason=reason)
    if is_sunday and hour < 10:
        return SignalFlag(
            flag=True,
            severity="low",
            score=8,
            reason=f"Ends {clock} UK on Sunday — weekend morning, fewer bidders",
        )
    if is_weekday and hour < 9:
        return SignalFlag(
            flag=True,
            severity="low",
            score=8,
            reason=f"Ends {clock} UK on a weekday — before the working-day rush",
        )
    return SignalFlag(flag=False, score=0)


def score_typo(title: str, category_id: str | None = None) -> SignalFlag:
    book = _brand_book()
    camera_ctx = _camera_context(title, category_id)
    matches: list[TypoMatch] = []
    seen: set[tuple[str, str]] = set()

    tokens = _TOKEN_RE.findall(title or "")
    for token in tokens:
        if len(token) < 4:
            continue
        lower = token.lower()
        if lower.isdigit() or _MODEL_RE.fullmatch(token):
            continue
        if lower in book.common_words or lower in book.ignore_spellings:
            continue
        if lower in book.exact_spellings:
            continue
        hit = _best_token_match(token, lower, book)
        if hit is None:
            continue
        if not _allow_ambiguous(hit, lower, camera_ctx, book):
            continue
        key = (lower, hit.suggestion.lower())
        if key in seen:
            continue
        seen.add(key)
        matches.append(hit)

    # Whole-word near-matches only. Interior windows ("dphone" in "headphones")
    # are too noisy for auction titles.
    for hit in _substring_matches(title or "", book, camera_ctx):
        key = (hit.token.lower(), hit.suggestion.lower())
        if key in seen:
            continue
        if hit.token.lower() in book.ignore_spellings:
            continue
        if hit.token.lower() in book.common_words:
            continue
        seen.add(key)
        matches.append(hit)

    if not matches:
        return SignalFlag(flag=False, score=0)

    high = any(m.distance == 1 for m in matches)
    base = _TYPO_HIGH if high else _TYPO_MEDIUM
    score = min(_TYPO_CAP, base + _TYPO_EXTRA * (len(matches) - 1))
    first = matches[0]
    if len(matches) == 1:
        reason = f"Possible brand typo: '{first.token}' → {first.suggestion}"
    else:
        reason = (
            f"{len(matches)} possible brand typos, e.g. "
            f"'{first.token}' → {first.suggestion}"
        )
    return SignalFlag(
        flag=True,
        severity="high" if high else "medium",
        score=score,
        reason=reason,
        matches=matches,
    )


def score_low_bids(bid_count: int) -> SignalFlag:
    n = max(0, int(bid_count))
    if n == 0:
        return SignalFlag(flag=True, severity="high", score=20, reason="0 bids")
    if n == 1:
        return SignalFlag(flag=True, severity="medium", score=10, reason="1 bid")
    if n <= 2:
        return SignalFlag(flag=True, severity="low", score=4, reason="2 bids")
    return SignalFlag(flag=False, score=0, reason="")


def score_ending_soon(seconds_remaining: int) -> SignalFlag:
    secs = int(seconds_remaining)
    if secs < 0:
        return SignalFlag(flag=False, score=0)
    if secs <= 15 * 60:
        return SignalFlag(
            flag=True,
            severity="high",
            score=18,
            reason=_fmt_remaining(secs),
        )
    if secs <= 60 * 60:
        return SignalFlag(
            flag=True,
            severity="medium",
            score=12,
            reason=_fmt_remaining(secs),
        )
    if secs <= 3 * 60 * 60:
        return SignalFlag(
            flag=True,
            severity="low",
            score=6,
            reason=_fmt_remaining(secs),
        )
    return SignalFlag(flag=False, score=0)


def apply_signals(item: Item, now: datetime | None = None) -> Item:
    """Mutate/return item with times (if needed) and item.signals filled."""
    end_utc = _parse_utc(item.end_time_utc)
    times = annotate_times(end_utc, now=now)
    item.end_time_utc = times["end_time_utc"]
    item.end_time_uk = times["end_time_uk"]
    item.uk_hour = times["uk_hour"]
    item.uk_weekday = times["uk_weekday"]
    item.seconds_remaining = times["seconds_remaining"]

    end_uk = end_utc.astimezone(LONDON)
    off_hours = score_off_hours(end_uk)
    typo = score_typo(item.title, item.category_id)
    low_bids = score_low_bids(item.bid_count)
    ending_soon = score_ending_soon(item.seconds_remaining)
    bargain_score = min(
        100, off_hours.score + typo.score + low_bids.score + ending_soon.score
    )
    item.signals = ItemSignals(
        off_hours=off_hours,
        typo=typo,
        low_bids=low_bids,
        ending_soon=ending_soon,
        bargain_score=bargain_score,
    )
    return item


# --- internals ----------------------------------------------------------------

class _BrandBook:
    __slots__ = (
        "common_words",
        "ignore_spellings",
        "exact_spellings",
        "ambiguous_by_brand",
        "all_ambiguous",
        "targets",
    )

    def __init__(
        self,
        common_words: frozenset[str],
        ignore_spellings: frozenset[str],
        exact_spellings: frozenset[str],
        ambiguous_by_brand: dict[str, frozenset[str]],
        targets: list[tuple[str, str]],
    ) -> None:
        self.common_words = common_words
        self.ignore_spellings = ignore_spellings
        self.exact_spellings = exact_spellings
        self.ambiguous_by_brand = ambiguous_by_brand
        self.all_ambiguous = frozenset(
            a for vals in ambiguous_by_brand.values() for a in vals
        )
        # (canonical name, lowercase spelling)
        self.targets = targets


_BRAND_CACHE: _BrandBook | None = None
_BRAND_MTIME: float | None = None


def _brand_book() -> _BrandBook:
    global _BRAND_CACHE, _BRAND_MTIME
    mtime = _BRANDS_PATH.stat().st_mtime
    if _BRAND_CACHE is not None and _BRAND_MTIME == mtime:
        return _BRAND_CACHE
    raw = json.loads(_BRANDS_PATH.read_text(encoding="utf-8"))
    common = frozenset(w.lower() for w in raw.get("common_words", []))
    ignore = frozenset(w.lower() for w in raw.get("ignore_spellings", []))

    spellings_by_name: dict[str, set[str]] = {}
    ambiguous_by_brand: dict[str, set[str]] = {}
    for brand in raw.get("brands", []):
        name = brand.get("name") or ""
        if not name:
            continue
        bucket = spellings_by_name.setdefault(name, set())
        bucket.add(name.lower())
        for alias in brand.get("aliases") or []:
            if alias:
                bucket.add(alias.lower())
        amb = ambiguous_by_brand.setdefault(name, set())
        for word in brand.get("ambiguous") or []:
            if word:
                amb.add(word.lower())

    exact: set[str] = set()
    targets: list[tuple[str, str]] = []
    seen_pair: set[tuple[str, str]] = set()
    for name, spellings in spellings_by_name.items():
        for spelling in spellings:
            exact.add(spelling)
            pair = (name, spelling)
            if pair not in seen_pair:
                seen_pair.add(pair)
                targets.append((name, spelling))

    book = _BrandBook(
        common_words=common,
        ignore_spellings=ignore,
        exact_spellings=frozenset(exact),
        ambiguous_by_brand={k: frozenset(v) for k, v in ambiguous_by_brand.items()},
        targets=targets,
    )
    _BRAND_CACHE = book
    _BRAND_MTIME = mtime
    return book


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    la, lb = len(a), len(b)
    if abs(la - lb) > 2:
        return abs(la - lb)
    if la < lb:
        a, b = b, a
        la, lb = lb, la
    prev = list(range(lb + 1))
    for i, ca in enumerate(a, 1):
        curr = [i]
        for j, cb in enumerate(b, 1):
            ins = curr[-1] + 1
            delete = prev[j] + 1
            sub = prev[j - 1] + (ca != cb)
            curr.append(min(ins, delete, sub))
        prev = curr
    return prev[-1]


def _token_distance_ok(distance: int, spelling_len: int) -> bool:
    if distance == 1 and spelling_len >= 4:
        return True
    if distance == 2 and spelling_len >= 6:
        return True
    return False


def _best_token_match(token: str, lower: str, book: _BrandBook) -> TypoMatch | None:
    best_dist = 3
    best_name: str | None = None
    best_len = -1
    for name, spelling in book.targets:
        if abs(len(lower) - len(spelling)) > 2:
            continue
        dist = _levenshtein(lower, spelling)
        if dist == 0 or dist > 2:
            continue
        if not _token_distance_ok(dist, len(spelling)):
            continue
        if dist < best_dist or (dist == best_dist and len(spelling) > best_len):
            best_dist = dist
            best_name = name
            best_len = len(spelling)
    if best_name is None:
        return None
    return TypoMatch(token=token, suggestion=best_name, distance=best_dist)


def _allow_ambiguous(
    match: TypoMatch, token_lower: str, camera_ctx: bool, book: _BrandBook
) -> bool:
    amb = book.ambiguous_by_brand.get(match.suggestion, frozenset())
    if token_lower == "cannon" or token_lower in amb:
        return camera_ctx
    return True


def _camera_context(title: str, category_id: str | None) -> bool:
    if category_id is not None and str(category_id) in _CAMERA_CATEGORIES:
        return True
    tokens = {t.lower() for t in _TOKEN_RE.findall(title or "")}
    return any(word in tokens for word in _CAMERA_WORDS)


def _normalise_title(title: str) -> str:
    chars: list[str] = []
    for ch in title.lower():
        if ch.isalnum() or ch.isspace():
            chars.append(ch)
        else:
            chars.append(" ")
    return " ".join("".join(chars).split())


def _original_window(title: str, window: str) -> str:
    """Recover original casing for a normalised window if it is a title token."""
    for token in _TOKEN_RE.findall(title):
        if token.lower() == window:
            return token
    return window


def _substring_matches(
    title: str, book: _BrandBook, camera_ctx: bool
) -> list[TypoMatch]:
    haystack = _normalise_title(title)
    if not haystack:
        return []
    found: list[TypoMatch] = []
    seen: set[tuple[str, str]] = set()
    for name, spelling in book.targets:
        n = len(spelling)
        # One-edit substring on short aliases is too noisy.
        if n < 6:
            continue
        if spelling in book.common_words or spelling in book.ignore_spellings:
            continue
        if spelling in haystack:
            continue
        hit = _near_substring(haystack, spelling)
        if hit is None:
            continue
        window, dist = hit
        window_l = window.lower()
        if window_l in book.ignore_spellings or window_l in book.common_words:
            continue
        if window_l in book.exact_spellings:
            continue
        if window_l == "cannon" or window_l in book.ambiguous_by_brand.get(
            name, frozenset()
        ):
            if not camera_ctx:
                continue
        key = (window_l, name.lower())
        if key in seen:
            continue
        seen.add(key)
        found.append(
            TypoMatch(
                token=_original_window(title, window_l),
                suggestion=name,
                distance=dist,
            )
        )
    return found


def _near_substring(haystack: str, needle: str) -> tuple[str, int] | None:
    """Return (word, 1) if a space-bounded word is one edit from needle."""
    n = len(needle)
    if n < 2 or not haystack:
        return None
    for word in haystack.split():
        if abs(len(word) - n) > 1:
            continue
        if _levenshtein(word, needle) == 1:
            return word, 1
    return None


def _as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _parse_utc(value: str) -> datetime:
    text = (value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return _as_utc(dt)


def _iso_utc(dt: datetime) -> str:
    utc = dt.astimezone(timezone.utc)
    if utc.microsecond:
        iso = utc.isoformat()
    else:
        iso = utc.replace(microsecond=0).isoformat()
    if iso.endswith("+00:00"):
        return iso[:-6] + "Z"
    return iso


def _fmt_remaining(seconds: int) -> str:
    if seconds < 60:
        return f"Ends in {seconds}s"
    minutes, sec = divmod(seconds, 60)
    if minutes < 60:
        if sec:
            return f"Ends in {minutes}m {sec}s"
        return f"Ends in {minutes}m"
    hours, minutes = divmod(minutes, 60)
    if minutes:
        return f"Ends in {hours}h {minutes}m"
    return f"Ends in {hours}h"
