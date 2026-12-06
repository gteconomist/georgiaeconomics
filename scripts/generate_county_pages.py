"""Generate /counties/<slug>/ profile pages for all 159 Georgia counties (Phase 5, WS4).

A clean per-county overview — population & migration, unemployment (with a
12-month trend), GDP, and housing — built entirely from JSON the site already
maintains:
  data/population.json   counties[]  (pop, growth, components of change)
  data/counties.json     frames[]    (monthly LAUS unemployment, 12 mo)
  data/gdp.json          county_gdp.counties{fips}  (GDP $bn + per-capita)
  data/housing.json      county_acs.counties{fips}  (home value/rent/income/ownership)
                         county_permits.counties{fips} (SF/MF permits)
  data/ga_msa_counties.json  msas{}  (which metro a county belongs to)
  data/county_jobs.json  counties{fips}  (QCEW jobs/wages/industry mix + LAUS
                         resident labor force; optional — section is omitted
                         until scripts/fetch_county_jobs.py has produced it)
  data/county_economy.json  income / gdp_industry / real_gdp layers (BEA personal
                         income + GDP by industry; optional, from fetch_county_income.py)
  data/county_people.json  acs / commute layers (ACS demographics + LEHD commuting
                         flows; optional, from fetch_county_people.py)
  data/county_trends.json  population / hpi / permits / business / apps layers
                         (long-run trends + business base; optional, from fetch_county_trends.py)

Values are baked into static HTML at build time (deterministic — unchanged data
produces no git diff), so the pages need no client-side data fetch; only the
12-month unemployment sparkline runs a tiny Chart.js init. Shared chrome
(head/header/footer) is injected afterwards by scripts/build_site.py via the
GEN markers, exactly like the MSA report pages.

Also:
  * fills the <!-- GEN:COUNTY_INDEX --> region on /counties/ with an A–Z list, and
  * writes data/county_index.json (fips -> slug/name/metro) for the clickable
    county map navigation in assets/app.js.

Usage:
  python3 scripts/generate_county_pages.py            # all 159
  python3 scripts/generate_county_pages.py 13121      # one FIPS
  python3 scripts/generate_county_pages.py fulton     # one slug
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
COUNTIES_DIR = ROOT / "counties"


def slugify(name: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", name.lower().replace("&", "and"))).strip("-")


# ---------- assemble per-county records from the shared JSON ----------

def load_records() -> tuple[list[dict], dict]:
    pop = json.loads((DATA / "population.json").read_text())
    cou = json.loads((DATA / "counties.json").read_text())
    gdp = json.loads((DATA / "gdp.json").read_text())
    hou = json.loads((DATA / "housing.json").read_text())
    msa = json.loads((DATA / "ga_msa_counties.json").read_text())
    try:
        jobs = json.loads((DATA / "county_jobs.json").read_text())
    except Exception:
        jobs = {}
    jobs_c = jobs.get("counties") or {}
    try:
        eco = json.loads((DATA / "county_economy.json").read_text())
    except Exception:
        eco = {}
    try:
        ppl = json.loads((DATA / "county_people.json").read_text())
    except Exception:
        ppl = {}
    pacs_l, com_l = ppl.get("acs") or {}, ppl.get("commute") or {}
    try:
        trn = json.loads((DATA / "county_trends.json").read_text())
    except Exception:
        trn = {}
    def _tl(k):
        return trn.get(k) or {}
    def _tc(k, f):
        return (_tl(k).get("counties") or {}).get(f)
    pacs_c, com_c = pacs_l.get("counties") or {}, com_l.get("counties") or {}
    inc_l, gdpi_l, rgdp_l = eco.get("income") or {}, eco.get("gdp_industry") or {}, eco.get("real_gdp") or {}
    inc_c, gdpi_c, rgdp_c = inc_l.get("counties") or {}, gdpi_l.get("counties") or {}, rgdp_l.get("counties") or {}

    gdp_c = gdp["county_gdp"]["counties"]
    acs_c = hou["county_acs"]["counties"]
    perm_c = hou["county_permits"]["counties"]

    # fips -> metro {slug,name}
    fips_metro = {}
    for cbsa, m in msa["msas"].items():
        s = slugify(m["short_name"])
        for f in m.get("counties", []):
            fips_metro[f] = {"cbsa": cbsa, "slug": s, "name": m["short_name"], "full": m["full_name"]}

    # unemployment: latest value + 12-month series, per fips
    frames = cou["frames"]
    ur_latest, ur_series = {}, {}
    for fr in frames:
        for p in fr["points"]:
            ur_series.setdefault(p["fips"], []).append({"date": fr["date"], "value": p["value"]})
    for f, ser in ur_series.items():
        ur_latest[f] = ser[-1]["value"]
    # rank by latest UR (1 = lowest = best)
    ranked = sorted([f for f in ur_latest if isinstance(ur_latest[f], (int, float))], key=lambda f: ur_latest[f])
    ur_rank = {f: i + 1 for i, f in enumerate(ranked)}
    n_ranked = len(ranked)

    # jobs / wage ranks (1 = most jobs / highest wage)
    def _rank(getter):
        vals = {f: getter(j) for f, j in jobs_c.items()}
        order = sorted([f for f, v in vals.items() if isinstance(v, (int, float))], key=lambda f: -vals[f])
        return {f: i + 1 for i, f in enumerate(order)}, len(order)
    def _latest_jobs(j):
        q = (j.get("quarter") or {}).get("jobs")
        if q is not None:
            return q
        a = [v for v in ((j.get("annual") or {}).get("jobs") or []) if v is not None]
        return a[-1] if a else None
    jobs_rank, n_jobs_ranked = _rank(_latest_jobs)
    wage_rank, n_wage_ranked = _rank(lambda j: (j.get("annual") or {}).get("avg_wkly_wage"))

    recs = []
    for c in pop["counties"]:
        f = c["fips"]
        metro = fips_metro.get(f)
        recs.append({
            "fips": f,
            "name": c["county"],
            "slug": slugify(c["county"]),
            "metro": metro,
            "pop_latest": c.get("pop_latest"),
            "pop_base": c.get("pop_base"),
            "growth_pct": c.get("growth_pct"),
            "growth_abs": c.get("growth_abs"),
            "dom_mig": c.get("dom_mig_total"),
            "intl_mig": c.get("intl_mig_total"),
            "natural": c.get("natural_total"),
            "ur_latest": ur_latest.get(f),
            "ur_series": ur_series.get(f, []),
            "ur_rank": ur_rank.get(f),
            "gdp_bn": (gdp_c.get(f) or {}).get("gdp_bn"),
            "gdp_pc": (gdp_c.get(f) or {}).get("gdp_per_capita"),
            "home_value": (acs_c.get(f) or {}).get("median_home_value"),
            "rent": (acs_c.get(f) or {}).get("median_gross_rent"),
            "income": (acs_c.get(f) or {}).get("median_household_income"),
            "ownership": (acs_c.get(f) or {}).get("pct_owner_occupied"),
            "permit_sf": (perm_c.get(f) or {}).get("single_family"),
            "permit_mf": (perm_c.get(f) or {}).get("multi_family"),
            "jobs": jobs_c.get(f),
            "poverty": (acs_c.get(f) or {}).get("pct_poverty"),
            "inc": inc_c.get(f),
            "pcpi": ((inc_c.get(f) or {}).get("pcpi") or [None])[-1],
            "gdpi": gdpi_c.get(f),
            "ppl": pacs_c.get(f) or {},
            "bachelors": (pacs_c.get(f) or {}).get("pct_bachelors_plus"),
            "lfpr": (pacs_c.get(f) or {}).get("lfpr"),
            "com": com_c.get(f),
            "t_pop": _tc("population", f),
            "t_hpi": _tc("hpi", f),
            "t_permits": _tc("permits", f),
            "t_biz": _tc("business", f),
            "t_apps": _tc("apps", f),
            "apps_per_1k": (round(([v for v in (_tc("apps", f) or []) if v is not None] or [0])[-1] / c["pop_latest"] * 1000, 1)
                            if (_tc("apps", f) and (_tc("apps", f) or [None])[-1] is not None and c.get("pop_latest")) else None),
            "rgdp": rgdp_c.get(f),
            "jobs_rank": jobs_rank.get(f),
            "wage_rank": wage_rank.get(f),
        })
    # ranks among the 159 counties, per metric (1 = highest unless low_first)
    def _rk(key, low_first=False):
        have = [r for r in recs if isinstance(r.get(key), (int, float))]
        have.sort(key=lambda r: r[key] if low_first else -r[key])
        return {r["fips"]: i + 1 for i, r in enumerate(have)}, len(have)
    rank_specs = [("pop_latest", False), ("growth_pct", False), ("gdp_pc", False), ("income", False),
                  ("home_value", False), ("poverty", True), ("pcpi", False),
                  ("bachelors", False), ("lfpr", False), ("apps_per_1k", False)]
    rank_n = {}
    for key, low in rank_specs:
        rk, n = _rk(key, low)
        rank_n[key] = n
        for r in recs:
            r.setdefault("ranks", {})[key] = rk.get(r["fips"])
    pov_u = sum((a.get("poverty_universe") or 0) for a in acs_c.values())
    pov_b = sum((a.get("poverty_below") or 0) for a in acs_c.values() if a.get("poverty_universe"))

    meta = {
        "ur_label": cou.get("latest_label"),
        "ur_state_avg": (cou.get("kpis") or {}).get("statewide_avg_unemp"),
        "n_ranked": n_ranked,
        "pop_year": pop.get("latest_year"),
        "gdp_year": gdp["county_gdp"].get("year"),
        "acs_year": hou["county_acs"].get("year"),
        "permit_year": hou["county_permits"].get("year"),
        "jobs_years": jobs.get("annual_years") or [],
        "jobs_quarter": jobs.get("latest_quarter") or {},
        "jobs_industry_year": jobs.get("industry_year"),
        "jobs_laus_label": jobs.get("laus_label"),
        "jobs_ga": (jobs.get("benchmarks") or {}).get("georgia") or {},
        "n_jobs_ranked": n_jobs_ranked,
        "n_wage_ranked": n_wage_ranked,
        "rank_n": rank_n,
        "inc_year": inc_l.get("year"),
        "inc_years": inc_l.get("years") or [],
        "emp_year": inc_l.get("emp_year"),
        "ppl_window": pacs_l.get("vintage_window"),
        "ppl_ga": (pacs_l.get("benchmarks") or {}).get("georgia") or {},
        "ppl_us": (pacs_l.get("benchmarks") or {}).get("us") or {},
        "com_year": com_l.get("year"),
        "t_pop_years": _tl("population").get("years") or [],
        "t_permit_years": _tl("permits").get("years") or [],
        "t_biz_year": _tl("business").get("year"),
        "t_apps_years": _tl("apps").get("years") or [],
        "inc_bench": inc_l.get("benchmarks") or {},
        "gdpi_year": gdpi_l.get("year"),
        "rgdp_year": rgdp_l.get("year"),
        "ga_pop": (pop.get("kpis") or {}).get("population_latest"),
        "ga_growth": (pop.get("kpis") or {}).get("growth_pct_5yr"),
        "ga_gdp_pc": (gdp.get("kpis") or {}).get("ga_gdp_per_capita"),
        "ga_poverty": (pov_b / pov_u * 100) if pov_u else None,
    }
    return recs, meta


# ---------- formatting helpers (mirror GE.fmt; null-safe) ----------

def _num(v):  return "—" if v is None else f"{round(v):,}"
def _usd(v):  return "—" if v is None else f"${round(v):,}"
def _pct(v):  return "—" if v is None else f"{v:.1f}%"
def _sg(v):   return "—" if v is None else (f"+{v:,}" if v >= 0 else f"{v:,}")
def _bn(v):   return "—" if v is None else f"${v:.2f}bn"


def _ord(n):
    if n is None: return "—"
    s = "th" if 10 <= n % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{s}"


# ---------- jobs & labor market section ----------

_MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _ym(label):
    try:
        y, m = label.split("-")
        return f"{_MON[int(m) - 1]} {y}"
    except Exception:
        return label or ""


def render_jobs(r: dict, meta: dict) -> dict:
    """Return {'kpis','panel','series'} HTML/JSON fragments ('' when no data yet)."""
    empty = {"kpis": "", "panel": "", "series": None}
    j = r.get("jobs") or {}
    ann = j.get("annual") or {}
    qtr = j.get("quarter") or {}
    res = j.get("residents") or {}
    years = meta["jobs_years"]
    a_jobs = ann.get("jobs") or []
    pairs = [(y, v) for y, v in zip(years, a_jobs) if v is not None]
    if not pairs and qtr.get("jobs") is None and not res:
        return empty
    name = r["name"]
    q = meta["jobs_quarter"]
    ga = meta["jobs_ga"]

    # headline: latest quarter (3rd month) if published, else latest annual average
    if qtr.get("jobs") is not None:
        head, head_when = qtr["jobs"], q.get("month_label", "")
        yoy_abs, yoy_pct = qtr.get("yoy_abs"), qtr.get("yoy_pct")
    elif pairs:
        head, head_when = pairs[-1][1], f"{pairs[-1][0]} average"
        yoy_abs = (pairs[-1][1] - pairs[-2][1]) if len(pairs) > 1 else None
        yoy_pct = (yoy_abs / pairs[-2][1] * 100) if (yoy_abs is not None and pairs[-2][1]) else None
    else:
        head, head_when, yoy_abs, yoy_pct = None, "", None, None
    # .delta.down is teal (good) — job growth is good
    yoy_cls = "flat" if yoy_abs is None or yoy_abs == 0 else ("down" if yoy_abs > 0 else "up")
    yoy_txt = "—" if yoy_abs is None else f"{_sg(round(yoy_abs))}" + (f" ({yoy_pct:+.1f}%)" if yoy_pct is not None else "")

    wage = ann.get("avg_wkly_wage")
    ga_wage = (ga.get("annual") or {}).get("avg_wkly_wage")
    if wage is not None and ga_wage:
        wage_vs = f"{wage / ga_wage * 100:.0f}% of Georgia average ({_usd(ga_wage)})"
    else:
        wage_vs = "per job, all industries"

    kpis = ""
    if head is not None:
        kpis = (f'<div class="kpi"><div class="label">Jobs</div><div class="value">{_num(head)}</div>'
                f'<div class="delta {yoy_cls}">{yoy_txt} vs year ago</div></div>\n    '
                f'<div class="kpi"><div class="label">Avg weekly wage</div><div class="value">{_usd(wage)}</div>'
                f'<div class="delta">{wage_vs}</div></div>')

    ten = ""
    if len(pairs) > 1 and pairs[0][1]:
        d = pairs[-1][1] - pairs[0][1]
        ten = (f'<div class="stat-card"><div class="label">Change {pairs[0][0]}&ndash;{pairs[-1][0]}</div>'
               f'<div class="value">{_sg(round(d))}</div><div class="stat-sub">{d / pairs[0][1] * 100:+.1f}%</div></div>')
    rank = (f'{_ord(r["jobs_rank"])} of {meta["n_jobs_ranked"]}' if r.get("jobs_rank") else "—")
    wrank = (f'{_ord(r["wage_rank"])}-highest of {meta["n_wage_ranked"]}' if r.get("wage_rank") else "")
    ann_year = pairs[-1][0] if pairs else ""

    stats = f"""
      <div class="stat-grid">
        <div class="stat-card"><div class="label">Total jobs</div><div class="value">{_num(head)}</div><div class="stat-sub">{head_when}</div></div>
        <div class="stat-card"><div class="label">Change vs year ago</div><div class="value">{yoy_txt.split(' (')[0]}</div><div class="stat-sub">{(f'{yoy_pct:+.1f}%' if yoy_pct is not None else '')}</div></div>
        {ten}
        <div class="stat-card"><div class="label">Rank by jobs</div><div class="value">{rank}</div><div class="stat-sub">Georgia counties</div></div>
        <div class="stat-card"><div class="label">Establishments</div><div class="value">{_num(ann.get('estabs'))}</div><div class="stat-sub">{ann_year} average</div></div>
        <div class="stat-card"><div class="label">Avg annual pay</div><div class="value">{_usd(ann.get('avg_annual_pay'))}</div><div class="stat-sub">{ann_year}{(' &middot; ' + wrank) if wrank else ''}</div></div>
      </div>"""

    trend = ""
    series = None
    if len(pairs) > 1:
        series = {"labels": [str(y) for y, _ in pairs], "values": [v for _, v in pairs]}
        trend = f"""
      <h3 class="cj-h">Jobs, annual average, {pairs[0][0]}&ndash;{pairs[-1][0]}</h3>
      <div class="chart-canvas-med cj-chart"><canvas id="jobs-trend"></canvas></div>"""

    ind_html = ""
    inds = j.get("industries") or []
    total = pairs[-1][1] if pairs else None
    if inds:
        shown = sorted([i for i in inds if i.get("jobs") is not None], key=lambda i: -i["jobs"])
        hidden = [i for i in inds if i.get("jobs") is None]
        rows = []
        for i in shown:
            share = (i["jobs"] / total * 100) if total else None
            bar = (f'<span class="cj-bar"><span style="width:{min(share, 100):.1f}%"></span></span>' if share is not None else "")
            lq = "—" if i.get("lq") is None else f'{i["lq"]:.2f}'
            rows.append(f'<tr><td class="row-name">{i["label"]}</td><td class="numeric">{_num(i["jobs"])}</td>'
                        f'<td class="numeric cj-share">{_pct(share)}{bar}</td><td class="numeric">{lq}</td></tr>')
        for i in hidden:
            rows.append(f'<tr><td class="row-name">{i["label"]}</td><td class="numeric">(D)</td>'
                        f'<td class="numeric">—</td><td class="numeric">—</td></tr>')
        note_d = " (D) = withheld by BLS to protect employer confidentiality." if hidden else ""
        ind_html = f"""
      <h3 class="cj-h">Jobs by industry, {meta['jobs_industry_year']}</h3>
      <div class="data-table-wrap">
        <table class="data-table">
          <thead><tr><th>Sector</th><th class="numeric">Jobs</th><th class="numeric">Share of jobs</th><th class="numeric">Location quotient</th></tr></thead>
          <tbody>
          {chr(10).join('          ' + x for x in rows).strip()}
          </tbody>
        </table>
      </div>
      <p class="source-note">Private-sector jobs by supersector plus all government (federal, state, local). Location quotient compares the sector's share of local jobs with its share nationally; above 1.00 means the county is more concentrated in that sector than the U.S.{note_d}</p>"""

    res_html = ""
    if res:
        ratio = j.get("jobs_per_employed_resident")
        if ratio is None:
            ratio_txt, ratio_sub = "—", ""
        else:
            ratio_txt = f"{ratio:.2f}"
            ratio_sub = "more jobs than working residents" if ratio > 1.02 else ("fewer jobs than working residents" if ratio < 0.98 else "jobs and working residents in balance")
        def _yoy(k):
            v = res.get(k)
            return "" if v is None else f"{_sg(v)} vs year ago"
        res_html = f"""
      <h3 class="cj-h">Resident labor force, {_ym(meta['jobs_laus_label'])}</h3>
      <div class="stat-grid">
        <div class="stat-card"><div class="label">Labor force</div><div class="value">{_num(res.get('labor_force'))}</div><div class="stat-sub">{_yoy('labor_force_yoy')}</div></div>
        <div class="stat-card"><div class="label">Employed residents</div><div class="value">{_num(res.get('employed'))}</div><div class="stat-sub">{_yoy('employed_yoy')}</div></div>
        <div class="stat-card"><div class="label">Unemployed</div><div class="value">{_num(res.get('unemployed'))}</div><div class="stat-sub">rate {_pct(r['ur_latest'])}</div></div>
        <div class="stat-card"><div class="label">Jobs per employed resident</div><div class="value">{ratio_txt}</div><div class="stat-sub">{ratio_sub}</div></div>
      </div>"""

    panel = f"""
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>Jobs &amp; labor market</h2>
    <p class="sub">Jobs located in {name} County, wherever the workers live (BLS Quarterly Census of Employment and Wages{', through ' + q['label'] if q.get('label') else ''}).</p>
    {stats.strip()}{trend}{ind_html}{res_html}
    <p class="source-note">Jobs, establishments and wages: BLS QCEW, covered employment by place of work (excludes the self-employed). Labor force and employed residents: BLS LAUS, by place of residence, not seasonally adjusted. The two differ because people commute across county lines.</p>
  </div>
"""
    return {"kpis": kpis, "panel": panel, "series": series}


