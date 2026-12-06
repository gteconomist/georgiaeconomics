"""Pull GA data-center data from BLS QCEW and the hand-reviewed DCA DRI filings.

Output: data/data_centers.json

Every figure on the data-center page comes from a checkable public source:
  • employment, wages, establishments (12 yrs) — BLS QCEW annual CSV slices, NAICS 518210
        (Computing infrastructure providers, data processing, web hosting), GA (area 13000),
        plus the all-private average weekly wage for comparison.
  • proposed projects — data/seeds/dri_data_centers.json: data-center filings in Georgia DCA's
        public Developments of Regional Impact list, read by hand, one filing link per row.

Removed in the Dec 2026 cleanup, and not to be re-added without a public, current source:
  - the facility inventory, capacity totals and county capacity rankings (a May 2026
    commercial-database export that could not be refreshed or checked by a reader)
  - the national capacity ranking, Georgia Power load curve and water-use model (hand-seeded
    or modelled figures)
  - active bills, pending announcements, water permits and the PSC headline (web-scraped)
  - Information-sector GDP (NAICS 51 is mostly telecom, publishing and software)

Rules:
  - No web scraping. No placeholders. Output is rebuilt from a whitelist each run.
  - If BLS is unreachable, the last successfully fetched values are kept, and
    _meta.data_year still tells the page which year it is showing.
"""

import csv
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path
from datetime import date

# ---------------------------------------------------------------------------
# Env
# ---------------------------------------------------------------------------

TODAY = date.today()
TODAY_ISO = TODAY.isoformat()

# 12-year window. QCEW annuals lag ~6-9 months, so the most recent
# complete year is usually (current year - 1).
END_YEAR   = TODAY.year - 1
START_YEAR = END_YEAR - 11

ROOT = Path(__file__).parent.parent
OUT_PATH = ROOT / "data" / "data_centers.json"
SEED_DIR = ROOT / "data" / "seeds"
DRI_SEED_JSON = SEED_DIR / "dri_data_centers.json"   # hand-reviewed DCA DRI filings

# NAICS code: Data Processing, Hosting, and Related Services
# This is the closest BLS/Census NAICS line to "data center industry" — broader
# than physical data centers (includes pure SaaS/cloud ops), but it's the only
# clean public series available. Page subtitle calls out the caveat.
NAICS_DC = "518210"

GA_AREA_FIPS  = "13000"


# ---------------------------------------------------------------------------
# HTTP helpers
# ---------------------------------------------------------------------------
def http_get(url, timeout=30, retries=3, headers=None):
    last_err = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=headers or {})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if 400 <= e.code < 500:
                raise RuntimeError(f"GET {url} → HTTP {e.code}") from e
            last_err = e
            time.sleep(1 + attempt)
        except urllib.error.URLError as e:
            last_err = e
            time.sleep(1 + attempt)
    raise RuntimeError(f"GET {url} failed after {retries} retries: {last_err}")


# ---------------------------------------------------------------------------
QCEW_AREA_URL = "https://data.bls.gov/cew/data/api/{year}/a/area/13000.csv"


def fetch_qcew_dc_employment_and_wages(start_year, end_year):
    """For each year in [start, end], pull GA's QCEW annual CSV, extract NAICS 518210
    employment and avg weekly wage. Also captures all-private (NAICS 10) avg wage for
    the wage-comparison chart. Returns
    [(year, emp_thousands, weekly_wage_dc, weekly_wage_allprivate, establishments)].
    """
    results = []
    fatal_network_error = False
    for yr in range(start_year, end_year + 1):
        if fatal_network_error:
            break
        url = QCEW_AREA_URL.format(year=yr)
        try:
            raw = http_get(url, timeout=20, retries=2)
        except RuntimeError as e:
            if "404" in str(e):
                print(f"      [QCEW {yr}] not yet published. Skipping.", file=sys.stderr)
                continue
            print(f"      [QCEW {yr}] fetch failed ({e}). Aborting QCEW.", file=sys.stderr)
            if not results:
                fatal_network_error = True
            continue

        text = raw.decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(text))

        dc_row = None
        ap_row = None  # all-private (NAICS 10)
        for row in reader:
            ic  = row.get("industry_code", "").strip()
            own = row.get("own_code", "").strip()
            if ic == NAICS_DC and own in ("0", "5"):
                # Prefer own_code=5 (private) for 518210 — it's nearly all private
                if dc_row is None or own == "5":
                    dc_row = row
            elif ic == "10" and own == "5":
                ap_row = row

        if not dc_row:
            print(f"      [QCEW {yr}] NAICS {NAICS_DC} not found. Skipping.", file=sys.stderr)
            continue

        try:
            emp = float(dc_row.get("annual_avg_emplvl", "0"))
            # Annual area CSV uses `annual_avg_wkly_wage`, NOT `avg_wkly_wage`
            # (the latter is a quarterly-file field). Earlier draft had the wrong
            # name and silently returned 0 for every year — chart rendered flat.
            wkw_dc = float(dc_row.get("annual_avg_wkly_wage", "0"))
        except (TypeError, ValueError):
            continue

        wkw_ap = None
        if ap_row:
            try:
                wkw_ap = float(ap_row.get("annual_avg_wkly_wage", "0"))
            except (TypeError, ValueError):
                pass

        try:
            estabs = int(float(dc_row.get("annual_avg_estabs", "0") or 0)) or None
        except (TypeError, ValueError):
            estabs = None

        emp_k = round(emp / 1000.0, 2)
        results.append((yr, emp_k, int(round(wkw_dc)), int(round(wkw_ap)) if wkw_ap else None, estabs))
        print(f"      [QCEW {yr}] NAICS 518210: emp={emp:,.0f} ({emp_k:.2f}K), wkly wage=${int(round(wkw_dc)):,}, "
              f"all-private wkly wage=${int(round(wkw_ap)) if wkw_ap else 'NA'}")
    return results




