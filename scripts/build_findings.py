"""Open every topic and industry page with a finding (2026 redesign).

Each page used to open with a label ("Georgia housing"). This script replaces
that with a headline and a sentence generated from the page's own data, and
keeps the label as a small line above it:

    GEORGIA HOUSING
    Georgia home prices are up 1.9% from a year ago.
    In the typical metro the affordability index is 135.6 ...

The words are TEMPLATES filled from data/*.json — one small function per page
below (labor, housing, gdp ...). Nobody writes them by hand; change wording or
thresholds here. A page whose data is missing keeps its plain label as the
headline, so a broken feed can never leave a wrong or empty claim on the site.

The result is stamped into each page between <!-- GEN:FINDING --> markers (the
first run wraps the existing <h1>; later runs only replace the block), so the
words are in the page source. Local JSON only, no network. Deterministic: an
unchanged set of inputs produces no git diff. Run after build_home.py:

    python3 scripts/build_findings.py
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

_MONTHS = ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"]
_MINUS = "−"
_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
          "eleven", "twelve"]
_ORD = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth", 6: "sixth", 7: "seventh",
        8: "eighth", 9: "ninth", 10: "tenth"}


def _load(name):
    return json.loads((DATA / f"{name}.json").read_text())


def _k(name):
    return _load(name).get("kpis") or {}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _need(*vals):
    """Raise (-> the page keeps its plain label) unless every value is a number."""
    for v in vals:
        if not _num(v):
            raise ValueError("missing figure")


def _month(ym):
    return _MONTHS[int(str(ym)[5:7]) - 1]


def _w(n):
    return _WORDS[n] if isinstance(n, int) and 0 <= n < len(_WORDS) else f"{n:,}"


def _updown(v, up="up", down="down"):
    return up if v >= 0 else down


def _approx(n):
    """565.4 -> '565'; 69.6 -> '70' ; used with a K/thousand suffix."""
    return f"{round(n):,}"


# ── one function per page: returns (headline, sentence) ────────────────────

def labor():
    home = _load("home")
    h = home["headline"]
    return f"{h['before']} {h['figure']} {h['after']}", home.get("lede") or ""


def housing():
    k = _k("housing")
    y = k.get("ga_home_price_yoy")
    _need(y)
    if y >= 5:
        head = f"Georgia home prices are climbing {y:.1f}% a year."
    elif y >= 0.5:
        head = f"Georgia home prices are up {y:.1f}% from a year ago."
    elif y > -0.5:
        head = "Georgia home prices are flat from a year ago."
    else:
        head = f"Georgia home prices are down {abs(y):.1f}% from a year ago."
    parts = []
    a = k.get("median_affordability_index")
    if _num(a):
        can = "can" if a >= 100 else "cannot"
        parts.append(f"In the typical metro the affordability index is {a:.1f}; at 100 a median-income household can just "
                     f"afford the median-priced home, so the typical household {can}.")
    if _num(k.get("median_pct_owner_occupied")):
        parts.append(f"{k['median_pct_owner_occupied']:.0f}% of homes there are owner-occupied.")
    return head, " ".join(parts)


def gdp():
    g = _load("gdp")
    k = g.get("kpis") or {}
    _need(k.get("ga_real_gdp_yoy"), k.get("ga_nominal_gdp_bn"))
    y, yr = k["ga_real_gdp_yoy"], g.get("latest_label")
    when = f" in {yr}" if re.match(r"^\d{4}$", str(yr)) else ""
    size = f"${k['ga_nominal_gdp_bn']:,.0f} billion"
    head = (f"Georgia’s economy grew {y:.1f}%{when}, to {size}." if y >= 0
            else f"Georgia’s economy shrank {abs(y):.1f}%{when}, to {size}.")
    parts = []
    if _num(k.get("ga_gdp_per_capita")):
        parts.append(f"That is ${k['ga_gdp_per_capita']:,} of output for every resident.")
    sec = re.sub(r"\s*\(\d+(-\d+)?\)\s*$", "", str(k.get("largest_sector") or "")).strip()
    if sec:
        parts.append(f"{sec} is the largest sector.")
    return head, " ".join(parts)


def population():
    k = _k("population")
    _need(k.get("population_latest"), k.get("growth_pct_5yr"), k.get("latest_year"))
    base = k["latest_year"] - 5
    g = k["growth_pct_5yr"]
    head = (f"Georgia has grown {g:.1f}% since {base}, to {k['population_latest'] / 1e6:.1f} million people." if g >= 0
            else f"Georgia has lost {abs(g):.1f}% of its population since {base}.")
    parts = []
    if _num(k.get("net_mig_latest")) and _num(k.get("natural_latest")):
        parts.append(f"In the latest year, net migration added {k['net_mig_latest']:,} residents and births minus deaths "
                     f"added {k['natural_latest']:,}.")
    if _num(k.get("n_growing")) and _num(k.get("n_counties")):
        parts.append(f"{k['n_growing']} of {k['n_counties']} counties grew.")
    return head, " ".join(parts)


def migration():
    k = _k("migration")
    d, i = k.get("net_domestic"), k.get("net_international")
    _need(d, i)
    if d >= 0 and i >= 0:
        head = ("More of Georgia’s new residents now come from abroad than from other states." if i > d
                else "Most of Georgia’s new residents come from other states.")
    elif d < 0 <= i:
        head = "Georgia is losing residents to other states and gaining them from abroad."
    else:
        head = f"Georgia’s net migration is {d + i:+,} a year."
    lede = f"Net international migration was {i:,} in the latest year; net migration from other states was {d:,}."
    o, t = k.get("top_origin_state"), k.get("top_dest_state")
    if o and t:
        lede += (f" {o} is both the largest source of movers and their top destination." if o == t
                 else f" {o} sends the most movers; {t} receives the most.")
    return head, lede


def inflation():
    j = _load("inflation")
    k = j.get("kpis") or {}
    head_s = j.get("south_headline") or {}
    south, us, when = k.get("headline_yoy_south"), k.get("headline_yoy_us"), None
    if not _num(south):
        # Latest month has no year-ago figure (BLS skipped a month): use the last one that does.
        for m, v, u in zip(reversed(head_s.get("months") or []), reversed(head_s.get("south_yoy") or []),
                           reversed(head_s.get("us_yoy") or [])):
            if _num(v):
                south, us, when = v, u, m
                break
    _need(south)
    head = f"Prices in the South are up {south:.1f}% in a year"
    if _num(us) and abs(south - us) >= 0.1:
        head += f", {'less' if south < us else 'more'} than the U.S. rate of {us:.1f}%"
    head += "."
    parts = []
    if when and re.match(r"^\d{4}-\d{2}$", str(when)):
        parts.append(f"That is the {_month(when)} {str(when)[:4]} reading, the latest with a year-ago comparison.")
    if _num(k.get("gas_latest")) and _num(k.get("gas_yoy_pct")):
        parts.append(f"Regular gasoline averages ${k['gas_latest']:.2f} a gallon, {_updown(k['gas_yoy_pct'])} "
                     f"{abs(k['gas_yoy_pct']):.0f}% from a year ago.")
    rw = k.get("real_wages_yoy")
    if _num(rw):
        parts.append(f"Pay is {'still rising faster than' if rw > 0 else 'not keeping up with'} prices: "
                     f"wages after inflation are {_updown(rw)} {abs(rw):.1f}%.")
    return head, " ".join(parts)


def outlook():
    k = _k("outlook")
    d, vs = str(k.get("cycle_direction") or "").lower(), k.get("cycle_vs_peak")
    _need(k.get("cycle_latest"), vs)
    at_peak = vs > -0.5
    if d in ("expanding", "recovering"):
        head = "Georgia’s economy is expanding" + (", at a new high." if at_peak else f", still {abs(vs):.1f}% below its peak.")
    elif d in ("contracting", "slowing"):
        head = f"Georgia’s economy is slowing, {abs(vs):.1f}% off its peak." if not at_peak else "Georgia’s economy is slowing from its peak."
    else:
        head = ("Georgia’s economy is holding steady at its cycle high." if at_peak
                else f"Georgia’s economy is steady, {abs(vs):.1f}% below its peak.")
    return head, (f"The statewide business-cycle index, built from payroll jobs and unemployment, reads "
                  f"{k['cycle_latest']:.1f}, where January 2019 is 100.")


def consumer():
    c = _load("consumer")
    k = c.get("kpis") or {}
    _need(k.get("pce_total_bn"), k.get("pce_yoy_pct"))
    yr = c.get("latest_label")
    when = f" in {yr}" if re.match(r"^\d{4}$", str(yr)) else ""
    y = k["pce_yoy_pct"]
    head = f"Georgians spent ${k['pce_total_bn']:,.0f} billion{when}, {_updown(y)} {abs(y):.1f}% from the year before."
    parts = []
    if _num(k.get("pce_per_capita")):
        parts.append(f"That is ${k['pce_per_capita']:,} per resident.")
    if _num(k.get("elec_price_cents_kwh")) and _num(k.get("elec_price_yoy_pct")):
        parts.append(f"Residential electricity costs {k['elec_price_cents_kwh']:.1f} cents a kilowatt-hour, "
                     f"{_updown(k['elec_price_yoy_pct'])} {abs(k['elec_price_yoy_pct']):.1f}% in a year.")
    return head, " ".join(parts)


def trade():
    t = _load("trade")
    k = t.get("kpis") or {}
    _need(k.get("savannah_teu_latest"), k.get("savannah_teu_yoy"))
    lab = t.get("latest_label")
    when = f" in {_month(lab)}" if re.match(r"^\d{4}-\d{2}$", str(lab)) else ""
    y = k["savannah_teu_yoy"]
    head = (f"The Port of Savannah handled {_approx(k['savannah_teu_latest'])},000 TEUs{when}, "
            f"{_updown(y)} {abs(y):.0f}% from a year ago.")
    parts = []
    if _num(k.get("brunswick_autos_latest")) and _num(k.get("brunswick_autos_yoy")):
        b = k["brunswick_autos_yoy"]
        parts.append(f"Brunswick handled {k['brunswick_autos_latest'] * 1000:,.0f} vehicles, {_updown(b)} {abs(b):.0f}%.")
    if _num(k.get("atl_cargo_yoy")):
        a = k["atl_cargo_yoy"]
        parts.append(f"Air cargo through Atlanta was {_updown(a)} {abs(a):.1f}%.")
    if k.get("top_export_country"):
        parts.append(f"{k['top_export_country']} is Georgia’s largest export market.")
    return head, " ".join(parts)


def agriculture():
    k = _k("agriculture")
    _need(k.get("total_cash_receipts_b"))
    head = f"Georgia farms bring in ${k['total_cash_receipts_b']:.1f} billion a year"
    n = k.get("n1_commodities")
    if isinstance(n, int) and n > 0:
        head += f" and lead the nation in {_w(n)} commodit{'y' if n == 1 else 'ies'}"
    head += "."
    lede = ""
    if _num(k.get("broilers_lbs_b")) and _num(k.get("peanuts_lbs_b")):
        lede = (f"The latest year brought {k['broilers_lbs_b']:.1f} billion pounds of broiler chicken and "
                f"{k['peanuts_lbs_b']:.1f} billion pounds of peanuts.")
    return head, lede


def automotive():
    k = _k("automotive")
    _need(k.get("ev_investment_total_b"))
    head = f"Automakers and battery makers have committed ${k['ev_investment_total_b']:.1f} billion to Georgia plants."
    parts = []
    if _num(k.get("employment_latest_k")) and _num(k.get("employment_yoy_pct")):
        e = k["employment_yoy_pct"]
        parts.append(f"Auto manufacturing employs {round(k['employment_latest_k'] * 1000, -2):,.0f} people, {_updown(e)} {abs(e):.1f}% in a year.")
    if isinstance(k.get("n_plants_total"), int) and isinstance(k.get("n_plants_operating"), int):
        rest = k["n_plants_total"] - k["n_plants_operating"]
        parts.append(f"Of {_w(k['n_plants_total'])} major plants, {_w(k['n_plants_operating'])} are operating"
                     + (f" and {_w(rest)} are under construction or announced." if rest > 0 else "."))
    return head, " ".join(parts)


def data_centers():
    k = _k("data_centers")
    op, pipe = k.get("operating_mw"), k.get("pipeline_mw")
    _need(op, pipe)
    if 0.8 <= pipe / op <= 1.25:
        head = f"Georgia has {op:,.0f} megawatts of data centers running and about as much again on the way."
    else:
        head = f"Georgia has {op:,.0f} megawatts of data centers running and {pipe:,.0f} more on the way."
    parts = []
    if _num(k.get("n_facilities_existing")) and _num(k.get("n_facilities_pipeline")):
        parts.append(f"{k['n_facilities_existing']} facilities are operating and {k['n_facilities_pipeline']} are under "
                     "construction or announced.")
    if _num(k.get("n_facilities_proposed")) and _num(k.get("proposed_mw")) and k["n_facilities_proposed"] > 0:
        parts.append(f"Another {k['n_facilities_proposed']} proposals filed for state review ask for "
                     f"{k['proposed_mw'] / 1000:.1f} gigawatts of power.")
    return head, " ".join(parts)


def film():
    k = _k("film")
    # NOTE: despite its name, production_spend_latest_b is the industry's GDP
    # (BEA, NAICS 512). The state's production-spend figure is decd_production_spend_b.
    g, y = k.get("production_spend_latest_b"), k.get("production_spend_yoy_pct")
    _need(g, y)
    if abs(y) < 1:
        head = f"Georgia’s film industry output held at ${g:.1f} billion."
    else:
        head = f"Georgia’s film industry output {'rose' if y > 0 else 'fell'} {abs(y):.0f}%, to ${g:.1f} billion."
    parts = []
    if _num(k.get("employment_latest_k")) and _num(k.get("employment_yoy_pct")):
        e = k["employment_yoy_pct"]
        parts.append(f"The industry employs {round(k['employment_latest_k'] * 1000, -2):,.0f} people, {_updown(e)} {abs(e):.1f}% in a year.")
    if _num(k.get("decd_production_spend_b")) and k.get("decd_production_spend_fy"):
        parts.append(f"Productions spent ${k['decd_production_spend_b']:.1f} billion in the state in fiscal {k['decd_production_spend_fy']}.")
    r = k.get("national_rank")
    if r in _ORD:
        parts.append(f"Georgia ranks {_ORD[r]} among the states by industry output.")
    return head, " ".join(parts)


def msa():
    m = (_load("home").get("metros") or {})
    if not m.get("title"):
        raise ValueError("no metro block")
    bits = [f"{c['name']} has the {c['label'][:1].lower() + c['label'][1:]}, at {c['v']}" for c in m.get("callouts", [])]
    lede = ("; ".join(bits) + ".") if bits else ""
    return m["title"] + ".", (lede[:1].upper() + lede[1:]) if lede else ""


PAGES = [
    ("labor/index.html", labor), ("housing/index.html", housing), ("gdp/index.html", gdp),
    ("population/index.html", population), ("migration/index.html", migration),
    ("inflation/index.html", inflation), ("outlook/index.html", outlook), ("consumer/index.html", consumer),
    ("trade/index.html", trade), ("industries/agriculture/index.html", agriculture),
    ("industries/automotive/index.html", automotive), ("industries/data-centers/index.html", data_centers),
    ("industries/film/index.html", film), ("msa/index.html", msa),
]

_BLOCK = re.compile(r"<!-- GEN:FINDING -->.*?<!-- /GEN:FINDING -->", re.S)
_KICKER = re.compile(r'<div class="lbl ph-kicker">(.*?)</div>', re.S)
_H1 = re.compile(r"<h1>(.*?)</h1>", re.S)


def _block(label_html, head, lede):
    e = html.escape
    if head:
        body = (f'    <div class="lbl ph-kicker">{label_html}</div>\n'
                f'    <h1 class="ph-finding">{e(head)}</h1>\n'
                + (f'    <p class="ph-lede">{e(lede)}</p>\n' if lede else ""))
    else:  # no data: the label is the headline again
        body = f'    <div class="lbl ph-kicker" hidden>{label_html}</div>\n    <h1>{label_html}</h1>\n'
    return f"<!-- GEN:FINDING -->\n{body}    <!-- /GEN:FINDING -->"


def stamp(rel, build):
    path = ROOT / rel
    if not path.exists():
        return None
    src = path.read_text()
    try:
        head, lede = build()
    except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError, FileNotFoundError) as e:
        print(f"build_findings: WARNING {rel}: no finding ({type(e).__name__}: {e}); keeping the plain title")
        head, lede = None, ""
    m = _BLOCK.search(src)
    if m:
        k = _KICKER.search(m.group(0))
        if not k:
            print(f"build_findings: WARNING {rel}: marker block has no label; skipped")
            return None
        new = src[:m.start()] + _block(k.group(1).strip(), head, lede) + src[m.end():]
    else:
        h = _H1.search(src)   # first run on this page: wrap its <h1>
        if not h:
            print(f"build_findings: WARNING {rel}: no <h1> to replace; skipped")
            return None
        new = src[:h.start()] + _block(h.group(1).strip(), head, lede) + src[h.end():]
    if new != src:
        path.write_text(new)
    return head


def main() -> int:
    n = 0
    for rel, build in PAGES:
        head = stamp(rel, build)
        if head:
            n += 1
            print(f"  {rel.rsplit('/', 1)[0]:<26} {head}")
    print(f"build_findings: {n} of {len(PAGES)} pages open with a finding.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
