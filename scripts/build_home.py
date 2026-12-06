"""Build the home page's data and its written lead (2026 redesign).

Two outputs, both derived only from JSON already in data/ (no network, no keys):

  data/home.json   everything assets/home.js renders: the headline and "what
                   moved" list, the three county-map layers, the labor chart and
                   sector table, the metro table and the site index readings.
  data/site.json   two dates for the utility bar on every page (assets/app.js).

It also stamps the headline, the summary sentence and the "what moved" list
straight into index.html between <!-- HOME:LEAD --> markers, so the words are
in the page source (search engines, no-JS readers) and not only drawn by script.

The sentences are TEMPLATES filled from the numbers — see _headline(), _lede(),
_labor_title() and _metro_title(). Nobody writes them by hand; change the
wording there. Each section is built independently and skipped with a warning
if its source is missing, so one bad feed cannot block the nightly run.

Deterministic: an unchanged set of inputs produces no git diff. Run after
build_scorecard.py:

    python3 scripts/build_home.py
"""
from __future__ import annotations

import html
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
INDEX = ROOT / "index.html"

_MONTHS = ["January", "February", "March", "April", "May", "June", "July",
           "August", "September", "October", "November", "December"]
_MINUS = "−"


def _load(name):
    return json.loads((DATA / f"{name}.json").read_text())


def _try_load(name):
    try:
        return _load(name)
    except (FileNotFoundError, ValueError) as e:
        print(f"build_home: WARNING could not read data/{name}.json ({type(e).__name__})")
        return {}


def _safe(label, build, default=None):
    try:
        return build()
    except (KeyError, TypeError, ValueError, IndexError, ZeroDivisionError) as e:
        print(f"build_home: WARNING skipped {label} ({type(e).__name__}: {e})")
        return default


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _month_long(ym):
    return f"{_MONTHS[int(ym[5:7]) - 1]} {ym[:4]}" if ym else ""


def _month_short(ym):
    return f"{_MONTHS[int(ym[5:7]) - 1][:3]} {ym[:4]}" if ym else ""


def _signed(v, digits=1, suffix="%"):
    """+1.2% / −0.4% with a real minus sign."""
    s = f"{abs(v):.{digits}f}{suffix}"
    return ("+" if v >= 0 else _MINUS) + s


def _whole_or_1(v):
    """25 -> '25', 5.04 -> '5.0' (big moves read better without the decimal)."""
    return f"{abs(v):.0f}" if abs(v) >= 10 else f"{abs(v):.1f}"


def _pct_move(v):
    return ("+" if v >= 0 else _MINUS) + _whole_or_1(v) + "%"


# ── sentence templates ────────────────────────────────────────────────────

_SECTOR_SHORT = {
    "Construction": "construction", "Manufacturing": "manufacturing",
    "Trade, Transportation & Utilities": "trade and transportation",
    "Information": "information", "Financial Activities": "finance",
    "Professional & Business Services": "business services",
    "Education & Health Services": "education and health",
    "Leisure & Hospitality": "leisure", "Other Services": "other services",
    "Government": "government",
}
_SECTOR_LABEL = {
    "Trade, Transportation & Utilities": "Trade, transport & utilities",
    "Professional & Business Services": "Professional & business",
    "Education & Health Services": "Education & health",
    "Leisure & Hospitality": "Leisure & hospitality",
    "Financial Activities": "Financial activities",
    "Other Services": "Other services",
}
_NUM_WORDS = ["None", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight",
              "Nine", "Ten", "Eleven", "Twelve"]


