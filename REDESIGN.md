# December 2026 redesign

A new look and a new home page, rolled out in three stages.

| Stage | Scope | Status |
|---|---|---|
| 1 | Shared look on every page; new home page with a generated headline | done |
| 2 | County profiles: new layout, ranks, takeaways, CSV download, compare, previous/next | done |
| 3 | Counties index, every map, metro reports, topic and industry lead blocks | done |

## The look

White page, black hairline rules, square corners, no drop shadows, monospaced
labels and figures. Amber marks things; it is never body text on white (use
`--ge-amber-text` when amber has to be read). Charcoal `#231f20`, amber
`#f7941e` and Geist are unchanged, so the site still sits with its siblings.

## Where things live

| File | What it holds |
|---|---|
| `styles.css` | Palette tokens in `:root`. Page background, shadows and two greys changed. |
| `assets/eig.css` | Loaded last on every page. `--ge-*` tokens, the page chrome (utility bar, header, search, footer) and a skin over the shared components. Old filename kept because 190 pages link it. |
| `partials/header.html`, `partials/footer.html` | The chrome markup, stamped into every page by `scripts/build_site.py`. |
| `assets/home.css`, `assets/home.js` | Home page only. The map and the unemployment chart are inline SVG, so the home page loads neither Plotly nor `maps.js`. |
| `scripts/build_home.py` | Writes `data/home.json` and `data/site.json`, and stamps the headline into `index.html`. |
| `scripts/build_county_shapes.py` | One-off: writes `data/ga_county_shapes.json` (county outlines as SVG paths). Not in any workflow. |

## The generated words

The home headline, the summary sentence, the "what moved" list and the two
section titles are templates filled from the numbers. They live in
`scripts/build_home.py` (`_headline`, `_lede`, `_moved`, `_labor_title`,
`_metro_title`). To change the wording or a threshold, edit them there. The
script stamps the result between the `<!-- HOME:LEAD -->` markers in
`index.html`; do not edit that block by hand.

`build_home.py` runs in `update-msa-reports.yml` and `update-labor.yml`, after
`build_scorecard.py`. Both workflows commit `index.html`, `data/home.json` and
`data/site.json`.

## Rules worth knowing

- **Radius and shadow reset.** `assets/eig.css` forces `border-radius: 0` and
  `box-shadow: none` inside `<main>`, the header and the footer with
  `!important`, because inner pages carry about 300 inline radius declarations.
  Exempt: `.swatch` legend dots and anything inside `.leaflet-container`. A new
  element that must be round needs its own `!important`.
- **Header breakpoint is 1240px**, set in `assets/eig.css`. It overrides the
  1024px rules in `assets/app.css`, which were sized for the old grouped menu.
- **Page-specific tags still go outside the GEN markers** in `index.html`.
- `assets/eig-home.css` is gone; `assets/home.css` replaces it.
- **Cache-buster.** The shared CSS and JS links in `partials/head.html` (and the two home files in `index.html`) carry `?v=...`. Bump it whenever those files change, then run `scripts/build_site.py`.

## Stage 2: county profiles

All 159 profiles come from `scripts/generate_county_pages.py`. Never edit a
generated page.

- **Layout.** Title block (name, one-sentence read, buttons, locator map,
  previous/next) -> KPI row with statewide rank chips -> section links -> eight
  sections, each with a takeaway on the left and the detail on the right.
- **Generated sentences.** `_summary()` and the `_take_*()` functions. Each
  falls back to plain wording when its data is missing.
- **Benchmarks table.** `render_benchmarks()`: county, rank, Georgia, U.S.,
  and the gap to Georgia.
- **CSV.** Each profile gets `counties/<slug>/data.csv` (`csv_rows()`), one
  tidy row per figure: section, measure, period, value, unit, source.
- **Compare.** `/counties/compare/?a=<slug>&b=<slug>` reads
  `data/county_compare.json` (`compare_payload()`); logic in `assets/compare.js`.
- **Files.** `assets/county.css`, `assets/county.js` (locator map),
  `assets/compare.js`. County assets carry their own cache-buster, `ASSET_V` in
  the generator (and the two links in `counties/compare/index.html`).
- The section renderers still return the old `.chart-panel` wrapper; `_unwrap()`
  strips it. If a renderer's opening markup changes, `_unwrap()` raises.

## Stage 3: maps, the counties index, metro reports, topic pages

- **Maps.** `maps.js` no longer uses Plotly. `drawGAChoropleth` and
  `drawGATimeChoropleth` keep their signatures but draw classed SVG maps from
  `data/ga_county_shapes.json`: five shades, a legend with county counts, hover
  label, click-through to the county profile. Classes sit at the data's
  quintiles, rounded to two significant figures (`_breaks`). `colorscale:
  'diverging'` greys out negative values. The Plotly `<script>` tags were removed
  from the seven pages that had them. Map styles are the `.gm` rules in
  `assets/eig.css`.
- **/counties/.** Rebuilt: a tab per measure (unemployment keeps its 12-month
  slider), lowest/highest lists, and a sortable, filterable table of all 159
  counties. The table and the sentence under the title are written into the page
  by `generate_county_pages.py` (`GEN:COUNTY_INDEX`, `GEN:COUNTY_LEAD`);
  behaviour is `assets/counties-index.js`.
- **Metro reports.** `assets/report.css`, linked from the Savannah template
  after its inline `<style>` and carried to the other 13 by
  `generate_msa_pages.py`. Styling only; markup and scripts untouched.
- **Topic and industry pages.** The six per-page "hero" boxes share one flat
  treatment in `assets/eig.css` (`main :is(.pop-hero, …)`). KPI rails and stat
  grids draw their own cell borders, so a short last row stays clean.
- **Not done:** chart colours inside the topic pages are still set page by page
  in their inline scripts, and the home page map (`assets/home.js`) is a
  separate, earlier copy of the map code with hand-picked classes.

## After stage 3

- **Findings on topic pages.** `scripts/build_findings.py` gives the 14 topic,
  industry and metro-index pages a generated headline and sentence, stamped
  between `<!-- GEN:FINDING -->` markers; the old title stays as a small label.
  One template function per page. A page with missing data keeps its plain
  title. Runs after `build_home.py` in `update-msa-reports.yml` and
  `update-labor.yml`.
- **Round map breaks.** `maps.js` snaps class breaks to round numbers (one step
  for evenly spread data, the 1-2-5 ladder for long-tailed data).
- **About** is back in the top menu.
- `film.json`'s `production_spend_latest_b` is industry GDP, not production
  spend, despite its name. The home page and film finding label it as output.
