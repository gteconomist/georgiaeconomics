/* Shared helpers for the four /industries/ pages (film, automotive, data centers,
   agriculture). Loaded WITHOUT defer, after app.js, outside the GEN:HEAD markers.

   The rule these pages follow (Dec 2026 cleanup): every number shown comes from a
   named, checkable source and carries the year of the data — not the date the
   pipeline last ran. Each section of data/<page>.json has a _meta entry:

     { source, source_url, data_year, stale_after, last_updated | last_verified }

   badge()  -> "2025 data" chip beside a heading (orange once stale_after passes)
   source() -> "Source: <linked name>. Retrieved Nov 8, 2026." under a chart
   A section whose data is missing is hidden outright (hide()) — never shown empty,
   never back-filled with a placeholder. */
window.GEI = (function () {
  'use strict';

  var COLORS = {
    navy: '#231f20', peachDeep: '#c9740f', peach: '#f7b45c', peachPale: '#fde8cc',
    mustard: '#f7941e', teal: '#3f7d52', coral: '#a8432f', grid: '#b8b0a4', khaki: '#9c867a'
  };
  var MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function fmtDate(iso) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || '');
    return m ? MONTHS[+m[2] - 1] + ' ' + (+m[3]) + ', ' + m[1] : '';
  }
  function today() { return new Date().toISOString().slice(0, 10); }
  function isStale(meta) { return !!(meta && meta.stale_after && today() > meta.stale_after); }

  function hide(id) { var el = $(id); if (el) el.style.display = 'none'; }
  function show(id) { var el = $(id); if (el) el.style.display = ''; }
  function text(id, v) { var el = $(id); if (el) el.textContent = v; }

  /* "2025 data" / "FY2026" chip. No data year -> no chip. */
  function badge(id, meta, fmt) {
    var el = $(id);
    if (!el) return;
    if (!meta || meta.data_year == null) { el.style.display = 'none'; return; }
    el.textContent = fmt ? fmt(meta.data_year) : meta.data_year + ' data';
    if (isStale(meta)) { el.classList.add('stale'); el.title = 'A newer release may be available.'; }
  }

  /* Source line with a link to the publisher and the retrieval / verification date. */
  function source(id, meta, note) {
    var el = $(id);
    if (!el) return;
    if (!meta || !meta.source) { el.style.display = 'none'; return; }
    var name = esc(meta.source);
    var html = 'Source: ' + (meta.source_url
      ? '<a href="' + esc(meta.source_url) + '" target="_blank" rel="noopener">' + name + '</a>' : name) + '.';
    if (meta.last_verified) html += ' Checked against the source ' + esc(fmtDate(meta.last_verified)) + '.';
    else if (meta.last_updated) html += ' Retrieved ' + esc(fmtDate(meta.last_updated)) + '.';
    if (note) html += ' ' + note;
    el.innerHTML = html;
  }

  /* Banner naming any section whose next release should already be out. */
  function staleBanner(metaAll, labels) {
    var names = Object.keys(labels).filter(function (k) { return isStale((metaAll || {})[k]); })
      .map(function (k) { return labels[k]; });
    if (!names.length) return;
    text('stale-banner-text', 'A newer release may be available for: ' + names.join(', ') +
      '. The figures shown are the latest this site has retrieved; each is labelled with its data year.');
    show('stale-banner');
  }

  /* KPI year-over-year line. goodUp: a rise is good news (jobs, output). */
  function yoy(id, pct, suffix) {
    var el = $(id);
    if (!el) return;
    if (pct == null) { el.textContent = suffix || ''; return; }
    el.textContent = (pct >= 0 ? '+' : '') + pct.toFixed(1) + '% from a year earlier';
    el.classList.add(pct >= 0 ? 'down' : 'up');   // site CSS: .down = green, .up = red
  }

  function load(name) {
    return fetch('/data/' + name + '.json?v=' + today()).then(function (r) {
      if (!r.ok) throw new Error(name + '.json HTTP ' + r.status);
      return r.json();
    });
  }

  /* Run a page's init after deferred scripts (Chart.js) are ready. */
  function boot(init, label) {
    document.addEventListener('DOMContentLoaded', function () {
      Promise.resolve().then(init).catch(function (err) {
        console.error(label + ' init failed:', err);
        document.querySelector('main').insertAdjacentHTML('beforeend',
          '<div style="padding:20px; color:var(--coral); font-weight:600;">Could not load this page’s data. Please try again shortly.</div>');
      });
    });
  }

  function axis(extra) {
    return Object.assign({ grid: { color: COLORS.grid, borderDash: [3, 4] },
      ticks: { color: COLORS.navy, font: { size: 11 } } }, extra || {});
  }
  function xaxis(extra) {
    return Object.assign({ grid: { display: false }, ticks: { color: COLORS.navy, font: { size: 11 } } }, extra || {});
  }

  /* Simple bar or line chart over a list of years. */
  function series(canvasId, kind, labels, values, color, tick, tip) {
    var ctx = $(canvasId).getContext('2d');
    var ds = { data: values, borderWidth: 0, backgroundColor: color };
    if (kind === 'line') {
      ds = { data: values, borderColor: color, backgroundColor: color + '22', fill: true, tension: 0.25,
             pointRadius: 3.5, pointBackgroundColor: color, borderWidth: 2.5, spanGaps: false };
    }
    return new Chart(ctx, {
      type: kind, data: { labels: labels, datasets: [ds] },
      options: {
        responsive: true, maintainAspectRatio: false,
        scales: { x: xaxis(), y: axis({ beginAtZero: true, ticks: { color: COLORS.navy, font: { size: 11 }, callback: tick } }) },
        plugins: { legend: { display: false }, tooltip: { callbacks: { label: function (it) { return tip(it.parsed.y, it.dataIndex); } } } }
      }
    });
  }

  /* Horizontal state-ranking bars. rows: [{state, value, rank, color}] */
  function ranking(canvasId, rows, tick, tip) {
    var ctx = $(canvasId).getContext('2d');
    return new Chart(ctx, {
      type: 'bar',
      data: { labels: rows.map(function (r) { return r.state; }),
              datasets: [{ data: rows.map(function (r) { return r.value; }),
                           backgroundColor: rows.map(function (r) { return r.color; }), borderWidth: 0 }] },
      options: {
        indexAxis: 'y', responsive: true, maintainAspectRatio: false,
        scales: { x: axis({ beginAtZero: true, ticks: { color: COLORS.navy, font: { size: 11 }, callback: tick } }),
                  y: { grid: { display: false }, ticks: { color: COLORS.navy, font: { size: 13, weight: 'bold' } } } },
        plugins: { legend: { display: false },
                   tooltip: { callbacks: { label: function (it) { return tip(it.parsed.x, rows[it.dataIndex]); } } } }
      }
    });
  }

  return { COLORS: COLORS, $: $, esc: esc, fmtDate: fmtDate, isStale: isStale, hide: hide, show: show, text: text,
           badge: badge, source: source, staleBanner: staleBanner, yoy: yoy, load: load, boot: boot,
           series: series, ranking: ranking, axis: axis, xaxis: xaxis };
})();
