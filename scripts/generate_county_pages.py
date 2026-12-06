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

import csv
import io
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
COUNTIES_DIR = ROOT / "counties"

# Cache-buster for the county-only CSS/JS. Bump when assets/county.css or
# assets/county.js changes (the shared files are versioned in partials/head.html).
ASSET_V = "20261206b"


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
    # previous / next county, alphabetical, wrapping at the ends
    order = sorted(recs, key=lambda x: x["name"])
    for i, r in enumerate(order):
        p, n = order[i - 1], order[(i + 1) % len(order)]
        r["prev"] = {"slug": p["slug"], "name": p["name"]}
        r["next"] = {"slug": n["slug"], "name": n["name"]}
    try:
        ga_ur = (json.loads((DATA / "labor.json").read_text()).get("kpis") or {}).get("unemployment_rate_latest")
    except Exception:
        ga_ur = None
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
        "jobs_us": (jobs.get("benchmarks") or {}).get("us") or {},
        "ga_ur": ga_ur,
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


# ---------- page template (December 2026 redesign) ----------
#
# Each profile is: title block (name, a one-sentence read on the county, action
# buttons, locator map, previous/next) -> KPI row with statewide ranks ->
# section nav -> sections. Every section has a narrow left column (label, a
# generated takeaway headline, a sentence) and the detail on the right.
#
# The takeaways are TEMPLATES filled from the numbers (_summary and the _take_*
# functions below). Change the wording there; nothing is written by hand, and
# every one falls back to plain wording when its data is missing.

_MINUS = "−"


def _unwrap(panel: str) -> str:
    """The section renderers above return a legacy '.chart-panel' block
    (wrapper div + <h2> + <p class="sub">). The redesigned page supplies its own
    heading, so keep only what follows the sub line."""
    if not panel:
        return ""
    m = re.match(r'\s*<div class="chart-panel"[^>]*>\s*<h2>.*?</h2>\s*<p class="sub">.*?</p>(.*)</div>\s*$', panel, re.S)
    if not m:
        raise ValueError("county section markup changed; update _unwrap()")
    return m.group(1).strip("\n")


def _approx(n):
    """946,985 -> '947,000'; 24,308 -> '24,300'; 740 -> '740' (for headlines)."""
    if n is None: return "—"
    if abs(n) >= 100000: return f"{round(n, -3):,}"
    if abs(n) >= 10000: return f"{round(n, -2):,}"
    return f"{round(n):,}"


def _big_usd(v_k):
    """Thousands of dollars -> '$267 billion' / '$1.4 billion' / '$412 million'."""
    if v_k is None: return "—"
    a = abs(v_k)
    if a >= 1e7: return f"${a / 1e6:,.0f} billion"
    if a >= 1e6: return f"${a / 1e6:.1f} billion"
    return f"${a / 1e3:,.0f} million"


def _spct(v, digits=1):
    return "—" if v is None else ("+" if v >= 0 else _MINUS) + f"{abs(v):.{digits}f}%"


def _sint(v):
    return "—" if v is None else ("+" if v >= 0 else _MINUS) + f"{abs(round(v)):,}"


def _rank_phrase(n, total, word="highest"):
    """1 -> 'the highest in Georgia'; 11 -> '11th-highest of 159'."""
    if not n: return ""
    # Count from the nearer end: 157th-highest of 159 reads better as 3rd-lowest.
    if word == "highest" and total and n > total / 2:
        n, word = total - n + 1, "lowest"
    return f"the {word} in Georgia" if n == 1 else f"{_ord(n)}-{word} of {total}"


def _jobs_now(r):
    j = r.get("jobs") or {}
    q = (j.get("quarter") or {})
    return q.get("jobs"), q.get("yoy_abs"), q.get("yoy_pct")


def _summary(r, meta):
    """One sentence under the county name."""
    name = r["name"]
    j = r.get("jobs") or {}
    jobs, _, _ = _jobs_now(r)
    ratio = j.get("jobs_per_employed_resident")
    wage = (j.get("quarter") or {}).get("wage")
    ga_wage = ((meta["jobs_ga"].get("quarter") or {}).get("wage"))
    wage_txt = ""
    if wage and ga_wage:
        d = (wage / ga_wage - 1) * 100
        wage_txt = (f"at wages {abs(d):.0f}% {'above' if d > 0 else 'below'} the state average" if abs(d) >= 1
                    else "at wages in line with the state average")
    if jobs is not None and ratio is not None:
        c = r.get("com") or {}
        mostly_out = (c.get("outflow") or 0) > 0.5 * (c.get("employed_residents") or 0) if c.get("employed_residents") else True
        if ratio >= 1.15 and (r.get("jobs_rank") or 999) <= 40:
            lead = "Georgia’s largest job center" if r.get("jobs_rank") == 1 else "A job center"
            return f"{lead}: {_approx(jobs)} jobs, or {ratio:.2f} for every working resident" + (f", {wage_txt}." if wage_txt else ".")
        if ratio <= 0.7 and mostly_out:
            return (f"A commuter county: {_approx(jobs)} jobs, or {ratio:.2f} for every working resident, "
                    "so most workers earn their paychecks somewhere else.")
        return f"{_num(r['pop_latest'])} residents and {_approx(jobs)} jobs" + (f", {wage_txt}." if wage_txt else ".")
    if r.get("ur_latest") is not None:
        return f"{_num(r['pop_latest'])} residents, with unemployment at {_pct(r['ur_latest'])}."
    return f"{_num(r['pop_latest'])} residents."