# ---------- income, GDP and comparison sections ----------

def _money_k(v):
    """Thousands of dollars -> '$1.23bn' / '$456.7m'."""
    if v is None: return "—"
    neg = "-" if v < 0 else ""
    a = abs(v)
    return f"{neg}${a / 1e6:.2f}bn" if a >= 1e6 else f"{neg}${a / 1e3:,.1f}m"


def _rank_txt(r, meta, key, word="highest"):
    n = (r.get("ranks") or {}).get(key)
    return f'{_ord(n)}-{word} of {meta["rank_n"].get(key)}' if n else ""


def _share_rows(items, total, none_txt="(D)"):
    """items: [(label, value)] -> table rows with share bars; None values listed last."""
    shown = sorted([i for i in items if i[1] is not None], key=lambda i: -i[1])
    rows = []
    for label, v in shown:
        share = (v / total * 100) if total else None
        bar = (f'<span class="cj-bar"><span style="width:{max(min(share, 100), 0):.1f}%"></span></span>' if share is not None else "")
        rows.append(f'<tr><td class="row-name">{label}</td><td class="numeric">{_money_k(v)}</td>'
                    f'<td class="numeric cj-share">{_pct(share)}{bar}</td></tr>')
    for label, v in items:
        if v is None:
            rows.append(f'<tr><td class="row-name">{label}</td><td class="numeric">{none_txt}</td><td class="numeric">—</td></tr>')
    return "\n          ".join(rows)


