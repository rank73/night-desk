"""Unit tests for Night Desk signal scoring. No network."""

from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.models import Item, Money, SignalFlag  # noqa: E402
from app.signals import (  # noqa: E402
    annotate_times,
    apply_signals,
    score_ending_soon,
    score_low_bids,
    score_off_hours,
    score_typo,
    uk_now,
)

LONDON = ZoneInfo("Europe/London")


def _item(**kwargs) -> Item:
    data = dict(
        item_id="v1|1|0",
        title="Some auction",
        url="https://www.ebay.co.uk/itm/1",
        current_price=Money(value=9.99, currency="GBP"),
        bid_count=3,
        end_time_utc="2026-09-11T12:00:00Z",
        end_time_uk="",
        uk_hour=0,
        uk_weekday="",
        seconds_remaining=0,
    )
    data.update(kwargs)
    return Item(**data)


def test_off_hours_0300_weekday_high():
    # 2026-09-10 is a Thursday.
    end_uk = datetime(2026, 9, 10, 3, 0, tzinfo=LONDON)
    flag = score_off_hours(end_uk)
    assert flag.flag is True
    assert flag.severity == "high"
    assert flag.score == 28
    assert "03:00" in flag.reason
    assert "UK" in flag.reason
    assert end_uk.tzinfo is not None


def test_off_hours_2300_medium():
    end_uk = datetime(2026, 9, 10, 23, 0, tzinfo=LONDON)
    flag = score_off_hours(end_uk)
    assert flag.flag is True
    assert flag.severity == "medium"
    assert flag.score == 16
    assert "23:00" in flag.reason
    assert "UK" in flag.reason


def test_off_hours_0800_monday_low():
    # 2026-09-14 is a Monday.
    end_uk = datetime(2026, 9, 14, 8, 0, tzinfo=LONDON)
    assert end_uk.strftime("%a") == "Mon"
    flag = score_off_hours(end_uk)
    assert flag.flag is True
    assert flag.severity == "low"
    assert flag.score == 8
    assert "08:00" in flag.reason
    assert "UK" in flag.reason


def test_off_hours_1500_tuesday_not_flagged():
    # 2026-09-08 is a Tuesday.
    end_uk = datetime(2026, 9, 8, 15, 0, tzinfo=LONDON)
    assert end_uk.strftime("%a") == "Tue"
    flag = score_off_hours(end_uk)
    assert flag.flag is False
    assert flag.score == 0
    assert flag.severity is None


def test_bst_vs_gmt_uses_zoneinfo():
    winter_uk = datetime(2026, 1, 15, 3, 0, tzinfo=LONDON)
    summer_uk = datetime(2026, 6, 15, 3, 0, tzinfo=LONDON)
    assert winter_uk.tzinfo is not None and summer_uk.tzinfo is not None
    assert winter_uk.utcoffset().total_seconds() == 0
    assert summer_uk.utcoffset().total_seconds() == 3600

    winter_utc = winter_uk.astimezone(timezone.utc)
    summer_utc = summer_uk.astimezone(timezone.utc)
    assert winter_utc.hour == 3
    assert summer_utc.hour == 2

    winter_info = annotate_times(winter_utc, now=winter_utc)
    summer_info = annotate_times(summer_utc, now=summer_utc)
    assert winter_info["uk_hour"] == 3
    assert summer_info["uk_hour"] == 3
    assert "+00:00" in winter_info["end_time_uk"]
    assert "+01:00" in summer_info["end_time_uk"]
    assert winter_info["end_time_utc"].endswith("Z")
    assert summer_info["end_time_utc"].endswith("Z")

    assert score_off_hours(winter_uk).score == 28
    assert score_off_hours(summer_uk).score == 28

    now_uk = uk_now(datetime(2026, 6, 15, 2, 0, tzinfo=timezone.utc))
    assert now_uk.tzinfo is not None
    assert now_uk.hour == 3
    assert now_uk.utcoffset().total_seconds() == 3600


def test_typo_nikie_nike_distance_1_high():
    flag = score_typo("Nikie Air Max 90 size 9")
    assert flag.flag is True
    assert flag.severity == "high"
    assert flag.score == 22
    assert flag.matches
    match = flag.matches[0]
    assert match.token == "Nikie"
    assert match.suggestion == "Nike"
    assert match.distance == 1


def test_typo_playstatoin_playstation():
    flag = score_typo("Playstatoin 5 console bundle")
    assert flag.flag is True
    assert any(
        m.suggestion == "PlayStation" and m.token.lower() == "playstatoin"
        for m in flag.matches
    )


def test_colour_is_not_a_typo():
    flag = score_typo("Blue colour shirt")
    assert flag.flag is False
    assert flag.score == 0
    assert flag.matches == []


def test_cannon_without_camera_context_is_not_a_typo():
    flag = score_typo("Antique naval cannon")
    assert flag.flag is False
    assert all(m.suggestion != "Canon" for m in flag.matches)


