"""Pull GA agriculture data from the USDA NASS Quick Stats API.

Output: data/agriculture.json

Everything on the agriculture page is a NASS survey estimate, labelled with its year:
  1. Georgia annual production, last 10 final years, for broilers, peanuts, pecans, cotton
  2. U.S. production for each commodity's latest year  -> Georgia's share of the U.S.
  3. Every state's production for that year             -> Georgia's rank among states
  4. County production for that year (where NASS publishes county estimates)

Rules (Dec 2026 cleanup):
  - SURVEY records only. Census of Agriculture figures (every five years) are never mixed
    into an annual series.
  - Final years only: nothing from the current calendar year, because in-season figures are
    forecasts. Each commodity carries its OWN latest year (crops publish in January,
    poultry in April), and the page prints that year beside every number.
  - No placeholders and no hand-typed rows. Rank and share are computed from NASS or
    omitted. A commodity or county map with no NASS data is absent and the page hides it.
  - Output is rebuilt from scratch each run. If NASS is unreachable for a commodity, its
    last successfully fetched block is kept as-is (it still carries its year).

Not on the page any more (no automated public source wired up): cash receipts and the
cash-receipts breakdown (USDA ERS publishes these; add a fetcher before restoring them),
and the hand-typed rankings for eggs, blueberries, watermelons, sweet corn, hay and onions.

Env: NASS_API_KEY (free at https://quickstats.nass.usda.gov/api)
"""

import json
import os
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
from pathlib import Path
from datetime import date

NASS_API_KEY = os.environ.get("NASS_API_KEY", "").strip()
NASS_URL = "https://quickstats.nass.usda.gov/api/api_GET/"
SOURCE_URL = "https://quickstats.nass.usda.gov/"

TODAY = date.today()
TODAY_ISO = TODAY.isoformat()
END_YEAR = TODAY.year - 1        # last calendar year that can have FINAL estimates
START_YEAR = END_YEAR - 9        # 10-year window

OUT_PATH = Path(__file__).parent.parent / "data" / "agriculture.json"

sys.path.insert(0, str(Path(__file__).parent))
from _ga_counties import GA_COUNTIES


# ---------- HTTP helper ----------
def nass_query(filters, retries=2):
    """GET against NASS. Returns a list of records, [] when NASS says "no data" (HTTP 400),
    or None when NASS could not be reached at all."""
    q = {"key": NASS_API_KEY, "format": "JSON", **filters}
    url = NASS_URL + "?" + urllib.parse.urlencode(q)
    last_err = None
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(url, timeout=45) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
                return payload.get("data", [])
        except urllib.error.HTTPError as e:
            if e.code == 400:
                try:
                    body_text = e.read().decode("utf-8")[:200]
                except Exception:
                    body_text = "(no body)"
                print(f"      [NASS 400] {filters} -> {body_text}", file=sys.stderr)
                return []
            last_err = e
            time.sleep(1 + attempt)
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
            last_err = e
            time.sleep(1 + attempt)
    print(f"      [NASS NETWORK FAIL] {filters} — {last_err}", file=sys.stderr)
    return None


def parse_value(v):
    if v is None:
        return None
    s = str(v).strip()
    if s in ("(D)", "(Z)", "(NA)", "(X)", "(S)", ""):
        return None
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return None


def _year(r):
    try:
        return int(r.get("year"))
    except (TypeError, ValueError):
        return None