def _take_jobs(r, meta):
    name = r["name"]
    jobs, yoy_abs, yoy_pct = _jobs_now(r)
    q = meta["jobs_quarter"]
    kicker = "Jobs &middot; BLS QCEW" + (f" &middot; {q['label']}" if q.get("label") else "")
    if jobs is None:
        return kicker, f"Jobs in {name} County", "Jobs located in the county, wherever the workers live."
    if yoy_pct is None or abs(yoy_pct) < 0.05:
        title = f"{_approx(jobs)} jobs, flat over the year"
    else:
        title = f"{_approx(jobs)} jobs, {'up' if yoy_pct > 0 else 'down'} {abs(yoy_pct):.1f}% in a year"
    parts = []
    ga = (meta["jobs_ga"].get("quarter") or {})
    if yoy_abs is not None and ga.get("yoy_abs") is not None:
        verb = lambda v: "added" if v >= 0 else "lost"
        link = "while" if (yoy_abs >= 0) != (ga["yoy_abs"] >= 0) else "as"
        parts.append(f"{name} {verb(yoy_abs)} {abs(round(yoy_abs)):,} jobs {link} Georgia as a whole {verb(ga['yoy_abs'])} {abs(round(ga['yoy_abs'])):,}.")
    ann = dict((y, v) for y, v in zip(meta["jobs_years"], ((r.get("jobs") or {}).get("annual") or {}).get("jobs") or []) if v is not None)
    if ann and 2019 in ann and ann[2019] and max(ann) > 2019:
        ly = max(ann)
        d = (ann[ly] / ann[2019] - 1) * 100
        parts.append(f"The {ly} average was {abs(d):.0f}% {'above' if d >= 0 else 'below'} 2019." if abs(d) >= 0.5
                     else f"The {ly} average was level with 2019.")
    return kicker, title, " ".join(parts) or "Jobs located in the county, wherever the workers live."


def _take_income(r, meta):
    name, inc = r["name"], (r.get("inc") or {})
    kicker = "Income &middot; BEA" + (f" &middot; {meta['inc_year']}" if meta.get("inc_year") else "")
    pcpi = r.get("pcpi")
    if pcpi is None:
        return kicker, f"Income in {name} County", "Personal income of residents from all sources."
    rk = _rank_phrase((r.get("ranks") or {}).get("pcpi"), meta["rank_n"].get("pcpi"))
    title = f"{_usd(pcpi)} per person" + (f", {rk}" if rk else "")
    adj, pi, tr = inc.get("residence_adj"), inc.get("personal_income"), inc.get("transfers")
    if adj is not None and pi and abs(adj) / pi >= 0.08:
        blurb = (f"Commuters matter here: residents bring home {_big_usd(adj)} from jobs in other counties." if adj > 0 else
                 f"Commuters matter here: workers who live elsewhere take {_big_usd(adj)} in earnings home to other counties.")
    elif tr is not None and pi:
        blurb = f"Transfer payments such as Social Security and Medicare make up {tr / pi * 100:.0f}% of personal income."
    else:
        blurb = "Personal income of residents from all sources."
    return kicker, title, blurb


def _take_gdp(r, meta):
    name, gi, rg = r["name"], (r.get("gdpi") or {}), (r.get("rgdp") or {})
    kicker = "Economy &middot; BEA county GDP" + (f" &middot; {meta['gdp_year']}" if meta.get("gdp_year") else "")
    inds = sorted([i for i in (gi.get("industries") or []) if i.get("gdp_k") is not None], key=lambda i: -i["gdp_k"])
    total = gi.get("total_k") or ((r["gdp_bn"] * 1e6) if r.get("gdp_bn") else None)
    if total is None:
        return kicker, f"The {name} County economy", "The value of goods and services produced in the county."
    article = "An" if _big_usd(total)[1] == "8" or _big_usd(total).startswith("$11 ") or _big_usd(total).startswith("$18 ") else "A"
    title = f"{article} {_big_usd(total)} economy"
    if inds:
        title += f" led by {inds[0]['label'].replace('&', 'and').lower()}"
    parts = []
    if len(inds) >= 3 and gi.get("total_k"):
        parts.append(f"The three largest sectors produce {sum(i['gdp_k'] for i in inds[:3]) / gi['total_k'] * 100:.0f}% of output.")
    g1, g5 = rg.get("growth_1y"), rg.get("growth_5y")
    if g1 is not None and g5 is not None:
        v = lambda g: f"{'grew' if g >= 0 else 'shrank'} {abs(g):.1f}%"
        parts.append(f"Real GDP {v(g1)} last year and {abs(g5):.1f}% over five." if (g1 >= 0) == (g5 >= 0)
                     else f"Real GDP {v(g1)} last year but {v(g5)} over five.")
    return kicker, title, " ".join(parts) or "The value of goods and services produced in the county."


def _take_business(r, meta):
    name, b = r["name"], (r.get("t_biz") or {})
    kicker = "Business &middot; Census"
    a_pairs = [(y, v) for y, v in zip(meta["t_apps_years"], r.get("t_apps") or []) if v is not None]
    title = f"Business in {name} County"
    if b.get("estab"):
        small = next((x["n"] for x in b.get("buckets") or [] if x["label"].startswith("Fewer")), None)
        title = f"{_num(b['estab'])} employers" + (f", {small / b['estab'] * 100:.0f}% with fewer than ten workers" if small is not None else "")
    blurb = "The employer base and how many new businesses are being started."
    if a_pairs:
        ly, lv = a_pairs[-1]
        by = dict(a_pairs)
        blurb = f"{_num(lv)} new business applications were filed in {ly}"
        if by.get(2019) and ly > 2019:
            d = (lv / by[2019] - 1) * 100
            blurb += f", {abs(d):.0f}% {'more' if d >= 0 else 'fewer'} than in 2019"
        blurb += "."
    return kicker, title, blurb


def _take_commute(r, meta):
    name, a, c = r["name"], (r.get("ppl") or {}), (r.get("com") or {})
    kicker = "Commuting &middot; Census ACS and LEHD"
    title = f"How {name} County gets to work"
    if c.get("jobs"):
        inflow, outflow, res = c.get("inflow") or 0, c.get("outflow") or 0, c.get("employed_residents") or 0
        if inflow >= outflow:
            title = f"{inflow / c['jobs'] * 100:.0f}% of jobs are filled by workers from other counties"
        elif res:
            title = f"{outflow / res * 100:.0f}% of working residents leave the county for work"
    blurb = "How residents get to work, and where the county’s workforce comes from."
    m, ga = a.get("mean_commute_min"), meta["ppl_ga"].get("mean_commute_min")
    if m is not None and ga is not None:
        d = m - ga
        blurb = (f"The average commute is {m:.0f} minutes one way, {abs(d):.0f} {'longer' if d > 0 else 'shorter'} than the Georgia average."
                 if abs(d) >= 1 else f"The average commute is {m:.0f} minutes one way, in line with the Georgia average.")
    return kicker, title, blurb


