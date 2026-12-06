/* georgiaeconomics.com — maps.js
 * County maps of Georgia, drawn as plain inline SVG.
 *
 * December 2026 redesign: the Plotly choropleths (a small state floating in a
 * wide box with a gradient colour bar) are gone. Every map on the site now uses
 * the home page's look — counties in five classed shades with white borders,
 * a legend that says how many counties fall in each class, a hover label, and
 * a click that opens the county's profile. No Plotly, no GeoJSON download: the
 * outlines come pre-projected from /data/ga_county_shapes.json (36 KB, built
 * once by scripts/build_county_shapes.py).
 *
 * The public API is unchanged, so pages did not need editing:
 *   gaMaps.drawGAChoropleth(elId, points, opts)       one map
 *   gaMaps.drawGATimeChoropleth(elId, frames, opts)   map + month slider + play
 *   gaMaps.renderLeaderboards(containerId, points, opts)
 *
 * points: [{ fips: '13121', value: 4.2, label: 'Fulton', hoverText?: '<b>…</b>' }]
 * opts:   metricLabel, unit ('%' | '$' | ''), valueFormatter(v),
 *         colorscale: 'sequential' (default) | 'diverging' | 'inverse' | [stops]
 *                     — 'diverging' greys out negative values (decline) and
 *                       ramps positive ones; everything else is one amber ramp,
 *         legend: 'side' (default on wide panels) | 'below',
 *         frameDuration (time map only).
 * Options from the Plotly era (zmin, zmax, bgcolor, fill, horizontalColorbar,
 * title …) are accepted and ignored.
 *
 * Click behaviour: a county opens /counties/<slug>/. A page that wants something
 * else (the metro map opens metro reports) registers el.on('plotly_click', fn),
 * exactly as it did with Plotly; fn receives { points: [{ location: fips }] }.
 */