def render_income(r: dict, meta: dict) -> dict:
    inc = r.get("inc") or {}
    name = r["name"]
    pcpi = r.get("pcpi")
    yr = meta.get("inc_year")
    b = meta["inc_bench"]
    cards = []
    series = None
    if pcpi is not None:
        vs = []
        if b.get("georgia_pcpi"): vs.append(f'{pcpi / b["georgia_pcpi"] * 100:.0f}% of Georgia')
        if b.get("us_pcpi"): vs.append(f'{pcpi / b["us_pcpi"] * 100:.0f}% of U.S.')
        cards.append(f'<div class="stat-card"><div class="label">Per capita personal income</div><div class="value">{_usd(pcpi)}</div><div class="stat-sub">{yr} &middot; {_rank_txt(r, meta, "pcpi")}</div><div class="stat-sub">{" &middot; ".join(vs)}</div></div>')
    if inc.get("personal_income") is not None:
        cards.append(f'<div class="stat-card"><div class="label">Total personal income</div><div class="value">{_money_k(inc["personal_income"])}</div><div class="stat-sub">{yr}</div></div>')
    if r.get("income") is not None:
        cards.append(f'<div class="stat-card"><div class="label">Median household income</div><div class="value">{_usd(r["income"])}</div><div class="stat-sub">ACS {meta["acs_year"]} &middot; {_rank_txt(r, meta, "income")}</div></div>')
    if r.get("poverty") is not None:
        ga = f' &middot; Georgia {_pct(meta["ga_poverty"])}' if meta.get("ga_poverty") is not None else ""
        cards.append(f'<div class="stat-card"><div class="label">Poverty rate</div><div class="value">{_pct(r["poverty"])}</div><div class="stat-sub">{_rank_txt(r, meta, "poverty", "lowest")}{ga}</div></div>')
    if not cards:
        return {"panel": "", "series": None}

    trend = ""
    pairs = [(y, v) for y, v in zip(meta["inc_years"], inc.get("pcpi") or []) if v is not None]
    if len(pairs) > 1:
        series = {"labels": [str(y) for y, _ in pairs], "values": [v for _, v in pairs]}
        trend = f"""
      <h3 class="cj-h">Per capita personal income, {pairs[0][0]}&ndash;{pairs[-1][0]}</h3>
      <div class="chart-canvas-med cj-chart"><canvas id="pcpi-trend"></canvas></div>"""

    src = ""
    parts = [("Net earnings from work", inc.get("net_earnings")),
             ("Dividends, interest &amp; rent", inc.get("dir")),
             ("Transfer receipts (Social Security, Medicare, Medicaid, etc.)", inc.get("transfers"))]
    if inc.get("personal_income") and any(v is not None for _, v in parts):
        src = f"""
      <h3 class="cj-h">Where personal income comes from, {yr}</h3>
      <div class="data-table-wrap">
        <table class="data-table">
          <thead><tr><th>Source</th><th class="numeric">Amount</th><th class="numeric">Share of personal income</th></tr></thead>
          <tbody>
          {_share_rows(parts, inc["personal_income"])}
          </tbody>
        </table>
      </div>"""

    extra = []
    adj = inc.get("residence_adj")
    if adj is not None:
        what = ("net earnings residents bring home from jobs in other counties" if adj >= 0
                else "net earnings that leave with workers who live elsewhere")
        extra.append(f'<div class="stat-card"><div class="label">Commuter earnings flow</div><div class="value">{("+" if adj >= 0 else "") + _money_k(adj)}</div><div class="stat-sub">{yr} &middot; {what}</div></div>')
    te, pe = inc.get("total_emp"), inc.get("proprietors_emp")
    if te is not None:
        extra.append(f'<div class="stat-card"><div class="label">Total employment (BEA)</div><div class="value">{_num(te)}</div><div class="stat-sub">{meta.get("emp_year") or yr} &middot; full- and part-time jobs, including the self-employed</div></div>')
    if te and pe is not None:
        extra.append(f'<div class="stat-card"><div class="label">Self-employed share</div><div class="value">{_pct(pe / te * 100)}</div><div class="stat-sub">{_num(pe)} proprietors</div></div>')
    extra_html = ""
    if extra:
        extra_html = f"""
      <h3 class="cj-h">{"Commuting and self-employment" if te is not None else "Commuting"}</h3>
      <div class="stat-grid">
        {chr(10).join('        ' + x for x in extra).strip()}
      </div>"""

    panel = f"""
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>Income</h2>
    <p class="sub">Personal income of {name} County residents from all sources (BEA), with household income and poverty from the Census ACS.</p>
    <div class="stat-grid">
      {chr(10).join('      ' + x for x in cards).strip()}
    </div>{trend}{src}{extra_html}
    <p class="source-note">Personal income and its sources: BEA regional accounts (CAINC1, CAINC4). Median household income and poverty: Census ACS 5-year. Per capita personal income is total income divided by population, so it runs higher than what a typical household earns.</p>
  </div>
"""
    return {"panel": panel, "series": series}


