/* georgiaeconomics.com — /counties/ (stage 3 of the 2026 redesign)
 *
 * 1. The county map with a tab per measure (maps.js draws it). Unemployment
 *    keeps its 12-month slider; the other measures are single snapshots.
 * 2. Sorting and filtering for the table of all 159 counties, which
 *    scripts/generate_county_pages.py writes into the page as plain HTML.
 */
(function () {
  "use strict";
  var GE = window.GE;
  function $(id) { return document.getElementById(id); }

  /* ── table: sort + filter ───────────────────────────────────────────── */
  function table() {
    var t = $("ci-table"), filter = $("ci-filter");
    if (!t) return;
    var body = t.tBodies[0], heads = Array.prototype.slice.call(t.tHead.rows[0].cells);
    heads.forEach(function (th, col) {
      th.querySelector("button").addEventListener("click", function () {
        var dir = th.getAttribute("aria-sort") === "ascending" ? -1 : (th.getAttribute("aria-sort") === "descending" ? 1 : (th.getAttribute("data-sort") === "num" ? -1 : 1));
        var num = th.getAttribute("data-sort") === "num";
        var rows = Array.prototype.slice.call(body.rows);
        rows.sort(function (a, b) {
          var x = a.cells[col].getAttribute("data-v"), y = b.cells[col].getAttribute("data-v");
          if (num) {
            if (x === "" && y === "") return 0;
            if (x === "") return 1;          // blanks always last
            if (y === "") return -1;
            return dir * (Number(x) - Number(y));
          }
          return dir * x.localeCompare(y);
        });
        rows.forEach(function (r) { body.appendChild(r); });
        heads.forEach(function (h) { h.setAttribute("aria-sort", "none"); });
        th.setAttribute("aria-sort", dir === 1 ? "ascending" : "descending");
      });
    });
    if (filter) {
      filter.addEventListener("input", function () {
        var q = filter.value.trim().toLowerCase();
        Array.prototype.forEach.call(body.rows, function (r) { r.hidden = !!q && r.getAttribute("data-q").indexOf(q) < 0; });
      });
      filter.addEventListener("keydown", function (e) {
        if (e.key !== "Enter") return;
        var first = Array.prototype.filter.call(body.rows, function (r) { return !r.hidden; })[0];
        if (first && filter.value.trim()) location.href = first.querySelector("a").getAttribute("href");
      });
    }
  }

  /* ── map: one tab per measure ───────────────────────────────────────── */
  var usd = function (v) { return "$" + Math.round(v).toLocaleString("en-US"); };
  var pct = function (v) { return v.toFixed(1) + "%"; };
  var spct = function (v) { return (v >= 0 ? "+" : "\u2212") + Math.abs(v).toFixed(1) + "%"; };
  var int = function (v) { return Math.round(v).toLocaleString("en-US"); };
  var sint = function (v) { return (v >= 0 ? "+" : "\u2212") + Math.abs(Math.round(v)).toLocaleString("en-US"); };

  function map() {
    var tabs = $("ci-tabs");
    if (!tabs || !GE || !window.gaMaps) return;
    Promise.all([GE.data("counties"), GE.data("county_metrics"), GE.data("county_compare"), GE.data("county_index")]).then(function (res) {
      var C = res[0], M = res[1], X = res[2], IDX = res[3].counties, layers = [];
      var names = {}, bySlug = {};
      Object.keys(IDX).forEach(function (f) { names[f] = IDX[f].name; bySlug[IDX[f].slug] = f; });
      function fromMetrics(key) {
        return Object.keys(M.counties).map(function (f) { return { fips: f, label: M.counties[f].name, value: M.counties[f][key] }; });
      }
      function fromCompare(key) {
        var i = X.metrics.map(function (m) { return m.key; }).indexOf(key);
        return Object.keys(X.counties).map(function (s) { return { fips: bySlug[s], label: X.counties[s].name, value: X.counties[s].v[i] }; });
      }
      var src = {};
      (M.metrics || []).forEach(function (m) { src[m.key] = m.source; });
      var frames = C.frames || [];
      if (frames.length) layers.push({ tab: "Unemployment", label: "Unemployment rate", frames: frames, fmt: pct, low: true,
        title: "Where unemployment is lowest and highest", source: "BLS LAUS, monthly, not seasonally adjusted" });
      layers.push({ tab: "Jobs", label: "Jobs", points: fromCompare("jobs"), fmt: int, title: "Where the jobs are", source: "BLS QCEW, by place of work" });
      layers.push({ tab: "Job growth", label: "Jobs, change from a year ago", points: fromCompare("jobs_yoy"), fmt: spct, scale: "diverging", title: "Where jobs are growing and shrinking", source: "BLS QCEW, year over year" });
      layers.push({ tab: "Weekly wage", label: "Average weekly wage", points: fromCompare("wage"), fmt: usd, title: "Where jobs pay the most", source: "BLS QCEW, by place of work" });
      layers.push({ tab: "Household income", label: "Median household income", points: fromMetrics("median_income"), fmt: usd, title: "Where households earn the most", source: src.median_income });
      layers.push({ tab: "Poverty", label: "Poverty rate", points: fromMetrics("poverty_rate"), fmt: pct, low: true, title: "Where poverty is lowest and highest", source: src.poverty_rate });
      layers.push({ tab: "Home value", label: "Median home value", points: fromMetrics("median_home_value"), fmt: usd, title: "Where homes cost the most", source: src.median_home_value });
      layers.push({ tab: "Population change", label: "Population change, 5 years", points: fromMetrics("population_change"), fmt: spct, scale: "diverging", title: "Where Georgia is growing and shrinking", source: src.population_change });
      layers.push({ tab: "Net migration", label: "Net migration", points: fromMetrics("net_migration"), fmt: sint, scale: "diverging", title: "Where people are moving to and from", source: src.net_migration });
      layers.push({ tab: "GDP per capita", label: "GDP per capita", points: fromMetrics("gdp_per_capita"), fmt: usd, title: "Where output per resident is highest", source: src.gdp_per_capita });
      layers = layers.filter(function (L) { return L.frames || (L.points && L.points.some(function (p) { return typeof p.value === "number"; })); });

      function show(i) {
        var L = layers[i], opts = { metricLabel: L.label, valueFormatter: L.fmt, colorscale: L.scale || "sequential", legend: "below" };
        var pts = L.frames ? L.frames[L.frames.length - 1].points : L.points;
        (L.frames ? window.gaMaps.drawGATimeChoropleth("ga-county-map", L.frames, opts) : window.gaMaps.drawGAChoropleth("ga-county-map", pts, opts));
        $("ci-title").textContent = L.title;
        $("ci-source").textContent = L.source || "";
        $("ci-best").textContent = L.low ? "Lowest" : "Highest";
        $("ci-worst").textContent = L.low ? "Highest" : "Lowest";
        window.gaMaps.renderLeaderboards("county-leaderboards", pts, { topN: 5, lowerIsBetter: !!L.low, valueFormatter: L.fmt });
        Array.prototype.forEach.call(tabs.children, function (b, j) { b.setAttribute("aria-pressed", j === i ? "true" : "false"); });
      }
      tabs.innerHTML = layers.map(function (L) { return '<button type="button" aria-pressed="false">' + L.tab + "</button>"; }).join("");
      Array.prototype.forEach.call(tabs.children, function (b, j) { b.addEventListener("click", function () { show(j); }); });
      if (layers.length) show(0);
    }).catch(function (e) { if (window.console) console.warn("counties map failed:", e); });
  }

  function start() { table(); map(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