(function () {
'use strict';

const GA_STATE_FIPS = '13';

/* ---------- Brand tokens (mirror :root in /styles.css) ---------- */
const BRAND_MAP = {
  navy: '#231f20',
  mustard: '#f7941e',
  teal: '#2f6b45',
  coral: '#a8432f',
  peach: '#f7b45c',
  peachDeep: '#c9740f',
  peachPale: '#fde8cc',
  cream: '#f6f5f2',
  mapBg: '#ffffff',
  ink: '#231f20',
  inkSoft: '#5f5a55',
  border: '#dcd9d4',
};

/* Five-class ramps. Sequential: pale amber -> deep brown. Diverging: two greys
   for decline, then the first three ambers for growth. */
const RAMP_SEQUENTIAL = ['#fdeed8', '#fbd3a0', '#f7941e', '#b3610a', '#5a2f06'];
const RAMP_DIVERGING  = ['#8f8a85', '#d9d6d1', '#fbd3a0', '#f7941e', '#b3610a'];
const NO_DATA = '#eeece9';

/* Kept so older code that reads these names does not break. */
const SCALE_SEQUENTIAL = RAMP_SEQUENTIAL.map((c, i) => [i / 4, c]);
const SCALE_DIVERGING  = RAMP_DIVERGING.map((c, i) => [i / 4, c]);
const SCALE_INVERSE    = SCALE_SEQUENTIAL;

/* ---------- County outlines (cached) ---------- */
let _shapesPromise = null;
function loadShapes() {
  if (!_shapesPromise) {
    _shapesPromise = fetch('/data/ga_county_shapes.json').then(r => {
      if (!r.ok) throw new Error('county shapes ' + r.status);
      return r.json();
    });
  }
  return _shapesPromise;
}
/* Legacy name; some pages awaited it to warm the cache. */
function loadUSCountiesGeoJSON() { return loadShapes(); }

/* ---------- Format helpers ---------- */
function fmtPct(v, digits) {
  if (v == null || isNaN(v)) return '—';
  return Number(v).toFixed(digits == null ? 1 : digits) + '%';
}
function fmtNum(v, digits) {
  if (v == null || isNaN(v)) return '—';
  return Number(v).toLocaleString('en-US', { maximumFractionDigits: digits == null ? 0 : digits });
}
function fmtMoney(v) {
  if (v == null || isNaN(v)) return '—';
  return '$' + Number(v).toLocaleString('en-US', { maximumFractionDigits: 0 });
}
function _formatter(opts) {
  const unit = opts.unit || '';
  return opts.valueFormatter || (v => {
    if (unit === '%') return fmtPct(v, 1);
    if (unit === '$') return fmtMoney(v);
    return fmtNum(v, Math.abs(v) < 20 && v % 1 !== 0 ? 1 : 0);
  });
}
function _esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
function _finite(values) { return values.filter(v => typeof v === 'number' && isFinite(v)); }

/* ---------- Class breaks ----------
 * Up to four break points -> five classes, on ROUND numbers a reader would
 * choose by hand: "$50,000 to $60,000", "3.0 to 3.5%", "10,000 to 20,000".
 *
 * Start from the data's quintiles, then snap them:
 *   - evenly spread data  -> multiples of one round step (0.5, 5, 10,000 …)
 *   - long-tailed data (a few very large counties: population, jobs)
 *                         -> the 1-2-5 ladder (10k, 20k, 50k, 100k …)
 * Snapping can merge two quintiles into one break; when that leaves a class
 * short, a break is added for the top tail so the extremes stay visible.
 * 'diverging' data always breaks at zero.
 */
function _quantile(sorted, p) {
  return sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(p * (sorted.length - 1))))];
}
function _roundStep(raw) {
  // Nearest of 1, 2, 5 x 10^k (compared on a log scale).
  if (!(raw > 0)) return 1;
  const k = Math.floor(Math.log10(raw));
  let best = null;
  [1, 2, 5, 10].forEach(m => {
    const c = m * Math.pow(10, k);
    if (best === null || Math.abs(Math.log(c / raw)) < Math.abs(Math.log(best / raw))) best = c;
  });
  return best;
}
function _fix(x) { return Number(x.toPrecision(10)); }
function _breaks(values, diverging, fmt) {
  const v = _finite(values).sort((a, b) => a - b);
  if (v.length < 5) return [];
  const lo = v[0], hi = v[v.length - 1];
  if (!(hi > lo)) return [];
  const neg = v.filter(x => x < 0), pos = v.filter(x => x >= 0);
  const split = diverging && neg.length >= 2 && pos.length >= 3;
  const q = split ? [_quantile(neg, 0.5), 0, _quantile(pos, 1 / 3), _quantile(pos, 2 / 3)]
                  : [0.2, 0.4, 0.6, 0.8].map(p => _quantile(v, p));
  const tail = _quantile(v, 0.95);
  const longTail = !split && q[0] > 0 && q[3] / q[0] > 4;
  let snap;
  if (longTail) {
    snap = x => (x > 0 ? _roundStep(x) : 0);
  } else {
    const spread = split ? (q[3] - 0) / 2 : (q[3] - q[0]) / 3;
    const step = _roundStep(spread > 0 ? spread : (hi - lo) / 5);
    snap = x => _fix(Math.round(x / step) * step);
  }
  const out = [];
  const add = x => {
    const b = x === 0 ? 0 : snap(x);
    const dup = out.some(o => o === b || (fmt && fmt(o) === fmt(b)));
    if (b > lo && b <= hi && !dup) out.push(b);
  };
  q.forEach(add);
  if (out.length < 4) add(tail);
  out.sort((a, b) => a - b);
  if (out.length < 2) {
    // Lopsided data — most counties share the lowest value (e.g. a crop grown in
    // a handful of counties). Give that floor its own class and split the rest.
    const rest = v.filter(x => x > lo);
    if (rest.length >= 4) {
      const r = [rest[0]];
      [0.4, 0.7, 0.9].forEach(p => { const b = _roundStep(_quantile(rest, p)); if (b > r[r.length - 1] && b <= hi) r.push(b); });
      r.floor = lo;
      return r;
    }
  }
  return out;
}
function _classOf(value, breaks) {
  let i = 0;
  while (i < breaks.length && value >= breaks[i]) i++;
  return i;
}
function _classes(values, opts) {
  const diverging = opts.colorscale === 'diverging' && _finite(values).some(x => x < 0);
  const fmt = _formatter(opts);
  const breaks = _breaks(values, diverging, fmt);
  const ramp = diverging && breaks.indexOf(0) === 1 ? RAMP_DIVERGING : RAMP_SEQUENTIAL;
  const n = breaks.length + 1;
  // With fewer than five classes, spread them across the ramp.
  const colors = [];
  for (let i = 0; i < n; i++) colors.push(ramp[n === 1 ? 2 : Math.round(i * (ramp.length - 1) / (n - 1))]);
  const f0 = b => (b === 0 ? '0' : fmt(b));
  const labels = colors.map((_, i) => {
    if (n === 1) return 'All counties';
    if (i === 0) return breaks.floor !== undefined ? f0(breaks.floor) : (breaks[0] === 0 ? 'Below 0' : 'Under ' + f0(breaks[0]));
    if (i === n - 1) return f0(breaks[i - 1]) + ' and up';
    return f0(breaks[i - 1]) + ' to ' + f0(breaks[i]);
  });
  return { breaks, colors, labels };
}

