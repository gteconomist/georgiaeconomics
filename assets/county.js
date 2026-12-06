/* georgiaeconomics.com — county profile behaviour (stage 2 of the 2026 redesign)
 *
 * Draws the small locator map in the title block: all 159 counties in grey with
 * this one in black, from the same static outlines the home page uses
 * (data/ga_county_shapes.json). Decorative, so it fails silently.
 * Loaded with `defer`, after /assets/app.js.
 */
(function () {
  "use strict";
  function start() {
    var el = document.getElementById("cp-locator"), fips = document.body.getAttribute("data-fips");
    if (!el || !fips || !window.GE) return;
    window.GE.data("ga_county_shapes").then(function (S) {
      var NS = "http://www.w3.org/2000/svg", svg = document.createElementNS(NS, "svg"), own = null;
      svg.setAttribute("viewBox", "0 0 " + S.w + " " + S.h);
      Object.keys(S.counties).forEach(function (f) {
        var p = document.createElementNS(NS, "path");
        p.setAttribute("d", S.counties[f].d);
        p.setAttribute("fill", "#e4e2df"); p.setAttribute("stroke", "#fff"); p.setAttribute("stroke-width", "1.2");
        if (f === fips) own = p; else svg.appendChild(p);
      });
      if (own) { own.setAttribute("fill", "#231f20"); own.setAttribute("stroke", "#231f20"); own.setAttribute("stroke-width", "3"); svg.appendChild(own); }
      el.appendChild(svg);
    }).catch(function () {});
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start); else start();
})();
