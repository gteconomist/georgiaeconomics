/* georgiaeconomics.com — home page behaviour (December 2026 redesign)
 *
 * Renders everything below the written lead from ONE file, data/home.json
 * (built nightly by scripts/build_home.py), plus the static county outlines in
 * data/ga_county_shapes.json. No Plotly and no Chart.js on this page: the map
 * and the unemployment chart are plain inline SVG, so the page is light and the
 * look is exactly the design.
 *
 * Loaded with `defer` from index.html, after /assets/app.js (window.GE).
 * Every section fails soft: if its data is missing the static markup stays.
 */
(function () {
  "use strict";
  var GE = window.GE;
  if (!GE) return;
  var SVG = "http://www.w3.org/2000/svg";

  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  function signed(v, d) { return (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(d == null ? 1 : d) + "%"; }
  function dirOf(v) { return v > 0.05 ? "up" : (v < -0.05 ? "dn" : ""); }

  /* ── KPI strip ───────────────────────────────────────────────────────── */
  function kpis(cards) {
    var el = $("hm-kpis");
    if (!el || !cards || !cards.length) return;
    el.innerHTML = cards.map(function (c) {
      var t = (c.trend === "good" || c.trend === "bad") ? c.trend : "";
      return '<a class="hm-kpi" href="' + esc(c.href) + '"><span class="lbl">' + esc(c.label) + '</span>' +
             '<span class="hm-kpi__v">' + esc(c.value) + '</span>' +
             '<span class="hm-kpi__d ' + t + '">' + esc(c.delta) + "</span></a>";
    }).join("");
  }

  /* ── County map ──────────────────────────────────────────────────────── */
  function countyMap(layers, shapes) {
    var canvas = $("hm-map-canvas"), tabs = $("hm-map-tabs");
    if (!canvas || !tabs || !layers || !layers.length || !shapes || !shapes.counties) return;
    var current = 0, paths = {};

    var svg = document.createElementNS(SVG, "svg");
    svg.setAttribute("viewBox", "0 0 " + shapes.w + " " + shapes.h);
    svg.setAttribute("role", "img");
    Object.keys(shapes.counties).forEach(function (fips) {
      var c = shapes.counties[fips];
      var a = document.createElementNS(SVG, "a");
      a.setAttribute("href", "/counties/" + c.s + "/");
      a.setAttribute("tabindex", "-1");            // 159 tab stops would bury the page; search + A–Z cover keyboard use
      a.setAttribute("aria-label", c.n + " County");
      var p = document.createElementNS(SVG, "path");
      p.setAttribute("d", c.d);
      p.setAttribute("fill", "#e9e7e3");
      a.appendChild(p); svg.appendChild(a);
      paths[fips] = { path: p, name: c.n };
      a.addEventListener("mousemove", function (e) { tip(e, fips); });
      a.addEventListener("mouseleave", hideTip);
    });
    canvas.innerHTML = "";
    canvas.appendChild(svg);
    (shapes.cities || []).forEach(function (c) {
      var s = document.createElement("span");
      s.className = "hm-city" + (c.x > 85 ? " hm-city--left" : "");
      s.style.left = c.x + "%"; s.style.top = c.y + "%";
      s.innerHTML = "<i></i>" + esc(c.n);
      canvas.appendChild(s);
    });
    var tipEl = document.createElement("div");
    tipEl.className = "hm-tip"; tipEl.hidden = true;
    canvas.appendChild(tipEl);

    function tip(e, fips) {
      var L = layers[current], v = L.counties[fips], r = canvas.getBoundingClientRect();
      tipEl.innerHTML = "<b>" + esc(paths[fips].name) + " County</b><span>" + esc(v ? v[1] : "n/a") + "</span>";
      tipEl.hidden = false;
      var x = Math.max(70, Math.min(r.width - 70, e.clientX - r.left));
      tipEl.style.left = x + "px"; tipEl.style.top = Math.max(34, e.clientY - r.top) + "px";
    }
    function hideTip() { tipEl.hidden = true; }

    function list(label, rows) {
      return '<div class="hm-list"><div class="lbl hm-list__h">' + esc(label) + "</div>" + rows.map(function (r) {
        var c = shapes.counties[r.f];
        return '<a href="/counties/' + (c ? c.s : "") + '/"><span>' + esc(r.n) + '</span><span class="num">' + esc(r.v) + "</span></a>";
      }).join("") + "</div>";
    }

    function show(i) {
      current = i;
      var L = layers[i];
      Object.keys(paths).forEach(function (fips) {
        var v = L.counties[fips];
        paths[fips].path.setAttribute("fill", v ? L.legend[v[0]].color : "#e9e7e3");
      });
      svg.setAttribute("aria-label", "Map of Georgia's 159 counties shaded by " + L.tab.toLowerCase() + ". " + L.title + ".");
      $("hm-map-title").textContent = L.title;
      $("hm-map-source").textContent = L.source;
      $("hm-map-legend").innerHTML = L.legend.map(function (g) {
        return '<div class="hm-leg"><i style="background:' + esc(g.color) + '"></i><span>' + esc(g.label) + "</span><small>" + g.n + (g.n === 1 ? " county" : " counties") + "</small></div>";
      }).join("");
      $("hm-map-lists").innerHTML = list(L.topLabel, L.top) + list(L.botLabel, L.bot);
      Array.prototype.forEach.call(tabs.children, function (b, j) { b.setAttribute("aria-pressed", j === i ? "true" : "false"); });
    }

    tabs.innerHTML = layers.map(function (L) { return '<button type="button" aria-pressed="false">' + esc(L.tab) + "</button>"; }).join("");
    Array.prototype.forEach.call(tabs.children, function (b, j) { b.addEventListener("click", function () { show(j); }); });
    show(0);
  }

  /* ── Unemployment chart (inline SVG) ─────────────────────────────────── */
  function laborChart(L) {
    var el = $("hm-labor-chart");
    if (!el || !L || !L.series || L.series.length < 6) return;
    var s = L.series, n = s.length;
    // Drawn at the container's real pixel size (and redrawn on resize) so the
    // labels stay 12px instead of shrinking with the chart on a phone.
    var W = Math.max(280, Math.round(el.clientWidth || 840));
    var H = Math.round(Math.max(210, Math.min(330, W * 0.5)));
    var X0 = 36, X1 = W - 8, Y0 = 26, Y1 = H - 30;
    var vals = s.map(function (p) { return p[1]; });
    var lo = Math.floor(Math.min.apply(null, vals)) - 0.5, hi = Math.ceil(Math.max.apply(null, vals)) + 0.5;
    if (lo < 0) lo = 0;
    function x(i) { return X0 + (X1 - X0) * i / (n - 1); }
    function y(v) { return Y1 - (v - lo) / (hi - lo) * (Y1 - Y0); }
    var out = [];
    for (var g = Math.ceil(lo + 0.01); g < hi; g++) {
      out.push('<path d="M' + X0 + " " + y(g).toFixed(1) + "H" + X1 + '" stroke="#e4e2df"/>');
      out.push('<text x="0" y="' + (y(g) + 4).toFixed(1) + '">' + g + "%</text>");
    }
    out.push('<path d="M' + X0 + " " + Y1 + "H" + X1 + '" stroke="#231f20"/>');
    var lastYear = null;
    s.forEach(function (p, i) {
      var yr = p[0].slice(0, 4);
      if (yr !== lastYear && (i === 0 || p[0].slice(5, 7) === "01")) {
        out.push('<text x="' + x(i).toFixed(1) + '" y="' + (Y1 + 20) + '"' + (i > n - 4 ? ' text-anchor="end"' : "") + ">" + yr + "</text>");
      }
      lastYear = yr;
    });
    out.push('<path fill="none" stroke="#231f20" stroke-width="2.2" stroke-linejoin="round" d="M' +
      s.map(function (p, i) { return x(i).toFixed(1) + "," + y(p[1]).toFixed(1); }).join("L") + '"/>');
    // Annotations: where it started, the low point, and the latest reading.
    var iMin = 0;
    vals.forEach(function (v, i) { if (v < vals[iMin]) iMin = i; });
    var last = s[n - 1], first = s[0];
    out.push('<text x="' + X0 + '" y="' + Math.max(12, y(first[1]) - 10).toFixed(1) + '" style="fill:#231f20">' + first[1].toFixed(1) + "% in " + GE.fmt.month(first[0]).replace(" ", " ’") + "</text>");
    if (iMin > 3 && iMin < n - 6) {
      out.push('<path d="M' + x(iMin).toFixed(1) + " " + (y(vals[iMin]) + 4).toFixed(1) + 'v9" stroke="#231f20"/>');
      out.push('<text x="' + (x(iMin) + 6).toFixed(1) + '" y="' + (y(vals[iMin]) + 22).toFixed(1) + '"' + (x(iMin) > W * 0.6 ? ' text-anchor="end"' : "") + ' style="fill:#231f20">Low: ' + vals[iMin].toFixed(1) + "%, " + GE.fmt.monthLong(s[iMin][0]) + "</text>");
    }
    out.push('<circle cx="' + X1 + '" cy="' + y(last[1]).toFixed(1) + '" r="5" fill="#f7941e" stroke="#231f20" stroke-width="1.5"/>');
    var tail = Math.max.apply(null, vals.slice(-Math.max(3, Math.ceil(n * 0.12))));   // clear the line near the right edge
    out.push('<text x="' + X1 + '" y="' + (y(tail) - 12).toFixed(1) + '" text-anchor="end" style="font-size:15px;font-weight:600;fill:#231f20">' + last[1].toFixed(1) + "%</text>");
    el.style.aspectRatio = W + " / " + H;
    el.innerHTML = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' +
      esc("Line chart of Georgia's unemployment rate from " + GE.fmt.monthLong(first[0]) + " to " + GE.fmt.monthLong(last[0]) +
          ". It was " + first[1].toFixed(1) + " percent at the start, reached a low of " + vals[iMin].toFixed(1) + " percent in " +
          GE.fmt.monthLong(s[iMin][0]) + ", and is " + last[1].toFixed(1) + " percent now.") + '">' + out.join("") + "</svg>";
  }

  function labor(L) {
    if (!L) return;
    if (L.title) $("hm-labor-title").textContent = L.title;
    if (L.asOf) $("hm-labor-kicker").textContent = "Labor market · BLS LAUS and CES · " + L.asOf;
    laborChart(L);
    var redraw = null, lastW = $("hm-labor-chart") ? $("hm-labor-chart").clientWidth : 0;
    window.addEventListener("resize", function () {
      clearTimeout(redraw);
      redraw = setTimeout(function () {
        var w = $("hm-labor-chart") ? $("hm-labor-chart").clientWidth : 0;
        if (w && w !== lastW) { lastW = w; laborChart(L); }
      }, 150);
    });
    var stats = [];
    if (L.payrolls) stats.push(["Payroll jobs", L.payrolls.toLocaleString("en-US") + ' <span class="num ' + (L.payrollsDir || "") + '">' + esc(L.payrollsYoy || "") + "</span>"]);
    if (L.laborForce) stats.push(["Labor force", L.laborForce.toLocaleString("en-US")]);
    if (L.growing) stats.push(["Sectors adding jobs", esc(L.growing)]);
    $("hm-labor-stats").innerHTML = stats.map(function (t) {
      return '<div><div class="lbl">' + t[0] + '</div><div class="hm-stat__v">' + t[1] + "</div></div>";
    }).join("");
    if (L.missing && L.missing.length) {
      $("hm-labor-source").textContent = "Source: BLS Local Area Unemployment Statistics. " + L.missing.join(", ") +
        (L.missing.length === 1 ? " was" : " were") + " not published.";
    }
    var rows = L.sectors || [], el = $("hm-sectors");
    if (!rows.length || !el) return;
    // Diverging bars on one shared scale inside a 116px track.
    var maxPos = Math.max.apply(null, rows.map(function (r) { return Math.max(r.yoy, 0); }).concat([0.1]));
    var maxNeg = Math.max.apply(null, rows.map(function (r) { return Math.max(-r.yoy, 0); }).concat([0.1]));
    var unit = 112 / (maxPos + maxNeg), zero = Math.round(maxNeg * unit) + 2;
    el.innerHTML = rows.map(function (r) {
      var w = Math.max(2, Math.abs(r.yoy) * unit), pos = r.yoy >= 0;
      return '<div class="hm-sec"><span>' + esc(r.name) + '</span>' +
        '<span class="hm-bar" aria-hidden="true" style="--zero:' + zero + 'px"><i class="' + (pos ? "" : "neg") + '" style="width:' + w.toFixed(1) + "px;left:" + (pos ? zero + 1 : zero - w).toFixed(1) + 'px"></i></span>' +
        '<span class="num ' + (pos ? "up" : "dn") + '">' + signed(r.yoy) + '</span><span class="num">' + esc(r.jobs) + "</span></div>";
    }).join("");
  }

  /* ── Metro table ─────────────────────────────────────────────────────── */
  function metros(M) {
    if (!M || !M.rows || !M.rows.length) return;
    if (M.title) $("hm-metro-title").textContent = M.title;
    $("hm-metro-callouts").innerHTML = (M.callouts || []).map(function (c) {
      return '<div class="hm-call"><span>' + esc(c.label) + "</span><span><b>" + esc(c.name) + '</b> <span class="num ' + esc(c.dir) + '">' + esc(c.v) + "</span></span></div>";
    }).join("");
    var all = M.rows.concat(M.state ? [M.state] : []);
    var urLo = Math.min.apply(null, all.map(function (r) { return r.ur; })) - 0.5;
    var urHi = Math.max.apply(null, all.map(function (r) { return r.ur; }));
    var yo = all.filter(function (r) { return r.yoy != null; }).map(function (r) { return r.yoy; });
    var maxPos = Math.max.apply(null, yo.map(function (v) { return Math.max(v, 0); }).concat([0.1]));
    var maxNeg = Math.max.apply(null, yo.map(function (v) { return Math.max(-v, 0); }).concat([0.1]));
    var unit = 62 / (maxPos + maxNeg), zero = Math.round(maxNeg * unit) + 2;
    var median = all.map(function (r) { return r.ur; }).sort(function (a, b) { return a - b; })[Math.floor(all.length / 2)];
    function row(r, state) {
      var w = r.yoy == null ? 0 : Math.max(2, Math.abs(r.yoy) * unit), pos = r.yoy == null || r.yoy >= 0;
      var cells = '<span>' + esc(state ? "Georgia" : r.name) + '</span><span class="num r">' + esc(r.pop) + "</span>" +
        '<span class="hm-cell"><span class="num">' + r.ur.toFixed(1) + '%</span><span class="hm-urbar' + (!state && r.ur > median + 0.3 ? " hi" : "") + '" aria-hidden="true" style="width:' + Math.round((r.ur - urLo) / (urHi - urLo) * 70) + '%"></span></span>' +
        '<span class="num r">' + esc(r.jobs) + "</span>" +
        '<span class="hm-cell"><span class="num ' + (r.yoy == null ? "" : dirOf(r.yoy)) + '" style="width:50px">' + (r.yoy == null ? "—" : signed(r.yoy)) + "</span>" +
        (r.yoy == null ? "" : '<span class="hm-bar" aria-hidden="true" style="--zero:' + zero + 'px"><i class="' + (pos ? "" : "neg") + '" style="width:' + w.toFixed(1) + "px;left:" + (pos ? zero + 1 : zero - w).toFixed(1) + 'px"></i></span>') + "</span>";
      return state ? '<div class="hm-mrow hm-mrow--state">' + cells + "</div>"
                   : '<a class="hm-mrow" href="/msa/' + esc(r.slug) + '/">' + cells + "</a>";
    }
    $("hm-metro-rows").innerHTML =
      '<div class="hm-mrow hm-mrow--head lbl"><span>Metro</span><span class="r">Population</span><span>Unemployment</span><span class="r">Jobs (K)</span><span>Jobs, YoY</span></div>' +
      (M.state ? row(M.state, true) : "") + M.rows.map(function (r) { return row(r, false); }).join("") +
      '<div class="lbl hm-mnote">Source: BLS LAUS and CES' + (M.asOf ? ", " + esc(M.asOf) : "") + "; Census population estimates. Highlighted bars mark above-median unemployment.</div>";
  }

  /* ── Index readings ──────────────────────────────────────────────────── */
  function readings(R) {
    if (!R) return;
    Array.prototype.forEach.call(document.querySelectorAll("[data-read]"), function (el) {
      var v = R[el.getAttribute("data-read")];
      if (v) el.textContent = v;
    });
  }

  /* ── "Go straight to your place" ─────────────────────────────────────── */
  function finder() {
    var form = $("hm-find"), input = $("hm-place"), box = $("hm-place-results");
    if (!form || !input || !box) return;
    var index = null, hits = [], active = 0;
    function load() {
      if (index) return;
      index = [];
      GE.data("search-index").then(function (j) {
        index = ((j && j.items) || []).filter(function (it) { return it.kind === "County" || it.kind === "Metro"; });
        if (!index.length) index = ((j && j.items) || []).filter(function (it) { return /^\/(counties|msa)\/[^/]+\/$/.test(it.url); });
        query();   // the visitor may have typed while it loaded
      }).catch(function () {});
    }
    function score(q, it) {
      var t = (it.title || "").toLowerCase();
      if (t === q) return 100;
      if (t.indexOf(q) === 0) return 80;
      if (t.indexOf(q) > 0) return 60;
      return ((it.keywords || "").toLowerCase().indexOf(q) >= 0) ? 40 : 0;
    }
    function render() {
      if (!hits.length) { box.hidden = true; input.setAttribute("aria-expanded", "false"); return; }
      box.innerHTML = hits.map(function (it, i) {
        return '<a role="option" href="' + esc(it.url) + '"' + (i === active ? ' class="active"' : "") + "><span>" + esc(it.title) + "</span><small>" + esc(it.kind || "") + "</small></a>";
      }).join("");
      box.hidden = false; input.setAttribute("aria-expanded", "true");
    }
    function query() {
      var q = input.value.trim().toLowerCase();
      hits = q.length < 2 || !index ? [] : index.map(function (it) { return { it: it, s: score(q, it) }; })
        .filter(function (h) { return h.s > 0; })
        .sort(function (a, b) { return b.s - a.s || a.it.title.length - b.it.title.length; })
        .slice(0, 6).map(function (h) { return h.it; });
      active = 0; render();
    }
    input.addEventListener("focus", load);
    input.addEventListener("input", function () { load(); query(); });
    input.addEventListener("keydown", function (e) {
      if (e.key === "ArrowDown" && hits.length) { e.preventDefault(); active = Math.min(active + 1, hits.length - 1); render(); }
      else if (e.key === "ArrowUp" && hits.length) { e.preventDefault(); active = Math.max(active - 1, 0); render(); }
      else if (e.key === "Escape") { hits = []; render(); }
    });
    form.addEventListener("submit", function (e) {
      // With a match, go straight to it; with none, fall through to the directory.
      if (hits.length) { e.preventDefault(); location.href = hits[active].url; }
    });
    document.addEventListener("click", function (e) { if (!e.target.closest("#hm-find")) { hits = []; render(); } });
  }

  function start() {
    finder();
    GE.data("home").then(function (H) {
      kpis(H.kpis);
      labor(H.labor);
      metros(H.metros);
      readings(H.readings);
      if (H.map && H.map.length) {
        GE.data("ga_county_shapes").then(function (S) { countyMap(H.map, S); })
          .catch(function (e) { if (window.console) console.warn("home map shapes failed:", e); });
      }
    }).catch(function (e) { if (window.console) console.warn("home data failed:", e); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