def _headline(k):
    """The home-page headline: unemployment clause + hiring clause.
    Returns (before, figure, after) so the page can underline the figure."""
    ur, d, jobs = k["unemployment_rate_latest"], k["unemployment_rate_yoy_delta"], k["total_payrolls_yoy_pct"]
    if d > 0.1:
        verb = "Unemployment rises to"
    elif d < -0.1:
        verb = "Unemployment falls to"
    else:
        verb = "Unemployment holds at"
    if jobs >= 2.0:
        tail = "as hiring runs strong."
    elif jobs >= 1.0:
        tail = "as employers keep adding jobs."
    elif jobs >= 0.5:
        tail = "as hiring cools."
    elif jobs >= 0.0:
        tail = "while hiring slows to a crawl."
    else:
        tail = "as employers cut jobs."
    return verb, f"{ur:.1f}%", tail


def _lede(labor):
    k = labor["kpis"]
    jobs_m = k["total_payrolls_k_latest"] / 1000.0
    yoy = k["total_payrolls_yoy_pct"]
    s = f"Georgia employers carry {jobs_m:.2f} million jobs, {'up' if yoy >= 0 else 'down'} {abs(yoy):.1f}% from a year ago."
    diff = labor.get("sector_diffusion") or {}
    n, tot = diff.get("n_growing"), diff.get("n_total")
    if _num(n) and _num(tot) and 0 <= n <= 12:
        losers = sorted((x for x in labor.get("sectors", []) if _num(x.get("yoy_pct")) and x["yoy_pct"] < 0),
                        key=lambda x: x["yoy_pct"])[:2]
        names = [_SECTOR_SHORT.get(x["name"], x["name"].lower()) for x in losers]
        if n == tot:
            s += f" All {tot} sectors are growing."
        elif names:
            s += f" {_NUM_WORDS[n]} of {_NUM_WORDS[tot].lower() if tot <= 12 else tot} sectors are still growing; {' and '.join(names)} {'is' if len(names) == 1 else 'are'} not."
        else:
            s += f" {_NUM_WORDS[n]} of {_NUM_WORDS[tot].lower() if tot <= 12 else tot} sectors are growing."
    return s


def _labor_title(k):
    ur, d = k["unemployment_rate_latest"], k["unemployment_rate_yoy_delta"]
    if d > 0.2:
        return "The labor market is loosening"
    if ur < 4.0 and d < -0.2:
        return "A tight labor market, still tightening"
    if ur < 4.0:
        return "A tight labor market that has stopped tightening"
    return "Georgia’s labor market, month by month"


def _metro_title(metros):
    ranked = sorted((m for m in metros if _num(m.get("yoy"))), key=lambda m: -m["yoy"])
    atl = next((m for m in metros if m["slug"] == "atlanta"), None)
    if not ranked:
        return "Georgia’s 14 metros, side by side"
    if atl and ranked[0]["slug"] == "atlanta":
        return "Atlanta is out-hiring every other Georgia metro"
    lead = [m["name"] for m in ranked[:2] if not atl or not _num(atl.get("yoy")) or m["yoy"] > atl["yoy"]]
    if atl and len(lead) == 2:
        return f"{lead[0]} and {lead[1]} are out-hiring Atlanta"
    if atl and len(lead) == 1:
        return f"{lead[0]} is out-hiring Atlanta"
    return "Georgia’s 14 metros, side by side"


# ── sections ──────────────────────────────────────────────────────────────