def render_gdp(r: dict, meta: dict) -> str:
    gi = r.get("gdpi") or {}
    rg = r.get("rgdp") or {}
    if r.get("gdp_bn") is None and not gi:
        return ""
    def _gr(v):
        return "—" if v is None else f"{v:+.1f}%"
    cards = [
        f'<div class="stat-card"><div class="label">GDP</div><div class="value">{_bn(r["gdp_bn"])}</div><div class="stat-sub">{meta["gdp_year"]}, current dollars</div></div>',
        f'<div class="stat-card"><div class="label">GDP per capita</div><div class="value">{_usd(r["gdp_pc"])}</div><div class="stat-sub">{_rank_txt(r, meta, "gdp_pc")}</div></div>',
    ]
    if rg:
        ry = meta.get("rgdp_year")
        cards.append(f'<div class="stat-card"><div class="label">Real GDP growth</div><div class="value">{_gr(rg.get("growth_1y"))}</div><div class="stat-sub">{ry - 1}&ndash;{ry}</div></div>')
        cards.append(f'<div class="stat-card"><div class="label">Real GDP growth, 5 years</div><div class="value">{_gr(rg.get("growth_5y"))}</div><div class="stat-sub">{ry - 5}&ndash;{ry}</div></div>')
    table = ""
    inds = gi.get("industries") or []
    if inds and gi.get("total_k"):
        hidden = any(i.get("gdp_k") is None for i in inds)
        note_d = " (D) = withheld by BEA to protect employer confidentiality." if hidden else ""
        table = f"""
      <h3 class="cj-h">GDP by industry, {meta['gdpi_year']}</h3>
      <div class="data-table-wrap">
        <table class="data-table">
          <thead><tr><th>Industry</th><th class="numeric">GDP</th><th class="numeric">Share of county GDP</th></tr></thead>
          <tbody>
          {_share_rows([(i["label"], i.get("gdp_k")) for i in inds], gi["total_k"])}
          </tbody>
        </table>
      </div>
      <p class="source-note">BEA county GDP by industry, current dollars.{note_d}</p>"""
    return f"""
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>Economy (GDP)</h2>
    <p class="sub">The value of goods and services produced in {r['name']} County (BEA).</p>
    <div class="stat-grid">
      {chr(10).join('      ' + x for x in cards).strip()}
    </div>{table}
  </div>
"""