def _take_people(r, meta):
    name = r["name"]
    kicker = "Population &middot; Census"
    g, base = r.get("growth_pct"), ((meta["pop_year"] - 5) if meta.get("pop_year") else None)
    comps = {"dom": r.get("dom_mig"), "intl": r.get("intl_mig"), "nat": r.get("natural")}
    title = f"Population of {name} County"
    if g is not None and base:
        have = {k: v for k, v in comps.items() if v is not None}
        if g >= 0:
            drv = max(have, key=lambda k: have[k]) if have else None
            why = {"dom": "as people move in from elsewhere in the U.S.", "intl": "on international migration",
                   "nat": "as births outnumber deaths"}.get(drv, "") if (drv and have[drv] > 0) else ""
            title = (f"Up {g:.1f}% since {base} {why}".strip() if g >= 0.05 else f"Population flat since {base}")
        else:
            drv = min(have, key=lambda k: have[k]) if have else None
            why = {"dom": "as residents move away", "intl": "on international out-migration",
                   "nat": "as deaths outnumber births"}.get(drv, "") if (drv and have[drv] < 0) else ""
            title = f"Down {abs(g):.1f}% since {base} {why}".strip()
    parts = []
    if r.get("growth_abs") is not None and base:
        ga_ = r["growth_abs"]
        s = f"{name} {'added' if ga_ >= 0 else 'lost'} {abs(ga_):,} residents since {base}"
        dm = comps["dom"]
        if dm is not None and ga_ > 0 and dm < 0:
            s += f" even as {abs(dm):,} more people left for other U.S. counties than arrived"
        elif dm is not None and ga_ < 0 and dm > 0:
            s += f" even though {abs(dm):,} more people moved in from other U.S. counties than left"
        parts.append(s + ".")
    age, ga_age = (r.get("ppl") or {}).get("median_age"), meta["ppl_ga"].get("median_age")
    if age is not None and ga_age is not None and abs(age - ga_age) >= 2:
        parts.append(f"The median resident is {age:.0f}, {'older' if age > ga_age else 'younger'} than Georgia’s {ga_age:.0f}.")
    return kicker, title, " ".join(parts) or "How the population is changing, and who lives here."


def _take_housing(r, meta):
    name = r["name"]
    kicker = "Housing &middot; Census ACS and FHFA"
    hv = r.get("home_value")
    if hv is None:
        return kicker, f"Housing in {name} County", "Home values, rents and building permits."
    rk = _rank_phrase((r.get("ranks") or {}).get("home_value"), meta["rank_n"].get("home_value"))
    title = f"The median home is worth {_usd(hv)}" + (f", {rk}" if rk else "")
    parts = []
    h = r.get("t_hpi") or {}
    if len(h.get("values") or []) >= 2:
        by = dict(zip(h["years"], h["values"]))
        ly = h["years"][-1]
        if by.get(ly - 5):
            d = (by[ly] / by[ly - 5] - 1) * 100
            parts.append(f"Home prices {'rose' if d >= 0 else 'fell'} {abs(d):.0f}% in the five years to {ly}.")
    if r.get("ownership") is not None:
        parts.append(f"{r['ownership']:.0f}% of households own their home.")
    return kicker, title, " ".join(parts) or "Home values, rents and building permits."