# ---------- Commodity definitions ----------
# NASS conventions:
#   - Broilers live under commodity=CHICKENS, class=BROILERS
#   - Survey cotton production is measured in "480 LB BALES" (plain "BALES" is the
#     Census of Agriculture unit, which is why the old query only ever returned 2017 and 2022)
#   - reference_period_desc=YEAR + source_desc=SURVEY = annual survey estimates
# crop_release_month: month of the following year in which the final estimate normally publishes.
COMMODITIES = [
    {"key": "broilers", "label": "Broilers", "unit": "billion lbs", "divisor": 1e9, "decimals": 2,
     "release_month": 4,
     "filters": {"commodity_desc": "CHICKENS", "class_desc": "BROILERS",
                 "statisticcat_desc": "PRODUCTION", "unit_desc": "LB"}},
    {"key": "peanuts", "label": "Peanuts", "unit": "billion lbs", "divisor": 1e9, "decimals": 2,
     "release_month": 1,
     "filters": {"commodity_desc": "PEANUTS", "statisticcat_desc": "PRODUCTION", "unit_desc": "LB"}},
    {"key": "pecans", "label": "Pecans", "unit": "million lbs", "divisor": 1e6, "decimals": 1,
     "release_month": 1,
     "filters": {"commodity_desc": "PECANS", "statisticcat_desc": "PRODUCTION", "unit_desc": "LB"}},
    {"key": "cotton", "label": "Upland cotton", "unit": "thousand bales", "divisor": 1e3, "decimals": 0,
     "release_month": 1,
     "filters": {"commodity_desc": "COTTON", "class_desc": "UPLAND",
                 "statisticcat_desc": "PRODUCTION", "unit_desc": "480 LB BALES"}},
]

SURVEY_YEAR = {"source_desc": "SURVEY", "reference_period_desc": "YEAR"}
NOT_A_STATE = {"US", "OT", ""}      # national total and "other states" rows


def max_by(rows, keyfn):
    """NASS returns several records per cell (classes, utilisation practices). The total
    is the largest, so keep the max value per key."""
    out = {}
    for r in rows:
        k = keyfn(r)
        v = parse_value(r.get("Value"))
        if k is None or v is None:
            continue
        if v > out.get(k, float("-inf")):
            out[k] = v
    return out


def fetch_state_series(filters):
    """{year: value} for Georgia, final survey years only. None if NASS was unreachable."""
    rows = nass_query(dict(filters, **SURVEY_YEAR, agg_level_desc="STATE", state_alpha="GA",
                           year__GE=str(START_YEAR), year__LE=str(END_YEAR)))
    if rows is None:
        return None
    by_year = max_by(rows, _year)
    return {y: v for y, v in by_year.items() if START_YEAR <= y <= END_YEAR and v > 0}


def fetch_us_total(filters, year):
    rows = nass_query(dict(filters, **SURVEY_YEAR, agg_level_desc="NATIONAL", year=str(year)))
    if not rows:
        return None
    vals = [v for v in (parse_value(r.get("Value")) for r in rows) if v]
    return max(vals) if vals else None


def fetch_state_rank(filters, year):
    """(Georgia's rank, number of states with a published figure) for the year, or (None, None)."""
    rows = nass_query(dict(filters, **SURVEY_YEAR, agg_level_desc="STATE", year=str(year)))
    if not rows:
        return None, None
    by_state = max_by(rows, lambda r: (r.get("state_alpha") or "").strip().upper()
                      if (r.get("state_alpha") or "").strip().upper() not in NOT_A_STATE else None)
    by_state = {s: v for s, v in by_state.items() if v > 0}
    if "GA" not in by_state or len(by_state) < 2:
        return None, None
    ranked = sorted(by_state.items(), key=lambda kv: -kv[1])
    return [s for s, _ in ranked].index("GA") + 1, len(ranked)


def fetch_county_shares(filters, year, state_total):
    """[{fips, label, value}] for all 159 counties, value = % of Georgia's production.
    Returns (points, n_counties_with_data); ([], 0) when NASS publishes no county estimates."""
    rows = nass_query(dict(filters, **SURVEY_YEAR, agg_level_desc="COUNTY", state_alpha="GA", year=str(year)))
    if not rows or not state_total:
        return [], 0
    by_code = max_by(rows, lambda r: (r.get("county_code") or "").strip() or None)
    pts, n = [], 0
    for fips, name in GA_COUNTIES:
        v = by_code.get(fips[2:])
        if v:
            n += 1
        pts.append({"fips": fips, "label": name, "value": round((v or 0.0) / state_total * 100, 2)})
    return pts, n