def render_compare(r: dict, meta: dict) -> str:
    j = r.get("jobs") or {}
    ga = meta["jobs_ga"]
    n = meta["n_ranked"]
    ranks = r.get("ranks") or {}
    def rk(v, total, word="highest"):
        return f"{_ord(v)}-{word} of {total}" if v else "—"
    jobs_now = (j.get("quarter") or {}).get("jobs")
    wage = (j.get("annual") or {}).get("avg_wkly_wage")
    rows = [
        ("Population", _num(r["pop_latest"]), rk(ranks.get("pop_latest"), meta["rank_n"]["pop_latest"], "largest"), _num(meta.get("ga_pop"))),
        ("Population growth, 5 years", _pct(r["growth_pct"]), rk(ranks.get("growth_pct"), meta["rank_n"]["growth_pct"], "fastest"), _pct(meta.get("ga_growth"))),
    ]
    if jobs_now is not None:
        rows.append(("Jobs", _num(jobs_now), rk(r.get("jobs_rank"), meta["n_jobs_ranked"], "most"), _num((ga.get("quarter") or {}).get("jobs"))))
    if wage is not None:
        rows.append(("Average weekly wage", _usd(wage), rk(r.get("wage_rank"), meta["n_wage_ranked"]), _usd((ga.get("annual") or {}).get("avg_wkly_wage"))))
    rows.append(("Unemployment rate", _pct(r["ur_latest"]), rk(r.get("ur_rank"), n, "lowest"), (_pct(meta["ur_state_avg"]) + " (county average)") if meta.get("ur_state_avg") is not None else "—"))
    if r.get("pcpi") is not None:
        rows.append(("Per capita personal income", _usd(r["pcpi"]), rk(ranks.get("pcpi"), meta["rank_n"]["pcpi"]), _usd(meta["inc_bench"].get("georgia_pcpi"))))
    a = r.get("ppl") or {}
    if a.get("pct_bachelors_plus") is not None:
        rows.append(("Bachelor&rsquo;s degree or higher", _pct(a["pct_bachelors_plus"]), rk(ranks.get("bachelors"), meta["rank_n"]["bachelors"]), _pct(meta["ppl_ga"].get("pct_bachelors_plus"))))
    if a.get("lfpr") is not None:
        rows.append(("Labor force participation", _pct(a["lfpr"]), rk(ranks.get("lfpr"), meta["rank_n"]["lfpr"]), _pct(meta["ppl_ga"].get("lfpr"))))
    rows += [
        ("Median household income", _usd(r["income"]), rk(ranks.get("income"), meta["rank_n"]["income"]), "—"),
        ("Poverty rate", _pct(r["poverty"]), rk(ranks.get("poverty"), meta["rank_n"]["poverty"], "lowest"), _pct(meta.get("ga_poverty"))),
        ("GDP per capita", _usd(r["gdp_pc"]), rk(ranks.get("gdp_pc"), meta["rank_n"]["gdp_pc"]), _usd(meta.get("ga_gdp_pc"))),
        ("Median home value", _usd(r["home_value"]), rk(ranks.get("home_value"), meta["rank_n"]["home_value"]), "—"),
    ]
    body = "\n          ".join(f'<tr><td class="row-name">{a}</td><td class="numeric">{b}</td><td class="numeric">{c}</td><td class="numeric">{d}</td></tr>' for a, b, c, d in rows)
    return f"""
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>How {r['name']} County compares</h2>
    <p class="sub">Rank among Georgia's 159 counties, with the statewide figure for reference.</p>
    <div class="data-table-wrap">
      <table class="data-table">
        <thead><tr><th>Measure</th><th class="numeric">{r['name']} County</th><th class="numeric">Rank</th><th class="numeric">Georgia</th></tr></thead>
        <tbody>
          {body}
        </tbody>
      </table>
    </div>
  </div>
"""


# ---------- people and commuting sections ----------

def _bench(meta, key, fmt):
    parts = []
    if meta["ppl_ga"].get(key) is not None: parts.append(f'Georgia {fmt(meta["ppl_ga"][key])}')
    if meta["ppl_us"].get(key) is not None: parts.append(f'U.S. {fmt(meta["ppl_us"][key])}')
    return " &middot; ".join(parts)


def _card(label, value, *subs):
    sub = "".join(f'<div class="stat-sub">{x}</div>' for x in subs if x)
    return f'<div class="stat-card"><div class="label">{label}</div><div class="value">{value}</div>{sub}</div>'


def _cards(cards, indent=6):
    pad = " " * indent
    return f'<div class="stat-grid">\n{pad}  ' + f"\n{pad}  ".join(cards) + f"\n{pad}</div>"


def render_people(r: dict, meta: dict) -> str:
    a = r.get("ppl") or {}
    if not any(a.get(k) is not None for k in ("median_age", "pct_bachelors_plus", "lfpr")):
        return ""
    _yrs = lambda v: f"{v:.1f}"
    cards = []
    if a.get("median_age") is not None:
        cards.append(_card("Median age", _yrs(a["median_age"]), "years", _bench(meta, "median_age", _yrs)))
    if a.get("pct_under_18") is not None:
        cards.append(_card("Under 18", _pct(a["pct_under_18"]), "of residents", _bench(meta, "pct_under_18", _pct)))
    if a.get("pct_65_plus") is not None:
        cards.append(_card("65 and older", _pct(a["pct_65_plus"]), "of residents", _bench(meta, "pct_65_plus", _pct)))
    if a.get("pct_hs_plus") is not None:
        cards.append(_card("High school diploma or higher", _pct(a["pct_hs_plus"]), "of adults 25+", _bench(meta, "pct_hs_plus", _pct)))
    if a.get("pct_bachelors_plus") is not None:
        cards.append(_card("Bachelor&rsquo;s degree or higher", _pct(a["pct_bachelors_plus"]), "of adults 25+ &middot; " + _rank_txt(r, meta, "bachelors"), _bench(meta, "pct_bachelors_plus", _pct)))
    if a.get("lfpr") is not None:
        cards.append(_card("Labor force participation", _pct(a["lfpr"]), "of residents 16+ &middot; " + _rank_txt(r, meta, "lfpr"), _bench(meta, "lfpr", _pct)))
    return f"""
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>People</h2>
    <p class="sub">Age, education and labor force participation of {r['name']} County residents (Census ACS 5-year, {meta['ppl_window']}).</p>
    {_cards(cards, 4)}
  </div>
"""


def render_commute(r: dict, meta: dict) -> str:
    a = r.get("ppl") or {}
    c = r.get("com") or {}
    name = r["name"]
    acs_cards = []
    if a.get("mean_commute_min") is not None:
        _min = lambda v: f"{v:.1f} min"
        acs_cards.append(_card("Average commute", _min(a["mean_commute_min"]), "one way", _bench(meta, "mean_commute_min", _min)))
    if a.get("pct_work_in_county") is not None:
        acs_cards.append(_card("Work in home county", _pct(a["pct_work_in_county"]), "of working residents", _bench(meta, "pct_work_in_county", _pct)))
    if a.get("pct_drive_alone") is not None:
        acs_cards.append(_card("Drive alone", _pct(a["pct_drive_alone"]), "of workers", _bench(meta, "pct_drive_alone", _pct)))
    if a.get("pct_wfh") is not None:
        acs_cards.append(_card("Work from home", _pct(a["pct_wfh"]), "of workers", _bench(meta, "pct_wfh", _pct)))
    if not acs_cards and not c.get("jobs"):
        return ""
    acs_html = _cards(acs_cards, 4) if acs_cards else ""

    flow_html = ""
    if c.get("jobs"):
        jobs, res, both = c["jobs"], c.get("employed_residents") or 0, c.get("live_and_work") or 0
        inflow, outflow = c.get("inflow") or 0, c.get("outflow") or 0
        net = inflow - outflow
        share = lambda n, d: (f"{n / d * 100:.1f}%" if d else "—")
        cards = [
            _card("Jobs in the county", _num(jobs), "primary jobs"),
            _card("Held by residents", _num(both), f"{share(both, jobs)} of jobs"),
            _card("Held by in-commuters", _num(inflow), f"{share(inflow, jobs)} of jobs"),
            _card("Residents commuting out", _num(outflow), f"{share(outflow, res)} of working residents"),
            _card("Net commuter flow", _sg(net), "more workers arrive than leave" if net > 0 else ("more workers leave than arrive" if net < 0 else "balanced")),
        ]

        def tbl(title, head, items, denom):
            if not items:
                return ""
            rows = "\n            ".join(
                f'<tr><td class="row-name">{i["name"]}</td><td class="numeric">{_num(i["n"])}</td><td class="numeric">{share(i["n"], denom)}</td></tr>'
                for i in items)
            return f"""
        <div>
          <h3 class="cj-h">{title}</h3>
          <div class="data-table-wrap">
            <table class="data-table">
              <thead><tr><th>County</th><th class="numeric">Workers</th><th class="numeric">{head}</th></tr></thead>
              <tbody>
            {rows}
              </tbody>
            </table>
          </div>
        </div>"""
        origins = [{"name": f"{name} (live and work here)", "n": both}] + [dict(i) for i in (c.get("top_origins") or [])]
        dests = [{"name": f"{name} (live and work here)", "n": both}] + [dict(i) for i in (c.get("top_destinations") or [])]
        flow_html = f"""
    <h3 class="cj-h">Worker flows, {meta['com_year']}</h3>
    {_cards(cards, 4)}
    <div class="cj-two">{tbl(f"Where people who work in {name} County live", "Share of jobs", origins, jobs)}{tbl(f"Where {name} County residents work", "Share of working residents", dests, res)}
    </div>"""
    return f"""
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>Commuting</h2>
    <p class="sub">How {name} County residents get to work, and where the county's workforce comes from.</p>
    {acs_html}{flow_html}
    <p class="source-note">Commute time, mode and work-in-county share: Census ACS 5-year ({meta['ppl_window']}), based on where residents say they work. Worker flows: Census LEHD Origin-Destination Employment Statistics ({meta['com_year']}), each worker's primary job, from employer payroll records, so the two sources will not match exactly.</p>
  </div>
"""