def render_benchmarks(r: dict, meta: dict):
    """County vs Georgia vs U.S. table. Returns (html, n_above, n_compared)."""
    j = r.get("jobs") or {}
    q, ann = (j.get("quarter") or {}), (j.get("annual") or {})
    ga_q, us_q = (meta["jobs_ga"].get("quarter") or {}), (meta["jobs_us"].get("quarter") or {})
    ga_a, us_a = (meta["jobs_ga"].get("annual") or {}), (meta["jobs_us"].get("annual") or {})
    a, pg, pu = (r.get("ppl") or {}), meta["ppl_ga"], meta["ppl_us"]
    ranks, rn = (r.get("ranks") or {}), meta["rank_n"]
    ql = meta["jobs_quarter"].get("label") or ""
    yr = meta["jobs_years"][-1] if meta["jobs_years"] else ""
    one = lambda v: "—" if v is None else f"{v:.1f}"
    # (measure, period, county, georgia, us, formatter, kind, rank text, higher_is_better)
    rows = [
        ("Average weekly wage", ql, q.get("wage"), ga_q.get("wage"), us_q.get("wage"), _usd, "ratio", (r.get("wage_rank"), meta["n_wage_ranked"], "highest"), True),
        ("Jobs, change from a year ago", ql, q.get("yoy_pct"), ga_q.get("yoy_pct"), us_q.get("yoy_pct"), _spct, "pp", None, True),
        ("Average annual pay", yr, ann.get("avg_annual_pay"), ga_a.get("avg_annual_pay"), us_a.get("avg_annual_pay"), _usd, "ratio", None, True),
        ("Unemployment rate", _ym(meta["ur_label"]), r.get("ur_latest"), meta.get("ga_ur"), None, _pct, "pp", (r.get("ur_rank"), meta["n_ranked"], "lowest"), False),
        ("Per capita personal income", meta.get("inc_year") or "", r.get("pcpi"), meta["inc_bench"].get("georgia_pcpi"), meta["inc_bench"].get("us_pcpi"), _usd, "ratio", (ranks.get("pcpi"), rn.get("pcpi"), "highest"), True),
        ("Median household income", f"ACS {meta['acs_year']}", r.get("income"), None, None, _usd, "ratio", (ranks.get("income"), rn.get("income"), "highest"), True),
        ("Poverty rate", f"ACS {meta['acs_year']}", r.get("poverty"), meta.get("ga_poverty"), None, _pct, "pp", (ranks.get("poverty"), rn.get("poverty"), "lowest"), False),
        ("GDP per capita", meta.get("gdp_year") or "", r.get("gdp_pc"), meta.get("ga_gdp_pc"), None, _usd, "ratio", (ranks.get("gdp_pc"), rn.get("gdp_pc"), "highest"), True),
        ("Population growth, 5 years", meta.get("pop_year") or "", r.get("growth_pct"), meta.get("ga_growth"), None, _spct, "pp", (ranks.get("growth_pct"), rn.get("growth_pct"), "fastest"), True),
        ("Bachelor’s degree or higher", f"ACS {meta.get('ppl_window') or ''}".strip(), a.get("pct_bachelors_plus"), pg.get("pct_bachelors_plus"), pu.get("pct_bachelors_plus"), _pct, "pp", (ranks.get("bachelors"), rn.get("bachelors"), "highest"), True),
        ("Labor force participation", f"ACS {meta.get('ppl_window') or ''}".strip(), a.get("lfpr"), pg.get("lfpr"), pu.get("lfpr"), _pct, "pp", (ranks.get("lfpr"), rn.get("lfpr"), "highest"), True),
        ("Median home value", f"ACS {meta['acs_year']}", r.get("home_value"), None, None, _usd, "ratio", (ranks.get("home_value"), rn.get("home_value"), "highest"), None),
    ]
    out, above, compared = [], 0, 0
    for label, when, c, g, u, fmt, kind, rank, better_high in rows:
        if c is None:
            continue
        diff, cls = "—", ""
        if g is not None and g != 0:
            if kind == "ratio":
                d = (c / g - 1) * 100
                diff = _spct(d, 0) if abs(d) >= 0.5 else "level"
            else:
                d = c - g
                diff = (("+" if d >= 0 else _MINUS) + f"{abs(d):.1f} pp") if abs(d) >= 0.05 else "level"
            if better_high is not None and diff != "level":
                good = (d > 0) == better_high
                cls = " up" if good else " dn"
                compared += 1
                above += 1 if good else 0
            elif better_high is not None:
                compared += 1
        rk = "—"
        if rank and rank[0]:
            rk = f"#{rank[0]} {rank[2]}" if rank[2] != "highest" else f"#{rank[0]}"
        out.append(
            f'<tr><td class="row-name">{label}<small>{when}</small></td><td class="numeric cp-own">{fmt(c)}</td>'
            f'<td class="numeric">{rk}</td><td class="numeric">{fmt(g) if g is not None else "—"}</td>'
            f'<td class="numeric">{fmt(u) if u is not None else "—"}</td><td class="numeric{cls}">{diff}</td></tr>')
    html = f"""<div class="data-table-wrap">
      <table class="data-table cp-bench">
        <thead><tr><th>Measure</th><th class="numeric">{r['name']}</th><th class="numeric">Rank of 159</th><th class="numeric">Georgia</th><th class="numeric">U.S.</th><th class="numeric">vs. Georgia</th></tr></thead>
        <tbody>
          {chr(10).join('          ' + x for x in out).strip()}
        </tbody>
      </table>
    </div>
    <p class="source-note">Green marks a figure better than the Georgia benchmark, red one that is worse. Rank counts all 159 counties. A dash means the benchmark is not published on the same basis.</p>"""
    return html, above, compared


def _section(sid, take, body):
    if not body:
        return ""
    kicker, title, blurb = take
    return f"""
  <section class="cp-sec" id="{sid}">
    <div class="cp-side">
      <div class="lbl">{kicker}</div>
      <h2>{title}</h2>
      <p>{blurb}</p>
    </div>
    <div class="cp-main">
    {body}
    </div>
  </section>
"""


