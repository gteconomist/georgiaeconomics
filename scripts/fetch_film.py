"""Pull GA film industry data from BLS QCEW and BEA Regional.

Output: data/film.json

Every figure on the film page comes from one of three checkable sources:
  • employment trend (12 yrs)      — BLS QCEW annual CSV slices, NAICS 5121, GA (area 13000)
  • industry GDP trend (12 yrs)    — BEA Regional SAGDP2, NAICS 512 (Motion picture & sound
                                     recording), GA. This is value-added, NOT production spend.
  • state comparison (latest year) — BEA Regional SAGDP2, NAICS 512, all states
  • direct production spend        — data/seeds/film_direct_spend.json: the Georgia Film Office's
                                     own fiscal-year announcements, hand-entered with a source
                                     link per year. Copied through unchanged.

Rules (Dec 2026 cleanup):
  - No web scraping. Nothing parsed out of search results is ever written to the page data.
  - No placeholders. A section with no sourced data is simply absent and the page hides it.
  - Output is rebuilt from a whitelist each run, so retired keys cannot linger in the JSON.
  - If a source is unreachable, the last successfully fetched values for that section are
    kept, and its _meta.data_year still tells the page which year it is showing.

Environment:
  BEA_API_KEY   — required for BEA Regional API (free; apps.bea.gov/API/signup)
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

# 12-year window
END_YEAR   = TODAY.year - 1  # Most recent complete calendar year (QCEW annuals lag ~6-9 months)
START_YEAR = END_YEAR - 11

OUT_PATH = Path(__file__).parent.parent / "data" / "film.json"
SPEND_SEED = Path(__file__).parent.parent / "data" / "seeds" / "film_direct_spend.json"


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
            # Don't retry on 4xx — server response is authoritative
            if 400 <= e.code < 500:
                raise RuntimeError(f"GET {url} → HTTP {e.code}") from e
            last_err = e
            time.sleep(1 + attempt)
        except urllib.error.URLError as e:
            last_err = e
            time.sleep(1 + attempt)
    raise RuntimeError(f"GET {url} failed after {retries} retries: {last_err}")


# ---------------------------------------------------------------------------
# BLS QCEW — annual NAICS 5121 employment for GA (FIPS 13000)
# ---------------------------------------------------------------------------
# QCEW publishes one CSV per (year, quarter) per area. For annual averages,
# the "qtr" param in the URL is the literal letter 'a'.
QCEW_AREA_URL = "https://data.bls.gov/cew/data/api/{year}/a/area/13000.csv"
GA_AREA_FIPS = "13000"
NAICS_5121 = "5121"

def fetch_qcew_employment_naics5121(start_year, end_year):
    """For each year in [start, end], download GA's QCEW annual CSV, filter to
    NAICS 5121, return list of (year, annual_avg_emplvl_in_thousands).
    Skips years that 404 (current year typically isn't published until summer).
    Aborts the whole range if we get a network/proxy failure on the FIRST year —
    no point burning ~3 minutes on retries when the host can't reach data.bls.gov.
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
            # 404 just means that year isn't published yet — keep going.
            if "404" in err_str:
                print(f"      [QCEW {yr}] not yet published. Skipping.", file=sys.stderr)
                continue
            # Other failures (403, proxy, DNS) on the first year are usually fatal —
            # don't waste time on the remaining 11 years.
            print(f"      [QCEW {yr}] fetch failed ({e}). Aborting QCEW.", file=sys.stderr)
            if not results:
                fatal_network_error = True
            continue
        text = raw.decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        # Prefer own_code=0 (Total covered, all ownership) which is the standard agg level.
        # Fall back to own_code=5 (Private) which dominates motion picture.
        best_row = None
        for row in reader:
            if row.get("industry_code", "").strip() != NAICS_5121:
                continue
            own = row.get("own_code", "").strip()
            if own not in ("0", "5"):
                continue
            # Prefer own_code=0
            if best_row is None or own == "0":
                best_row = row
                if own == "0":
                    break
        if best_row is None:
            print(f"      [QCEW {yr}] NAICS 5121 row not found in GA CSV. Skipping.", file=sys.stderr)
            continue
        try:
            emp_lvl = float(best_row.get("annual_avg_emplvl", "0"))
        except ValueError:
            print(f"      [QCEW {yr}] could not parse annual_avg_emplvl. Skipping.", file=sys.stderr)
            continue
        emp_k = emp_lvl / 1000.0
        results.append((yr, round(emp_k, 1)))
        print(f"      [QCEW {yr}] NAICS 5121 employment = {emp_lvl:,.0f} ({emp_k:.1f}K) "
              f"[own_code={best_row.get('own_code')}]")
    return results


# ---------------------------------------------------------------------------
# BEA Regional API — SAGDP2 (GDP by state), NAICS 512 (Motion picture & sound recording)
# ---------------------------------------------------------------------------
BEA_URL = "https://apps.bea.gov/api/data"

# Each state's GeoFips → 2-letter abbreviation + display name.
# (Limited to the 50 states; territories and BEA regions excluded for the
# state-comparison chart.)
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
    """Make a GET request to the BEA Regional API. Returns parsed JSON or raises."""
    p = dict(params)
    p["UserID"] = BEA_API_KEY
    p["ResultFormat"] = "JSON"
    url = BEA_URL + "?" + urllib.parse.urlencode(p)
    raw = http_get(url)
    j = json.loads(raw.decode("utf-8"))
    # BEA wraps everything in BEAAPI / Results
    results = j.get("BEAAPI", {}).get("Results", {})
    if isinstance(results, dict) and results.get("Error"):
        raise RuntimeError(f"BEA error: {results['Error']}")
    return results


def bea_find_motion_picture_linecode():
    """Look up the SAGDP2 LineCode whose description matches NAICS 512
    (Motion picture and sound recording industries).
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
    # Find best match — prefer exact "Motion picture and sound recording industries"
    for v in values:
        desc = v.get("Desc", "")
        if "motion picture" in desc.lower() and "sound" in desc.lower():
            print(f"      [BEA] LineCode for NAICS 512: {v.get('Key')} → \"{desc}\"")
            return str(v.get("Key"))
    raise RuntimeError("Could not find LineCode for 'Motion picture and sound recording' in SAGDP2")


def bea_fetch_sagdp2n_series(line_code, geo_fips, years):
    """Fetch SAGDP2 series for the given LineCode + GeoFips + years.
    Returns list of (year, value_millions_of_dollars).
    SAGDP2 values are reported in millions of current dollars.
    """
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
    """Fetch SAGDP2 for ALL states for a single year. Returns list of
    {fips, abbr, name, value_m_usd} sorted descending by value.
    """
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
        try:
            val = float(str(row.get("DataValue", "0")).replace(",", ""))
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
KPI_KEYS = ("industry_gdp_latest_b", "industry_gdp_yoy_pct", "employment_latest_k",
            "employment_yoy_pct", "national_rank")
META_KEYS = ("employment", "industry_gdp", "state_comparison")


def load_direct_spend():
    """Georgia Film Office fiscal-year direct spend, from the hand-verified seed."""
    with open(SPEND_SEED) as f:
        seed = json.load(f)
    rows = sorted((r for r in seed.get("series", []) if r.get("spend_b") is not None and r.get("source_url")),
                  key=lambda r: r["fy"])
    return rows, seed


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

    # ----- 1) BLS QCEW employment (NAICS 5121 GA) -----
    print(f"\n[1/4] BLS QCEW NAICS 5121 employment — GA, {START_YEAR}-{END_YEAR}:")
    try:
        emp_series = fetch_qcew_employment_naics5121(START_YEAR, END_YEAR)
        if emp_series:
            years      = [y for y, _ in emp_series]
            emp_values = [v for _, v in emp_series]
            out["trends"]["employment_k_years"] = years
            out["trends"]["employment_k"]       = emp_values
            latest_emp = emp_values[-1]
            prior_emp  = emp_values[-2] if len(emp_values) >= 2 else None
            out["kpis"]["employment_latest_k"] = latest_emp
            out["kpis"]["employment_yoy_pct"]  = round((latest_emp - prior_emp) / prior_emp * 100, 1) if prior_emp else None
            meta["employment"] = {
                "last_updated": TODAY_ISO,
                "source": "BLS QCEW annual averages, NAICS 5121 (motion picture and video industries), Georgia",
                "source_url": "https://www.bls.gov/cew/",
                "coverage_years": [years[0], years[-1]],
                "data_year": years[-1],
            }
            live.append("employment")
            print(f"      OK: {len(years)} years; latest {years[-1]} = {latest_emp}K")
        else:
            print("      WARN: BLS QCEW returned no data — keeping last fetched values.", file=sys.stderr)
    except Exception as e:
        print(f"      ERROR: BLS QCEW fetch failed ({e}) — keeping last fetched values.", file=sys.stderr)

    # ----- 2 & 3) BEA SAGDP2: GA industry GDP + state comparison -----
    if not BEA_API_KEY:
        print("\n[2-3/4] BEA Regional — SKIPPED (no BEA_API_KEY)", file=sys.stderr)
    else:
        try:
            line_code = bea_find_motion_picture_linecode()
        except Exception as e:
            print(f"      ERROR: could not look up BEA LineCode ({e})", file=sys.stderr)
            line_code = None

        if line_code:
            print(f"\n[2/4] BEA SAGDP2 NAICS 512 GDP — GA, {START_YEAR}-{END_YEAR}:")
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
                        "source": "BEA Regional Economic Accounts, SAGDP2 — motion picture and sound recording industries (NAICS 512), Georgia",
                        "source_url": "https://apps.bea.gov/itable/?ReqID=70&step=1",
                        "coverage_years": [years[0], years[-1]],
                        "data_year": years[-1],
                    }
                    live.append("industry_gdp")
                    print(f"      OK: {len(years)} years; latest {years[-1]} = ${gdp_b[-1]}B")
            except Exception as e:
                print(f"      ERROR: BEA GA timeseries fetch failed ({e}) — keeping last fetched values.", file=sys.stderr)

            print("\n[3/4] BEA SAGDP2 NAICS 512 GDP — all states, latest year:")
            try:
                cmp_year = END_YEAR
                state_rows = bea_fetch_state_comparison(line_code, cmp_year)
                if not state_rows:
                    cmp_year = END_YEAR - 1
                    print(f"      no data for {END_YEAR}; falling back to {cmp_year}", file=sys.stderr)
                    state_rows = bea_fetch_state_comparison(line_code, cmp_year)
                if state_rows:
                    top = state_rows[:8]
                    if not any(r["abbr"] == "GA" for r in top):
                        ga_row = next((r for r in state_rows if r["abbr"] == "GA"), None)
                        if ga_row:
                            top = top[:7] + [ga_row]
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
                        "source": "BEA Regional Economic Accounts, SAGDP2 — NAICS 512 GDP by state",
                        "source_url": "https://apps.bea.gov/itable/?ReqID=70&step=1",
                        "year": cmp_year,
                        "data_year": cmp_year,
                    }
                    live.append("state_comparison")
                    print(f"      OK: {len(cmp_rows)} states; GA = #{out['kpis'].get('national_rank', '?')}")
            except Exception as e:
                print(f"      ERROR: BEA state comparison failed ({e}) — keeping last fetched values.", file=sys.stderr)

    # ----- 4) Georgia Film Office direct spend (hand-verified seed, copied through) -----
    print("\n[4/4] Georgia Film Office direct spend — verified seed:")
    try:
        rows, seed = load_direct_spend()
        if rows:
            out["direct_spend"] = rows
            last = rows[-1]
            prior = rows[-2] if len(rows) >= 2 and rows[-2]["fy"] == last["fy"] - 1 else None
            out["kpis"]["direct_spend_latest_b"] = last["spend_b"]
            out["kpis"]["direct_spend_fy"] = last["fy"]
            out["kpis"]["direct_spend_productions"] = last.get("productions")
            out["kpis"]["direct_spend_yoy_pct"] = (
                round((last["spend_b"] - prior["spend_b"]) / prior["spend_b"] * 100, 1) if prior else None)
            meta["direct_spend"] = {
                "last_verified": seed.get("_verified_at"),
                "source": seed.get("_source"),
                "source_url": last["source_url"],
                "data_year": last["fy"],
            }
            print(f"      OK: FY{rows[0]['fy']}-FY{last['fy']}; latest ${last['spend_b']}B")
    except Exception as e:
        print(f"      ERROR: direct-spend seed unreadable ({e}) — section omitted.", file=sys.stderr)

    # When should a newer release be out? The page flags a section once this passes.
    #   QCEW annual averages for year Y+1 publish ~June of Y+2
    #   BEA state GDP by industry for year Y+1 publishes ~late September of Y+2
    #   The Film Office announces fiscal year FY+1 in the summer after it ends
    for key, m in meta.items():
        y = m.get("data_year")
        if not y:
            continue
        m["stale_after"] = (f"{y + 2}-09-01" if key == "employment"
                            else f"{y + 1}-11-01" if key == "direct_spend"
                            else f"{y + 2}-12-01")

    if live:
        out["fetched_at"] = TODAY_ISO
    out["_meta"] = meta
    with open(OUT_PATH, "w") as f:
        json.dump(out, f, indent=2)
    print(f"\nWrote {OUT_PATH}")
    print(f"  Fetched live this run: {live or '(none — last good values kept)'}")
    print(f"  KPIs: {json.dumps(out['kpis'], indent=2)}")


if __name__ == "__main__":
    main()