# ---------- long-run trends and business base ----------

def _chg(now, then):
    """('+1,234', '+5.6%') or None."""
    if now is None or not then:
        return None
    d = now - then
    return _sg(round(d)), f"{d / then * 100:+.1f}%"


def render_pop_trend(r: dict, meta: dict) -> dict:
    pairs = [(y, v) for y, v in zip(meta["t_pop_years"], r.get("t_pop") or []) if v is not None]
    if len(pairs) < 2:
        return {"html": "", "series": None}
    by = dict(pairs)
    last_y, last_v = pairs[-1]
    cards = []
    for base in (2000, 2010, 2020):
        c = _chg(last_v, by.get(base))
        if c and base < last_y:
            cards.append(_card(f"Change since {base}", c[0], c[1]))
    html = f"""
    <h3 class="cj-h">Population, {pairs[0][0]}&ndash;{last_y}</h3>
    {_cards(cards, 4) if cards else ''}
    <div class="chart-canvas-med cj-chart" style="margin-top:12px;"><canvas id="pop-trend"></canvas></div>
    <p class="source-note">Census Bureau midyear population estimates, as published by BEA.</p>"""
    return {"html": html, "series": {"labels": [str(y) for y, _ in pairs], "values": [v for _, v in pairs]}}


def render_housing_trend(r: dict, meta: dict) -> dict:
    out = {"html": "", "hpi": None, "permits": None}
    parts = []
    h = r.get("t_hpi") or {}
    if len(h.get("values") or []) >= 2:
        ys, vs = h["years"], h["values"]
        by = dict(zip(ys, vs))
        last_y, last_v = ys[-1], vs[-1]
        cards = []
        for n, lab in ((1, "1 year"), (5, "5 years"), (10, "10 years")):
            c = _chg(last_v, by.get(last_y - n))
            if c:
                cards.append(_card(f"Home prices, {lab}", c[1], f"{last_y - n}&ndash;{last_y}"))
        parts.append(f"""
    <h3 class="cj-h">Home price index, {ys[0]}&ndash;{last_y}</h3>
    {_cards(cards, 4) if cards else ''}
    <div class="chart-canvas-med cj-chart" style="margin-top:12px;"><canvas id="hpi-trend"></canvas></div>
    <p class="source-note">FHFA all-transactions house price index for {r['name']} County (repeat sales and appraisals of the same homes; index level, not a dollar price).</p>""")
        out["hpi"] = {"labels": [str(y) for y in ys], "values": vs}
    pm = r.get("t_permits") or {}
    yrs = meta["t_permit_years"]
    if yrs and any(v is not None for v in (pm.get("sf") or []) + (pm.get("mf") or [])):
        sf = [v or 0 for v in pm.get("sf") or []]
        mf = [v or 0 for v in pm.get("mf") or []]
        total = sum(sf) + sum(mf)
        parts.append(f"""
    <h3 class="cj-h">Housing units permitted, {yrs[0]}&ndash;{yrs[-1]}</h3>
    <div class="chart-canvas-med cj-chart"><canvas id="permit-trend"></canvas></div>
    <p class="source-note">{_num(total)} units permitted over {len(yrs)} years ({_num(sum(sf))} single-family, {_num(sum(mf))} multi-family). Census Building Permits Survey.</p>""")
        out["permits"] = {"labels": [str(y) for y in yrs], "sf": sf, "mf": mf}
    out["html"] = "".join(parts)
    return out


def render_business(r: dict, meta: dict) -> dict:
    b = r.get("t_biz") or {}
    apps = r.get("t_apps") or []
    a_pairs = [(y, v) for y, v in zip(meta["t_apps_years"], apps) if v is not None]
    if not b and not a_pairs:
        return {"panel": "", "series": None}
    name = r["name"]
    cards = []
    if b.get("estab") is not None:
        cards.append(_card("Business establishments", _num(b["estab"]), f"with employees, {meta['t_biz_year']}"))
        if b.get("emp") and b.get("estab"):
            cards.append(_card("Average size", f"{b['emp'] / b['estab']:.1f}", "employees per establishment"))
        small = next((x["n"] for x in b.get("buckets") or [] if x["label"].startswith("Fewer")), None)
        if small is not None:
            cards.append(_card("Small establishments", _pct(small / b["estab"] * 100), "have fewer than 10 employees"))
    series = None
    if a_pairs:
        ly, lv = a_pairs[-1]
        cards.append(_card("New business applications", _num(lv), f"{ly}"))
        if r.get("apps_per_1k") is not None:
            cards.append(_card("Applications per 1,000 residents", f"{r['apps_per_1k']:.1f}", _rank_txt(r, meta, "apps_per_1k")))
        by = dict(a_pairs)
        c = _chg(lv, by.get(2019))
        if c and ly > 2019:
            cards.append(_card("Applications vs 2019", c[1], f"{_num(by[2019])} in 2019"))
        if len(a_pairs) > 1:
            series = {"labels": [str(y) for y, _ in a_pairs], "values": [v for _, v in a_pairs]}
    size_html = ""
    bk = [x for x in (b.get("buckets") or [])]
    if b.get("estab") and any(x["n"] is not None for x in bk):
        rows = []
        for x in bk:
            if x["n"] is None:
                rows.append(f'<tr><td class="row-name">{x["label"]}</td><td class="numeric">(D)</td><td class="numeric">—</td></tr>')
            else:
                sh = x["n"] / b["estab"] * 100
                rows.append(f'<tr><td class="row-name">{x["label"]}</td><td class="numeric">{_num(x["n"])}</td>'
                            f'<td class="numeric cj-share">{_pct(sh)}<span class="cj-bar"><span style="width:{min(sh, 100):.1f}%"></span></span></td></tr>')
        size_html = f"""
    <h3 class="cj-h">Establishments by size, {meta['t_biz_year']}</h3>
    <div class="data-table-wrap">
      <table class="data-table">
        <thead><tr><th>Employees</th><th class="numeric">Establishments</th><th class="numeric">Share</th></tr></thead>
        <tbody>
          {chr(10).join('          ' + x for x in rows).strip()}
        </tbody>
      </table>
    </div>"""
    chart = ""
    if series:
        chart = f"""
    <h3 class="cj-h">New business applications, {a_pairs[0][0]}&ndash;{a_pairs[-1][0]}</h3>
    <div class="chart-canvas-med cj-chart"><canvas id="apps-trend"></canvas></div>"""
    panel = f"""
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>Business</h2>
    <p class="sub">The employer base in {name} County and how many new businesses are being started.</p>
    {_cards(cards, 4)}{size_html}{chart}
    <p class="source-note">Establishments: Census County Business Patterns (private employers; size classes with very few establishments are not published, so shares may not sum to 100%). Applications: Census Business Formation Statistics, applications for a federal employer ID number, a leading indicator of new business starts.</p>
  </div>
"""
    return {"panel": panel, "series": series}


