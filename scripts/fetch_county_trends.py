"""Build data/county_trends.json — long-run trends and the business base for all 159
Georgia counties. Powers the population-history chart, the home-price and permit
trend charts, and the "Business" section of /counties/<slug>/.

Five independent layers (each keeps its previous values if its source is down):

  population  BEA CAINC1 line 2 — midyear resident population, 2000 to latest
              (Census estimates, consistent across the 2010/2020 census breaks)
  hpi         FHFA all-transactions house price index, annual, via FRED series
              ATNHPIUS{fips}A (FRED_API_KEY). Not published for every small county.
  permits     Census Building Permits Survey county annual files, last 10 years
              (single-family / multi-family units)
  business    Census County Business Patterns (CENSUS_API_KEY): establishments,
              employment, and establishments by employment-size class
  apps        Census Business Formation Statistics — annual business applications
              by county, 2005 to latest (Excel file, parsed with the stdlib)

Usage:  python3 scripts/fetch_county_trends.py
"""
from __future__ import annotations

import io
import json
import re
import sys
import time
import urllib.request
import zipfile
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).parent))
import fetch_housing as H            # _census_get, fetch_county_permits, _fred_observations
import fetch_county_income as I      # county_values / latest_year (BEA)
from _ga_counties import GA_COUNTIES

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "county_trends.json"
GA = {f for f, _ in GA_COUNTIES}
UA = {"User-Agent": "GeorgiaEconomics-county-trends (georgiaeconomics.com)"}
BFS_URL = "https://www.census.gov/econ/bfs/xlsx/bfs_county_apps_annual.xlsx"

# CBP employment-size codes -> the four buckets shown on the page
SIZE_BUCKETS = [
    ("Fewer than 10 employees", {"210", "220"}),
    ("10 to 49", {"230", "241"}),
    ("50 to 249", {"242", "251"}),
    ("250 or more", {"252", "254", "260"}),
]


# ---------- population ----------

def build_population():
    year, latest = I.latest_year("CAINC1", "2")
    if not year:
        return None
    years = list(range(2000, year + 1))
    by_year = {year: latest}
    for y in years[:-1]:
        by_year[y] = I.county_values("CAINC1", "2", y)
    counties = {f: [by_year.get(y, {}).get(f) for y in years] for f in latest}
    return {"years": years, "counties": counties,
            "source": "BEA CAINC1 line 2 (Census Bureau midyear population estimates)"}


# ---------- home prices ----------

def build_hpi():
    if H._fred_observations is None:
        return None
    counties = {}
    misses = 0
    for fips, _ in GA_COUNTIES:
        obs = H._fred_observations(f"ATNHPIUS{fips}A", "2000-01-01")
        if not obs:
            misses += 1
            if misses >= 12 and not counties:      # key missing / FRED down — stop early
                return None
            continue
        pts = []
        for o in obs:
            try:
                pts.append((int(o["date"][:4]), round(float(o["value"]), 2)))
            except (KeyError, ValueError, TypeError):
                continue
        if len(pts) >= 2:
            counties[fips] = {"years": [y for y, _ in pts], "values": [v for _, v in pts]}
    print(f"  hpi: {len(counties)} counties with a series ({misses} without)")
    return {"counties": counties,
            "source": "FHFA all-transactions house price index (annual), via FRED"}


# ---------- permits ----------

def build_permits():
    y = date.today().year - 1
    got = {}
    tries = 0
    while len(got) < 10 and tries < 13:
        tries += 1
        layer = H.fetch_county_permits(year=y)
        if layer and layer.get("counties"):
            got[y] = layer["counties"]
        y -= 1
        time.sleep(0.3)
    if len(got) < 2:
        return None
    years = sorted(got)
    counties = {}
    for f in GA:
        sf = [(got[yr].get(f) or {}).get("single_family") for yr in years]
        mf = [(got[yr].get(f) or {}).get("multi_family") for yr in years]
        if any(v is not None for v in sf + mf):
            counties[f] = {"sf": sf, "mf": mf}
    return {"years": years, "counties": counties,
            "source": "Census Building Permits Survey, county annual files"}


# ---------- business base (CBP) ----------

def _cbp(year: int):
    base = f"{H.CENSUS_BASE}/{year}/cbp?get=NAME,ESTAB,EMP,EMPSZES,EMPSZES_LABEL"
    tail = f"&for=county:*&in=state:13&NAICS2017=00&key={H.CENSUS_API_KEY}"
    rows = H._census_get(base + ",LFO" + tail) or H._census_get(base + tail)
    if not rows or len(rows) < 2:
        return None
    hdr = rows[0]
    return [dict(zip(hdr, r)) for r in rows[1:]]


