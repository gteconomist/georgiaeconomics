"""Pull GA automotive industry data from BLS QCEW and BEA Regional.

Output: data/automotive.json

Every figure on the automotive page comes from a checkable source:
  • employment + establishments (12 yrs) — BLS QCEW annual CSV slices, NAICS 3361+3362+3363,
                                           GA (area 13000). Battery-cell plants are classified
                                           elsewhere (NAICS 3359) and are NOT in this series.
  • industry GDP trend (12 yrs)          — BEA Regional SAGDP2, "Motor vehicles, bodies and
                                           trailers, and parts manufacturing", GA
  • state comparison (latest year)       — same BEA line, all states
  • plant scorecard                      — data/seeds/auto_plants.json: hand-verified, one source
                                           link per plant, copied through unchanged.

Rules (Dec 2026 cleanup):
  - No web scraping. Nothing parsed out of search results is ever written to the page data.
  - No placeholders. A section with no sourced data is absent and the page hides it.
  - Output is rebuilt from a whitelist each run, so retired keys cannot linger in the JSON.
  - If a source is unreachable, the last successfully fetched values for that section are
    kept, and its _meta.data_year still tells the page which year it is showing.

Environment:
  BEA_API_KEY — required for BEA Regional API (free; apps.bea.gov/API/signup)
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
BEA_API_KEY    = os.environ.get("BEA_API_KEY",    "").strip()

TODAY = date.today()
TODAY_ISO = TODAY.isoformat()

# 12-year window. QCEW annuals lag ~6-9 months, so the most recent
# complete year is usually (current year - 1).
END_YEAR   = TODAY.year - 1
START_YEAR = END_YEAR - 11

OUT_PATH = Path(__file__).parent.parent / "data" / "automotive.json"
PLANT_SEED = Path(__file__).parent.parent / "data" / "seeds" / "auto_plants.json"

# NAICS codes for the auto manufacturing complex:
#   3361 = Motor Vehicle Manufacturing (final assembly)
#   3362 = Motor Vehicle Body & Trailer Manufacturing
#   3363 = Motor Vehicle Parts Manufacturing
# The page sums these to get the broad "auto manufacturing" employment number.
NAICS_AUTO = ("3361", "3362", "3363")


# ---------------------------------------------------------------------------
# HTTP helpers (copied from fetch_film.py for symmetry)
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
# BLS QCEW — annual NAICS 3361+3362+3363 employment for GA (area 13000)
# ---------------------------------------------------------------------------
QCEW_AREA_URL = "https://data.bls.gov/cew/data/api/{year}/a/area/13000.csv"
GA_AREA_FIPS = "13000"


def fetch_qcew_auto_employment(start_year, end_year):
    """For each year in [start, end], pull GA's QCEW annual CSV, sum
    annual_avg_emplvl across NAICS 3361, 3362, 3363, return
    [(year, total_emp_in_thousands, {naics: emp}, total_establishments)].

    Skips years that 404 (current year typically isn't published until summer).
    Aborts the remaining years if we get a non-404 failure on year #1 (proxy/DNS
    issue — no point burning ~3 minutes on retries).
    """
    results = []
    fatal_network_error = False
    for yr in range(start_year, end_year + 1):
        if fatal_network_error:
            break
        url = QCEW_AREA_URL.format(year=yr)
        try:
            raw = http_get(url, timeout=15, retries=2)
        except RuntimeError as e:
            err_str = str(e)
            if "404" in err_str:
                print(f"      [QCEW {yr}] not yet published. Skipping.", file=sys.stderr)
                continue
            print(f"      [QCEW {yr}] fetch failed ({e}). Aborting QCEW.", file=sys.stderr)
            if not results:
                fatal_network_error = True
            continue

        text = raw.decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(text))

        # We want one row per NAICS. Prefer own_code=0 (Total covered);
        # fall back to own_code=5 (Private), which dominates auto manufacturing.
        # Keyed by (naics) so we don't double-count.
        chosen = {n: None for n in NAICS_AUTO}
        for row in reader:
            ic = row.get("industry_code", "").strip()
            if ic not in NAICS_AUTO:
                continue
            own = row.get("own_code", "").strip()
            if own not in ("0", "5"):
                continue
            cur = chosen[ic]
            # Prefer own_code=0 (total) over own_code=5 (private)
            if cur is None or own == "0":
                chosen[ic] = row

        total_emp = 0.0
        total_estabs = 0
        per_naics = {}
        any_found = False
        for naics, row in chosen.items():
            if not row:
                continue
            try:
                v = float(row.get("annual_avg_emplvl", "0"))
            except ValueError:
                continue
            per_naics[naics] = round(v, 0)
            total_emp += v
            any_found = True
            try:
                total_estabs += int(float(row.get("annual_avg_estabs", "0") or 0))
            except ValueError:
                pass

        if not any_found:
            print(f"      [QCEW {yr}] no auto NAICS rows found. Skipping.", file=sys.stderr)
            continue

        total_k = round(total_emp / 1000.0, 2)
        results.append((yr, total_k, per_naics, total_estabs))
        breakdown = "  ".join(f"{n}={int(per_naics.get(n,0)):,}" for n in NAICS_AUTO)
        print(f"      [QCEW {yr}] auto total = {total_emp:,.0f} ({total_k:.2f}K)  ({breakdown})")
    return results


# ---------------------------------------------------------------------------
# BEA Regional API — SAGDP2, "Motor vehicles, bodies and trailers, and parts mfg"
# ---------------------------------------------------------------------------
BEA_URL = "https://apps.bea.gov/api/data"

STATE_FIPS = [
    ("01000", "AL", "Alabama"),       ("02000", "AK", "Alaska"),
    ("04000", "AZ", "Arizona"),       ("05000", "AR", "Arkansas"),
    ("06000", "CA", "California"),    ("08000", "CO", "Colorado"),
    ("09000", "CT", "Connecticut"),   ("10000", "DE", "Delaware"),
    ("11000", "DC", "DC"),            ("12000", "FL", "Florida"),
    ("13000", "GA", "Georgia"),       ("15000", "HI", "Hawaii"),
    ("16000", "ID", "Idaho"),         ("17000", "IL", "Illinois"),
    ("18000", "IN", "Indiana"),       ("19000", "IA", "Iowa"),
    ("20000", "KS", "Kansas"),        ("21000", "KY", "Kentucky"),
    ("22000", "LA", "Louisiana"),     ("23000", "ME", "Maine"),
    ("24000", "MD", "Maryland"),      ("25000", "MA", "Massachusetts"),
    ("26000", "MI", "Michigan"),      ("27000", "MN", "Minnesota"),
    ("28000", "MS", "Mississippi"),   ("29000", "MO", "Missouri"),
    ("30000", "MT", "Montana"),       ("31000", "NE", "Nebraska"),
    ("32000", "NV", "Nevada"),        ("33000", "NH", "New Hampshire"),
    ("34000", "NJ", "New Jersey"),    ("35000", "NM", "New Mexico"),
    ("36000", "NY", "New York"),      ("37000", "NC", "North Carolina"),
    ("38000", "ND", "North Dakota"),  ("39000", "OH", "Ohio"),
    ("40000", "OK", "Oklahoma"),      ("41000", "OR", "Oregon"),
    ("42000", "PA", "Pennsylvania"),  ("44000", "RI", "Rhode Island"),
    ("45000", "SC", "South Carolina"),("46000", "SD", "South Dakota"),
    ("47000", "TN", "Tennessee"),     ("48000", "TX", "Texas"),
    ("49000", "UT", "Utah"),          ("50000", "VT", "Vermont"),
    ("51000", "VA", "Virginia"),      ("53000", "WA", "Washington"),
    ("54000", "WV", "West Virginia"), ("55000", "WI", "Wisconsin"),
    ("56000", "WY", "Wyoming"),
]
FIPS_TO_ABBR = {f: a for f, a, _ in STATE_FIPS}
FIPS_TO_NAME = {f: n for f, _, n in STATE_FIPS}


def bea_get(params):
    p = dict(params)
    p["UserID"] = BEA_API_KEY
    p["ResultFormat"] = "JSON"
    url = BEA_URL + "?" + urllib.parse.urlencode(p)
    raw = http_get(url)
    j = json.loads(raw.decode("utf-8"))
    results = j.get("BEAAPI", {}).get("Results", {})
    if isinstance(results, dict) and results.get("Error"):
        raise RuntimeError(f"BEA error: {results['Error']}")
    return results


def bea_find_motor_vehicle_linecode():
    """Find the SAGDP2 LineCode whose description is the auto-manufacturing aggregate:
    'Motor vehicles, bodies and trailers, and parts manufacturing'
    (NAICS 3361-3363 rolled up — the only motor-vehicle line published in SAGDP2).
    """
    res = bea_get({
        "method": "GetParameterValuesFiltered",
        "datasetname": "Regional",
        "TargetParameter": "LineCode",
        "TableName": "SAGDP2",
    })
    values = res.get("ParamValue", []) if isinstance(res, dict) else []
    if not isinstance(values, list):
        values = [values]

    # Prefer exact 'Motor vehicles, bodies and trailers' phrase
    candidates = []
    for v in values:
        desc = (v.get("Desc") or "").lower()
        key = str(v.get("Key", "")).strip()
        if not key:
            continue
        if "motor vehicle" in desc and "trailer" in desc:
            candidates.append((0, key, desc))   # best
        elif "motor vehicle" in desc:
            candidates.append((1, key, desc))   # acceptable

    if not candidates:
        raise RuntimeError("Could not find a 'Motor vehicles…' LineCode in SAGDP2")

    candidates.sort()
    rank, key, desc = candidates[0]
    print(f"      [BEA] LineCode for motor vehicles: {key} → \"{desc}\"")
    return key


def bea_fetch_sagdp2n_series(line_code, geo_fips, years):
    res = bea_get({
        "method": "GetData",
        "datasetname": "Regional",
        "TableName": "SAGDP2",
        "LineCode": line_code,
        "GeoFips": geo_fips,
        "Year": ",".join(str(y) for y in years),
    })
    data_rows = res.get("Data", []) if isinstance(res, dict) else []
    if isinstance(data_rows, dict):
        data_rows = [data_rows]
    out = []
    for row in data_rows:
        try:
            yr = int(row.get("TimePeriod"))
            val = float(str(row.get("DataValue", "0")).replace(",", ""))
            out.append((yr, val))
        except (TypeError, ValueError):
            continue
    out.sort()
    return out


def bea_fetch_state_comparison(line_code, year):
    res = bea_get({
        "method": "GetData",
        "datasetname": "Regional",
        "TableName": "SAGDP2",
        "LineCode": line_code,
        "GeoFips": "STATE",
        "Year": str(year),
    })
    data_rows = res.get("Data", []) if isinstance(res, dict) else []
    if isinstance(data_rows, dict):
        data_rows = [data_rows]
    rows = []
    for row in data_rows:
        fips = row.get("GeoFips", "")
        if fips not in FIPS_TO_ABBR:
            continue
        raw_val = str(row.get("DataValue", "0")).replace(",", "").strip()
        # BEA suppresses small/sensitive values with "(D)" — skip those
        if raw_val in ("(D)", "(L)", "(NA)", ""):
            continue
        try:
            val = float(raw_val)
        except (TypeError, ValueError):
            continue
        rows.append({
            "fips": fips,
            "abbr": FIPS_TO_ABBR[fips],
            "state": FIPS_TO_NAME[fips],
            "value_m_usd": round(val, 1),
        })
    rows.sort(key=lambda r: -r["value_m_usd"])
    return rows


# ---------------------------------------------------------------------------
# Main — rebuild from a whitelist; keep last good values when a source is down
# ---------------------------------------------------------------------------
TREND_KEYS = ("years", "gdp_b", "employment_k_years", "employment_k")
KPI_KEYS = ("industry_gdp_latest_b", "industry_gdp_yoy_pct", "employment_latest_k", "employment_yoy_pct",
            "employment_breakdown", "establishments_latest", "national_rank")
META_KEYS = ("employment", "industry_gdp", "state_comparison")
ACTIVE_STATUSES = ("operating", "under-construction", "announced")


def load_plants():
    """Hand-verified plant scorecard. Entries without a source link are dropped."""
    with open(PLANT_SEED) as f:
        seed = json.load(f)
    plants = [p for p in seed.get("plants", []) if p.get("source_url") and p.get("status") in ACTIVE_STATUSES]
    return plants, seed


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
    if existing.get("state_comparison"):
        out["state_comparison"] = existing["state_comparison"]
    meta = {k: prev_meta[k] for k in META_KEYS if k in prev_meta}
    live = []

    # ----- 1) BLS QCEW employment + establishments (NAICS 3361+3362+3363, GA) -----
    print(f"\n[1/4] BLS QCEW auto manufacturing employment — GA {START_YEAR}-{END_YEAR}:")
    try:
        emp_series = fetch_qcew_auto_employment(START_YEAR, END_YEAR)
        if emp_series:
            years      = [r[0] for r in emp_series]
            emp_values = [r[1] for r in emp_series]
            out["trends"]["employment_k_years"] = years
            out["trends"]["employment_k"]       = emp_values
            prior_emp = emp_values[-2] if len(emp_values) >= 2 else None
            out["kpis"]["employment_latest_k"] = emp_values[-1]
            out["kpis"]["employment_yoy_pct"]  = round((emp_values[-1] - prior_emp) / prior_emp * 100, 1) if prior_emp else None
            out["kpis"]["employment_breakdown"] = {k: int(v) for k, v in emp_series[-1][2].items()}
            if emp_series[-1][3]:
                out["kpis"]["establishments_latest"] = emp_series[-1][3]
            else:
                out["kpis"].pop("establishments_latest", None)
            meta["employment"] = {
                "last_updated": TODAY_ISO,
                "source": "BLS QCEW annual averages, NAICS 3361 + 3362 + 3363 (motor vehicles, bodies and trailers, and parts manufacturing), Georgia",
                "source_url": "https://www.bls.gov/cew/",
                "coverage_years": [years[0], years[-1]],
                "data_year": years[-1],
            }
            live.append("employment")
            print(f"      OK: {len(years)} years; latest {years[-1]} = {emp_values[-1]}K, "
                  f"{out['kpis'].get('establishments_latest')} establishments")
        else:
            print("      WARN: BLS QCEW returned no data — keeping last fetched values.", file=sys.stderr)
    except Exception as e:
        print(f"      ERROR: BLS QCEW fetch failed ({e}) — keeping last fetched values.", file=sys.stderr)

    # ----- 2 & 3) BEA SAGDP2: industry GDP timeseries + state comparison -----
    if not BEA_API_KEY:
        print("\n[2-3/4] BEA Regional — SKIPPED (no BEA_API_KEY)", file=sys.stderr)
    else:
        try:
            line_code = bea_find_motor_vehicle_linecode()
        except Exception as e:
            print(f"      ERROR: could not look up BEA LineCode ({e})", file=sys.stderr)
            line_code = None

        if line_code:
            print(f"\n[2/4] BEA SAGDP2 motor-vehicle GDP — GA, {START_YEAR}-{END_YEAR}:")
            try:
                ga_series = bea_fetch_sagdp2n_series(line_code, GA_AREA_FIPS, list(range(START_YEAR, END_YEAR + 1)))
                if ga_series:
                    years = [y for y, _ in ga_series]
                    gdp_b = [round(v / 1000.0, 3) for _, v in ga_series]
                    out["trends"]["years"] = years
                    out["trends"]["gdp_b"] = gdp_b
                    prior_b = gdp_b[-2] if len(gdp_b) >= 2 else None
                    out["kpis"]["industry_gdp_latest_b"] = gdp_b[-1]
                    out["kpis"]["industry_gdp_yoy_pct"]  = round((gdp_b[-1] - prior_b) / prior_b * 100, 1) if prior_b else None
                    meta["industry_gdp"] = {
                        "last_updated": TODAY_ISO,
                        "source": "BEA Regional Economic Accounts, SAGDP2 — motor vehicles, bodies and trailers, and parts manufacturing, Georgia",
                        "source_url": "https://apps.bea.gov/itable/?ReqID=70&step=1",
                        "coverage_years": [years[0], years[-1]],
                        "data_year": years[-1],
                    }
                    live.append("industry_gdp")
                    print(f"      OK: {len(years)} years; latest {years[-1]} = ${gdp_b[-1]}B GDP")
            except Exception as e:
                print(f"      ERROR: BEA GA timeseries fetch failed ({e}) — keeping last fetched values.", file=sys.stderr)

            print("\n[3/4] BEA SAGDP2 motor-vehicle GDP — all states, latest year:")
            try:
                cmp_year = END_YEAR
                state_rows = bea_fetch_state_comparison(line_code, cmp_year)
                if not state_rows:
                    cmp_year = END_YEAR - 1
                    print(f"      no data for {END_YEAR}; falling back to {cmp_year}", file=sys.stderr)
                    state_rows = bea_fetch_state_comparison(line_code, cmp_year)
                if state_rows:
                    top = state_rows[:10]
                    if not any(r["abbr"] == "GA" for r in top):
                        ga_row = next((r for r in state_rows if r["abbr"] == "GA"), None)
                        if ga_row:
                            top = top[:9] + [ga_row]
                    cmp_rows = []
                    for i, r in enumerate(state_rows):
                        if r not in top:
                            continue
                        cmp_rows.append({
                            "state": r["state"], "abbr": r["abbr"],
                            "gdp_b": round(r["value_m_usd"] / 1000.0, 2), "rank": i + 1,
                            "color": ("#c9740f" if r["abbr"] == "GA" else "#231f20" if i == 0
                                      else "#3f7d52" if i == 1 else "#9c867a"),
                        })
                    cmp_rows.sort(key=lambda r: -r["gdp_b"])
                    out["state_comparison"] = cmp_rows
                    ga_rank = next((i + 1 for i, x in enumerate(state_rows) if x["abbr"] == "GA"), None)
                    if ga_rank:
                        out["kpis"]["national_rank"] = ga_rank
                    meta["state_comparison"] = {
                        "last_updated": TODAY_ISO,
                        "source": "BEA Regional Economic Accounts, SAGDP2 — motor-vehicle manufacturing GDP by state",
                        "source_url": "https://apps.bea.gov/itable/?ReqID=70&step=1",
                        "year": cmp_year,
                        "data_year": cmp_year,
                    }
                    live.append("state_comparison")
                    print(f"      OK: {len(cmp_rows)} states; GA = #{out['kpis'].get('national_rank', '?')}")
            except Exception as e:
                print(f"      ERROR: BEA state comparison failed ({e}) — keeping last fetched values.", file=sys.stderr)

    # ----- 4) Plant scorecard (hand-verified seed, copied through) -----
    print("\n[4/4] Plant scorecard — verified seed:")
    try:
        plants, seed = load_plants()
        if plants:
            out["plants"] = plants
            with_figure = [p for p in plants if p.get("investment_b")]
            out["kpis"]["n_plants_total"]     = len(plants)
            out["kpis"]["n_plants_operating"] = sum(1 for p in plants if p["status"] == "operating")
            out["kpis"]["announced_investment_b"] = round(sum(p["investment_b"] for p in with_figure), 1)
            out["kpis"]["announced_investment_n"] = len(with_figure)
            verified = seed.get("_verified_at")
            meta["plants"] = {
                "last_verified": verified,
                "source": seed.get("_source"),
                "scope": seed.get("_scope"),
                # the list is hand-kept: flag it if nobody has re-checked it in six months
                "stale_after": _add_months(verified, 6) if verified else None,
            }
            print(f"      OK: {len(plants)} plants; ${out['kpis']['announced_investment_b']}B announced "
                  f"across {len(with_figure)} with a published figure")
    except Exception as e:
        print(f"      ERROR: plant seed unreadable ({e}) — scorecard omitted.", file=sys.stderr)

    # When should a newer release be out? The page flags a section once this passes.
    #   QCEW annual averages for year Y+1 publish ~June of Y+2
    #   BEA state GDP by industry for year Y+1 publishes ~late September of Y+2
    for key, m in meta.items():
        y = m.get("data_year")
        if y:
            m["stale_after"] = f"{y + 2}-09-01" if key == "employment" else f"{y + 2}-12-01"

    if live:
        out["fetched_at"] = TODAY_ISO
    out["_meta"] = meta
    with open(OUT_PATH, "w") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(f"\nWrote {OUT_PATH}")
    print(f"  Fetched live this run: {live or '(none — last good values kept)'}")
    print(f"  KPIs: {json.dumps(out['kpis'], indent=2)}")


def _add_months(iso, n):
    y, m, d = (int(x) for x in iso.split("-"))
    m += n
    y, m = y + (m - 1) // 12, (m - 1) % 12 + 1
    return f"{y:04d}-{m:02d}-{min(d, 28):02d}"


if __name__ == "__main__":
    main()