# ---------- page template ----------

def render_page(r: dict, meta: dict) -> str:
    name = r["name"]
    metro = r["metro"]
    if metro:
        place_line = f'In the <a href="/msa/{metro["slug"]}/">{metro["name"]} metro</a> &middot; Georgia'
        metro_card = f'<a href="/msa/{metro["slug"]}/">{metro["name"]} metro &rarr;</a>'
    else:
        place_line = "Non-metro Georgia"
        metro_card = "Non-metro Georgia"

    # unemployment vs state average
    ur, avg = r["ur_latest"], meta["ur_state_avg"]
    if ur is not None and avg is not None:
        d = ur - avg
        cls = "up" if d > 0.05 else ("down" if d < -0.05 else "flat")
        ur_delta = f'<div class="delta {cls}">{d:+.1f} pp vs state ({_pct(avg)})</div>'
    else:
        ur_delta = '<div class="delta">vs state avg</div>'
    rank_line = (f'{_ord(r["ur_rank"])}-lowest of {meta["n_ranked"]} counties'
                 if r["ur_rank"] else "")

    # .delta.down is teal (good), .delta.up is coral — population growth is "good",
    # so positive growth uses the "down" (teal) class.
    growth_cls = "down" if (r["growth_pct"] or 0) >= 0 else "up"
    base_year = (meta["pop_year"] - 5) if meta.get("pop_year") else ""  # PEP 2020 base → latest

    labels = [p["date"] for p in r["ur_series"]]
    values = [p["value"] for p in r["ur_series"]]
    series_json = json.dumps({"labels": labels, "values": values}, separators=(",", ":"))

    # population components (only render the row if we have any)
    comp_cards = ""
    if any(r[k] is not None for k in ("dom_mig", "intl_mig", "natural")):
        comp_cards = f"""
      <div class="stat-grid">
        <div class="stat-card"><div class="label">Domestic migration</div><div class="value">{_sg(r['dom_mig'])}</div></div>
        <div class="stat-card"><div class="label">International migration</div><div class="value">{_sg(r['intl_mig'])}</div></div>
        <div class="stat-card"><div class="label">Natural change</div><div class="value">{_sg(r['natural'])}</div></div>
        <div class="stat-card"><div class="label">Net population change</div><div class="value">{_sg(r['growth_abs'])}</div></div>
      </div>"""

    jb = render_jobs(r, meta)
    kpi_cls = "kpi-grid kpi-grid-8" if jb["kpis"] else "kpi-grid"
    jobs_kpis = ("\n    " + jb["kpis"]) if jb["kpis"] else ""
    jobs_series_json = json.dumps(jb["series"], separators=(",", ":")) if jb["series"] else "null"

    inc_b = render_income(r, meta)
    pcpi_series_json = json.dumps(inc_b["series"], separators=(",", ":")) if inc_b["series"] else "null"
    gdp_panel = render_gdp(r, meta)
    compare_panel = render_compare(r, meta)
    people_panel = render_people(r, meta)
    commute_panel = render_commute(r, meta)
    pop_t = render_pop_trend(r, meta)
    hou_t = render_housing_trend(r, meta)
    biz = render_business(r, meta)
    _js = lambda v: json.dumps(v, separators=(",", ":")) if v else "null"

    permits = "—"
    if r["permit_sf"] is not None or r["permit_mf"] is not None:
        permits = f"{(r['permit_sf'] or 0) + (r['permit_mf'] or 0):,} ({_num(r['permit_sf'])} SF / {_num(r['permit_mf'])} MF)"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{name} County, Georgia — Population, Jobs, GDP & Housing | Georgia Economics</title>
<meta name="description" content="{name} County, Georgia at a glance: population {_num(r['pop_latest'])}, unemployment {_pct(r['ur_latest'])}, GDP per capita {_usd(r['gdp_pc'])}, median home value {_usd(r['home_value'])}. Live data from BLS, BEA, and Census.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<!-- GEN:HEAD -->
<!-- /GEN:HEAD -->
<style>
.kpi-grid.kpi-grid-8 {{ grid-template-columns: repeat(4, 1fr); }}
@media (max-width: 600px) {{ .kpi-grid.kpi-grid-8 {{ grid-template-columns: repeat(2, 1fr); }} }}
.stat-sub {{ font-size: 12px; color: var(--ink-soft); margin-top: 2px; min-height: 1em; }}
.cj-h {{ font-size: 15px; font-weight: 700; color: var(--ink); margin: 24px 0 8px; }}
.cj-chart {{ height: 280px; }}
.cj-share {{ white-space: nowrap; }}
.cj-bar {{ display: inline-block; width: 90px; height: 8px; margin-left: 10px; background: var(--border); border-radius: 4px; overflow: hidden; vertical-align: middle; }}
.cj-bar span {{ display: block; height: 100%; background: var(--peach-deep); }}
@media (max-width: 600px) {{ .cj-bar {{ display: none; }} }}
.cj-two {{ display: grid; grid-template-columns: 1fr 1fr; gap: 0 28px; }}
.cj-two > div {{ min-width: 0; }}
@media (max-width: 800px) {{ .cj-two {{ grid-template-columns: 1fr; }} }}
</style>
</head>
<body>

<!-- GEN:HEADER -->
<!-- /GEN:HEADER -->

<main>
  <section class="page-header">
    <h1>{name} County</h1>
    <p class="subtitle">{place_line}</p>
    <div class="latest">Unemployment as of <strong>{meta['ur_label']}</strong> &middot; population vintage <strong>{meta['pop_year']}</strong> &middot; GDP <strong>{meta['gdp_year']}</strong> &middot; ACS <strong>{meta['acs_year']}</strong></div>
  </section>

  <div class="{kpi_cls}">
    <div class="kpi"><div class="label">Population</div><div class="value">{_num(r['pop_latest'])}</div><div class="delta {growth_cls}">{_pct(r['growth_pct'])} since {base_year} ({_sg(r['growth_abs'])})</div></div>
    <div class="kpi"><div class="label">Unemployment</div><div class="value">{_pct(r['ur_latest'])}</div>{ur_delta}</div>
    <div class="kpi"><div class="label">GDP / capita</div><div class="value">{_usd(r['gdp_pc'])}</div><div class="delta">Total {_bn(r['gdp_bn'])}</div></div>
    <div class="kpi"><div class="label">Median home value</div><div class="value">{_usd(r['home_value'])}</div><div class="delta">Rent {_usd(r['rent'])}/mo</div></div>
    <div class="kpi"><div class="label">Median household income</div><div class="value">{_usd(r['income'])}</div><div class="delta">Homeownership {_pct(r['ownership'])}</div></div>
    <div class="kpi"><div class="label">Metro area</div><div class="value" style="font-size:16px; line-height:1.25;">{metro_card}</div><div class="delta">{rank_line}</div></div>{jobs_kpis}
  </div>
{compare_panel}{jb["panel"]}
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>Unemployment — last 12 months</h2>
    <p class="sub">Monthly local-area unemployment rate (BLS LAUS), {labels[0] if labels else ''} – {labels[-1] if labels else ''}.</p>
    <div class="chart-canvas-med"><canvas id="ur-trend"></canvas></div>
  </div>