def _moved(labor, trade, film, auto):
    """Two biggest gains and two biggest declines. The fastest- and weakest-
    growing job sectors always lead, so the list agrees with the headline."""
    k = labor["kpis"]
    ups, downs = [], []
    if _num(k.get("fastest_growing_sector_yoy_pct")) and k["fastest_growing_sector_yoy_pct"] > 0:
        ups.append((k["fastest_growing_sector_yoy_pct"],
                    f"{k['fastest_growing_sector']} jobs, the fastest-growing sector", "/labor/"))
    if _num(k.get("weakest_sector_yoy_pct")) and k["weakest_sector_yoy_pct"] < 0:
        downs.append((k["weakest_sector_yoy_pct"],
                      f"{k['weakest_sector']} jobs, the weakest sector", "/labor/"))
    pool = []
    tk = trade.get("kpis") or {}
    mon = _MONTHS[int(trade["latest_label"][5:7]) - 1] if re.match(r"^\d{4}-\d{2}$", str(trade.get("latest_label"))) else None
    when = f" in {mon}" if mon else ""
    if _num(tk.get("savannah_teu_yoy")) and _num(tk.get("savannah_teu_latest")):
        pool.append((tk["savannah_teu_yoy"], f"Port of Savannah containers, {tk['savannah_teu_latest']:.0f}K TEU{when}", "/trade/"))
    if _num(tk.get("brunswick_autos_yoy")) and _num(tk.get("brunswick_autos_latest")):
        pool.append((tk["brunswick_autos_yoy"], f"Port of Brunswick vehicles, {tk['brunswick_autos_latest']:.0f}K units{when}", "/trade/"))
    if _num(tk.get("atl_cargo_yoy")):
        pool.append((tk["atl_cargo_yoy"], "Air cargo through Atlanta’s airport", "/trade/"))
    fk = film.get("kpis") or {}
    # Georgia Film Office direct spend (state fiscal year), not BEA industry GDP.
    if _num(fk.get("direct_spend_yoy_pct")) and _num(fk.get("direct_spend_latest_b")) and fk.get("direct_spend_fy"):
        pool.append((fk["direct_spend_yoy_pct"],
                     f"Film production spending in fiscal {fk['direct_spend_fy']}, to ${fk['direct_spend_latest_b']:.1f}B",
                     "/industries/film/"))
    ak = auto.get("kpis") or {}
    if _num(ak.get("employment_yoy_pct")):
        pool.append((ak["employment_yoy_pct"], "Auto manufacturing jobs", "/industries/automotive/"))
    best = sorted((p for p in pool if p[0] > 0), key=lambda p: -p[0])
    worst = sorted((p for p in pool if p[0] < 0), key=lambda p: p[0])
    ups += best[:2 - len(ups)]
    downs += worst[:2 - len(downs)]
    return [{"v": _pct_move(v), "dir": "up" if v >= 0 else "dn", "text": t, "href": h} for v, t, h in ups + downs]


_RAMP = ["#fdeed8", "#fbd3a0", "#f7941e", "#b3610a", "#5a2f06"]


def _usd(v):
    return f"${v:,.0f}"


def _map_layer(key, tab, values, names, bins, labels, colors, fmt, top_label, bot_label, top_high, title, source):
    """One selectable layer of the county map: a class index per county, the
    legend with county counts, and the five highest / lowest."""
    cls, counts = {}, [0] * (len(bins) + 1)
    for fips, v in values.items():
        if not _num(v):
            continue
        i = sum(v >= b for b in bins)
        cls[fips] = [i, fmt(v)]
        counts[i] += 1
    ranked = sorted(((f, v) for f, v in values.items() if _num(v)), key=lambda t: (t[1], names.get(t[0], "")))
    low = [{"f": f, "n": names.get(f, f), "v": fmt(v)} for f, v in ranked[:5]]
    high = [{"f": f, "n": names.get(f, f), "v": fmt(v)} for f, v in reversed(ranked[-5:])]
    return {
        "key": key, "tab": tab, "title": title, "source": source,
        "legend": [{"label": lab, "color": col, "n": n} for lab, col, n in zip(labels, colors, counts)],
        "topLabel": top_label, "top": high if top_high else low,
        "botLabel": bot_label, "bot": low if top_high else high,
        "counties": dict(sorted(cls.items())),
    }