/* ---------- The map component ---------- */
function _build(el, shapes, opts) {
  const NS = 'http://www.w3.org/2000/svg';
  el.classList.add('gm');
  el.classList.remove('map-failed');
  el.style.height = 'auto'; el.style.minHeight = '0'; el.style.padding = '0';
  el.innerHTML = '';
  const side = opts.legend !== 'below' && (el.clientWidth || 900) >= 640;
  el.classList.toggle('gm--side', side);

  const canvas = document.createElement('div'); canvas.className = 'gm__canvas';
  const svg = document.createElementNS(NS, 'svg');
  svg.setAttribute('viewBox', '0 0 ' + shapes.w + ' ' + shapes.h);
  svg.setAttribute('role', 'img');
  const paths = {};
  Object.keys(shapes.counties).forEach(fips => {
    const c = shapes.counties[fips];
    const a = document.createElementNS(NS, 'a');
    a.setAttribute('href', '/counties/' + c.s + '/');
    a.setAttribute('tabindex', '-1');
    a.setAttribute('aria-label', c.n + ' County');
    const p = document.createElementNS(NS, 'path');
    p.setAttribute('d', c.d); p.setAttribute('fill', NO_DATA);
    a.appendChild(p); svg.appendChild(a);
    paths[fips] = p;
    a.addEventListener('mousemove', e => showTip(e, fips));
    a.addEventListener('mouseleave', () => { tip.hidden = true; });
    a.addEventListener('click', e => {
      if (typeof el._geClick === 'function') { e.preventDefault(); el._geClick({ points: [{ location: fips }] }); }
    });
  });
  canvas.appendChild(svg);
  const tip = document.createElement('div'); tip.className = 'gm__tip'; tip.hidden = true;
  canvas.appendChild(tip);

  const aside = document.createElement('div'); aside.className = 'gm__side';
  const title = document.createElement('div'); title.className = 'gm__title';
  const legend = document.createElement('div'); legend.className = 'gm__legend';
  aside.appendChild(title); aside.appendChild(legend);
  const controls = document.createElement('div'); controls.className = 'gm__controls'; controls.hidden = true;

  const left = document.createElement('div'); left.className = 'gm__left';
  left.appendChild(canvas); left.appendChild(controls);
  el.appendChild(left); el.appendChild(aside);

  // Plotly-compatible hook: el.on('plotly_click', fn) overrides the default click.
  el.on = function (evt, fn) { if (evt === 'plotly_click') el._geClick = fn; return el; };
  if (typeof el._geClick !== 'function') el._geClick = null;   // keep a handler across redraws

  let current = {};
  function showTip(e, fips) {
    const d = current[fips], r = canvas.getBoundingClientRect();
    tip.innerHTML = d ? d.html : '<b>' + _esc(shapes.counties[fips].n) + ' County</b><span>no data</span>';
    tip.hidden = false;
    tip.style.left = Math.max(80, Math.min(r.width - 80, e.clientX - r.left)) + 'px';
    tip.style.top = Math.max(40, e.clientY - r.top) + 'px';
  }

  function paint(points, cls, when) {
    const fmt = _formatter(opts);
    const counts = cls.colors.map(() => 0);
    current = {};
    Object.keys(paths).forEach(f => paths[f].setAttribute('fill', NO_DATA));
    points.forEach(d => {
      const p = paths[d.fips];
      if (!p) return;
      const ok = typeof d.value === 'number' && isFinite(d.value);
      if (ok) { const i = _classOf(d.value, cls.breaks); counts[i]++; p.setAttribute('fill', cls.colors[i]); }
      const name = d.label || (shapes.counties[d.fips] || {}).n || d.fips;
      current[d.fips] = {
        html: d.hoverText ? '<span class="gm__tiphtml">' + d.hoverText.replace(/<br>\s*<i>.*?<\/i>/i, '') + '</span>'
                          : '<b>' + _esc(name) + ' County</b><span>' + _esc(ok ? fmt(d.value) : 'no data') + '</span>',
      };
    });
    const label = (opts.metricLabel || 'Value') + (when ? ' · ' + when : '');
    title.textContent = label;
    legend.innerHTML = cls.colors.map((c, i) =>
      '<div class="gm__leg"><i style="background:' + c + '"></i><span>' + _esc(cls.labels[i]) + '</span><small>' +
      counts[i] + (counts[i] === 1 ? ' county' : ' counties') + '</small></div>').join('');
    svg.setAttribute('aria-label', 'Map of Georgia counties shaded by ' + (opts.metricLabel || 'value').toLowerCase() + (when ? ', ' + when : '') + '.');
  }
  return { paint, controls };
}

function _fail(el, e) {
  if (window.console) console.warn('map failed:', e);
  if (el) { el.classList.add('map-failed'); el.innerHTML = '<a class="map-fallback" href="/counties/">Explore all 159 Georgia counties →</a>'; }
}