def build_business():
    if not H.CENSUS_API_KEY:
        return None
    rows, year = None, None
    for y in range(date.today().year - 1, date.today().year - 6, -1):
        rows = _cbp(y)
        if rows:
            year = y
            break
    if not rows:
        return None

    def n(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None
    counties, labels = {}, {}
    for r in rows:
        if "LFO" in r and str(r["LFO"]) != "001":
            continue
        fips = f"{r.get('state')}{r.get('county')}"
        if fips not in GA:
            continue
        code = str(r.get("EMPSZES"))
        labels[code] = r.get("EMPSZES_LABEL")
        rec = counties.setdefault(fips, {"estab": None, "emp": None, "sizes": {}})
        if code == "001":
            rec["estab"], rec["emp"] = n(r.get("ESTAB")), n(r.get("EMP"))
        else:
            rec["sizes"][code] = n(r.get("ESTAB"))
    for rec in counties.values():
        raw = rec.pop("sizes")
        rec["buckets"] = [{"label": lab, "n": (sum(raw[c] or 0 for c in codes if c in raw) if any(c in raw for c in codes) else None)}
                          for lab, codes in SIZE_BUCKETS]
    counties = {f: r for f, r in counties.items() if r.get("estab")}
    return {"year": year, "counties": counties, "size_labels": labels,
            "source": f"Census County Business Patterns, {year}"}


# ---------- business applications (BFS xlsx, stdlib parser) ----------

_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def _xlsx_rows(blob: bytes) -> list:
    """Rows of the largest worksheet as lists of strings (None for empty cells)."""
    z = zipfile.ZipFile(io.BytesIO(blob))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", _NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % _NS["m"])))
    sheets = sorted((nm for nm in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", nm)),
                    key=lambda nm: -z.getinfo(nm).file_size)
    out = []
    for row in ET.fromstring(z.read(sheets[0])).iter("{%s}row" % _NS["m"]):
        cells = {}
        for c in row.findall("m:c", _NS):
            ref = c.get("r") or ""
            col = 0
            for ch in re.sub(r"\d", "", ref):
                col = col * 26 + (ord(ch) - 64)
            v = c.find("m:v", _NS)
            if c.get("t") == "s" and v is not None:
                val = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                val = "".join(t.text or "" for t in c.iter("{%s}t" % _NS["m"]))
            else:
                val = v.text if v is not None else None
            cells[col] = val
        if cells:
            out.append([cells.get(i) for i in range(1, max(cells) + 1)])
    return out


def build_apps():
    req = urllib.request.Request(BFS_URL, headers=UA)
    with urllib.request.urlopen(req, timeout=120) as r:
        rows = _xlsx_rows(r.read())
    hi = next((i for i, row in enumerate(rows)
               if sum(1 for c in row if c and re.search(r"(19|20)\d\d", str(c))) >= 5), None)
    if hi is None:
        print("  apps: header row not found", file=sys.stderr)
        return None
    hdr = [re.sub(r"[^a-z0-9]", "", str(c or "").lower()) for c in rows[hi]]
    ycols = [(i, int(re.search(r"((19|20)\d\d)", str(c)).group(1))) for i, c in enumerate(rows[hi])
             if c and re.search(r"(19|20)\d\d", str(c))]
    ycols.sort(key=lambda t: t[1])

    def col(*names):
        return next((hdr.index(nm) for nm in names if nm in hdr), None)
    c_code, c_st, c_cty = col("countycode", "countyfips", "fips"), col("fipstate"), col("fipscty")

    def num(v):
        try:
            return int(float(v))
        except (TypeError, ValueError):
            return None
    counties = {}
    for row in rows[hi + 1:]:
        row = row + [None] * (len(hdr) - len(row))
        fips = None
        if c_code is not None and num(row[c_code]) is not None:
            fips = f"{num(row[c_code]):05d}"
        elif c_st is not None and c_cty is not None and num(row[c_st]) is not None and num(row[c_cty]) is not None:
            fips = f"{num(row[c_st]):02d}{num(row[c_cty]):03d}"
        if fips in GA:
            counties[fips] = [num(row[i]) if i < len(row) else None for i, _ in ycols]
    return {"years": [y for _, y in ycols], "counties": counties,
            "header": [str(c) for c in rows[hi][:8]],
            "source": "Census Business Formation Statistics, annual business applications by county"}


def main() -> int:
    try:
        old = json.loads(OUT.read_text())
    except Exception:
        old = {}
    print("fetch_county_trends: population, home prices, permits, business base, applications")
    out = {"_note": "Per-county long-run trends and business base; built by scripts/fetch_county_trends.py."}
    layers = (("population", build_population, 80), ("hpi", build_hpi, 40), ("permits", build_permits, 40),
              ("business", build_business, 80), ("apps", build_apps, 80))
    for name, fn, need in layers:
        try:
            layer = fn()
        except Exception as e:
            print(f"  {name}: failed ({type(e).__name__}: {e})", file=sys.stderr)
            layer = None
        if layer and len(layer.get("counties") or {}) >= need:
            out[name] = layer
            print(f"  {name}: {len(layer['counties'])} counties")
        elif old.get(name):
            out[name] = old[name]
            print(f"  {name}: unavailable — kept previous values", file=sys.stderr)
        else:
            print(f"  {name}: unavailable — no data yet", file=sys.stderr)
    if not any(k in out for k, _, _ in layers):
        print("ERROR: no layer produced data — not writing county_trends.json", file=sys.stderr)
        return 1
    if {k: v for k, v in old.items() if k != "fetched_at"} == out:
        print("  no change — county_trends.json left as is")
        return 0
    out["fetched_at"] = date.today().isoformat()
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"  wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