def csv_rows(r: dict, meta: dict) -> list[list]:
    """Every figure on the profile as tidy rows for the downloadable CSV."""
    rows = [["section", "measure", "period", "value", "unit", "source"]]
    def add(sec, measure, period, value, unit, source):
        if value is not None:
            rows.append([sec, measure, period, value, unit, source])
    j = r.get("jobs") or {}
    q, ann, res = (j.get("quarter") or {}), (j.get("annual") or {}), (j.get("residents") or {})
    ql = meta["jobs_quarter"].get("label") or ""
    yrs = meta["jobs_years"]
    ay = yrs[-1] if yrs else ""
    add("Population", "Population", meta.get("pop_year"), r.get("pop_latest"), "people", "Census PEP")
    base = (meta["pop_year"] - 5) if meta.get("pop_year") else ""
    add("Population", f"Population change since {base}", meta.get("pop_year"), r.get("growth_pct"), "percent", "Census PEP")
    add("Population", f"Net population change since {base}", meta.get("pop_year"), r.get("growth_abs"), "people", "Census PEP")
    add("Population", f"Domestic migration since {base}", meta.get("pop_year"), r.get("dom_mig"), "people", "Census PEP")
    add("Population", f"International migration since {base}", meta.get("pop_year"), r.get("intl_mig"), "people", "Census PEP")
    add("Population", f"Natural change since {base}", meta.get("pop_year"), r.get("natural"), "people", "Census PEP")
    for y, v in zip(meta["t_pop_years"], r.get("t_pop") or []):
        add("Population", "Population, annual", y, v, "people", "Census / BEA")
    add("Jobs", "Jobs (place of work)", ql, q.get("jobs"), "jobs", "BLS QCEW")
    add("Jobs", "Jobs, change from a year ago", ql, q.get("yoy_abs"), "jobs", "BLS QCEW")
    add("Jobs", "Jobs, change from a year ago", ql, q.get("yoy_pct"), "percent", "BLS QCEW")
    add("Jobs", "Average weekly wage", ql, q.get("wage"), "dollars", "BLS QCEW")
    add("Jobs", "Establishments", ql, q.get("estabs"), "establishments", "BLS QCEW")
    add("Jobs", "Average annual pay", ay, ann.get("avg_annual_pay"), "dollars", "BLS QCEW")
    for y, v in zip(yrs, ann.get("jobs") or []):
        add("Jobs", "Jobs, annual average", y, v, "jobs", "BLS QCEW")
    for i in j.get("industries") or []:
        add("Jobs by industry", i["label"], meta.get("jobs_industry_year"), i.get("jobs"), "jobs", "BLS QCEW")
        add("Jobs by industry", i["label"] + ", location quotient", meta.get("jobs_industry_year"), i.get("lq"), "ratio to U.S.", "BLS QCEW")
        add("Jobs by industry", i["label"] + ", average weekly wage", meta.get("jobs_industry_year"), i.get("wage"), "dollars", "BLS QCEW")
    ll = meta.get("jobs_laus_label") or ""
    add("Labor force", "Labor force (residents)", ll, res.get("labor_force"), "people", "BLS LAUS")
    add("Labor force", "Employed residents", ll, res.get("employed"), "people", "BLS LAUS")
    add("Labor force", "Unemployed residents", ll, res.get("unemployed"), "people", "BLS LAUS")
    add("Labor force", "Jobs per employed resident", ll, j.get("jobs_per_employed_resident"), "ratio", "BLS QCEW / LAUS")
    for p in r.get("ur_series") or []:
        add("Labor force", "Unemployment rate", p["date"], p["value"], "percent", "BLS LAUS")
    inc = r.get("inc") or {}
    iy = meta.get("inc_year")
    for y, v in zip(meta["inc_years"], inc.get("pcpi") or []):
        add("Income", "Per capita personal income", y, v, "dollars", "BEA")
    for k, lab in (("personal_income", "Total personal income"), ("net_earnings", "Net earnings from work"),
                   ("dir", "Dividends, interest and rent"), ("transfers", "Transfer receipts"),
                   ("residence_adj", "Residence adjustment (commuter earnings flow)")):
        add("Income", lab, iy, inc.get(k), "thousands of dollars", "BEA")
    ac = f"{meta['acs_year']} (5-year)"
    add("Income", "Median household income", ac, r.get("income"), "dollars", "Census ACS")
    add("Income", "Poverty rate", ac, r.get("poverty"), "percent", "Census ACS")
    add("Economy", "GDP", meta.get("gdp_year"), r.get("gdp_bn"), "billions of dollars", "BEA")
    add("Economy", "GDP per capita", meta.get("gdp_year"), r.get("gdp_pc"), "dollars", "BEA")
    rg = r.get("rgdp") or {}
    add("Economy", "Real GDP growth, 1 year", meta.get("rgdp_year"), rg.get("growth_1y"), "percent", "BEA")
    add("Economy", "Real GDP growth, 5 years", meta.get("rgdp_year"), rg.get("growth_5y"), "percent", "BEA")
    for i in (r.get("gdpi") or {}).get("industries") or []:
        add("GDP by industry", i["label"], meta.get("gdpi_year"), i.get("gdp_k"), "thousands of dollars", "BEA")
    b = r.get("t_biz") or {}
    add("Business", "Business establishments", meta.get("t_biz_year"), b.get("estab"), "establishments", "Census CBP")
    for x in b.get("buckets") or []:
        add("Business", f"Establishments, {x['label'].lower()}", meta.get("t_biz_year"), x.get("n"), "establishments", "Census CBP")
    for y, v in zip(meta["t_apps_years"], r.get("t_apps") or []):
        add("Business", "New business applications", y, v, "applications", "Census BFS")
    a = r.get("ppl") or {}
    pw = meta.get("ppl_window") or ""
    for k, lab, unit in (("median_age", "Median age", "years"), ("pct_under_18", "Under 18", "percent"),
                         ("pct_65_plus", "65 and older", "percent"), ("pct_hs_plus", "High school diploma or higher", "percent"),
                         ("pct_bachelors_plus", "Bachelor's degree or higher", "percent"), ("lfpr", "Labor force participation", "percent"),
                         ("mean_commute_min", "Average commute, one way", "minutes"), ("pct_work_in_county", "Work in home county", "percent"),
                         ("pct_drive_alone", "Drive alone to work", "percent"), ("pct_wfh", "Work from home", "percent")):
        add("People and commuting", lab, pw, a.get(k), unit, "Census ACS")
    c = r.get("com") or {}
    for k, lab in (("jobs", "Primary jobs in the county"), ("live_and_work", "Jobs held by residents"),
                   ("inflow", "Jobs held by in-commuters"), ("outflow", "Residents commuting out")):
        add("People and commuting", lab, meta.get("com_year"), c.get(k), "workers", "Census LEHD")
    add("Housing", "Median home value", ac, r.get("home_value"), "dollars", "Census ACS")
    add("Housing", "Median gross rent", ac, r.get("rent"), "dollars per month", "Census ACS")
    add("Housing", "Homeownership rate", ac, r.get("ownership"), "percent", "Census ACS")
    add("Housing", "Single-family permits", meta.get("permit_year"), r.get("permit_sf"), "units", "Census BPS")
    add("Housing", "Multi-family permits", meta.get("permit_year"), r.get("permit_mf"), "units", "Census BPS")
    h = r.get("t_hpi") or {}
    for y, v in zip(h.get("years") or [], h.get("values") or []):
        add("Housing", "Home price index", y, v, "index", "FHFA")
    return rows


