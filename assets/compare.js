/* georgiaeconomics.com — /counties/compare/ (stage 2 of the 2026 redesign)
 *
 * Two county pickers and one table, from data/county_compare.json (written by
 * scripts/generate_county_pages.py). The choice lives in the URL
 * (?a=fulton&b=gwinnett) so a comparison can be bookmarked or shared.
 */
(function () {
  "use strict";
  var GE = window.GE;
  function $(id) { return document.getElementById(id); }
  function esc(s) { return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]; }); }
  var M = "−";
  function fmt(v, f) {
    if (v === null || v === undefined) return "—";
    switch (f) {
      case "int":  return Math.round(v).toLocaleString("en-US");
      case "usd":  return "$" + Math.round(v).toLocaleString("en-US");
      case "pct":  return v.toFixed(1) + "%";
      case "spct": return (v >= 0 ? "+" : M) + Math.abs(v).toFixed(1) + "%";
      case "num2": return v.toFixed(2);
      default:     return v.toFixed(1);
    }
  }
  function diff(a, b, f) {
    if (a == null || b == null) return "—";
    var d = a - b, s = d >= 0 ? "+" : M, x = Math.abs(d);
    switch (f) {
      case "int":  return s + Math.round(x).toLocaleString("en-US");
      case "usd":  return s + "$" + Math.round(x).toLocaleString("en-US");
      case "pct": case "spct": return s + x.toFixed(1) + " pp";
      case "num2": return s + x.toFixed(2);
      default:     return s + x.toFixed(1);
    }
  }
  function start() {
    var A = $("cmp-a"), B = $("cmp-b"), body = $("cmp-body");
    if (!GE || !A || !B || !body) return;
    GE.data("county_compare").then(function (D) {
      var slugs = Object.keys(D.counties).sort(function (x, y) { return D.counties[x].name.localeCompare(D.counties[y].name); });
      var opts = slugs.map(function (s) { return '<option value="' + esc(s) + '">' + esc(D.counties[s].name) + " County</option>"; }).join("");
      A.innerHTML = opts; B.innerHTML = opts;
      var q = new URLSearchParams(location.search);
      var a = D.counties[q.get("a")] ? q.get("a") : "fulton";
      var b = D.counties[q.get("b")] ? q.get("b") : (a === "gwinnett" ? "fulton" : "gwinnett");
      A.value = a; B.value = b;
      function draw() {
        var ca = D.counties[A.value], cb = D.counties[B.value];
        $("cmp-ha").innerHTML = '<a href="/counties/' + esc(A.value) + '/">' + esc(ca.name) + "</a>";
        $("cmp-hb").innerHTML = '<a href="/counties/' + esc(B.value) + '/">' + esc(cb.name) + "</a>";
        body.innerHTML = D.metrics.map(function (m, i) {
          var va = ca.v[i], vb = cb.v[i], g = D.georgia[i], wa = "", wb = "";
          if (m.better !== null && va != null && vb != null && va !== vb) {
            if ((va > vb) === m.better) wa = " win"; else wb = " win";
          }
          return '<tr><td class="row-name">' + esc(m.label) + '</td><td class="numeric' + wa + '">' + fmt(va, m.fmt) +
                 '</td><td class="numeric' + wb + '">' + fmt(vb, m.fmt) + '</td><td class="numeric">' + fmt(g, m.fmt) +
                 '</td><td class="numeric">' + diff(va, vb, m.fmt) + "</td></tr>";
        }).join("");
        document.title = ca.name + " vs. " + cb.name + " County, Georgia | Georgia Economics";
        try { history.replaceState(null, "", "?a=" + encodeURIComponent(A.value) + "&b=" + encodeURIComponent(B.value)); } catch (e) {}
      }
      A.addEventListener("change", draw); B.addEventListener("change", draw);
      draw();
    }).catch(function (e) { if (window.console) console.warn("compare data failed:", e); });
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