{commute_panel}{inc_b["panel"]}{gdp_panel}{biz["panel"]}
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>Population &amp; migration</h2>
    <p class="sub">Components of change behind {name} County's {_pct(r['growth_pct'])} growth (Census PEP, {meta['pop_year']}).</p>
    {comp_cards or '<p class="source-note">County component-of-change detail not available.</p>'}{pop_t["html"]}
  </div>

{people_panel}
  <div class="chart-panel" style="margin-top: 22px;">
    <h2>Housing</h2>
    <p class="sub">Median values from Census ACS ({meta['acs_year']}); permits from the Building Permits Survey ({meta['permit_year']}).</p>{hou_t["html"]}
    <h3 class="cj-h">Housing snapshot</h3>
    <div class="data-table-wrap">
      <table class="data-table">
        <tbody>
          <tr><td class="row-name">Median home value</td><td class="numeric">{_usd(r['home_value'])}</td></tr>
          <tr><td class="row-name">Median gross rent</td><td class="numeric">{_usd(r['rent'])}/mo</td></tr>
          <tr><td class="row-name">Median household income</td><td class="numeric">{_usd(r['income'])}</td></tr>
          <tr><td class="row-name">Homeownership rate</td><td class="numeric">{_pct(r['ownership'])}</td></tr>
          <tr><td class="row-name">Building permits ({meta['permit_year']})</td><td class="numeric">{permits}</td></tr>
        </tbody>
      </table>
    </div>
    <p class="source-note">A county-level overview. For deep metro analysis, see the {name} County metro report linked above. Statewide context: <a href="/population/">Population</a> &middot; <a href="/labor/">Labor</a> &middot; <a href="/gdp/">GDP</a> &middot; <a href="/housing/">Housing</a>.</p>
  </div>
</main>

<!-- GEN:FOOTER -->
<!-- /GEN:FOOTER -->

<script>
document.addEventListener('DOMContentLoaded', function () {{
  var S = {series_json};
  var el = document.getElementById('ur-trend');
  if (!el || !window.Chart || !S.labels.length) return;
  new Chart(el.getContext('2d'), {{
    type: 'line',
    data: {{ labels: S.labels, datasets: [{{
      label: 'Unemployment %', data: S.values,
      borderColor: GE.BRAND.coral, backgroundColor: 'rgba(168,67,47,0.10)',
      borderWidth: 2, fill: true, tension: 0.3, pointRadius: 2,
    }}] }},
    options: {{ responsive: true, maintainAspectRatio: false,
      plugins: {{ legend: {{ display: false }} }},
      scales: GE.axes({{ xTicks: 12 }}) }},
  }});
}});
document.addEventListener('DOMContentLoaded', function () {{
  function trend(id, S, unit) {{
    var el = document.getElementById(id);
    if (!el || !window.Chart || !S) return;
    var f = function (v) {{ return (unit === '$' ? '$' : '') + Number(v).toLocaleString('en-US'); }};
    var sc = GE.axes({{ xTicks: 12 }});
    sc.y.ticks.callback = f;
    new Chart(el.getContext('2d'), {{
      type: 'line',
      data: {{ labels: S.labels, datasets: [{{
        data: S.values,
        borderColor: GE.BRAND.navy, backgroundColor: 'rgba(247,148,30,0.14)',
        borderWidth: 2, fill: true, tension: 0.25, pointRadius: 3,
      }}] }},
      options: {{ responsive: true, maintainAspectRatio: false,
        plugins: {{ legend: {{ display: false }},
          tooltip: {{ callbacks: {{ label: function (c) {{ return f(c.parsed.y) + (unit === '$' ? '' : ' ' + unit); }} }} }} }},
        scales: sc }},
    }});
  }}
  trend('jobs-trend', {jobs_series_json}, 'jobs');
  trend('pcpi-trend', {pcpi_series_json}, '$');
  trend('pop-trend', {_js(pop_t["series"])}, 'residents');
  trend('hpi-trend', {_js(hou_t["hpi"])}, '');
  trend('apps-trend', {_js(biz["series"])}, 'applications');
  (function () {{
    var P = {_js(hou_t["permits"])};
    var el = document.getElementById('permit-trend');
    if (!el || !window.Chart || !P) return;
    var sc = GE.axes({{ xTicks: 12, zero: true }});
    sc.x.stacked = true; sc.y.stacked = true;
    new Chart(el.getContext('2d'), {{
      type: 'bar',
      data: {{ labels: P.labels, datasets: [
        {{ label: 'Single-family', data: P.sf, backgroundColor: GE.BRAND.navy }},
        {{ label: 'Multi-family', data: P.mf, backgroundColor: '#f7941e' }},
      ] }},
      options: {{ responsive: true, maintainAspectRatio: false,
        plugins: {{ legend: {{ display: true, position: 'bottom' }} }}, scales: sc }},
    }});
  }})();
}});
</script>
</body>
</html>
"""


# ---------- county A–Z index (filled into /counties/) ----------

def render_county_index(recs: list[dict]) -> str:
    rows = []
    for r in sorted(recs, key=lambda x: x["name"]):
        metro = f' <span class="cx-metro">{r["metro"]["name"]}</span>' if r["metro"] else ""
        rows.append(f'<a href="/counties/{r["slug"]}/"><span class="cx-name">{r["name"]}</span>{metro}</a>')
    return '<div class="county-az">\n  ' + "\n  ".join(rows) + "\n</div>"


def fill_region(path: Path, name: str, body: str) -> bool:
    html = path.read_text()
    pat = re.compile(rf"(<!-- GEN:{name} -->).*?(<!-- /GEN:{name} -->)", re.S)
    if not pat.search(html):
        return False
    path.write_text(pat.sub(lambda _m: f"<!-- GEN:{name} -->\n{body}\n<!-- /GEN:{name} -->", html))
    return True


def main(argv: list[str]) -> int:
    recs, meta = load_records()
    targets = recs
    if argv:
        want = {a.lower() for a in argv}
        targets = [r for r in recs if r["fips"] in want or r["slug"] in want or r["name"].lower() in want]
        if not targets:
            print(f"no county matched {argv}", file=sys.stderr)
            return 2

    for r in targets:
        out = COUNTIES_DIR / r["slug"] / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_page(r, meta))
    print(f"generate_county_pages: wrote {len(targets)} county page(s).")

    # Only refresh the index + lookup when generating the full set.
    if not argv:
        idx = {r["fips"]: {"slug": r["slug"], "name": r["name"],
                           "metro": (r["metro"]["slug"] if r["metro"] else None)} for r in recs}
        (DATA / "county_index.json").write_text(
            json.dumps({"_note": "fips -> county profile slug/name/metro; generated by generate_county_pages.py",
                        "counties": idx}, ensure_ascii=False, indent=1) + "\n")
        if fill_region(COUNTIES_DIR / "index.html", "COUNTY_INDEX", render_county_index(recs)):
            print("  filled GEN:COUNTY_INDEX on /counties/")
        else:
            print("  (no GEN:COUNTY_INDEX marker on /counties/ — skipped A–Z list)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