/* ---------- drawGAChoropleth: one map ---------- */
async function drawGAChoropleth(elId, dataPoints, opts) {
  opts = opts || {};
  const el = document.getElementById(elId);
  if (!el) return;
  try {
    const shapes = await loadShapes();
    const ui = _build(el, shapes, opts);
    ui.paint(dataPoints, _classes(dataPoints.map(d => d.value), opts), null);
  } catch (e) { _fail(el, e); }
}

/* ---------- drawGATimeChoropleth: map + month slider ----------
 * framesByDate: [{ date: '2026-03', points: [...] }] oldest first. Classes are
 * computed across ALL frames so a colour means the same thing in every month.
 */
function _monthLabel(ym) {
  const m = /^(\d{4})-(\d{2})$/.exec(String(ym));
  if (!m) return String(ym);
  return new Date(Number(m[1]), Number(m[2]) - 1, 1).toLocaleString('en-US', { month: 'long', year: 'numeric' });
}
async function drawGATimeChoropleth(elId, framesByDate, opts) {
  opts = opts || {};
  const el = document.getElementById(elId);
  if (!el || !framesByDate || !framesByDate.length) return;
  try {
    const shapes = await loadShapes();
    const ui = _build(el, shapes, opts);
    const all = [];
    framesByDate.forEach(f => f.points.forEach(p => all.push(p.value)));
    const cls = _classes(all, opts);
    const last = framesByDate.length - 1;
    const c = ui.controls;
    c.hidden = false;
    c.innerHTML = '<button type="button" class="gm__play" aria-label="Play the months in order">Play</button>' +
      '<input type="range" min="0" max="' + last + '" step="1" value="' + last + '" aria-label="Month">' +
      '<span class="gm__when"></span>';
    const btn = c.querySelector('button'), range = c.querySelector('input'), when = c.querySelector('.gm__when');
    let timer = null;
    function show(i) {
      const f = framesByDate[i];
      range.value = i; when.textContent = _monthLabel(f.date);
      ui.paint(f.points, cls, _monthLabel(f.date));
    }
    function stop() { clearInterval(timer); timer = null; btn.textContent = 'Play'; }
    btn.addEventListener('click', () => {
      if (timer) { stop(); return; }
      btn.textContent = 'Pause';
      let i = Number(range.value) >= last ? 0 : Number(range.value) + 1;
      show(i);
      timer = setInterval(() => { if (i >= last) { stop(); return; } show(++i); }, opts.frameDuration || 700);
    });
    range.addEventListener('input', () => { stop(); show(Number(range.value)); });
    show(last);
  } catch (e) { _fail(el, e); }
}

/* ---------- Best & worst leaderboards ----------
 * Fills two tables next to a map. containerId holds two .leaderboard children:
 *   <div class="leaderboard" data-role="best">  <table><tbody></tbody></table> </div>
 *   <div class="leaderboard" data-role="worst"> <table><tbody></tbody></table> </div>
 */
function renderLeaderboards(containerId, dataPoints, opts) {
  opts = opts || {};
  const n = opts.topN || 5;
  const direction = opts.lowerIsBetter ? 1 : -1; // -1: high = best (e.g. income); 1: low = best (e.g. unemployment)
  const sorted = dataPoints.filter(d => typeof d.value === 'number' && isFinite(d.value))
    .sort((a, b) => direction * (a.value - b.value));
  const best  = sorted.slice(0, n);
  const worst = sorted.slice(-n).reverse();
  const fmt = _formatter(opts);
  const container = document.getElementById(containerId);
  if (!container) return;
  const fill = (role, rows) => {
    const tbody = container.querySelector(`[data-role="${role}"] tbody`);
    if (!tbody) return;
    tbody.innerHTML = rows.map(r => `<tr><td>${_esc(r.label || r.fips)}</td><td>${_esc(fmt(r.value))}</td></tr>`).join('');
  };
  fill('best',  best);
  fill('worst', worst);
}

/* Export to window for use in pages */
window.gaMaps = {
  drawGAChoropleth,
  drawGATimeChoropleth,
  renderLeaderboards,
  loadUSCountiesGeoJSON,
  loadShapes,
  BRAND_MAP,
  SCALE_SEQUENTIAL,
  SCALE_DIVERGING,
  SCALE_INVERSE,
  GA_STATE_FIPS,
};

/* These names were page-level globals before this file became a module; keep
   them reachable for any inline script that leaned on them. */
['fmtPct', 'fmtNum', 'fmtMoney'].forEach(function (n, i) {
  if (!(n in window)) window[n] = [fmtPct, fmtNum, fmtMoney][i];
});
if (!('BRAND_MAP' in window)) window.BRAND_MAP = BRAND_MAP;
})();