# ---------------------------------------------------------------------------
# Georgia DCA DRI filings (hand-reviewed seed, copied through)
# ---------------------------------------------------------------------------
DRI_LIST_URL = "https://apps.dca.ga.gov/DRI/Submissions.aspx"

# Only what the filing itself states is published. Reviewer annotations in the
# seed (operator, status, note) are deliberately left out.
FILING_FIELDS = ("dri_id", "dri_url", "dri_filed", "property_name", "developer", "city", "county",
                 "rba_sf", "land_acres", "capacity_total_utility_kw", "value_b", "ftes", "water_mgd",
                 "completion", "lat", "lng", "location_approx")

COUNTY_FIPS = {
    "Fulton":"13121","Douglas":"13097","Bartow":"13015","Wilkes":"13317","Rockdale":"13247",
    "Newton":"13217","Gwinnett":"13135","Fayette":"13113","Walton":"13297","Cobb":"13067",
    "Morgan":"13211","Whitfield":"13313","Clayton":"13063","Coweta":"13077","Lamar":"13171",
    "Richmond":"13245","Floyd":"13115","Forsyth":"13117","Henry":"13151","DeKalb":"13089",
    "Cherokee":"13057","Paulding":"13223","Spalding":"13255","Carroll":"13045","Hall":"13139",
    "Columbia":"13073", "Putnam":"13237", "Candler":"13043", "Effingham":"13103", "Troup":"13285",
    "Irwin":"13155", "Early":"13099", "McDuffie":"13189",
}


def load_dri_filings():
    """Returns (filings, seed). A filing without its DRI link or a map position is dropped."""
    with open(DRI_SEED_JSON) as f:
        seed = json.load(f)
    filings = []
    for r in seed.get("facilities", []):
        if not r.get("dri_url") or r.get("lat") is None or r.get("lng") is None:
            continue
        filings.append({k: r.get(k) for k in FILING_FIELDS})
    filings.sort(key=lambda r: (-(r.get("capacity_total_utility_kw") or 0), r.get("property_name") or ""))
    return filings, seed


def county_rollup(filings):
    agg = {}
    for f in filings:
        c = f.get("county")
        if not c:
            continue
        a = agg.setdefault(c, {"name": c, "fips": COUNTY_FIPS.get(c, ""), "filings": 0, "kw": 0, "sf": 0})
        a["filings"] += 1
        a["kw"] += f.get("capacity_total_utility_kw") or 0
        a["sf"] += f.get("rba_sf") or 0
    rows = [{"name": a["name"], "fips": a["fips"], "filings": a["filings"],
             "requested_mw": round(a["kw"] / 1000, 1), "sq_ft": a["sf"]} for a in agg.values()]
    rows.sort(key=lambda r: (-r["requested_mw"], -r["filings"], r["name"]))
    return rows


def _add_months(iso, n):
    y, m, d = (int(x) for x in iso.split("-"))
    m += n
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}-{min(d, 28):02d}"


# ---------------------------------------------------------------------------
# Main — rebuild from a whitelist; keep last good values when BLS is down
# ---------------------------------------------------------------------------
TREND_KEYS = ("employment_k_years", "employment_k", "wages_weekly", "wages_weekly_allprivate")
KPI_KEYS = ("employment_latest_k", "employment_yoy_pct", "avg_weekly_wage", "wage_vs_private_ratio",
            "establishments_latest")
META_KEYS = ("employment",)