def stale_after(year, release_month):
    """The final estimate for year+1 publishes in `release_month` of year+2; allow two months' grace."""
    m = release_month + 2
    return f"{year + 2 + (m - 1) // 12}-{(m - 1) % 12 + 1:02d}-01"


def build_commodity(c, prev):
    """Returns the commodity block, or `prev` (last good block) if NASS can't be reached."""
    print(f"  -> {c['key']}")
    series = fetch_state_series(c["filters"])
    if series is None:
        print("      NASS unreachable — keeping the last fetched block." if prev else "      NASS unreachable — omitted.")
        return prev
    if len(series) < 3:
        print(f"      only {len(series)} final survey year(s) — omitted (not enough to chart).")
        return None
    years = sorted(series)
    latest = years[-1]
    dp = c["decimals"] + 1
    block = {
        "key": c["key"], "label": c["label"], "unit": c["unit"], "decimals": c["decimals"],
        "years": years,
        "values": [round(series[y] / c["divisor"], dp) for y in years],
        "latest_year": latest,
        "latest_value": round(series[latest] / c["divisor"], dp),
        "stale_after": stale_after(latest, c["release_month"]),
    }
    if len(years) >= 2 and years[-2] == latest - 1 and series[years[-2]]:
        block["yoy_pct"] = round((series[latest] - series[years[-2]]) / series[years[-2]] * 100, 1)

    us = fetch_us_total(c["filters"], latest)
    if us and us >= series[latest]:
        block["us_value"] = round(us / c["divisor"], dp)
        block["share_pct"] = round(series[latest] / us * 100, 1)
    rank, n_states = fetch_state_rank(c["filters"], latest)
    if rank:
        block["national_rank"] = rank
        block["n_states_ranked"] = n_states

    pts, n = fetch_county_shares(c["filters"], latest, series[latest])
    if n >= 5:
        block["county"] = {"year": latest, "n_counties": n, "unit": "%",
                           "metric_label": f"{c['label']} — share of Georgia production, {latest}",
                           "points": pts}
    print(f"      OK: {years[0]}-{latest}; {latest} = {block['latest_value']} {c['unit']}; "
          f"share={block.get('share_pct')}%, rank={block.get('national_rank')} of {block.get('n_states_ranked')}, "
          f"county estimates={n}")
    return block


def main():
    if not NASS_API_KEY:
        print("ERROR: NASS_API_KEY env var not set.", file=sys.stderr)
        sys.exit(2)

    existing = {}
    if OUT_PATH.exists():
        with open(OUT_PATH) as f:
            existing = json.load(f)
    prev = {c.get("key"): c for c in existing.get("commodities", []) if isinstance(c, dict)}

    print(f"Fetching NASS survey estimates — {START_YEAR}..{END_YEAR}")
    blocks = [b for b in (build_commodity(c, prev.get(c["key"])) for c in COMMODITIES) if b]
    if not blocks:
        print("\nFATAL: no commodity data at all — leaving data/agriculture.json untouched.", file=sys.stderr)
        sys.exit(3)

    out = {
        "fetched_at": TODAY_ISO,
        "commodities": blocks,
        "_meta": {
            "production": {
                "last_updated": TODAY_ISO,
                "source": "USDA National Agricultural Statistics Service, Quick Stats (annual survey estimates)",
                "source_url": SOURCE_URL,
                "data_year": max(b["latest_year"] for b in blocks),
            }
        },
    }
    with open(OUT_PATH, "w") as f:
        json.dump(out, f, indent=2)
    print(f"\nWrote {OUT_PATH}")
    for b in blocks:
        print(f"  {b['key']}: {b['latest_year']} = {b['latest_value']} {b['unit']}")


if __name__ == "__main__":
    main()