def _map_layers():
    index = _load("county_index")["counties"]
    names = {f: c["name"] for f, c in index.items()}
    layers = []

    def unemployment():
        c = _load("counties")
        frame = c["frames"][-1]
        vals = {p["fips"]: p["value"] for p in frame["points"]}
        ranked = sorted(((v, names.get(f, f)) for f, v in vals.items() if _num(v)))
        return _map_layer(
            "ur", "Unemployment", vals, names, [3.0, 3.5, 4.0, 5.0],
            ["Under 3.0%", "3.0 to 3.4%", "3.5 to 3.9%", "4.0 to 4.9%", "5.0% and up"], _RAMP,
            lambda v: f"{v:.1f}%", "Lowest", "Highest", False,
            f"County unemployment runs from {ranked[0][0]:.1f}% in {ranked[0][1]} to {ranked[-1][0]:.1f}% in {ranked[-1][1]}",
            f"BLS LAUS · {_month_short(frame['date'])}")

    def income():
        m = _load("county_metrics")
        vals = {f: c.get("median_income") for f, c in m["counties"].items()}
        ranked = sorted(((v, names.get(f, f)) for f, v in vals.items() if _num(v)))
        return _map_layer(
            "inc", "Household income", vals, names, [45000, 55000, 70000, 90000],
            ["Under $45K", "$45K to $55K", "$55K to $70K", "$70K to $90K", "$90K and up"], _RAMP,
            _usd, "Highest", "Lowest", True,
            f"Median household income runs from {_usd(ranked[0][0])} in {ranked[0][1]} to {_usd(ranked[-1][0])} in {ranked[-1][1]}",
            "Census ACS \u00b7 " + str(m.get("acs_vintage", "")).replace("-", "\u2013"))

    def population():
        m = _load("county_metrics")
        pk = _load("population")["kpis"]
        vals = {f: c.get("population_change") for f, c in m["counties"].items()}
        base, latest = pk["latest_year"] - 5, pk["latest_year"]
        grow = sum(1 for v in vals.values() if _num(v) and v >= 0)
        shrink = sum(1 for v in vals.values() if _num(v) and v < 0)
        return _map_layer(
            "pop", "Population change", vals, names, [0, 3, 8, 15],
            ["Declining", "0 to 3%", "3 to 8%", "8 to 15%", "15% and up"], ["#d9d6d1"] + _RAMP[:4],
            lambda v: _signed(v), "Fastest growing", "Fastest shrinking", True,
            f"{grow} counties have grown since {base}; {shrink} have shrunk",
            f"Census PEP · {base}–{latest}")

    for label, build in (("map: unemployment", unemployment), ("map: income", income), ("map: population", population)):
        layer = _safe(label, build)
        if layer and len(layer["counties"]) >= 100:
            layers.append(layer)
    return layers


def _labor_block(labor):
    k = labor["kpis"]
    series = [[d, v] for d, v in labor["unemployment_rate"] if d >= "2021-01" and _num(v)]
    # Months BLS never published (e.g. Oct 2025, skipped in the federal shutdown).
    missing = []
    for (a, _), (b, _) in zip(series, series[1:]):
        ya, ma, yb, mb = int(a[:4]), int(a[5:7]), int(b[:4]), int(b[5:7])
        gap = (yb - ya) * 12 + (mb - ma)
        for i in range(1, gap):
            t = ma - 1 + i
            missing.append(f"{_MONTHS[t % 12]} {ya + t // 12}")
    sectors = sorted((x for x in labor.get("sectors", []) if _num(x.get("yoy_pct")) and _num(x.get("latest_k"))),
                     key=lambda x: -x["yoy_pct"])
    diff = labor.get("sector_diffusion") or {}
    return {
        "title": _labor_title(k),
        "asOf": _month_short(labor.get("latest_label")),
        "series": series,
        "missing": missing,
        "payrolls": round(k["total_payrolls_k_latest"] * 1000),
        "payrollsYoy": _signed(k["total_payrolls_yoy_pct"]),
        "payrollsDir": "up" if k["total_payrolls_yoy_pct"] >= 0 else "dn",
        "laborForce": round(k["labor_force_k_latest"] * 1000) if _num(k.get("labor_force_k_latest")) else None,
        "growing": f"{diff['n_growing']} of {diff['n_total']}" if _num(diff.get("n_growing")) else None,
        "sectors": [{"name": _SECTOR_LABEL.get(x["name"], x["name"]), "yoy": x["yoy_pct"],
                     "jobs": f"{x['latest_k']:,.1f}"} for x in sectors],
    }


