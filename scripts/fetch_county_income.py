"""Build data/county_economy.json — personal income and GDP-by-industry detail for
all 159 Georgia counties (BEA Regional accounts). Powers the "Income" and
"Economy (GDP)" sections of the /counties/<slug>/ profiles.

Three independent layers (each keeps its previous values if BEA is unavailable):

  income        CAINC1 line 3  per capita personal income, ~11-year trend
                CAINC4         personal income and its sources for the latest year:
                               net earnings, dividends/interest/rent, transfer receipts,
                               adjustment for residence (commuter income flow), and
                               total / proprietors employment (BEA's jobs count, which
                               unlike QCEW includes the self-employed)
                SAINC1 line 3  Georgia and U.S. per capita personal income (benchmarks)
  gdp_industry  CAGDP2         current-dollar GDP by major industry, latest year
  real_gdp      CAGDP9 line 1  real GDP — 1-year and 5-year growth

BEA request pattern (proven in fetch_gdp.py): one LineCode + one Year per call with
GeoFips=COUNTY, filtered here to FIPS 13xxx. Line codes are resolved from BEA's own
LineCode list by description, with hard-coded fallbacks; the codes and BEA
descriptions actually used are recorded under "_lines" for auditing.

Env: BEA_API_KEY.   Usage: python3 scripts/fetch_county_income.py
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fetch_gdp as G   # bea_get / _rows / _val / _bea_linecodes

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "county_economy.json"
N_TREND_YEARS = 11

# key -> (fallback LineCode, description must contain)
CAINC4_LINES = {
    "personal_income": ("10", "personal income (thousands of dollars)"),
    "net_earnings":    ("45", "net earnings by place of residence"),
    "dir":             ("46", "dividends, interest, and rent"),
    "transfers":       ("47", "personal current transfer receipts"),
    "residence_adj":   ("42", "adjustment for residence"),
}
# Employment lives in its own table (CAEMP25N), which can lag income by a year.
CAEMP_LINES = {
    "total_emp":       ("10", "total employment"),
    "proprietors_emp": ("40", "proprietors employment"),
}
# (fallback LineCode, BEA industry name, short label shown on the page)
CAGDP2_INDUSTRIES = [
    ("3",  "Agriculture, forestry, fishing and hunting", "Agriculture, forestry & fishing"),
    ("6",  "Mining, quarrying, and oil and gas extraction", "Mining & quarrying"),
    ("10", "Utilities", "Utilities"),
    ("11", "Construction", "Construction"),
    ("12", "Manufacturing", "Manufacturing"),
    ("34", "Wholesale trade", "Wholesale trade"),
    ("35", "Retail trade", "Retail trade"),
    ("36", "Transportation and warehousing", "Transportation & warehousing"),
    ("45", "Information", "Information"),
    ("50", "Finance, insurance, real estate, rental, and leasing", "Finance, insurance & real estate"),
    ("59", "Professional and business services", "Professional & business services"),
    ("68", "Educational services, health care, and social assistance", "Education & health care"),
    ("75", "Arts, entertainment, recreation, accommodation, and food services", "Arts, accommodation & food"),
    ("82", "Other services (except government and government enterprises)", "Other services"),
    ("83", "Government and government enterprises", "Government"),
]


NOTE_SEEN = [False]   # did any BEA row carry a NoteRef flag this run?


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (s or "").lower())


def _tail(desc: str) -> str:
    """'[CAGDP2] Gross domestic product (GDP): Manufacturing' -> 'Manufacturing'."""
    d = re.sub(r"^\[[^\]]+\]\s*", "", desc or "")
    return d.split(": ", 1)[1] if ": " in d else d


def county_values(table: str, line: str, year: int) -> dict:
    """{fips: value or None} for Georgia counties; {} when the year isn't published."""
    res = G.bea_get({"method": "GetData", "DataSetName": "Regional", "TableName": table,
                     "LineCode": line, "GeoFips": "COUNTY", "Year": str(year)})
    time.sleep(0.7)
    out = {}
    for row in G._rows(res):
        fips = (row.get("GeoFips") or "").strip()
        if len(fips) == 5 and fips.startswith("13") and fips != "13000":
            v = G._val(row)
            # BEA reports withheld cells as DataValue "(D)" or as 0 with a NoteRef flag.
            note = str(row.get("NoteRef") or "")
            if note:
                NOTE_SEEN[0] = True
            if "(D)" in note or "(NA)" in note:
                v = None
            out[fips] = v
    return out


def latest_year(table: str, line: str):
    """Most recent published year (probe back from last year) + its values."""
    y = date.today().year - 1
    for _ in range(3):
        vals = county_values(table, line, y)
        if sum(v is not None for v in vals.values()) >= 80:
            return y, vals
        y -= 1
    return None, {}


def resolve_lines(table: str, spec: dict) -> dict:
    codes = G._bea_linecodes(table)
    by_code = {str(c.get("Key")): c.get("Desc") for c in codes}
    out = {}
    for key, (fallback, needle) in spec.items():
        hit = next((c for c in codes if _norm(needle) in _norm(c.get("Desc", ""))), None)
        code = str(hit["Key"]) if hit else fallback
        out[key] = {"code": code, "matched": bool(hit), "desc": by_code.get(code)}
    return out


