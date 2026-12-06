"""Build data/county_people.json — demographics and commuting for all 159 Georgia
counties. Powers the "People" and "Commuting" sections of /counties/<slug>/.

Two independent layers (each keeps its previous values if its source is down):

  acs      Census ACS 5-year (CENSUS_API_KEY) — counties, plus Georgia and U.S.:
             median age, share under 18 / 65+, high-school and bachelor's attainment
             (age 25+), labor force participation (16+), mean travel time to work,
             drive-alone / transit / work-from-home shares, and the share of working
             residents whose job is in their home county.
           Variable labels are read back from the Census API and stored under
           "labels" so the mapping can be audited.

  commute  Census LEHD LODES8 origin-destination files (no key), primary jobs:
             jobs located in the county, how many are held by residents vs.
             in-commuters, how many residents commute out, and the top home
             counties of the workforce / top work counties of residents.
           Uses Georgia's main + aux files and the aux files of the five
           neighboring states (for Georgians who work across the state line).
           LODES is annual; the download is skipped when the latest year is
           already in the file.

Usage:  python3 scripts/fetch_county_people.py
        LODES_FIXTURE_DIR=/path ...   # offline test: reads {st}_od_{part}_JT01_{year}.csv.gz
"""
from __future__ import annotations

import csv
import gzip
import io
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fetch_housing as H            # _census_get / _latest_acs_vintage / CENSUS_API_KEY
from _ga_counties import GA_COUNTIES

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "county_people.json"
GA_NAME = {f: n for f, n in GA_COUNTIES}
UA = {"User-Agent": "GeorgiaEconomics-county-people (georgiaeconomics.com)"}

# key -> (dataset suffix, variable)
ACS_VARS = {
    "median_age":        ("", "B01002_001E"),
    "workers_total":     ("", "B08007_001E"),
    "workers_in_county": ("", "B08007_003E"),
    "pct_under_18":      ("/subject", "S0101_C02_022E"),
    "pct_65_plus":       ("/subject", "S0101_C02_030E"),
    "pct_hs_plus":       ("/subject", "S1501_C02_014E"),
    "pct_bachelors_plus": ("/subject", "S1501_C02_015E"),
    "lfpr":              ("/subject", "S2301_C02_001E"),
    "mean_commute_min":  ("/profile", "DP03_0025E"),
    "pct_drive_alone":   ("/profile", "DP03_0019PE"),
    "pct_transit":       ("/profile", "DP03_0021PE"),
    "pct_wfh":           ("/profile", "DP03_0024PE"),
}

LODES_URL = "https://lehd.ces.census.gov/data/lodes/LODES8/{st}/od/{st}_od_{part}_JT01_{year}.csv.gz"
NEIGHBORS = ["al", "fl", "nc", "sc", "tn"]
FIXTURE_DIR = os.environ.get("LODES_FIXTURE_DIR", "").strip()


# ---------- ACS ----------

def _acs_rows(year: int, suffix: str, variables: list, geo: str) -> list:
    url = (f"{H.CENSUS_BASE}/{year}/acs/acs5{suffix}?get={','.join(['NAME'] + variables)}"
           f"&{geo}&key={H.CENSUS_API_KEY}")
    rows = H._census_get(url)
    if not rows or len(rows) < 2:
        return []
    hdr = rows[0]
    return [dict(zip(hdr, r)) for r in rows[1:]]