def main():
    existing = {}
    if OUT_PATH.exists():
        with open(OUT_PATH) as f:
            existing = json.load(f)
    prev_tr, prev_k, prev_meta = (existing.get(k) or {} for k in ("trends", "kpis", "_meta"))

    out = {
        # the date federal data was last actually retrieved (set below if anything came back live)
        "fetched_at": existing.get("fetched_at") or TODAY_ISO,
        "kpis":   {k: prev_k[k] for k in KPI_KEYS if k in prev_k},
        "trends": {k: prev_tr[k] for k in TREND_KEYS if k in prev_tr},
    }
    meta = {k: prev_meta[k] for k in META_KEYS if k in prev_meta}
    live = []

    # ----- 1) BLS QCEW employment, wages, establishments (NAICS 518210, GA) -----
    print(f"\n[1/2] BLS QCEW NAICS 518210 — GA {START_YEAR}-{END_YEAR}:")
    try:
        series = fetch_qcew_dc_employment_and_wages(START_YEAR, END_YEAR)
        if series:
            years  = [r[0] for r in series]
            emp    = [r[1] for r in series]
            wkw_dc = [r[2] for r in series]
            wkw_ap = [r[3] for r in series]
            out["trends"].update(employment_k_years=years, employment_k=emp,
                                 wages_weekly=wkw_dc, wages_weekly_allprivate=wkw_ap)
            prior = emp[-2] if len(emp) >= 2 else None
            out["kpis"]["employment_latest_k"] = emp[-1]
            out["kpis"]["employment_yoy_pct"]  = round((emp[-1] - prior) / prior * 100, 1) if prior else None
            out["kpis"]["avg_weekly_wage"]     = wkw_dc[-1]
            if wkw_ap[-1]:
                out["kpis"]["wage_vs_private_ratio"] = round(wkw_dc[-1] / wkw_ap[-1], 2)
            else:
                out["kpis"].pop("wage_vs_private_ratio", None)
            if series[-1][4]:
                out["kpis"]["establishments_latest"] = series[-1][4]
            else:
                out["kpis"].pop("establishments_latest", None)
            meta["employment"] = {
                "last_updated": TODAY_ISO,
                "source": "BLS QCEW annual averages, NAICS 518210 (computing infrastructure providers, data processing, web hosting and related services), Georgia",
                "source_url": "https://www.bls.gov/cew/",
                "coverage_years": [years[0], years[-1]],
                "data_year": years[-1],
                # QCEW annual averages for year Y+1 publish ~June of Y+2
                "stale_after": f"{years[-1] + 2}-09-01",
            }
            live.append("employment")
            print(f"      OK: {len(years)} years; latest {years[-1]} = {emp[-1]}K jobs, ${wkw_dc[-1]:,}/wk, "
                  f"{out['kpis'].get('establishments_latest')} establishments")
        else:
            print("      WARN: BLS QCEW returned no data — keeping last fetched values.", file=sys.stderr)
    except Exception as e:
        print(f"      ERROR: BLS QCEW fetch failed ({e}) — keeping last fetched values.", file=sys.stderr)

    # ----- 2) DCA DRI filings (hand-reviewed seed) -----
    print("\n[2/2] Georgia DCA DRI data-center filings — reviewed seed:")
    try:
        filings, seed = load_dri_filings()
        if filings:
            with_mw = [f for f in filings if f.get("capacity_total_utility_kw")]
            out["filings"] = filings
            out["filing_counties"] = county_rollup(filings)
            out["kpis"]["n_filings"] = len(filings)
            out["kpis"]["n_filings_with_mw"] = len(with_mw)
            out["kpis"]["requested_mw"] = round(sum(f["capacity_total_utility_kw"] for f in with_mw) / 1000, 1)
            reviewed = seed.get("_reviewed_at")
            meta["filings"] = {
                "last_verified": reviewed,
                "source": "Georgia Department of Community Affairs, Developments of Regional Impact filings",
                "source_url": DRI_LIST_URL,
                "earliest_filed": min(f["dri_filed"] for f in filings if f.get("dri_filed")),
                "latest_filed": max(f["dri_filed"] for f in filings if f.get("dri_filed")),
                # new filings arrive most months: flag the list if not re-read within three months
                "stale_after": _add_months(reviewed, 3) if reviewed else None,
            }
            print(f"      OK: {len(filings)} filings; {out['kpis']['requested_mw']:,} MW requested across {len(with_mw)}")
    except Exception as e:
        print(f"      ERROR: DRI seed unreadable ({e}) — filings omitted.", file=sys.stderr)

    if live:
        out["fetched_at"] = TODAY_ISO
    out["_meta"] = meta
    with open(OUT_PATH, "w") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(f"\nWrote {OUT_PATH}")
    print(f"  Fetched live this run: {live or '(none — last good values kept)'}")
    print(f"  KPIs: {json.dumps(out['kpis'], indent=2)}")


if __name__ == "__main__":
    main()