def resolve_cagdp2() -> list:
    codes = G._bea_linecodes("CAGDP2")
    by_name = {_norm(_tail(c.get("Desc", ""))): c for c in codes}
    out = []
    for fallback, name, label in CAGDP2_INDUSTRIES:
        hit = by_name.get(_norm(name))
        code = str(hit["Key"]) if hit else fallback
        out.append({"code": code, "label": label, "matched": bool(hit),
                    "desc": next((c.get("Desc") for c in codes if str(c.get("Key")) == code), None)})
    return out


# ---------- layers ----------

def build_income():
    year, pcpi_latest = latest_year("CAINC1", "3")
    if not year:
        return None
    print(f"  income: latest year {year}")
    years = list(range(year - N_TREND_YEARS + 1, year + 1))
    pcpi = {year: pcpi_latest}
    for y in years[:-1]:
        pcpi[y] = county_values("CAINC1", "3", y)
    lines = resolve_lines("CAINC4", CAINC4_LINES)
    comp = {k: county_values("CAINC4", v["code"], year) for k, v in lines.items()}
    emp_lines = resolve_lines("CAEMP25N", CAEMP_LINES)
    emp_year, tot_emp = latest_year("CAEMP25N", emp_lines["total_emp"]["code"])
    if emp_year:
        comp["total_emp"] = tot_emp
        comp["proprietors_emp"] = county_values("CAEMP25N", emp_lines["proprietors_emp"]["code"], emp_year)
        lines.update(emp_lines)
    print(f"  income: employment year {emp_year}")
    counties = {}
    for fips in pcpi_latest:
        rec = {"pcpi": [pcpi.get(y, {}).get(fips) for y in years]}
        for k in lines:
            rec[k] = comp[k].get(fips)
        counties[fips] = rec
    # Georgia + U.S. per capita personal income
    bench = {}
    res = G.bea_get({"method": "GetData", "DataSetName": "Regional", "TableName": "SAINC1",
                     "LineCode": "3", "GeoFips": "STATE", "Year": str(year)})
    for row in G._rows(res):
        f = (row.get("GeoFips") or "").strip()
        if f == "13000":
            bench["georgia_pcpi"] = G._val(row)
        elif f == "00000":
            bench["us_pcpi"] = G._val(row)
    return {"year": year, "years": years, "emp_year": emp_year, "benchmarks": bench,
            "counties": counties, "lines": lines,
            "source": "BEA CAINC1 / CAINC4 (county personal income), SAINC1 (state, U.S.)"}


def build_gdp_industry():
    year, total = latest_year("CAGDP2", "1")
    if not year:
        return None
    print(f"  gdp_industry: latest year {year}")
    inds = resolve_cagdp2()
    vals = {i["code"]: county_values("CAGDP2", i["code"], year) for i in inds}
    counties = {}
    for fips, tot in total.items():
        rows = [{"label": i["label"], "gdp_k": vals[i["code"]].get(fips)} for i in inds]
        # Fallback when BEA sends withheld cells as bare zeros with no flag: if the
        # industries don't add up to the county total, the zeros are withheld values.
        known = sum(r["gdp_k"] or 0 for r in rows)
        if not NOTE_SEEN[0] and tot and known < 0.995 * tot:
            for r in rows:
                if r["gdp_k"] == 0:
                    r["gdp_k"] = None
        counties[fips] = {"total_k": tot, "industries": rows}
    return {"year": year, "counties": counties, "note_flags_seen": NOTE_SEEN[0],
            "lines": {i["label"]: {"code": i["code"], "matched": i["matched"], "desc": i["desc"]} for i in inds},
            "source": "BEA CAGDP2 (county GDP by industry, current $, thousands)"}


def build_real_gdp():
    year, now = latest_year("CAGDP9", "1")
    if not year:
        return None
    print(f"  real_gdp: latest year {year}")
    prev = county_values("CAGDP9", "1", year - 1)
    five = county_values("CAGDP9", "1", year - 5)

    def g(a, b):
        return round((a / b - 1) * 100, 1) if (a is not None and b) else None
    counties = {f: {"growth_1y": g(v, prev.get(f)), "growth_5y": g(v, five.get(f))} for f, v in now.items()}
    return {"year": year, "counties": counties,
            "source": "BEA CAGDP9 (county real GDP, chained dollars)"}


def main() -> int:
    try:
        old = json.loads(OUT.read_text())
    except Exception:
        old = {}
    if not G.BEA_API_KEY:
        print("fetch_county_income: BEA_API_KEY not set — keeping existing data", file=sys.stderr)
        return 0 if old else 1
    print("fetch_county_income: BEA county income + GDP by industry")
    out = {"_note": "Per-county personal income, income sources and GDP by industry (BEA); "
                    "built by scripts/fetch_county_income.py."}
    for name, fn in (("income", build_income), ("gdp_industry", build_gdp_industry), ("real_gdp", build_real_gdp)):
        try:
            layer = fn()
        except Exception as e:           # never let one layer take down the rest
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
    if not any(k in out for k in ("income", "gdp_industry", "real_gdp")):
        print("ERROR: no layer produced data — not writing county_economy.json", file=sys.stderr)
        return 1
    if {k: v for k, v in old.items() if k != "fetched_at"} == out:
        print("  no change — county_economy.json left as is")
        return 0
    out["fetched_at"] = date.today().isoformat()
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(f"  wrote {OUT.relative_to(ROOT)} ({OUT.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