def render_page(r: dict, meta: dict) -> str:
    name, slug = r["name"], r["slug"]
    metro = r["metro"]
    ranks, rn = (r.get("ranks") or {}), meta["rank_n"]
    base_year = (meta["pop_year"] - 5) if meta.get("pop_year") else ""

    labels = [p["date"] for p in r["ur_series"]]
    values = [p["value"] for p in r["ur_series"]]
    series_json = json.dumps({"labels": labels, "values": values}, separators=(",", ":"))
    _js = lambda v: json.dumps(v, separators=(",", ":")) if v else "null"

    jb = render_jobs(r, meta)
    inc_b = render_income(r, meta)
    pop_t = render_pop_trend(r, meta)
    hou_t = render_housing_trend(r, meta)
    biz = render_business(r, meta)
    bench_html, above, compared = render_benchmarks(r, meta)

    # ---- KPI row: value, statewide rank chip, one comparison ----
    jobs, yoy_abs, yoy_pct = _jobs_now(r)
    q = (r.get("jobs") or {}).get("quarter") or {}
    ga_q = meta["jobs_ga"].get("quarter") or {}
    def chip(n, total, word=None):
        if not n: return ""
        return f'<span class="cp-rank">#{n} {word}</span>' if word else f'<span class="cp-rank">#{n} of {total}</span>'
    def kpi(label, value, rank, note, cls=""):
        return (f'<div class="cp-kpi"><span class="lbl">{label}</span><span class="cp-kpi__v">{value}</span>'
                f'<span class="cp-kpi__d">{rank}<span class="num {cls}">{note}</span></span></div>')
    g = r.get("growth_pct")
    kpis = [kpi("Population", _num(r["pop_latest"]), chip(ranks.get("pop_latest"), rn.get("pop_latest")),
                f"{_spct(g)} since {base_year}" if g is not None else "", "up" if (g or 0) > 0 else ("dn" if (g or 0) < 0 else ""))]
    if jobs is not None:
        kpis.append(kpi("Jobs", _num(jobs), chip(r.get("jobs_rank"), meta["n_jobs_ranked"]),
                        f"{_spct(yoy_pct)} YoY" if yoy_pct is not None else "", "up" if (yoy_pct or 0) > 0 else ("dn" if (yoy_pct or 0) < 0 else "")))
    kpis.append(kpi("Unemployment", _pct(r["ur_latest"]), chip(r.get("ur_rank"), meta["n_ranked"], "lowest"),
                    f"Georgia {_pct(meta['ga_ur'])}" if meta.get("ga_ur") is not None else ""))
    if q.get("wage") is not None:
        kpis.append(kpi("Avg. weekly wage", _usd(q["wage"]), chip(r.get("wage_rank"), meta["n_wage_ranked"]),
                        f"Georgia {_usd(ga_q.get('wage'))}" if ga_q.get("wage") else ""))
    kpis.append(kpi("Household income", _usd(r["income"]), chip(ranks.get("income"), rn.get("income")), "median"))
    kpis.append(kpi("GDP per capita", _usd(r["gdp_pc"]), chip(ranks.get("gdp_pc"), rn.get("gdp_pc")),
                    f"Georgia {_usd(meta['ga_gdp_pc'])}" if meta.get("ga_gdp_pc") else ""))

    # ---- sections ----
    ur_chart = f"""
      <h3 class="cj-h">Unemployment rate, last 12 months</h3>
      <div class="chart-canvas-med cj-chart"><canvas id="ur-trend"></canvas></div>
      <p class="source-note">Monthly local-area unemployment rate (BLS LAUS), {_ym(labels[0]) if labels else ''} to {_ym(labels[-1]) if labels else ''}. Not seasonally adjusted.</p>""" if labels else ""
    jobs_body = (_unwrap(jb["panel"]) + ur_chart) if jb["panel"] else ur_chart.strip("\n")

    comp_cards = ""
    if any(r[k] is not None for k in ("dom_mig", "intl_mig", "natural")):
        comp_cards = f"""<h3 class="cj-h" style="margin-top:0">Population change, {base_year}&ndash;{meta['pop_year']}</h3>
      <div class="stat-grid">
        <div class="stat-card"><div class="label">International migration</div><div class="value">{_sint(r['intl_mig'])}</div></div>
        <div class="stat-card"><div class="label">Births minus deaths</div><div class="value">{_sint(r['natural'])}</div></div>
        <div class="stat-card"><div class="label">Domestic migration</div><div class="value">{_sint(r['dom_mig'])}</div></div>
        <div class="stat-card"><div class="label">Net population change</div><div class="value">{_sint(r['growth_abs'])}</div></div>
      </div>"""
    people_inner = _unwrap(render_people(r, meta))
    people_body = (comp_cards + pop_t["html"] + (f'\n      <h3 class="cj-h">Who lives here</h3>\n    {people_inner}'
                                                  f'\n      <p class="source-note">Age, education and labor force participation: Census ACS 5-year ({meta["ppl_window"]}).</p>' if people_inner else "")).strip("\n")

    permits = "—"
    if r["permit_sf"] is not None or r["permit_mf"] is not None:
        permits = f"{(r['permit_sf'] or 0) + (r['permit_mf'] or 0):,} ({_num(r['permit_sf'])} single-family, {_num(r['permit_mf'])} multi-family)"
    housing_body = f"""<h3 class="cj-h" style="margin-top:0">Housing snapshot</h3>
      <div class="data-table-wrap">
        <table class="data-table">
          <tbody>
            <tr><td class="row-name">Median home value</td><td class="numeric">{_usd(r['home_value'])}</td></tr>
            <tr><td class="row-name">Median gross rent</td><td class="numeric">{_usd(r['rent'])}/mo</td></tr>
            <tr><td class="row-name">Homeownership rate</td><td class="numeric">{_pct(r['ownership'])}</td></tr>
            <tr><td class="row-name">Poverty rate</td><td class="numeric">{_pct(r['poverty'])}</td></tr>
            <tr><td class="row-name">Building permits, {meta['permit_year']}</td><td class="numeric">{permits}</td></tr>
          </tbody>
        </table>
      </div>
      <p class="source-note">Median values: Census ACS 5-year ({meta['acs_year']}). Permits: Census Building Permits Survey.</p>{hou_t["html"]}"""

    bench_take = ("Benchmarks", f"{name} vs. Georgia and the U.S.",
                  (f"{name} County is ahead of the state on {above} of the {compared} measures that can be compared directly."
                   if compared else "How the county stacks up against the state and the nation."))
    sections = [
        ("jobs", "Jobs", _section("jobs", _take_jobs(r, meta), jobs_body)),
        ("compare", f"{name} vs. Georgia", _section("compare", bench_take, bench_html)),
        ("income", "Income", _section("income", _take_income(r, meta), _unwrap(inc_b["panel"]))),
        ("economy", "Economy", _section("economy", _take_gdp(r, meta), _unwrap(render_gdp(r, meta)))),
        ("business", "Business", _section("business", _take_business(r, meta), _unwrap(biz["panel"]))),
        ("commuting", "Commuting", _section("commuting", _take_commute(r, meta), _unwrap(render_commute(r, meta)))),
        ("population", "Population", _section("population", _take_people(r, meta), people_body)),
        ("housing", "Housing", _section("housing", _take_housing(r, meta), housing_body)),
    ]
    nav = "\n    ".join(f'<a href="#{sid}">{label}</a>' for sid, label, html_ in sections if html_)
    body = "".join(html_ for _, _, html_ in sections)

    metro_btn = (f'<a class="cp-btn" href="/msa/{metro["slug"]}/">Part of the {metro["name"]} metro &rarr;</a>' if metro
                 else '<span class="cp-btn cp-btn--static">Non-metro Georgia</span>')
    prev_, next_ = r["prev"], r["next"]

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{name} County, Georgia — Population, Jobs, GDP & Housing | Georgia Economics</title>
<meta name="description" content="{name} County, Georgia at a glance: population {_num(r['pop_latest'])}, unemployment {_pct(r['ur_latest'])}, GDP per capita {_usd(r['gdp_pc'])}, median home value {_usd(r['home_value'])}. Live data from BLS, BEA, and Census.">
<meta name="viewport" content="width=device-width, initial-scale=1">
<!-- GEN:HEAD -->
<!-- /GEN:HEAD -->
<!-- County-profile layout and behaviour. Outside the GEN:HEAD markers so
     scripts/build_site.py keeps them; rules are scoped to body.county. -->
