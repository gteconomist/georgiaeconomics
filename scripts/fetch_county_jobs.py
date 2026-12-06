"""Build data/county_jobs.json — jobs & labor-market detail for all 159 Georgia counties.

Powers the "Jobs & labor market" section of the /counties/<slug>/ profiles.

Two sources, deliberately kept distinct on the page:

  BLS QCEW (place of WORK — jobs located in the county; no API key)
    * total covered employment, establishments, average weekly wage, average
      annual pay — annual averages for the last ~11 years (10-year trend)
    * latest quarter: 3rd-month employment + over-the-year change
    * industry mix for the latest annual year: private supersectors + government,
      with employment location quotients (vs. U.S.)
    Open-data "industry slice" CSVs — one nationwide file per industry per period:
      https://data.bls.gov/cew/data/api/{year}/{qtr|a}/industry/{code}.csv

  BLS LAUS (place of RESIDENCE — county residents, wherever they work; BLS_API_KEY)
    * labor force, employed residents, unemployed (latest month + year-over-year)

Derived: jobs per employed resident (QCEW jobs / LAUS employed, same month) —
above 1.0 the county imports workers, below 1.0 it exports them.

Failure policy: every layer is independent. If a layer cannot be fetched, the
values already in data/county_jobs.json for that layer are preserved, so a BLS
outage never blanks the pages. The file is only rewritten when data changed.

Usage:
  python3 scripts/fetch_county_jobs.py
  QCEW_FIXTURE_DIR=/path python3 scripts/fetch_county_jobs.py   # offline test:
      reads {year}_{qtr}_{code}.csv from the directory instead of data.bls.gov
"""
from __future__ import annotations

import csv
import io
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from _ga_counties import GA_COUNTIES

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "county_jobs.json"

QCEW_URL = "https://data.bls.gov/cew/data/api/{year}/{qtr}/industry/{code}.csv"
BLS_URL = "https://api.bls.gov/publicAPI/v2/timeseries/data/"
UA = {"User-Agent": "GeorgiaEconomics-county-jobs (georgiaeconomics.com)"}
FIXTURE_DIR = os.environ.get("QCEW_FIXTURE_DIR", "").strip()
BLS_API_KEY = os.environ.get("BLS_API_KEY", "").strip()

GA_FIPS = {f for f, _ in GA_COUNTIES}
STATE_FIPS, US_FIPS = "13000", "US000"
N_ANNUAL_YEARS = 11          # 11 points = a 10-year change

# Private-sector supersectors (QCEW "industry" codes). Government is taken from the
# ownership rows of the all-industry file, so private supersectors + government = total.
SUPERSECTORS = [
    ("1011", "Natural resources & mining"),
    ("1012", "Construction"),
    ("1013", "Manufacturing"),
    ("1021", "Trade, transportation & utilities"),
    ("1022", "Information"),
    ("1023", "Financial activities"),
    ("1024", "Professional & business services"),
    ("1025", "Education & health services"),
    ("1026", "Leisure & hospitality"),
    ("1027", "Other services"),
]
MONTHS = ["January", "February", "March", "April", "May", "June", "July",
          "August", "September", "October", "November", "December"]


class NotPublished(Exception):
    pass


def _get(url: str, timeout: int = 90, retries: int = 3) -> bytes:
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise NotPublished(url) from e
            last = e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
        time.sleep(2 + 2 * attempt)
    raise RuntimeError(f"GET {url} failed: {last}")


def qcew_rows(year: int, qtr, code: str):
    """Yield dict rows for Georgia counties, Georgia and the U.S. from one slice."""
    if FIXTURE_DIR:
        p = Path(FIXTURE_DIR) / f"{year}_{qtr}_{code}.csv"
        if not p.exists():
            raise NotPublished(str(p))
        text = p.read_text()
    else:
        text = _get(QCEW_URL.format(year=year, qtr=qtr, code=code)).decode("utf-8", "replace")
        time.sleep(1)
    for row in csv.DictReader(io.StringIO(text)):
        a = (row.get("area_fips") or "").strip()
        if a in GA_FIPS or a == STATE_FIPS or a == US_FIPS:
            row["area_fips"] = a
            yield row


def _n(row: dict, key: str):
    """Numeric field, or None when missing / suppressed."""
    if (row.get("disclosure_code") or "").strip() == "N":
        return None
    v = (row.get(key) or "").strip()
    if v == "":
        return None
    try:
        f = float(v)
    except ValueError:
        return None
    return int(f) if f == int(f) else round(f, 2)


def _own(row: dict) -> str:
    return (row.get("own_code") or "").strip()


# ---------- QCEW layers ----------

