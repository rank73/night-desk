'use strict';

(function () {
  const LIMIT = 80;
  const REFRESH_MS = 60000;
  const SEARCH_HISTORY_KEY = 'nightdesk.searches.v1';
  const SEARCH_HISTORY_MAX = 16;
  const KEYWORD_WILDCARDS = { '': true, '*': true, '%': true, any: true, all: true };

  const state = {
    status: null,
    categories: [],
    selectedCategoryId: null,
    expanded: new Set(),
    catQuery: '',
    nodeCount: 0,
    items: [],
    total: 0,
    highlights: { off_hours: 0, typos: 0, zero_bids: 0, ending_soon: 0 },
    source: null,
    watchlist: [],
    chips: { off_hours: false, typos: false, zero_bids: false, ending_soon: false },
    sort: 'bargain',
    loading: false,
    loadingMore: false,
    error: null,
    hasHunted: false,
    offset: 0,
    hasMore: false,
    snipeItem: null,
    tab: 'hunt',
  };

  const els = {};
  let refreshTimer = null;

  function $(id) {
    return document.getElementById(id);
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function escapeRe(value) {
    return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function safeUrl(url) {
    try {
      const parsed = new URL(url);
      if (parsed.protocol === 'https:' || parsed.protocol === 'http:') return parsed.href;
    } catch (_) {
      /* ignore */
    }
    return '';
  }

  function errorDetail(payload, fallback) {
    if (!payload) return fallback;
    const detail = payload.detail;
    if (typeof detail === 'string') return detail;
    if (Array.isArray(detail)) {
      return detail.map(function (item) {
        if (!item) return '';
        if (typeof item === 'string') return item;
        return item.msg || JSON.stringify(item);
      }).filter(Boolean).join('; ') || fallback;
    }
    if (detail && typeof detail === 'object') return JSON.stringify(detail);
    if (payload.message) return String(payload.message);
    return fallback;
  }

  async function api(path, options) {
    const opts = options || {};
    const headers = Object.assign({}, opts.headers || {});
    if (opts.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json';
    const res = await fetch(path, Object.assign({}, opts, { headers: headers }));
    const text = await res.text();
    let body = null;
    if (text) {
      try {
        body = JSON.parse(text);
      } catch (_) {
        body = null;
      }
    }
    if (!res.ok) {
      throw new Error(errorDetail(body, res.status + ' ' + res.statusText + (text && !body ? ': ' + text : '')));
    }
    return body;
  }

  function formatGbp(money) {
    if (!money || typeof money.value !== 'number') return '—';
    try {
      return new Intl.NumberFormat('en-GB', {
        style: 'currency',
        currency: money.currency || 'GBP',
      }).format(money.value);
    } catch (_) {
      return '£' + money.value.toFixed(2);
    }
  }

  function ukParts(date) {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: 'Europe/London',
      weekday: 'short',
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hour12: false,
      timeZoneName: 'short',
    }).formatToParts(date);
    const map = {};
    parts.forEach(function (part) {
      if (part.type !== 'literal') map[part.type] = part.value;
    });
    return map;
  }

  function formatUkEnd(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return '';
    const p = ukParts(date);
    return (p.weekday || '') + ' ' + (p.hour || '--') + ':' + (p.minute || '--');
  }

  function remainingSeconds(iso) {
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return 0;
    return Math.max(0, Math.floor((date.getTime() - Date.now()) / 1000));
  }

  function formatRelative(sec) {
    if (sec <= 0) return 'ended';
    const d = Math.floor(sec / 86400);
    const h = Math.floor((sec % 86400) / 3600);
    const m = Math.floor((sec % 3600) / 60);
    const s = sec % 60;
    if (d > 0) return 'in ' + d + 'd ' + h + 'h';
    if (h > 0) return 'in ' + h + 'h ' + m + 'm';
    if (m > 0) return 'in ' + m + 'm ' + s + 's';
    return 'in ' + s + 's';
  }

  function highlightTitle(title, matches) {
    const safe = escapeHtml(title || '');
    if (!matches || !matches.length) return safe;
    const tokens = [];
    const seen = new Set();
    matches.forEach(function (match) {
      const token = match && match.token;
      if (!token) return;
      const key = token.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      tokens.push(token);
    });
    if (!tokens.length) return safe;
    tokens.sort(function (a, b) { return b.length - a.length; });
    const re = new RegExp('(' + tokens.map(escapeRe).join('|') + ')', 'gi');
    return safe.replace(re, '<mark class="typo">$1</mark>');
  }

  function reasonLine(item) {
    const signals = item.signals;
    if (!signals) return '';
    const parts = [];
    ['off_hours', 'typo', 'low_bids', 'ending_soon'].forEach(function (key) {
      const flag = signals[key];
      if (!flag || !flag.flag) return;
      if (flag.reason) {
        parts.push(flag.reason);
        return;
      }
      if (key === 'typo' && flag.matches && flag.matches.length) {
        parts.push(flag.matches.map(function (m) {
          return m.token + ' → ' + m.suggestion;
        }).join(', '));
      }
    });
    return parts.join(' · ');
  }

  function bargainScore(item) {
    const n = item && item.signals && item.signals.bargain_score;
    return typeof n === 'number' ? n : 0;
  }

  function watchIds() {
    const ids = new Set();
    state.watchlist.forEach(function (entry) {
      if (entry && entry.item_id) ids.add(entry.item_id);
    });
    return ids;
  }

  function hoursLabel(hours) {
    return hours === 1 ? '1 hour' : hours + ' hours';
  }

  function updateHoursUi() {
    const hours = Number(els.hours.value);
    els.hoursLabel.textContent = hoursLabel(hours);
    const pct = ((hours - 1) / (72 - 1)) * 100;
    els.hours.style.setProperty('--hours-pct', pct + '%');
  }

  function tickClock() {
    const now = new Date();
    const p = ukParts(now);
    els.clock.textContent = (p.weekday || '') + ' ' + (p.hour || '--') + ':' + (p.minute || '--') + ':' + (p.second || '--');
    els.clock.dateTime = now.toISOString();
    els.clockMeta.textContent = (p.timeZoneName || 'UK') + ' · London';
  }

  function updateCountdowns() {
    els.results.querySelectorAll('[data-end]').forEach(function (node) {
      const sec = remainingSeconds(node.getAttribute('data-end'));
      node.textContent = formatRelative(sec);
      node.classList.toggle('is-soon', sec > 0 && sec <= 3600);
      node.classList.toggle('is-ended', sec <= 0);
      const card = node.closest('.card');
      if (card) card.classList.toggle('is-ended', sec <= 0);
    });
  }

  function categoryMatches(cat, q) {
    if (!q) return true;
    if ((cat.name || '').toLowerCase().includes(q) || String(cat.id || '').includes(q)) return true;
    return (cat.children || []).some(function (child) { return categoryMatches(child, q); });
  }

  function renderTree(focusId) {
    const q = (state.catQuery && state.catQuery.length >= 2) ? state.catQuery : '';
    const cats = state.categories || [];
    if (!cats.length) {
      els.tree.innerHTML = '<p class="tree-empty">No categories loaded.</p>';
      return;
    }

    function nodeHtml(cat, depth) {
      if (!categoryMatches(cat, q)) return '';
      const children = cat.children || [];
      const hasKids = children.length > 0;
      const expanded = (q && q.length >= 2) || state.expanded.has(cat.id);
      const selected = state.selectedCategoryId === cat.id;
      const kids = hasKids && expanded
        ? '<div role="group">' + children.map(function (child) { return nodeHtml(child, depth + 1); }).join('') + '</div>'
        : '';
      return (
        '<div class="tree-node" role="treeitem" aria-selected="' + (selected ? 'true' : 'false') + '"' +
        (hasKids ? ' aria-expanded="' + (expanded ? 'true' : 'false') + '"' : '') +
        ' data-cat="' + escapeHtml(cat.id) + '" tabindex="-1" style="--d:' + depth + '">' +
          '<div class="tree-row' + (selected ? ' is-selected' : '') + '">' +
            '<button type="button" class="twist" data-twist="' + escapeHtml(cat.id) + '" tabindex="-1"' +
            (hasKids ? ' aria-label="' + (expanded ? 'Collapse' : 'Expand') + ' ' + escapeHtml(cat.name) + '"' : ' hidden') + '>' +
            (hasKids ? (expanded ? '▾' : '▸') : '') + '</button>' +
            '<span class="tree-label"><span class="tree-name">' + escapeHtml(cat.name) + '</span>' +
            '<span class="tree-id">' + escapeHtml(cat.id) + '</span></span>' +
          '</div>' +
          kids +
        '</div>'
      );
    }

    const html = cats.map(function (cat) { return nodeHtml(cat, 0); }).join('');
    const hint = (q && q.length < 2)
      ? '<p class="tree-empty">Type at least 2 characters to search the full tree.</p>'
      : '';
    els.tree.innerHTML = html ? hint + html : '<p class="tree-empty">No categories match.</p>';

    const selected = els.tree.querySelector('.tree-row.is-selected');
    const first = els.tree.querySelector('[data-cat]');
    const restore = focusId ? els.tree.querySelector('[data-cat="' + CSS.escape(focusId) + '"]') : null;
    const focusable = restore || (selected ? selected.closest('[data-cat]') : first);
    if (focusable) {
      focusable.tabIndex = 0;
      if (restore) focusable.focus();
    }

    if (state.selectedCategoryId) {
      const found = findCategory(cats, state.selectedCategoryId);
      els.catSelected.hidden = !found;
      els.catSelected.textContent = found
        ? ('Selected · ' + found.name + ' · ' + found.id + '  (click to clear)')
        : '';
    } else {
      els.catSelected.hidden = true;
      els.catSelected.textContent = '';
    }
  }

  function collectCategoryMatches(list, q, acc) {
    const out = acc || [];
    (list || []).forEach(function (cat) {
      const nameHit = (cat.name || '').toLowerCase().includes(q) || String(cat.id || '').includes(q);
      if (nameHit) out.push(cat);
      collectCategoryMatches(cat.children || [], q, out);
    });
    return out;
  }

  function huntCategoryId() {
    const q = (state.catQuery && state.catQuery.length >= 2) ? state.catQuery : '';
    if (q) {
      const matches = collectCategoryMatches(state.categories, q);
      if (!matches.length) return null;
      if (state.selectedCategoryId && matches.some(function (cat) { return cat.id === state.selectedCategoryId; })) {
        return state.selectedCategoryId;
      }
      if (matches.length === 1) return matches[0].id;
      const leaves = matches.filter(function (cat) { return !(cat.children && cat.children.length); });
      if (leaves.length === 1) return leaves[0].id;
      return null;
    }
    return state.selectedCategoryId;
  }

  function findCategory(list, id) {
    for (let i = 0; i < list.length; i += 1) {
      const cat = list[i];
      if (cat.id === id) return cat;
      const kids = cat.children || [];
      if (kids.length) {
        const hit = findCategory(kids, id);
        if (hit) return hit;
      }
    }
    return null;
  }

  function visibleTreeItems() {
    return Array.prototype.slice.call(els.tree.querySelectorAll('[data-cat]'));
  }

  function selectCategory(id) {
    state.selectedCategoryId = state.selectedCategoryId === id ? null : id;
    renderTree(id);
  }

  function toggleExpand(id) {
    if (state.expanded.has(id)) state.expanded.delete(id);
    else state.expanded.add(id);
    renderTree(id);
  }

  function visibleItems() {
    let items = state.items.slice();
    if (state.chips.off_hours) items = items.filter(function (item) { return item.signals && item.signals.off_hours && item.signals.off_hours.flag; });
    if (state.chips.typos) items = items.filter(function (item) { return item.signals && item.signals.typo && item.signals.typo.flag; });
    if (state.chips.zero_bids) items = items.filter(function (item) { return item.bid_count === 0; });
    if (state.chips.ending_soon) items = items.filter(function (item) { return item.signals && item.signals.ending_soon && item.signals.ending_soon.flag; });
    return sortItems(items, state.sort);
  }

  function sortItems(items, sort) {
    const copy = items.slice();
    copy.sort(function (a, b) {
      if (sort === 'ending') {
        const ae = new Date(a.end_time_utc || a.end_time_uk || 0).getTime();
        const be = new Date(b.end_time_utc || b.end_time_uk || 0).getTime();
        return ae - be;
      }
      if (sort === 'bids') return (a.bid_count || 0) - (b.bid_count || 0);
      if (sort === 'price') return ((a.current_price && a.current_price.value) || 0) - ((b.current_price && b.current_price.value) || 0);
      return bargainScore(b) - bargainScore(a);
    });
    return copy;
  }

  function renderToolbar() {
    const shown = state.loading && !state.hasHunted ? 0 : visibleItems().length;
    const total = state.total;
    const source = state.source ? ' · ' + state.source : '';
    if (!state.hasHunted && !state.loading) {
      els.resultCount.textContent = 'Awaiting hunt';
    } else if (shown !== total && state.hasHunted) {
      els.resultCount.textContent = shown + ' of ' + total + ' listings' + source;
    } else {
      els.resultCount.textContent = (state.loading ? '…' : total) + ' listings' + source;
    }
    els.hlOff.textContent = String(state.highlights.off_hours || 0);
    els.hlTypo.textContent = String(state.highlights.typos || 0);
    els.hlZero.textContent = String(state.highlights.zero_bids || 0);
    els.hlSoon.textContent = String(state.highlights.ending_soon || 0);
    els.chips.querySelectorAll('[data-chip]').forEach(function (chip) {
      const key = chip.getAttribute('data-chip');
      chip.setAttribute('aria-pressed', state.chips[key] ? 'true' : 'false');
    });
  }

  function skeletonHtml() {
    let html = '<div class="cards" aria-hidden="true">';
    for (let i = 0; i < 6; i += 1) {
      html += '<div class="skel"><div class="skel-img"></div><div class="skel-body"><div class="skel-line"></div><div class="skel-line short"></div><div class="skel-line"></div></div></div>';
    }
    return html + '</div>';
  }

  function cardHtml(item, pinned) {
    const signals = item.signals || {};
    const score = bargainScore(item);
    const endIso = item.end_time_utc || item.end_time_uk || '';
    const sec = remainingSeconds(endIso);
    const url = safeUrl(item.url);
    const img = item.image ? safeUrl(item.image) : '';
    const matches = signals.typo && signals.typo.matches ? signals.typo.matches : [];
    const badges = [];
    if (signals.off_hours && signals.off_hours.flag) {
      badges.push('<span class="badge badge-off" title="' + escapeHtml(signals.off_hours.reason || '') + '">Off-hours</span>');
    }
    if (signals.typo && signals.typo.flag) {
      badges.push('<span class="badge badge-typo" title="' + escapeHtml(signals.typo.reason || '') + '">Typo</span>');
    }
    if (item.bid_count === 0) {
      badges.push('<span class="badge badge-zero">0 bids</span>');
    }
    if (signals.ending_soon && signals.ending_soon.flag) {
      badges.push('<span class="badge badge-soon" title="' + escapeHtml(signals.ending_soon.reason || '') + '">Ending soon</span>');
    }
    const loc = [item.condition, item.location].filter(Boolean).join(' · ');
    const reason = reasonLine(item);
    const padded = String(Math.max(0, Math.min(100, score))).padStart(3, '0');
    return (
      '<article class="card' + (score >= 70 ? ' is-hot' : '') + (sec <= 0 ? ' is-ended' : '') + '" data-item="' + escapeHtml(item.item_id) + '">' +
        '<div class="thumb' + (img ? '' : ' empty') + '">' +
          (img ? '<img data-thumb alt="" src="' + escapeHtml(img) + '">' : '') +
        '</div>' +
        '<div class="card-body">' +
          '<div class="card-top">' +
            '<h2 class="title">' + highlightTitle(item.title, matches) + '</h2>' +
            '<div class="score" aria-label="Bargain score ' + score + '">' +
              '<span class="score-label">Score</span>' +
              '<span class="score-val">' + padded + '</span>' +
              '<div class="score-track"><div class="score-fill" style="width:' + Math.max(0, Math.min(100, score)) + '%"></div></div>' +
            '</div>' +
          '</div>' +
          '<div class="meta">' +
            '<span class="price">' + escapeHtml(formatGbp(item.current_price)) + '</span>' +
            (item.shipping ? '<span class="ship">+ ' + escapeHtml(formatGbp(item.shipping)) + ' ship</span>' : '') +
            '<span class="bids' + (item.bid_count === 0 ? ' is-zero' : '') + '">' + (item.bid_count === 0 ? '0 bids' : item.bid_count + (item.bid_count === 1 ? ' bid' : ' bids')) + '</span>' +
            '<span class="when">' + escapeHtml(formatUkEnd(item.end_time_uk || endIso)) + '</span>' +
            '<span class="rel' + (sec > 0 && sec <= 3600 ? ' is-soon' : '') + (sec <= 0 ? ' is-ended' : '') + '" data-end="' + escapeHtml(endIso) + '">' + formatRelative(sec) + '</span>' +
          '</div>' +
          (badges.length ? '<div class="badges">' + badges.join('') + '</div>' : '') +
          (reason ? '<p class="reason">' + escapeHtml(reason) + '</p>' : '') +
          (loc ? '<p class="where">' + escapeHtml(loc) + '</p>' : '') +
          '<div class="actions">' +
            (url ? '<a href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">Open on eBay</a>' : '') +
            '<button type="button" data-pin="' + escapeHtml(item.item_id) + '" aria-pressed="' + (pinned ? 'true' : 'false') + '">' +
              (pinned ? 'Pinned' : 'Pin') +
            '</button>' +
            '<button type="button" data-snipe="' + escapeHtml(item.item_id) + '">Snipe</button>' +
          '</div>' +
        '</div>' +
      '</article>'
    );
  }

  function renderMore() {
    if (!els.moreWrap) return;
    const show = state.hasHunted && state.hasMore && !state.error && state.items.length;
    els.moreWrap.hidden = !show;
    if (els.moreBtn) {
      els.moreBtn.disabled = Boolean(state.loadingMore);
      els.moreBtn.textContent = state.loadingMore ? 'Loading…' : ('Show next ' + LIMIT);
    }
    if (els.moreMeta) {
      els.moreMeta.textContent = show
        ? ('Showing ' + state.items.length + ' of ' + state.total)
        : '';
    }
  }

  function renderResults() {
    renderToolbar();
    renderMore();
    if (state.loading && !state.items.length) {
      els.results.innerHTML = skeletonHtml();
      return;
    }
    if (state.error) {
      els.results.innerHTML =
        '<div class="error"><h2>Hunt failed</h2><p>The desk could not fetch listings.</p><pre>' +
        escapeHtml(state.error) + '</pre></div>';
      return;
    }
    const items = visibleItems();
    if (state.hasHunted && !items.length) {
      const catId = huntCategoryId();
      const cat = catId ? findCategory(state.categories, catId) : null;
      const keyword = els.keyword.value.trim();
      const bits = [];
      if (cat) bits.push('category “' + cat.name + '”');
      else if (state.selectedCategoryId && state.catQuery) bits.push('all categories (tree filter had no unique match)');
      else bits.push('all categories');
      if (keyword) bits.push('keyword “' + keyword + '”');
      bits.push('ending within ' + (els.hours.value || '6') + 'h');
      els.results.innerHTML =
        '<div class="empty"><h2>No sleepy auctions in this window.</h2><p>Searched ' +
        escapeHtml(bits.join(' · ')) +
        '. Wrong category is the usual miss — clear the selection or hunt by keyword only.</p></div>';
      return;
    }
    if (!items.length) {
      els.results.innerHTML = '';
      return;
    }
    const pinned = watchIds();
    els.results.innerHTML = '<div class="cards">' + items.map(function (item) {
      return cardHtml(item, pinned.has(item.item_id));
    }).join('') + '</div>';
    els.results.querySelectorAll('img[data-thumb]').forEach(function (img) {
      img.addEventListener('error', function () {
        img.remove();
        if (img.parentElement) img.parentElement.classList.add('empty');
      });
    });
  }

  function renderWatchlist() {
    const items = state.watchlist || [];
    const n = items.length;
    els.watchCount.textContent = 'Watch · ' + n;
    els.watchHeadCount.textContent = String(n);
    els.watchEmpty.hidden = n > 0;
    els.watchItems.innerHTML = items.map(function (entry) {
      const url = safeUrl(entry.url);
      return (
        '<li>' +
          (url
            ? '<a href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">' + escapeHtml(entry.title || entry.item_id) + '</a>'
            : '<span>' + escapeHtml(entry.title || entry.item_id) + '</span>') +
          '<button type="button" data-unpin="' + escapeHtml(entry.item_id) + '" aria-label="Unpin ' + escapeHtml(entry.title || entry.item_id) + '">Unpin</button>' +
        '</li>'
      );
    }).join('');
  }

  function renderStatus() {
    const status = state.status;
    if (!status) {
      els.statusPill.textContent = '…';
      els.statusPill.className = 'pill pill-idle';
      return;
    }
    const mode = String(status.mode || 'demo').toUpperCase();
    els.statusPill.textContent = mode;
    els.statusPill.className = 'pill ' + (mode === 'LIVE' ? 'pill-live' : 'pill-demo');
    if (!status.has_credentials) {
      els.demoHint.hidden = false;
      els.demoHint.innerHTML = 'Running on demo listings. Add <code>EBAY_CLIENT_ID</code> and <code>EBAY_CLIENT_SECRET</code> to <code>.env</code> for live ebay.co.uk.';
    } else if (status.mode === 'live') {
      els.demoHint.hidden = true;
    } else {
      els.demoHint.hidden = false;
      els.demoHint.textContent = 'Keys are loaded. Set Source to Live ebay.co.uk and Hunt.';
    }
  }

  function setLoading(on, silent) {
    state.loading = on;
    els.results.setAttribute('aria-busy', on ? 'true' : 'false');
    els.spinner.hidden = !on;
    els.huntBtn.disabled = on && !silent;
    document.body.classList.toggle('is-refreshing', Boolean(on && silent));
  }

  async function loadStatus() {
    try {
      state.status = await api('/api/status');
      renderStatus();
    } catch (err) {
      els.statusPill.textContent = 'ERR';
      els.statusPill.className = 'pill';
    }
  }

  async function loadCategories() {
    try {
      const data = await api('/api/categories');
      state.categories = (data && data.categories) || [];
      state.nodeCount = data && data.node_count ? data.node_count : 0;
      if (els.catCount) {
        els.catCount.textContent = state.nodeCount
          ? state.nodeCount.toLocaleString('en-GB') + ' cats'
          : '';
      }
      renderTree();
    } catch (err) {
      els.tree.innerHTML = '<p class="tree-empty">' + escapeHtml(err.message || 'Could not load categories') + '</p>';
    }
  }

  async function loadWatchlist() {
    try {
      const data = await api('/api/watchlist');
      state.watchlist = (data && data.items) || [];
      renderWatchlist();
      if (state.items.length) renderResults();
    } catch (err) {
      els.watchEmpty.hidden = false;
      els.watchEmpty.textContent = err.message || 'Watchlist unavailable';
    }
  }

  function loadSearchHistory() {
    try {
      const raw = JSON.parse(localStorage.getItem(SEARCH_HISTORY_KEY) || '[]');
      return Array.isArray(raw) ? raw : [];
    } catch (err) {
      return [];
    }
  }

  function saveSearchHistory(list) {
    try {
      localStorage.setItem(SEARCH_HISTORY_KEY, JSON.stringify(list.slice(0, SEARCH_HISTORY_MAX)));
    } catch (err) { /* quota / private mode */ }
  }

  function rememberSearch() {
    const q = els.keyword.value.trim();
    if (!q || KEYWORD_WILDCARDS[q.toLowerCase()]) return;
    const catId = huntCategoryId() || '';
    const cat = catId ? findCategory(state.categories, catId) : null;
    const entry = {
      q: q,
      category_id: catId,
      category_name: cat ? cat.name : '',
    };
    const list = loadSearchHistory().filter(function (row) {
      return !(
        String(row.q || '').toLowerCase() === q.toLowerCase() &&
        String(row.category_id || '') === catId
      );
    });
    list.unshift(entry);
    saveSearchHistory(list);
    renderSearchHistory();
  }

  function renderSearchHistory() {
    if (!els.kwHistory) return;
    const list = loadSearchHistory();
    if (!list.length) {
      els.kwHistory.hidden = true;
      els.kwHistory.innerHTML = '';
      return;
    }
    els.kwHistory.hidden = false;
    els.kwHistory.innerHTML = list.map(function (row, index) {
      const label = row.category_name ? (row.q + ' · ' + row.category_name) : row.q;
      return (
        '<button type="button" class="kw-chip" data-hist="' + index + '" title="' + escapeHtml(label) + '">' +
          '<span>' + escapeHtml(label) + '</span>' +
          '<span class="kw-x" data-hist-del="' + index + '" aria-label="Remove">×</span>' +
        '</button>'
      );
    }).join('');
  }

  function applySearchHistory(index) {
    const row = loadSearchHistory()[index];
    if (!row) return;
    els.keyword.value = row.q || '*';
    if (row.category_id) {
      state.selectedCategoryId = String(row.category_id);
      const node = findCategory(state.categories, state.selectedCategoryId);
      if (node) {
        state.expanded.add(state.selectedCategoryId);
        els.catSearch.value = '';
        state.catQuery = '';
      }
      renderTree();
    }
    hunt();
  }

  function deleteSearchHistory(index) {
    const list = loadSearchHistory();
    list.splice(index, 1);
    saveSearchHistory(list);
    renderSearchHistory();
  }

  function formParams(offset) {
    const params = new URLSearchParams();
    const categoryId = huntCategoryId();
    if (categoryId) params.set('category_id', categoryId);
    const q = els.keyword.value.trim();
    params.set('q', q === '' ? '*' : q);
    params.set('hours', String(els.hours.value || '6'));
    const bids = els.form.querySelector('input[name="max_bids"]:checked');
    params.set('max_bids', bids ? bids.value : '1');
    const minP = els.minPrice.value.trim();
    const maxP = els.maxPrice.value.trim();
    if (minP !== '') params.set('min_price', minP);
    if (maxP !== '') params.set('max_price', maxP);
    params.set('limit', String(LIMIT));
    params.set('offset', String(offset || 0));
    params.set('source', (els.source && els.source.value) || 'auto');
    params.set('sort', state.sort);
    return params;
  }

  function recountHighlights() {
    const items = state.items || [];
    state.highlights = {
      off_hours: items.filter(function (item) { return item.signals && item.signals.off_hours && item.signals.off_hours.flag; }).length,
      typos: items.filter(function (item) { return item.signals && item.signals.typo && item.signals.typo.flag; }).length,
      zero_bids: items.filter(function (item) { return item.bid_count === 0; }).length,
      ending_soon: items.filter(function (item) { return item.signals && item.signals.ending_soon && item.signals.ending_soon.flag; }).length,
    };
  }

  function applyPage(data, append) {
    const page = (data && data.items) || [];
    if (append) {
      const seen = new Set(state.items.map(function (item) { return item.item_id; }));
      page.forEach(function (item) {
        if (item && item.item_id && !seen.has(item.item_id)) {
          state.items.push(item);
          seen.add(item.item_id);
        }
      });
    } else {
      state.items = page;
    }
    state.hasHunted = true;
    state.total = typeof data.total === 'number' ? data.total : state.items.length;
    state.offset = typeof data.offset === 'number' ? data.offset : 0;
    state.hasMore = Boolean(data.has_more);
    state.source = data.source || null;
    state.error = null;
    recountHighlights();
    if (data.warning && els.demoHint) {
      els.demoHint.hidden = false;
      els.demoHint.textContent = data.warning;
    }
  }

  async function hunt(options) {
    const silent = options && options.silent;
    const more = options && options.more;
    if (more) {
      state.loadingMore = true;
      if (els.moreBtn) els.moreBtn.disabled = true;
    } else {
      setLoading(true, silent);
      state.error = null;
      state.offset = 0;
      state.hasMore = false;
      if (!silent) {
        state.items = [];
        renderResults();
      }
    }
    try {
      const offset = more ? state.items.length : 0;
      const data = await api('/api/search?' + formParams(offset).toString());
      applyPage(data, Boolean(more));
      if (!more && !silent) rememberSearch();
    } catch (err) {
      state.hasHunted = true;
      state.error = more ? state.error : (err.message || String(err));
      if (!more && !silent) {
        state.items = [];
        state.total = 0;
        state.hasMore = false;
      }
      if (more && els.moreMeta) {
        els.moreMeta.textContent = err.message || 'Could not load more';
      }
    } finally {
      state.loadingMore = false;
      if (!more) setLoading(false, silent);
      renderResults();
    }
  }

  async function pinItem(item) {
    await api('/api/watchlist', {
      method: 'POST',
      body: JSON.stringify({
        item_id: item.item_id,
        title: item.title || '',
        url: item.url || '',
      }),
    });
    await loadWatchlist();
  }

  async function unpinItem(id) {
    await api('/api/watchlist/' + encodeURIComponent(id), { method: 'DELETE' });
    await loadWatchlist();
  }

  function showTab(name) {
    state.tab = name === 'sniper' ? 'sniper' : 'hunt';
    const hunt = state.tab === 'hunt';
    document.body.classList.toggle('is-sniper', !hunt);
    if (els.huntDesk) els.huntDesk.hidden = !hunt;
    if (els.sniperDesk) els.sniperDesk.hidden = hunt;
    document.querySelectorAll('.tab').forEach(function (tab) {
      tab.setAttribute('aria-selected', tab.getAttribute('data-tab') === state.tab ? 'true' : 'false');
    });
    if (state.tab === 'sniper') {
      if (location.hash !== '#sniper') location.hash = 'sniper';
      loadSniperFrame(true);
    } else if (location.hash === '#sniper') {
      history.replaceState(null, '', location.pathname);
    }
  }

  async function loadSniperFrame(force) {
    if (!els.sniperFrame || !els.sniperOffline) return;
    const frameUrl = '/snipe-ui/';
    try {
      const data = await api('/api/sniper/status');
      const up = Boolean(data && data.up);
      if (els.sniperOpen && data && data.url) {
        els.sniperOpen.href = String(data.url).replace(/\/$/, '') + '/';
      }
      if (up) {
        els.sniperOffline.hidden = true;
        els.sniperFrame.hidden = false;
        if (force || els.sniperFrame.getAttribute('src') !== frameUrl) {
          els.sniperFrame.src = frameUrl;
        }
      } else {
        els.sniperFrame.hidden = true;
        els.sniperOffline.hidden = false;
      }
    } catch (err) {
      els.sniperFrame.hidden = true;
      els.sniperOffline.hidden = false;
    }
  }

  function openSnipe(item) {
    state.snipeItem = item;
    if (!els.snipeModal) return;
    if (els.snipeTitle) els.snipeTitle.textContent = item.title || 'Listing';
    const price = formatGbp(item.current_price);
    const end = formatUkEnd(item.end_time_uk || item.end_time_utc || '');
    if (els.snipeMeta) els.snipeMeta.textContent = price + ' · ' + (item.bid_count || 0) + ' bids · ' + end;
    if (els.snipeMax) {
      const value = item.current_price && item.current_price.value;
      els.snipeMax.value = (typeof value === 'number' && isFinite(value)) ? String(value) : '';
    }
    if (els.snipeLead) els.snipeLead.value = '5';
    if (els.snipeConfirm) els.snipeConfirm.checked = false;
    if (els.snipeError) {
      els.snipeError.hidden = true;
      els.snipeError.textContent = '';
    }
    const dry = document.querySelector('input[name="snipe_mode"][value="dry_run"]');
    if (dry) dry.checked = true;
    els.snipeModal.showModal();
    if (els.snipeMax) els.snipeMax.focus();
  }

  async function sendSnipe() {
    const item = state.snipeItem;
    if (!item) return;
    if (els.snipeError) {
      els.snipeError.hidden = true;
      els.snipeError.textContent = '';
    }
    if (els.snipeSend) els.snipeSend.disabled = true;
    const modeEl = document.querySelector('input[name="snipe_mode"]:checked');
    try {
      await api('/api/sniper/snipe', {
        method: 'POST',
        body: JSON.stringify({
          item_number: item.legacy_id || item.url || '',
          url: item.url || '',
          max_amount: els.snipeMax ? els.snipeMax.value.trim() : '',
          currency: 'GBP',
          lead_seconds: els.snipeLead ? Number(els.snipeLead.value) : 5,
          mode: modeEl ? modeEl.value : 'dry_run',
          confirm_spending_limit: Boolean(els.snipeConfirm && els.snipeConfirm.checked),
        }),
      });
      if (els.snipeModal) els.snipeModal.close();
      showTab('sniper');
      loadSniperFrame(true);
    } catch (err) {
      if (els.snipeError) {
        els.snipeError.hidden = false;
        els.snipeError.textContent = err.message || String(err);
      }
    } finally {
      if (els.snipeSend) els.snipeSend.disabled = false;
    }
  }

  function setAutoRefresh(on) {
    if (refreshTimer) {
      clearInterval(refreshTimer);
      refreshTimer = null;
    }
    if (on) {
      refreshTimer = setInterval(function () {
        if (state.loading) return;
        hunt({ silent: true });
      }, REFRESH_MS);
    }
  }

  function bind() {
    if (els.kwHistory) {
      els.kwHistory.addEventListener('click', function (event) {
        const del = event.target.closest('[data-hist-del]');
        if (del) {
          event.preventDefault();
          event.stopPropagation();
          deleteSearchHistory(Number(del.getAttribute('data-hist-del')));
          return;
        }
        const chip = event.target.closest('[data-hist]');
        if (!chip) return;
        applySearchHistory(Number(chip.getAttribute('data-hist')));
      });
    }

    els.form.addEventListener('submit', function (event) {
      event.preventDefault();
      state.catQuery = els.catSearch.value.trim().toLowerCase();
      hunt();
    });

    if (els.moreBtn) {
      els.moreBtn.addEventListener('click', function () {
        if (state.loadingMore || !state.hasMore) return;
        hunt({ more: true });
      });
    }

    els.hours.addEventListener('input', updateHoursUi);

    let catTimer = null;
    els.catSearch.addEventListener('input', function () {
      const value = els.catSearch.value.trim().toLowerCase();
      if (catTimer) clearTimeout(catTimer);
      catTimer = setTimeout(function () {
        state.catQuery = value;
        renderTree();
      }, 160);
    });

    els.catSelected.addEventListener('click', function () {
      if (!state.selectedCategoryId) return;
      state.selectedCategoryId = null;
      renderTree();
    });

    els.tree.addEventListener('click', function (event) {
      const twist = event.target.closest('[data-twist]');
      if (twist && twist.getAttribute('data-twist') && !twist.hidden) {
        event.preventDefault();
        toggleExpand(twist.getAttribute('data-twist'));
        return;
      }
      const item = event.target.closest('[data-cat]');
      if (item) selectCategory(item.getAttribute('data-cat'));
    });

    els.tree.addEventListener('keydown', function (event) {
      const current = event.target.closest('[data-cat]');
      if (!current) return;
      const items = visibleTreeItems();
      const index = items.indexOf(current);
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        const next = event.key === 'ArrowDown' ? items[index + 1] : items[index - 1];
        if (next) {
          current.tabIndex = -1;
          next.tabIndex = 0;
          next.focus();
        }
      } else if (event.key === 'Enter' || event.key === ' ') {
        event.preventDefault();
        selectCategory(current.getAttribute('data-cat'));
      } else if (event.key === 'ArrowRight') {
        event.preventDefault();
        const id = current.getAttribute('data-cat');
        if (current.getAttribute('aria-expanded') === 'false') toggleExpand(id);
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        const id = current.getAttribute('data-cat');
        if (current.getAttribute('aria-expanded') === 'true') toggleExpand(id);
      } else if (event.key === 'Home') {
        event.preventDefault();
        if (items[0]) items[0].focus();
      } else if (event.key === 'End') {
        event.preventDefault();
        if (items.length) items[items.length - 1].focus();
      }
    });

    els.sort.addEventListener('change', function () {
      state.sort = els.sort.value;
      if (state.hasHunted) hunt({ silent: true });
      else renderResults();
    });

    els.autoRefresh.addEventListener('change', function () {
      setAutoRefresh(els.autoRefresh.checked);
    });

    els.chips.addEventListener('click', function (event) {
      const chip = event.target.closest('[data-chip]');
      if (!chip) return;
      const key = chip.getAttribute('data-chip');
      if (!Object.prototype.hasOwnProperty.call(state.chips, key)) return;
      state.chips[key] = !state.chips[key];
      renderResults();
    });

    els.results.addEventListener('click', function (event) {
      const snipeBtn = event.target.closest('[data-snipe]');
      if (snipeBtn) {
        const snipeId = snipeBtn.getAttribute('data-snipe');
        const snipeItem = state.items.find(function (entry) { return entry.item_id === snipeId; });
        if (snipeItem) openSnipe(snipeItem);
        return;
      }
      const btn = event.target.closest('[data-pin]');
      if (!btn) return;
      const id = btn.getAttribute('data-pin');
      const item = state.items.find(function (entry) { return entry.item_id === id; });
      if (!item) return;
      btn.disabled = true;
      const already = watchIds().has(id);
      const op = already ? unpinItem(id) : pinItem(item);
      op.catch(function () {
        btn.setAttribute('title', already ? 'Could not unpin' : 'Could not pin');
      }).finally(function () {
        btn.disabled = false;
      });
    });

    document.querySelectorAll('.tab').forEach(function (tab) {
      tab.addEventListener('click', function () {
        showTab(tab.getAttribute('data-tab') || 'hunt');
      });
    });

    if (els.snipeCancel) {
      els.snipeCancel.addEventListener('click', function () {
        if (els.snipeModal) els.snipeModal.close();
      });
    }
    if (els.snipeForm) {
      els.snipeForm.addEventListener('submit', function (event) {
        event.preventDefault();
        sendSnipe();
      });
    }

    els.watchItems.addEventListener('click', function (event) {
      const btn = event.target.closest('[data-unpin]');
      if (!btn) return;
      const id = btn.getAttribute('data-unpin');
      btn.disabled = true;
      unpinItem(id).catch(function (err) {
        els.watchEmpty.hidden = false;
        els.watchEmpty.textContent = err.message || String(err);
      });
    });
  }

  function cacheEls() {
    els.form = $('hunt-form');
    els.catSearch = $('cat-search');
    els.catCount = $('cat-count');
    els.tree = $('cat-tree');
    els.catSelected = $('cat-selected');
    els.keyword = $('keyword');
    els.kwHistory = $('kw-history');
    els.hours = $('hours');
    els.hoursLabel = $('hours-label');
    els.minPrice = $('min-price');
    els.maxPrice = $('max-price');
    els.huntBtn = $('hunt-btn');
    els.source = $('source');
    els.demoHint = $('demo-hint');
    els.clock = $('uk-clock');
    els.clockMeta = $('uk-clock-meta');
    els.statusPill = $('status-pill');
    els.watchCount = $('watch-count');
    els.watchHeadCount = $('watch-head-count');
    els.watchItems = $('watch-items');
    els.watchEmpty = $('watch-empty');
    els.resultCount = $('result-count');
    els.chips = $('chips');
    els.hlOff = $('hl-off');
    els.hlTypo = $('hl-typo');
    els.hlZero = $('hl-zero');
    els.hlSoon = $('hl-soon');
    els.sort = $('sort');
    els.autoRefresh = $('auto-refresh');
    els.spinner = $('spinner');
    els.results = $('results');
    els.moreWrap = $('more-wrap');
    els.moreBtn = $('more-btn');
    els.moreMeta = $('more-meta');
    els.huntDesk = $('hunt-desk');
    els.sniperDesk = $('sniper-desk');
    els.sniperFrame = $('sniper-frame');
    els.sniperOffline = $('sniper-offline');
    els.sniperOpen = $('sniper-open');
    els.snipeModal = $('snipe-modal');
    els.snipeForm = $('snipe-form');
    els.snipeTitle = $('snipe-title');
    els.snipeMeta = $('snipe-meta');
    els.snipeMax = $('snipe-max');
    els.snipeLead = $('snipe-lead');
    els.snipeConfirm = $('snipe-confirm');
    els.snipeError = $('snipe-error');
    els.snipeCancel = $('snipe-cancel');
    els.snipeSend = $('snipe-send');
  }

  function init() {
    cacheEls();
    bind();
    renderSearchHistory();
    updateHoursUi();
    tickClock();
    setInterval(function () {
      tickClock();
      updateCountdowns();
    }, 1000);
    if (location.hash === '#sniper') showTab('sniper');
    Promise.all([loadStatus(), loadCategories(), loadWatchlist()]).then(function () {
      if (!state.selectedCategoryId) {
        const games = findCategory(state.categories, '1249');
        if (games) {
          state.selectedCategoryId = '1249';
          state.expanded.add('1249');
          renderTree();
        }
      }
      hunt();
    });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