<link rel="stylesheet" href="/assets/county.css?v={ASSET_V}">
<script defer src="/assets/county.js?v={ASSET_V}"></script>
</head>
<body class="county" data-fips="{r['fips']}">

<!-- GEN:HEADER -->
<!-- /GEN:HEADER -->

<main>
  <section class="cp-title">
    <div class="cp-title__text">
      <h1>{name} County</h1>
      <p class="cp-summary">{_summary(r, meta)}</p>
      <div class="cp-actions">
        {metro_btn}
        <a class="cp-btn" href="/counties/compare/?a={slug}">Compare with another county</a>
        <a class="cp-btn cp-btn--solid" href="/counties/{slug}/data.csv" download="{slug}-county-georgia.csv">Download the data (CSV)</a>
      </div>
    </div>
    <div class="cp-title__map">
      <div class="cp-locator" id="cp-locator" aria-hidden="true"></div>
      <div class="cp-pager"><a href="/counties/{prev_['slug']}/" rel="prev">&larr; {prev_['name']}</a><a href="/counties/{next_['slug']}/" rel="next">{next_['name']} &rarr;</a></div>
    </div>
  </section>

  <section class="cp-kpis" aria-label="{name} County at a glance">
    {chr(10).join('    ' + k for k in kpis).strip()}
  </section>

  <nav class="cp-nav" aria-label="On this page">
    {nav}
  </nav>
{body}
  <p class="source-note cp-foot">Data as of: unemployment {_ym(meta['ur_label'])}; population {meta['pop_year']}; GDP {meta['gdp_year']}; Census ACS {meta['acs_year']}. Statewide context: <a href="/population/">Population</a> &middot; <a href="/labor/">Labor</a> &middot; <a href="/gdp/">GDP</a> &middot; <a href="/housing/">Housing</a>.</p>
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
      borderColor: GE.BRAND.navy, backgroundColor: 'rgba(247,148,30,0.14)',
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
  trend('jobs-trend', {json.dumps(jb["series"], separators=(",", ":")) if jb["series"] else "null"}, 'jobs');
  trend('pcpi-trend', {json.dumps(inc_b["series"], separators=(",", ":")) if inc_b["series"] else "null"}, '$');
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


# ---------- data behind /counties/compare/ ----------

# (key, label, format, higher_is_better) — format is read by assets/compare.js.
COMPARE_METRICS = [
    ("pop", "Population", "int", None), ("growth", "Population growth, 5 years", "spct", True),
    ("jobs", "Jobs", "int", None), ("jobs_yoy", "Jobs, change from a year ago", "spct", True),
    ("wage", "Average weekly wage", "usd", True), ("ur", "Unemployment rate", "pct", False),
    ("pcpi", "Per capita personal income", "usd", True), ("income", "Median household income", "usd", True),
    ("poverty", "Poverty rate", "pct", False), ("gdp_pc", "GDP per capita", "usd", True),
    ("gdp_bn", "GDP ($ billions)", "num2", None), ("home_value", "Median home value", "usd", None),
    ("rent", "Median gross rent", "usd", None), ("ownership", "Homeownership rate", "pct", None),
    ("bachelors", "Bachelor’s degree or higher", "pct", True), ("lfpr", "Labor force participation", "pct", True),
    ("median_age", "Median age", "num1", None), ("commute", "Average commute (minutes)", "num1", False),
    ("jobs_ratio", "Jobs per employed resident", "num2", None),
]


def compare_payload(recs: list[dict], meta: dict) -> dict:
    def vals(r):
        j = r.get("jobs") or {}
        q, a = (j.get("quarter") or {}), (r.get("ppl") or {})
        return {"pop": r.get("pop_latest"), "growth": r.get("growth_pct"), "jobs": q.get("jobs"), "jobs_yoy": q.get("yoy_pct"),
                "wage": q.get("wage"), "ur": r.get("ur_latest"), "pcpi": r.get("pcpi"), "income": r.get("income"),
                "poverty": r.get("poverty"), "gdp_pc": r.get("gdp_pc"), "gdp_bn": r.get("gdp_bn"),
                "home_value": r.get("home_value"), "rent": r.get("rent"), "ownership": r.get("ownership"),
                "bachelors": a.get("pct_bachelors_plus"), "lfpr": a.get("lfpr"), "median_age": a.get("median_age"),
                "commute": a.get("mean_commute_min"), "jobs_ratio": j.get("jobs_per_employed_resident")}
    ga_q = meta["jobs_ga"].get("quarter") or {}
    georgia = {"pop": meta.get("ga_pop"), "growth": meta.get("ga_growth"), "jobs": ga_q.get("jobs"), "jobs_yoy": ga_q.get("yoy_pct"),
               "wage": ga_q.get("wage"), "ur": meta.get("ga_ur"), "pcpi": meta["inc_bench"].get("georgia_pcpi"),
               "poverty": (round(meta["ga_poverty"], 1) if meta.get("ga_poverty") is not None else None),
               "gdp_pc": meta.get("ga_gdp_pc"), "bachelors": meta["ppl_ga"].get("pct_bachelors_plus"),
               "lfpr": meta["ppl_ga"].get("lfpr"), "median_age": meta["ppl_ga"].get("median_age"),
               "commute": meta["ppl_ga"].get("mean_commute_min")}
    keys = [m[0] for m in COMPARE_METRICS]
    return {
        "_note": "Per-county figures for /counties/compare/; generated by generate_county_pages.py. Each county's values follow the order of `metrics`.",
        "metrics": [{"key": k, "label": lab, "fmt": f, "better": b} for k, lab, f, b in COMPARE_METRICS],
        "georgia": [georgia.get(k) for k in keys],
        "counties": {r["slug"]: {"name": r["name"], "v": [vals(r).get(k) for k in keys]}
                     for r in sorted(recs, key=lambda x: x["slug"])},
    }