def fetch_annual_totals() -> dict | None:
    """Annual averages (all industries) for the most recent N years that exist."""
    years, by_year = [], {}
    y = date.today().year
    tried = 0
    while len(years) < N_ANNUAL_YEARS and tried < N_ANNUAL_YEARS + 4:
        tried += 1
        try:
            rows = list(qcew_rows(y, "a", "10"))
        except NotPublished:
            y -= 1
            continue
        if rows:
            years.append(y)
            by_year[y] = rows
            print(f"  QCEW annual {y}: {len(rows)} GA/US rows")
        y -= 1
    if not years:
        return None
    years.sort()
    areas: dict[str, dict] = {}
    for yr in years:
        for row in by_year[yr]:
            if _own(row) != "0":
                continue
            a = areas.setdefault(row["area_fips"], {"jobs": {}, "estabs": {}, "wage": {}, "pay": {}})
            a["jobs"][yr] = _n(row, "annual_avg_emplvl")
            a["estabs"][yr] = _n(row, "annual_avg_estabs")
            a["wage"][yr] = _n(row, "annual_avg_wkly_wage")
            a["pay"][yr] = _n(row, "avg_annual_pay")
    latest = years[-1]
    gov = {}
    for row in by_year[latest]:
        if _own(row) in ("1", "2", "3"):
            v = _n(row, "annual_avg_emplvl")
            if v is not None:
                gov[row["area_fips"]] = gov.get(row["area_fips"], 0) + v
    return {"years": years, "areas": areas, "gov": gov}


def fetch_latest_quarter() -> dict | None:
    today = date.today()
    y, q = today.year, (today.month - 1) // 3 + 1
    for _ in range(8):
        try:
            rows = [r for r in qcew_rows(y, q, "10") if _own(r) == "0"]
        except NotPublished:
            rows = []
        if rows:
            print(f"  QCEW latest quarter: {y} Q{q} ({len(rows)} rows)")
            areas = {}
            for row in rows:
                areas[row["area_fips"]] = {
                    "jobs": _n(row, "month3_emplvl"),
                    "yoy_abs": _n(row, "oty_month3_emplvl_chg"),
                    "yoy_pct": _n(row, "oty_month3_emplvl_pct_chg"),
                    "estabs": _n(row, "qtrly_estabs"),
                    "wage": _n(row, "avg_wkly_wage"),
                }
            return {"year": y, "qtr": q, "label": f"{y} Q{q}",
                    "month": f"{y}-{q * 3:02d}", "month_label": f"{MONTHS[q * 3 - 1]} {y}",
                    "areas": areas}
        q -= 1
        if q == 0:
            y, q = y - 1, 4
    return None


def fetch_industries(year: int) -> dict | None:
    """Private supersector employment + location quotient, per county."""
    out: dict[str, list] = {}
    got = 0
    for code, label in SUPERSECTORS:
        try:
            rows = [r for r in qcew_rows(year, "a", code) if _own(r) == "5"]
        except NotPublished:
            print(f"  QCEW industry {code} {year}: not published — skipped", file=sys.stderr)
            continue
        except RuntimeError as e:
            print(f"  QCEW industry {code}: {e} — skipped", file=sys.stderr)
            continue
        got += 1
        seen = set()
        for row in rows:
            a = row["area_fips"]
            if a in seen:
                continue
            seen.add(a)
            out.setdefault(a, []).append({
                "code": code, "label": label,
                "jobs": _n(row, "annual_avg_emplvl"),
                "lq": _n(row, "lq_annual_avg_emplvl"),
                "wage": _n(row, "annual_avg_wkly_wage"),
            })
        print(f"  QCEW industry {code} ({label}): {len(seen)} areas")
    return out if got else None


# ---------- LAUS layer ----------

def fetch_laus() -> dict | None:
    if not BLS_API_KEY:
        print("  LAUS: BLS_API_KEY not set — keeping existing resident labor-force values", file=sys.stderr)
        return None
    measures = {"04": "unemployed", "05": "employed", "06": "labor_force"}
    ids = [f"LAUCN{f}00000000{m}" for f, _ in GA_COUNTIES for m in measures]
    end = date.today().year
    series: dict[str, dict] = {}
    for i in range(0, len(ids), 50):
        body = json.dumps({"seriesid": ids[i:i + 50], "startyear": str(end - 2),
                           "endyear": str(end), "registrationkey": BLS_API_KEY}).encode()
        req = urllib.request.Request(BLS_URL, data=body, headers={"Content-Type": "application/json", **UA})
        resp = None
        for attempt in range(3):
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    resp = json.loads(r.read().decode())
                break
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                print(f"  LAUS batch retry ({e})", file=sys.stderr)
                time.sleep(2 ** attempt)
        if not resp or resp.get("status") != "REQUEST_SUCCEEDED":
            print(f"  LAUS batch failed: {(resp or {}).get('message')}", file=sys.stderr)
            return None
        for s in resp["Results"]["series"]:
            sid = s["seriesID"]
            fips, m = sid[5:10], sid[-2:]
            d = series.setdefault(fips, {}).setdefault(measures[m], {})
            for obs in s.get("data", []):
                p = obs.get("period", "")
                if not p.startswith("M") or p == "M13":
                    continue
                try:
                    d[f"{obs['year']}-{p[1:].zfill(2)}"] = int(float(obs["value"]))
                except (TypeError, ValueError):
                    continue
        time.sleep(0.5)
    month_sets = [set(v.get("employed", {})) for v in series.values() if v.get("employed")]
    if not month_sets:
        return None
    common = sorted(set.intersection(*month_sets))
    if not common:
        return None
    latest = common[-1]
    prior = f"{int(latest[:4]) - 1}{latest[4:]}"
    print(f"  LAUS levels: latest common month {latest} ({len(series)} counties)")
    return {"label": latest, "prior": prior, "series": series}