def _metro_block(labor, msa):
    rows = []
    for m in labor.get("metro_labor", []):
        if not _num(m.get("unemployment_rate")):
            continue
        pop = m.get("population")
        rows.append({
            "slug": m["slug"], "name": m["short_name"],
            "pop": (f"{pop / 1e6:.2f}M" if pop >= 1e6 else f"{round(pop / 1000)}K") if _num(pop) else "—",
            "ur": m["unemployment_rate"],
            "jobs": f"{m['nonfarm_k']:,.1f}" if _num(m.get("nonfarm_k")) else "—",
            "yoy": round(m["nonfarm_yoy_pct"], 1) if _num(m.get("nonfarm_yoy_pct")) else None,
        })
    k = labor["kpis"]
    callouts = []
    if rows:
        lo = min(rows, key=lambda r: r["ur"])
        callouts.append({"label": "Lowest unemployment", "name": lo["name"], "v": f"{lo['ur']:.1f}%", "dir": ""})
        hired = [r for r in rows if r["yoy"] is not None]
        if hired:
            hi = max(hired, key=lambda r: r["yoy"])
            callouts.append({"label": "Fastest job growth", "name": hi["name"], "v": _signed(hi["yoy"]),
                             "dir": "up" if hi["yoy"] >= 0 else "dn"})
    rich = (msa.get("callouts") or {}).get("richest") or {}
    if rich.get("msa") and _num(rich.get("value")):
        callouts.append({"label": "Highest GDP per capita", "name": rich["msa"], "v": _usd(rich["value"]), "dir": ""})
    pop = (_try_load("population").get("kpis") or {}).get("population_latest")
    return {
        "title": _metro_title(rows),
        "asOf": _month_short(labor.get("latest_label")),
        "state": {"pop": f"{pop / 1e6:.2f}M" if _num(pop) else "—", "ur": k["unemployment_rate_latest"],
                  "jobs": f"{k['total_payrolls_k_latest']:,.1f}", "yoy": k["total_payrolls_yoy_pct"]},
        "callouts": callouts,
        "rows": rows,
    }


def _readings(score):
    """Current reading for every page in the site index, keyed by its path."""
    out = {}
    cards = {c["href"]: c for c in score.get("cards", [])}
    for href in ("/labor/", "/housing/", "/population/", "/migration/", "/inflation/", "/outlook/", "/consumer/"):
        if href in cards:
            out[href] = cards[href]["value"]
    def put(href, build):
        v = _safe(f"reading {href}", build)
        if v:
            out[href] = v

    gdp = (_try_load("gdp").get("kpis") or {})
    put("/gdp/", lambda: f"${gdp['ga_nominal_gdp_bn']:,.0f}B")
    pop = (_try_load("population").get("kpis") or {})
    put("/population/", lambda: f"{pop['population_latest'] / 1e6:.2f}M")
    tr = (_try_load("trade").get("kpis") or {})
    put("/trade/", lambda: f"{tr['savannah_teu_latest']:.0f}K TEU")
    dc = (_try_load("data_centers").get("kpis") or {})
    put("/industries/data-centers/", lambda: f"{dc['requested_mw'] / 1000:.1f} GW")
    au = (_try_load("automotive").get("kpis") or {})
    put("/industries/automotive/", lambda: f"{au['employment_latest_k']:.1f}K")
    fi = (_try_load("film").get("kpis") or {})
    put("/industries/film/", lambda: f"${fi['direct_spend_latest_b']:.1f}B")
    ag = {c.get("key"): c for c in (_try_load("agriculture").get("commodities") or [])}
    put("/industries/agriculture/", lambda: f"{ag['broilers']['latest_value']:.1f}B lbs")
    return dict(sorted(out.items()))