def test_cannon_eos_is_canon_typo():
    flag = score_typo("Cannon EOS 5D Mark II")
    assert flag.flag is True
    assert any(
        m.suggestion == "Canon" and m.token.lower() == "cannon" for m in flag.matches
    )
    by_category = score_typo("Used Cannon body only", category_id="625")
    assert by_category.flag is True
    assert any(m.suggestion == "Canon" for m in by_category.matches)


def test_bargain_score_capped_at_100(monkeypatch):
    high = SignalFlag(flag=True, severity="high", score=40, reason="boosted")
    monkeypatch.setattr("app.signals.score_off_hours", lambda *_a, **_k: high)
    monkeypatch.setattr("app.signals.score_typo", lambda *_a, **_k: high)
    monkeypatch.setattr("app.signals.score_low_bids", lambda *_a, **_k: high)
    monkeypatch.setattr("app.signals.score_ending_soon", lambda *_a, **_k: high)
    item = apply_signals(
        _item(), now=datetime(2026, 9, 11, 10, 0, tzinfo=timezone.utc)
    )
    assert item.signals is not None
    total = (
        item.signals.off_hours.score
        + item.signals.typo.score
        + item.signals.low_bids.score
        + item.signals.ending_soon.score
    )
    assert total == 160
    assert item.signals.bargain_score == 100
    assert item.signals.bargain_score == min(100, total)


def test_zero_bids_0300_nikie_high_combined_score():
    item = _item(
        title="Nikie Air Max 90 size 9",
        bid_count=0,
        end_time_utc="2026-01-15T03:00:00Z",
    )
    now = datetime(2026, 1, 15, 1, 0, tzinfo=timezone.utc)
    out = apply_signals(item, now=now)
    sig = out.signals
    assert sig is not None
    assert sig.off_hours.severity == "high" and sig.off_hours.score == 28
    assert sig.typo.severity == "high" and sig.typo.score == 22
    assert sig.low_bids.severity == "high" and sig.low_bids.score == 20
    assert sig.bargain_score == 28 + 22 + 20 + sig.ending_soon.score
    assert sig.bargain_score >= 70


def test_apply_signals_fills_minimal_item():
    item = _item(
        title="Sealed game",
        bid_count=4,
        end_time_utc="2026-09-11T12:00:00Z",
        end_time_uk="",
        uk_hour=0,
        uk_weekday="",
        seconds_remaining=0,
    )
    now = datetime(2026, 9, 11, 10, 0, tzinfo=timezone.utc)
    out = apply_signals(item, now=now)
    assert out is item
    assert out.signals is not None
    assert out.uk_hour == 13  # September is BST
    assert out.uk_weekday == "Fri"
    assert out.seconds_remaining == 2 * 3600
    assert out.end_time_uk
    assert "+01:00" in out.end_time_uk
    assert out.end_time_utc.endswith("Z")
    assert out.signals.bargain_score == min(
        100,
        out.signals.off_hours.score
        + out.signals.typo.score
        + out.signals.low_bids.score
        + out.signals.ending_soon.score,
    )


def test_low_bids_and_ending_soon_bands():
    assert score_low_bids(0).score == 20 and score_low_bids(0).severity == "high"
    assert score_low_bids(1).score == 10 and score_low_bids(1).severity == "medium"
    assert score_low_bids(2).score == 4 and score_low_bids(2).severity == "low"
    assert score_low_bids(3).flag is False and score_low_bids(3).score == 0

    assert score_ending_soon(15 * 60).severity == "high"
    assert score_ending_soon(15 * 60).score == 18
    assert score_ending_soon(60 * 60).severity == "medium"
    assert score_ending_soon(60 * 60).score == 12
    assert score_ending_soon(3 * 60 * 60).severity == "low"
    assert score_ending_soon(3 * 60 * 60).score == 6
    assert score_ending_soon(3 * 60 * 60 + 1).flag is False
    assert "Ends in" in score_ending_soon(5400).reason


def test_uk_now_default_is_aware_london():
    stamp = uk_now()
    assert stamp.tzinfo is not None
    assert stamp.tzinfo.utcoffset(stamp) is not None


def test_gaming_is_not_garmin():
    flag = score_typo("ASUS ROG Strix Z790 Gaming WiFi ATX motherboard")
    assert flag.flag is False
    assert not any(m.suggestion == "Garmin" for m in flag.matches)


def test_nintendo_switch_is_not_swatch():
    flag = score_typo("Nintendo Switch OLED White Handheld Console")
    assert flag.flag is False


def test_headphones_is_not_iphone():
    flag = score_typo("Bose QuietComfort 45 wireless headphones")
    assert flag.flag is False


def test_addidas_is_adidas_typo():
    flag = score_typo("Addidas Gazelle trainers UK 8 navy")
    assert flag.flag is True
    assert any(m.suggestion == "Adidas" for m in flag.matches)