# ---------- assemble ----------

def main() -> int:
    try:
        old = json.loads(OUT.read_text())
    except Exception:
        old = {}
    old_c = old.get("counties") or {}

    print("fetch_county_jobs: BLS QCEW + LAUS")
    try:
        annual = fetch_annual_totals()
    except RuntimeError as e:
        print(f"  QCEW annual failed: {e}", file=sys.stderr)
        annual = None
    try:
        quarter = fetch_latest_quarter()
    except RuntimeError as e:
        print(f"  QCEW quarter failed: {e}", file=sys.stderr)
        quarter = None
    industries = fetch_industries(annual["years"][-1]) if annual else None
    laus = fetch_laus()

    out = {
        "_note": "Per-county jobs (BLS QCEW, place of work) and resident labor force "
                 "(BLS LAUS, place of residence); built by scripts/fetch_county_jobs.py.",
        "source": "BLS Quarterly Census of Employment and Wages; BLS Local Area Unemployment Statistics",
        "annual_years": annual["years"] if annual else old.get("annual_years"),
        "latest_quarter": ({k: quarter[k] for k in ("year", "qtr", "label", "month", "month_label")}
                           if quarter else old.get("latest_quarter")),
        "industry_year": (annual["years"][-1] if industries else old.get("industry_year")),
        "laus_label": laus["label"] if laus else old.get("laus_label"),
        "benchmarks": dict(old.get("benchmarks") or {}),
        "counties": {},
    }

    def annual_block(fips):
        a = annual["areas"].get(fips)
        if not a:
            return None
        ys = annual["years"]
        return {"jobs": [a["jobs"].get(y) for y in ys], "estabs": a["estabs"].get(ys[-1]),
                "avg_wkly_wage": a["wage"].get(ys[-1]), "avg_annual_pay": a["pay"].get(ys[-1])}

    def industry_block(fips):
        rows = [dict(r) for r in (industries.get(fips) or [])]
        g = annual["gov"].get(fips)
        if g is not None:
            rows.append({"code": "gov", "label": "Government", "jobs": g, "lq": None, "wage": None})
        return rows or None

    for key, fips in (("georgia", STATE_FIPS), ("us", US_FIPS)):
        b = out["benchmarks"].setdefault(key, {})
        if annual and annual_block(fips):
            b["annual"] = annual_block(fips)
        if quarter and fips in quarter["areas"]:
            b["quarter"] = quarter["areas"][fips]

    for fips, name in GA_COUNTIES:
        prev = old_c.get(fips) or {}
        rec = {"name": name}
        rec["annual"] = (annual_block(fips) if annual else None) or prev.get("annual")
        rec["quarter"] = (quarter["areas"].get(fips) if quarter else None) or prev.get("quarter")
        rec["industries"] = (industry_block(fips) if industries else None) or prev.get("industries")
        if laus and fips in laus["series"]:
            s = laus["series"][fips]
            lab, pri = laus["label"], laus["prior"]
            res = {k: s.get(k, {}).get(lab) for k in ("labor_force", "employed", "unemployed")}
            for k in ("labor_force", "employed"):
                now, then = s.get(k, {}).get(lab), s.get(k, {}).get(pri)
                res[f"{k}_yoy"] = (now - then) if (now is not None and then is not None) else None
            rec["residents"] = res
            # jobs per employed resident — same month as the QCEW quarter when LAUS has it
            ratio = None
            if quarter and (quarter["areas"].get(fips) or {}).get("jobs"):
                emp = s.get("employed", {}).get(quarter["month"])
                if emp:
                    ratio = round(quarter["areas"][fips]["jobs"] / emp, 2)
            rec["jobs_per_employed_resident"] = ratio if ratio is not None else prev.get("jobs_per_employed_resident")
        else:
            rec["residents"] = prev.get("residents")
            rec["jobs_per_employed_resident"] = prev.get("jobs_per_employed_resident")
        out["counties"][fips] = rec

    n_jobs = sum(1 for r in out["counties"].values() if (r.get("annual") or {}).get("jobs"))
    n_res = sum(1 for r in out["counties"].values() if r.get("residents"))
    print(f"  coverage: annual jobs {n_jobs}/159, resident labor force {n_res}/159")
    if n_jobs == 0 and n_res == 0:
        print("ERROR: no layer produced any data — not writing county_jobs.json", file=sys.stderr)
        return 1

    comparable = {k: v for k, v in old.items() if k != "fetched_at"}
    if comparable == out:
        print("  no change — county_jobs.json left as is")
        return 0
    out["fetched_at"] = date.today().isoformat()
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"  wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