def _rebuilt(sources):
    """Latest fetch date across the source files, as YYYY-MM-DD."""
    dates = [str(s.get("fetched_at"))[:10] for s in sources if s.get("fetched_at")]
    dates = [d for d in dates if re.match(r"^\d{4}-\d{2}-\d{2}$", d)]
    return max(dates) if dates else None


# ── static lead stamped into index.html ───────────────────────────────────

def _lead_html(home):
    e = html.escape
    h = home["headline"]
    rows = "\n".join(
        f'        <a class="hm-moved__row" href="{e(m["href"])}"><span class="num {m["dir"]}">{e(m["v"])}</span><span>{e(m["text"])}</span></a>'
        for m in home.get("moved", []))
    moved = (f'      <div class="hm-moved">\n        <div class="lbl hm-moved__h">What moved</div>\n{rows}\n      </div>\n'
             if rows else "")
    return (
        f'      <span class="lbl hm-kicker">This month in Georgia &middot; {e(home["month"])}</span>\n'
        f'      <h1>{e(h["before"])} <span class="hm-fig">{e(h["figure"])}</span> {e(h["after"])}</h1>\n'
        f'      <p class="hm-lede">{e(home["lede"])}</p>\n'
        f'{moved}'.rstrip("\n"))


def _stamp_index(home):
    if not INDEX.exists():
        return False
    src = INDEX.read_text()
    pat = re.compile(r"(<!-- HOME:LEAD -->).*?(<!-- /HOME:LEAD -->)", re.S)
    if not pat.search(src):
        print("build_home: WARNING index.html has no HOME:LEAD markers; lead not stamped")
        return False
    new = pat.sub(lambda _m: f"<!-- HOME:LEAD -->\n{_lead_html(home)}\n      <!-- /HOME:LEAD -->", src)
    if new != src:
        INDEX.write_text(new)
    return True


def main() -> int:
    labor = _load("labor")
    k = labor["kpis"]
    score = _try_load("scorecard")
    trade, film, auto, msa = _try_load("trade"), _try_load("film"), _try_load("automotive"), _try_load("msa")

    before, figure, after = _headline(k)
    home = {
        "_note": "Home-page data and generated sentences; built by scripts/build_home.py. Do not edit by hand.",
        "dataThrough": labor.get("latest_label"),
        "month": _month_long(labor.get("latest_label")),
        "headline": {"before": before, "figure": figure, "after": after},
        "lede": _safe("lede", lambda: _lede(labor), ""),
        "moved": _safe("what moved", lambda: _moved(labor, trade, film, auto), []),
        "kpis": score.get("cards", []),
        "map": _map_layers(),
        "labor": _safe("labor block", lambda: _labor_block(labor)),
        "metros": _safe("metro block", lambda: _metro_block(labor, msa)),
        "readings": _safe("index readings", lambda: _readings(score), {}),
    }
    (DATA / "home.json").write_text(json.dumps(home, ensure_ascii=False, separators=(",", ":")) + "\n")

    site = {
        "_note": "Dates for the site-wide utility bar; built by scripts/build_home.py.",
        "dataThrough": labor.get("latest_label"),
        "rebuilt": _rebuilt([labor, trade, msa, _try_load("counties"), _try_load("housing"), _try_load("gdp")]),
    }
    (DATA / "site.json").write_text(json.dumps(site, ensure_ascii=False, indent=1) + "\n")

    stamped = _stamp_index(home)
    print(f"build_home: wrote data/home.json ({len(home['map'])} map layers, {len(home['moved'])} movers), "
          f"data/site.json{', stamped index.html lead' if stamped else ''}")
    print(f"build_home: headline -> {before} {figure} {after}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