def _f(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x >= 0 else None        # ACS uses large negatives as null flags


def build_acs():
    if not H.CENSUS_API_KEY:
        print("  acs: CENSUS_API_KEY not set", file=sys.stderr)
        return None
    year = H._latest_acs_vintage()
    by_suffix: dict[str, list] = {}
    for key, (suffix, var) in ACS_VARS.items():
        by_suffix.setdefault(suffix, []).append((key, var))
    counties: dict[str, dict] = {}
    bench = {"georgia": {}, "us": {}}
    for suffix, items in by_suffix.items():
        variables = [v for _, v in items]
        rows = _acs_rows(year, suffix, variables, "for=county:*&in=state:13")
        if not rows:
            print(f"  acs: no rows for acs5{suffix} {year}", file=sys.stderr)
            continue
        for row in rows:
            rec = counties.setdefault(f"{row['state']}{row['county']}", {})
            for key, var in items:
                rec[key] = _f(row.get(var))
        for name, geo in (("georgia", "for=state:13"), ("us", "for=us:1")):
            r = _acs_rows(year, suffix, variables, geo)
            if r:
                for key, var in items:
                    bench[name][key] = _f(r[0].get(var))
        time.sleep(0.3)
    for rec in list(counties.values()) + list(bench.values()):
        t, c = rec.get("workers_total"), rec.get("workers_in_county")
        rec["pct_work_in_county"] = round(100 * c / t, 1) if (t and c is not None) else None
    counties = {f: r for f, r in counties.items() if f in GA_NAME}
    # read the labels back so the variable mapping can be checked
    labels = {}
    for key, (suffix, var) in ACS_VARS.items():
        try:
            req = urllib.request.Request(f"{H.CENSUS_BASE}/{year}/acs/acs5{suffix}/variables/{var}.json", headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                j = json.loads(r.read().decode())
            labels[key] = {"var": var, "label": j.get("label"), "concept": j.get("concept")}
        except Exception as e:
            labels[key] = {"var": var, "label": None, "error": type(e).__name__}
    return {"year": year, "vintage_window": f"{year - 4}-{year}", "counties": counties,
            "benchmarks": bench, "labels": labels,
            "source": f"Census ACS 5-year {year - 4}-{year}"}


# ---------- LODES ----------

def _lodes_exists(year: int) -> bool:
    if FIXTURE_DIR:
        return (Path(FIXTURE_DIR) / f"ga_od_main_JT01_{year}.csv.gz").exists()
    req = urllib.request.Request(LODES_URL.format(st="ga", part="main", year=year), method="HEAD", headers=UA)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except Exception:
        return False


def _lodes_pairs(st: str, part: str, year: int, flows: dict, keep) -> bool:
    """Stream one OD file, adding S000 (total jobs) to flows[(work_county, home_county)]."""
    name = f"{st}_od_{part}_JT01_{year}.csv.gz"
    if FIXTURE_DIR:
        path = Path(FIXTURE_DIR) / name
        if not path.exists():
            return False
        tmp = None
    else:
        tmp = tempfile.NamedTemporaryFile(suffix=".csv.gz", delete=False)
        path = Path(tmp.name)
        try:
            req = urllib.request.Request(LODES_URL.format(st=st, part=part, year=year), headers=UA)
            with urllib.request.urlopen(req, timeout=300) as r:
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    tmp.write(chunk)
            tmp.close()
        except Exception as e:
            print(f"  lodes: {name} failed ({type(e).__name__}: {e})", file=sys.stderr)
            tmp.close()
            path.unlink(missing_ok=True)
            return False
    n = 0
    with gzip.open(path, "rt", newline="") as fh:
        rd = csv.reader(fh)
        hdr = next(rd)
        iw, ih, ij = hdr.index("w_geocode"), hdr.index("h_geocode"), hdr.index("S000")
        for row in rd:
            w, h = row[iw][:5], row[ih][:5]
            if keep(w, h):
                flows[(w, h)] = flows.get((w, h), 0) + int(row[ij])
                n += 1
    if tmp is not None:
        path.unlink(missing_ok=True)
    print(f"  lodes: {name}: {n:,} block pairs kept")
    return True


def _county_names() -> dict:
    """{fips: 'Hamilton, Tennessee'} for every U.S. county (labels for cross-state flows)."""
    out = {}
    if not H.CENSUS_API_KEY or FIXTURE_DIR:
        return out
    year = H._latest_acs_vintage()
    rows = H._census_get(f"{H.CENSUS_BASE}/{year}/acs/acs5?get=NAME&for=county:*&key={H.CENSUS_API_KEY}")
    for r in (rows or [])[1:]:
        try:
            county, state = r[0].rsplit(", ", 1)
        except ValueError:
            continue
        for suf in (" County", " Parish", " Borough", " Census Area", " Municipality"):
            if county.endswith(suf):
                county = county[: -len(suf)]
        out[f"{r[1]}{r[2]}"] = f"{county}, {state}"
    return out


def build_commute(old_layer: dict):
    year = next((y for y in range(date.today().year - 1, 2019, -1) if _lodes_exists(y)), None)
    if not year:
        print("  lodes: no published year found", file=sys.stderr)
        return None
    if old_layer.get("year") == year and len(old_layer.get("counties") or {}) >= 150:
        print(f"  lodes: {year} already loaded — skipped download")
        return old_layer
    print(f"  lodes: latest year {year}")
    flows: dict = {}
    ok = _lodes_pairs("ga", "main", year, flows, lambda w, h: True)
    if not ok:
        return None
    _lodes_pairs("ga", "aux", year, flows, lambda w, h: True)          # out-of-state residents working in GA
    out_of_state = 0
    for st in NEIGHBORS:                                                 # Georgians working in neighbor states
        if _lodes_pairs(st, "aux", year, flows, lambda w, h: h.startswith("13")):
            out_of_state += 1
    names = _county_names()

    def label(f):
        if f in GA_NAME:
            return GA_NAME[f]
        return names.get(f) or f"County {f}"

    by_work: dict[str, dict] = {}
    by_home: dict[str, dict] = {}
    for (w, h), n in flows.items():
        by_work.setdefault(w, {})[h] = n
        by_home.setdefault(h, {})[w] = n
    counties = {}
    for fips in GA_NAME:
        wk, hm = by_work.get(fips, {}), by_home.get(fips, {})
        jobs, residents, both = sum(wk.values()), sum(hm.values()), wk.get(fips, 0)

        def top(d):
            items = sorted(((f, n) for f, n in d.items() if f != fips), key=lambda x: (-x[1], x[0]))[:5]
            return [{"fips": f, "name": label(f), "n": n} for f, n in items]
        counties[fips] = {"jobs": jobs, "employed_residents": residents, "live_and_work": both,
                          "inflow": jobs - both, "outflow": residents - both,
                          "top_origins": top(wk), "top_destinations": top(hm)}
    return {"year": year, "job_type": "primary jobs (JT01)", "counties": counties,
            "neighbor_states_loaded": out_of_state,
            "source": f"Census LEHD LODES8 origin-destination, {year}, primary jobs"}


def main() -> int:
    try:
        old = json.loads(OUT.read_text())
    except Exception:
        old = {}
    print("fetch_county_people: Census ACS + LEHD LODES")
    out = {"_note": "Per-county demographics (Census ACS) and commuting flows (Census LEHD LODES); "
                    "built by scripts/fetch_county_people.py."}
    for name, fn in (("acs", build_acs), ("commute", lambda: build_commute(old.get("commute") or {}))):
        try:
            layer = fn()
        except Exception as e:
            print(f"  {name}: failed ({type(e).__name__}: {e})", file=sys.stderr)
            layer = None
        if layer and len(layer.get("counties") or {}) >= 80:
            out[name] = layer
            print(f"  {name}: {len(layer['counties'])} counties")
        elif old.get(name):
            out[name] = old[name]
            print(f"  {name}: unavailable — kept previous values", file=sys.stderr)
        else:
            print(f"  {name}: unavailable — no data yet", file=sys.stderr)
    if "acs" not in out and "commute" not in out:
        print("ERROR: no layer produced data — not writing county_people.json", file=sys.stderr)
        return 1
    if {k: v for k, v in old.items() if k != "fetched_at"} == out:
        print("  no change — county_people.json left as is")
        return 0
    out["fetched_at"] = date.today().isoformat()
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"  wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