# ---------- county A–Z index (filled into /counties/) ----------

def render_county_index(recs: list[dict]) -> str:
    """Sortable table of all 159 counties for /counties/ (sorting and the filter
    box are wired up by assets/counties-index.js; data-v holds the raw value)."""
    def cell(v, text, cls="numeric"):
        return f'<td class="{cls}" data-v="{"" if v is None else v}">{text}</td>'
    rows = []
    for r in sorted(recs, key=lambda x: x["name"]):
        q = ((r.get("jobs") or {}).get("quarter") or {})
        g = r.get("growth_pct")
        metro = r["metro"]["name"] if r["metro"] else ""
        rows.append(
            f'<tr data-q="{r["name"].lower()} {metro.lower()}"><td class="row-name" data-v="{r["name"]}"><a href="/counties/{r["slug"]}/">{r["name"]}</a></td>'
            f'<td class="ci-metro" data-v="{metro or "~"}">{metro or "&mdash;"}</td>'
            + cell(r.get("pop_latest"), _num(r.get("pop_latest")))
            + cell(g, _spct(g), "numeric" + ("" if g is None else (" up" if g > 0 else " dn" if g < 0 else "")))
            + cell(q.get("jobs"), _num(q.get("jobs")))
            + cell(r.get("ur_latest"), _pct(r.get("ur_latest")))
            + cell(q.get("wage"), _usd(q.get("wage")))
            + cell(r.get("income"), _usd(r.get("income")))
            + cell(r.get("gdp_pc"), _usd(r.get("gdp_pc"))) + "</tr>")
    head = "".join(f'<th{" class=numeric" if n else ""} data-sort="{"num" if n else "text"}" aria-sort="none"><button type="button">{t}</button></th>'
                   for t, n in (("County", 0), ("Metro", 0), ("Population", 1), ("Pop. change", 1), ("Jobs", 1),
                                ("Unemployment", 1), ("Weekly wage", 1), ("Household income", 1), ("GDP per capita", 1)))
    return ('<div class="data-table-wrap">\n<table class="data-table ci-table" id="ci-table">\n<thead><tr>' + head + '</tr></thead>\n<tbody>\n'
            + "\n".join(rows) + '\n</tbody>\n</table>\n</div>\n'
            '<p class="source-note">Population and change: Census PEP. Jobs and weekly wage: BLS QCEW, by place of work. '
            'Unemployment: BLS LAUS. Household income: Census ACS. GDP per capita: BEA. Dates are on each county&rsquo;s profile.</p>')


def render_county_lead(recs: list[dict], meta: dict) -> str:
    """The generated sentence under the /counties/ title."""
    ur = sorted(((r["ur_latest"], r["name"]) for r in recs if r.get("ur_latest") is not None))
    grow = sum(1 for r in recs if (r.get("growth_pct") or 0) > 0)
    shrink = sum(1 for r in recs if (r.get("growth_pct") or 0) < 0)
    base = (meta["pop_year"] - 5) if meta.get("pop_year") else None
    parts = []
    if ur:
        parts.append(f"Unemployment runs from {_pct(ur[0][0])} in {ur[0][1]} to {_pct(ur[-1][0])} in {ur[-1][1]}.")
    if base:
        parts.append(f"{grow} counties have grown since {base} and {shrink} have shrunk.")
    text = " ".join(parts) or "All 159 Georgia counties on one map and in one table."
    return (f'    <p class="subtitle">{text}</p>\n'
            f'    <div class="latest">Unemployment as of <strong>{_ym(meta["ur_label"])}</strong> &middot; population <strong>{meta["pop_year"]}</strong> &middot; Census ACS <strong>{meta["acs_year"]}</strong></div>')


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
        buf = io.StringIO()
        csv.writer(buf, lineterminator="\n").writerows(csv_rows(r, meta))
        (out.parent / "data.csv").write_text(buf.getvalue())
    print(f"generate_county_pages: wrote {len(targets)} county page(s).")

    # Only refresh the index + lookup when generating the full set.
    if not argv:
        idx = {r["fips"]: {"slug": r["slug"], "name": r["name"],
                           "metro": (r["metro"]["slug"] if r["metro"] else None)} for r in recs}
        (DATA / "county_index.json").write_text(
            json.dumps({"_note": "fips -> county profile slug/name/metro; generated by generate_county_pages.py",
                        "counties": idx}, ensure_ascii=False, indent=1) + "\n")
        (DATA / "county_compare.json").write_text(
            json.dumps(compare_payload(recs, meta), ensure_ascii=False, separators=(",", ":")) + "\n")
        fill_region(COUNTIES_DIR / "index.html", "COUNTY_LEAD", render_county_lead(recs, meta))
        if fill_region(COUNTIES_DIR / "index.html", "COUNTY_INDEX", render_county_index(recs)):
            print("  filled GEN:COUNTY_INDEX on /counties/")
        else:
            print("  (no GEN:COUNTY_INDEX marker on /counties/ — skipped A–Z list)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
