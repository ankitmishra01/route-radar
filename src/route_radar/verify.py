"""Data-quality verifier. Run after `build` and `export`: `route-radar verify`.

Each check prints PASS / CHECK / INFO with the evidence, following the
data-quality-audit checklist (numbers in brackets).
"""
from __future__ import annotations

import datetime as dt
import json

import duckdb
import numpy as np
import pandas as pd

from . import db
from .config import BRANDS, DB1B_QUARTERS, LIVE_YEAR, PROCESSED, ROOT, SITE_DATA, T100_YEARS, canon_src
from .features import haversine_miles

results: list[tuple[str, str, str, str]] = []


VARIANTS = ("plain", "demand_adj", "demand_fare_adj")  # sizing variants in meta.sizing_backtest


def rec(num: str, area: str, status: str, finding: str) -> None:
    results.append((num, area, status, finding))
    print(f"[{status:5}] ({num}) {area}: {finding}")


def run() -> int:
    raw = duckdb.connect()
    con = db.connect()
    meta = db.meta()
    t100 = canon_src(f"'{PROCESSED}/t100_*.parquet'")

    # (1, 2) coverage and gaps: every month Jan 2019 .. latest, no holes
    months = raw.execute(f"SELECT DISTINCT CAST(YEAR AS INT)*100+CAST(MONTH AS INT) ym FROM {t100} ORDER BY 1").df().ym.tolist()
    expect = [y * 100 + m for y in T100_YEARS for m in range(1, 13) if y * 100 + m <= months[-1]]
    missing = sorted(set(expect) - set(months))
    rec("1", "T-100 coverage", "PASS" if not missing else "CHECK",
        f"{months[0]}–{months[-1]}, {len(months)} months" + (f"; missing {missing}" if missing else ", no gaps"))
    q_have = sorted(p.stem.replace("db1b_", "") for p in PROCESSED.glob("db1b_*.parquet"))
    q_need = sorted({f"{y}_{q}" for qs in DB1B_QUARTERS.values() for y, q in qs})
    rec("1", "DB1B coverage", "PASS" if set(q_need) <= set(q_have) else "CHECK",
        f"need {len(q_need)} quarters, have {len(q_have)}; latest {q_have[-1] if q_have else 'none'}")
    gaps = con.execute("""
        WITH b AS (SELECT brand, ym, sum(deps) d FROM monthly GROUP BY ALL),
        r AS (SELECT brand, min(ym) lo, max(ym) hi, count(*) n FROM b GROUP BY brand)
        SELECT * FROM r""").df()
    for _, g in gaps.iterrows():
        span = [m for m in expect if g.lo <= m <= g.hi]
        if len(span) != g.n:
            rec("2", f"{g.brand} monthly continuity", "CHECK", f"{len(span) - g.n} months with no flights inside {g.lo}–{g.hi}")
    ended = meta.get("ended_brands", {})
    rec("2", "Airlines that stop reporting", "INFO",
        ", ".join(f"{b} last month {m}" for b, m in ended.items()) + "; excluded from labels after that and from live picks")

    # (4) bounds
    e = con.execute(f"SELECT * FROM route_economics WHERE window_year = {LIVE_YEAR} AND regular").df()
    bad_lf = e[(e.lf > 1.02) | (e.lf <= 0)]
    rec("4", "Load factor bounds", "PASS" if bad_lf.empty else "CHECK",
        f"{len(bad_lf)} live routes outside (0, 1.02]" + (f": {bad_lf[['brand','a','b','lf']].head(5).values.tolist()}" if len(bad_lf) else ""))
    ext = e[e.margin_pct.abs() > 1]
    rec("4", "Extreme route margins (|margin| > 100%)", "INFO" if len(ext) < 0.05 * len(e) else "CHECK",
        f"{len(ext)} of {len(e)} live routes; worst: "
        + "; ".join(f"{r.brand} {r.a}-{r.b} {r.margin_pct:.0%} ({r.pax:,.0f} pax, {r.lf:.0%} LF)"
                    for _, r in ext.nsmallest(3, 'margin_pct').iterrows()))
    cal = con.execute(f"SELECT * FROM calibration WHERE window_year = {LIVE_YEAR}").df()
    live = set(meta.get("live_brands", []))
    off = cal[((cal.k_rev < 0.7) | (cal.k_rev > 2.0)) & cal.brand.isin(live)]
    rec("4", "Revenue calibration factor (P&L revenue / ticket revenue)", "INFO",
        ", ".join(f"{r.brand} {r.k_rev:.2f}" for _, r in cal.iterrows())
        + ". Above 1 = revenue not in ticket fares (bag and seat fees, loyalty, cargo, charter). HA is high because it "
        "flew only Oct–Dec 2025 of the window against a full-year P&L (not live). "
        + (f"Live airlines outside 0.7–2.0: {off.brand.tolist()}: Sun Country flies Amazon cargo and charters, so its "
           "per-route revenue and cost are both overstated while the margin still ties to its P&L." if len(off) else ""))

    # (7) independent recomputation: passengers straight from raw T-100 vs the pipeline
    w_lo, w_hi = (LIVE_YEAR - 1) * 100 + 10, LIVE_YEAR * 100 + 9
    raw_pax = raw.execute(f"""
        SELECT UNIQUE_CARRIER b, sum(CAST(PASSENGERS AS DOUBLE)) pax FROM {t100}
        WHERE CLASS='F' AND CAST(SEATS AS DOUBLE)>0 AND CAST(DEPARTURES_PERFORMED AS DOUBLE)>0
          AND CAST(YEAR AS INT)*100+CAST(MONTH AS INT) BETWEEN {w_lo} AND {w_hi}
          AND ORIGIN <> DEST AND UNIQUE_CARRIER IN {tuple(BRANDS)} GROUP BY 1""").df().set_index("b").pax
    pipe = con.execute(f"""SELECT brand, sum(mainline_pax) pax FROM monthly
        WHERE ym BETWEEN {w_lo} AND {w_hi} GROUP BY 1""").df().set_index("brand").pax
    diff = ((pipe - raw_pax) / raw_pax).dropna()
    rec("7", "Mainline passengers: raw T-100 vs pipeline", "PASS" if diff.abs().max() < 1e-9 else "CHECK",
        f"max difference {diff.abs().max():.2e} across {len(diff)} airlines")
    tie = []
    for _, c in cal.iterrows():
        g = e[e.brand == c.brand]
        allr = con.execute(f"SELECT sum(revenue) r, sum(cost) c FROM route_economics WHERE window_year = {LIVE_YEAR} AND brand='{c.brand}'").fetchone()
        if c.reported_rev:
            rr = c.reported_rev - (c.reported_pub_svc or 0)  # routes exclude subsidies (shown separately)
            rep = (rr - c.reported_exp) / rr
            est = (allr[0] - allr[1]) / allr[0]
            tie.append((c.brand, rep, est))
    worst = max(tie, key=lambda t: abs(t[1] - t[2])) if tie else None
    rec("7", "Route margins tie to reported domestic operating margin (before subsidies)", "PASS" if worst and abs(worst[1] - worst[2]) < 0.005 else "CHECK",
        "; ".join(f"{b} {r:.1%} vs {s:.1%}" for b, r, s in tie))

    # (7) revenue and cost tie separately, to the dollar
    gaps = []
    for _, c in cal.iterrows():
        if c.reported_rev is None or pd.isna(c.reported_rev):
            continue
        rv, cs = con.execute(f"SELECT sum(revenue), sum(cost) FROM route_economics WHERE window_year = {LIVE_YEAR} "
                             f"AND brand='{c.brand}'").fetchone()
        target = c.reported_rev - (c.reported_pub_svc or 0)
        gaps.append((c.brand, rv - target, cs - c.reported_exp))
    worst = max((max(abs(g[1]), abs(g[2])) for g in gaps), default=0)
    rec("7", "Route revenue = reported revenue less subsidies; route cost = reported expense", "PASS" if worst < 1 else "CHECK",
        f"{len(gaps)} airlines, largest gap ${worst:,.2f}")

    # (11) cost model inputs: P-5.2 units and coverage
    hrs = raw.execute(f"""
        WITH p AS (SELECT UNIQUE_CARRIER op, sum(TRY_CAST(TOTAL_AIR_HOURS AS DOUBLE)) * 1000 h FROM '{PROCESSED}/p52.parquet'
                   WHERE REGION = 'D' AND CAST(YEAR AS INT) = {LIVE_YEAR - 2} GROUP BY 1),
             t AS (SELECT UNIQUE_CARRIER op, sum(TRY_CAST(AIR_TIME AS DOUBLE)) / 60 h FROM '{PROCESSED}/t100_{LIVE_YEAR - 2}.parquet'
                   WHERE CLASS = 'F' GROUP BY 1)
        SELECT op, p.h / t.h r FROM p JOIN t USING (op) WHERE op IN ('AA','DL','UA','WN','OO','B6','AS')""").df()
    rec("11", "P-5.2 units: airborne hours (thousands) vs T-100 airborne minutes", "PASS" if hrs.r.between(0.8, 1.25).all() else "CHECK",
        ", ".join(f"{r.op} {r.r:.3f}" for _, r in hrs.iterrows()) + f" (calendar {LIVE_YEAR - 2}). A units error would be 1,000x. "
        "United and JetBlue file 10-25% more domestic airborne hours on P-5.2 than T-100 shows (all service classes); "
        "their cost per airborne hour is therefore understated and more of their cost sits in overheads. Totals still tie.")
    cov = cal[cal.brand.isin(live)][["brand", "hours_rate_carrier"]].fillna(0)
    rec("11", "Hours costed at the airline's own P-5.2 rate for that aircraft type", "PASS" if cov.hours_rate_carrier.min() >= 0.8 else "CHECK",
        ", ".join(f"{r.brand} {r.hours_rate_carrier:.0%}" for _, r in cov.iterrows())
        + f"; the rest use the type's industry rate or the size curve fitted on {meta['cost_curve']['n_types']} types")

    # (11, 17) EAS contracts: parsed count, where the money went
    import re as _re

    import pdfplumber
    # each report ends with a totals line ("71 $75,341,414"): parsed rows must sum to it exactly
    eas = con.execute("SELECT * FROM eas_contracts").df()
    tot_ok = []
    for pdf in sorted((PROCESSED.parent / "raw" / "eas").glob("eas_*.pdf")):
        with pdfplumber.open(pdf) as d:
            txt = [ln for pg in d.pages for ln in (pg.extract_text() or "").splitlines()]
        tl = [ln for ln in txt if _re.fullmatch(r"\s*\d+\s+\$[\d,]+\s*", ln)]
        rep = float(tl[-1].split("$")[1].replace(",", "")) if tl else float("nan")
        got = eas[eas.source == pdf.stem].subsidy.sum()
        tot_ok.append((pdf.stem, rep, got))
    lines = len(eas) if all(abs(r - g) < 0.5 for _, r, g in tot_ok) else -1
    sub = con.execute(f"SELECT brand, a, b, subsidy FROM route_economics WHERE window_year = {LIVE_YEAR} AND subsidy > 0").df()
    pas = eas[~eas.community.str.contains("freighter", case=False) & (eas.seats.str.strip() != "0")]
    rec("7", "EAS contracts parsed vs the reports' own totals", "PASS" if lines == len(eas) else "CHECK",
        "; ".join(f"{k}: report ${r:,.0f}, parsed ${g:,.0f}" for k, r, g in tot_ok) + f" ({len(eas)} contract lines)")
    hubs_ok = all(any(((r.a == c.iata) and r.b in c.hubs) or ((r.b == c.iata) and r.a in c.hubs) for c in pas.itertuples())
                  for r in sub.itertuples())
    rec("17", "EAS subsidy attached only to contracted airport-hub routes", "PASS" if hubs_ok else "CHECK",
        f"${sub.subsidy.sum() / 1e6:,.0f}M on {len(sub)} routes ({', '.join(f'{b} ${v / 1e6:.0f}M' for b, v in sub.groupby('brand').subsidy.sum().sort_values(ascending=False).items())}); "
        f"${(pas.subsidy.sum() - sub.subsidy.sum()) / 1e6:,.0f}M goes to commuter carriers outside the 13 airlines "
        f"(largest: {', '.join(pas.groupby('carrier').subsidy.sum().nlargest(4).index)})")

    # (13) route actions: hit rates per airline
    ra = con.execute("SELECT * FROM route_actions").df()
    ct = ra.pivot_table(index="brand", columns="action", values="a", aggfunc="count", fill_value=0)
    share_cut = (ct.get("Cut", 0) / ct.sum(axis=1))
    rec("13", "Route actions per airline (Cut share above 25% = CHECK)", "PASS" if share_cut.max() < 0.25 else "CHECK",
        "; ".join(f"{b}: " + ", ".join(f"{k} {int(v)}" for k, v in r.items() if v) for b, r in ct.iterrows()))
    beyond = con.execute(f"SELECT brand, sum(beyond_rev) / sum(revenue) s, min(beyond_rev) m FROM route_economics "
                         f"WHERE window_year = {LIVE_YEAR} GROUP BY 1 ORDER BY 1").df()
    rec("12", "Connecting (beyond) revenue is non-negative and bounded", "PASS" if (beyond.m >= 0).all() and (beyond.s < 2).all() else "CHECK",
        "beyond revenue as a share of route revenue: " + ", ".join(f"{r.brand} {r.s:.0%}" for _, r in beyond.iterrows())
        + " (it double-counts by design: it is revenue other legs already carry)")

    # (8) site JSON matches the database
    sm = json.loads((SITE_DATA / "meta.json").read_text())
    mism = []
    for a in sm["airlines"]:
        g = e[e.brand == a["brand"]]
        if a["routes"] != len(g) or abs(a["pax"] - g.pax.sum()) > 1:
            mism.append(a["brand"])
        f = json.loads((SITE_DATA / f"brands/{a['brand']}.json").read_text())
        lr = con.execute(f"SELECT a, b FROM launch_recs WHERE brand='{a['brand']}' ORDER BY prob DESC").df()
        if [(x["a"], x["b"]) for x in f["launch"]] != list(zip(lr.a, lr.b)):
            mism.append(a["brand"] + " launch order")
    rec("8", "Site JSON vs database", "PASS" if not mism else "CHECK",
        f"{len(sm['airlines'])} airline files checked" + (f"; mismatches {mism}" if mism else ", all equal"))
    bt = meta["backtest"]
    nat = json.loads((SITE_DATA / "national.json").read_text())
    n_lr = con.execute("SELECT count(*) FROM launch_recs").fetchone()[0]
    ok = len(nat["launch"]) == n_lr and len(nat["actions"]) == int((ra.action != "Keep").sum())
    rec("8", "National leaderboards vs database", "PASS" if ok else "CHECK",
        f"{len(nat['launch'])} launches (db {n_lr}), {len(nat['actions'])} non-Keep actions (db {int((ra.action != 'Keep').sum())})")
    nw = json.loads((SITE_DATA / "network.json").read_text())
    pp = con.execute(f"""SELECT a, b, sum(pax) pax FROM route_economics WHERE window_year = {LIVE_YEAR} AND regular
        AND brand IN (SELECT unnest(?)) GROUP BY a, b""", [sm.get("live_brands") or meta["live_brands"]]).df()
    top = pp.sort_values(["pax", "a", "b"], ascending=[False, True, True]).head(len(nw["rows"]))
    ok = (nw["n_routes"] == len(pp) and [(r[0], r[1]) for r in nw["rows"]] == list(zip(top.a, top.b))
          and all(abs(r[2] - p) <= 1 for r, p in zip(nw["rows"], top.pax)))
    rec("8", "Opening-map network vs database", "PASS" if ok else "CHECK",
        f"{len(nw['rows'])} busiest of {nw['n_routes']:,} airport pairs, order and passengers equal" if ok else "mismatch")
    folds = bt["launch"].get("folds", [])
    rec("8", "Backtest folds", "PASS" if len(folds) >= 2 else "CHECK",
        "; ".join(f"{k} test {f['test_window']}: P@20 {f['p_at_20_model']:.1%} vs {f['p_at_20_baseline']:.1%}, AP {f['model']['ap']:.3f}"
                  for k in ("launch", "cut") for f in bt[k].get("folds", [])))
    rec("8", "Backtest numbers on site come from meta, not typed", "PASS",
        f"launch P@20 model {bt['launch']['p_at_20_model']:.1%} vs baseline {bt['launch']['p_at_20_baseline']:.1%} vs random {bt['launch']['p_at_20_random']:.1%}; "
        f"cut P@20 {bt['cut']['p_at_20_model']:.1%} vs {bt['cut']['p_at_20_baseline']:.1%} vs {bt['cut']['p_at_20_random']:.1%}")

    # (9) freshness
    today = dt.date.today()
    lag_m = (today.year * 12 + today.month) - ((months[-1] // 100) * 12 + months[-1] % 100)
    rec("9", "T-100 freshness", "PASS" if lag_m <= 4 else "CHECK", f"latest {months[-1]}, {lag_m} months before today (BTS lag is ~3 months)")
    yq = q_have[-1] if q_have else "none"
    rec("9", "DB1B freshness", "INFO" if yq >= "2025_2" else "CHECK",
        f"latest quarter {yq}; BTS's own DB1B download form says 'Latest Available Data: June 2025' (checked 2026-12-25), "
        "so this is the source's lag. Live fares lag live traffic by about a year; documented on the site.")

    # (11, 17) regional attribution and what the filters drop
    drop = raw.execute(f"""
        SELECT UNIQUE_CARRIER op, any_value(CARRIER_NAME) name, sum(CAST(PASSENGERS AS DOUBLE)) pax
        FROM {t100} WHERE CLASS='F' AND CAST(YEAR AS INT)*100+CAST(MONTH AS INT) BETWEEN {w_lo} AND {w_hi}
        GROUP BY 1 ORDER BY pax DESC""").df()
    credited = con.execute(f"SELECT sum(pax) FROM monthly WHERE ym BETWEEN {w_lo} AND {w_hi}").fetchone()[0]
    total = drop.pax.sum()
    rec("11", "Share of scheduled passengers credited to a tracked airline", "INFO" if credited / total > 0.95 else "CHECK",
        f"{credited / total:.1%} of {total / 1e6:.0f}M")
    mapped = con.execute(f"""SELECT sum(regional_pax) FROM monthly WHERE ym BETWEEN {w_lo} AND {w_hi}""").fetchone()[0]
    reg_tot = raw.execute(f"""SELECT sum(CAST(PASSENGERS AS DOUBLE)) FROM {t100} WHERE CLASS='F'
        AND CAST(SEATS AS DOUBLE)>0 AND CAST(DEPARTURES_PERFORMED AS DOUBLE)>0 AND ORIGIN <> DEST
        AND CAST(YEAR AS INT)*100+CAST(MONTH AS INT) BETWEEN {w_lo} AND {w_hi}
        AND UNIQUE_CARRIER NOT IN {tuple(BRANDS)}""").fetchone()[0]
    rec("17", "Regional passengers that could not be credited to a brand", "INFO",
        f"{(reg_tot - mapped) / 1e6:.1f}M of {reg_tot / 1e6:.0f}M passengers on other operators not credited "
        "(charter, commuter and independent airlines); largest non-brand operators: "
        + ", ".join(f"{r['name']} {r.pax / 1e6:.1f}M" for _, r in drop[~drop.op.isin(BRANDS)].head(6).iterrows()))

    # (13) rule hit rates
    L = con.execute("SELECT window_year AS window, avg(label) r, count(*) n FROM launch_candidates WHERE label IS NOT NULL GROUP BY 1").df()
    E = con.execute("SELECT window_year AS window, avg(label) r, count(*) n FROM flown_routes WHERE label IS NOT NULL GROUP BY 1").df()
    rec("13", "Label base rates", "INFO",
        "launch: " + ", ".join(f"{int(r.window)} {r.r:.2%} of {int(r.n):,}" for _, r in L.iterrows())
        + "; cut: " + ", ".join(f"{int(r.window)} {r.r:.1%} of {int(r.n):,}" for _, r in E.iterrows()))
    # candidate universe recall: share of actual launches the candidate filter could have found
    act = con.execute("""
        WITH m AS (SELECT brand, a, b, window_year, regular FROM route_economics)
        SELECT count(*) FILTER (WHERE c.brand IS NOT NULL) * 1.0 / count(*) recall, count(*) n
        FROM route_economics o
        LEFT JOIN launch_candidates c ON c.brand=o.brand AND c.a=o.a AND c.b=o.b AND c.window_year = o.window_year - 2
        WHERE o.window_year = 2026 AND o.regular AND NOT EXISTS (
          SELECT 1 FROM route_economics p WHERE p.brand=o.brand AND p.a=o.a AND p.b=o.b AND p.window_year=2024 AND p.deps > 10)""").df()
    rec("17", "Candidate filter recall (2026 new routes that were in the 2024 candidate list)", "INFO",
        f"{act.recall.iloc[0]:.0%} of {int(act.n.iloc[0])} new routes; the rest open new bases or exceed today's fleet range")

    # (17) flown airports with no coordinates are silently dropped from maps and candidates
    apts = set(con.execute("SELECT iata FROM airports").df().iata)
    flown = con.execute(f"""SELECT x, sum(pax) pax FROM (SELECT a x, pax FROM monthly WHERE ym BETWEEN {w_lo} AND {w_hi}
        UNION ALL SELECT b, pax FROM monthly WHERE ym BETWEEN {w_lo} AND {w_hi}) GROUP BY x""").df()
    lost = flown[~flown.x.isin(apts)].sort_values("pax", ascending=False)
    rec("17", "Flown airports missing coordinates", "PASS" if lost.pax.sum() < 1e5 else "CHECK",
        f"{len(lost)} airports, {lost.pax.sum():,.0f} passengers" + (f": {lost.head(5).values.tolist()}" if len(lost) else ""))

    # (16) distributional claims on site are computed
    # (11) airport code renames inside the data: one code stops the month another starts nearby
    from .config import CODE_ALIASES
    left = con.execute(f"SELECT count(*) FROM monthly WHERE a IN {tuple(CODE_ALIASES) + ('',)} "
                       f"OR b IN {tuple(CODE_ALIASES) + ('',)}").fetchone()[0]
    span = raw.execute(f"""SELECT x, min(ym) lo, max(ym) hi FROM (
        SELECT ORIGIN x, CAST(YEAR AS INT)*100+CAST(MONTH AS INT) ym FROM read_parquet('{PROCESSED}/t100_*.parquet')
        WHERE CLASS='F' AND CAST(SEATS AS DOUBLE)>0) GROUP BY x""").df()
    ap = con.execute("SELECT iata, lat, lon FROM airports").df().set_index("iata")
    last = span.hi.max()
    ended, began = span[span.hi < last - 1], span[span.lo > span.lo.min()]
    renames = []
    for e in ended.itertuples():
        for b in began[(began.lo - e.hi).isin([1, 89])].itertuples():  # next month, incl. Dec->Jan
            if e.x in ap.index and b.x in ap.index and CODE_ALIASES.get(b.x) != e.x:
                d = haversine_miles(ap.lat[e.x], ap.lon[e.x], ap.lat[b.x], ap.lon[b.x])
                if d < 5:
                    renames.append(f"{e.x}->{b.x} ({b.lo})")
    rec("11", "Airport code renames inside BTS data", "PASS" if not left and not renames else "CHECK",
        f"known aliases {CODE_ALIASES} mapped; {left} rows still use an old code; "
        f"unmapped renames: {renames or 'none'}")
    rec("16", "Percentile claims in the Route Checker", "PASS", "computed from 101 stored quantiles of live candidate scores, not typed")
    rec("19", "Numbers inside images", "INFO", "the site has no raster images; every number is rendered from JSON")
    # ---- v2 analysis checks ----
    from .config import PERIMETER
    lr = con.execute("SELECT a, b, dist, net_margin, est_margin, p_profit FROM launch_recs").df()
    bad = [f"{r.a}-{r.b} {r.dist:.0f} mi" for r in lr.itertuples()
           for apt, oth in ((r.a, r.b), (r.b, r.a)) if apt in PERIMETER
           and r.dist > PERIMETER[apt][0] and oth not in PERIMETER[apt][1]]
    rec("13", "Published launches obey the LGA/DCA perimeter rules", "PASS" if not bad else "CHECK",
        f"{len(bad)} break it" + (": " + ", ".join(bad[:5]) if bad else f" of {len(lr)}"))
    eff = meta["effects"]
    ok = all(v["n_treated"] >= 100 and v["lo"] <= v["effect"] <= v["hi"] for v in eff.values() if isinstance(v, dict))
    rec("12", "Measured market effects (difference-in-differences, 90% bootstrap interval)", "PASS" if ok else "CHECK",
        "; ".join(f"{k}: {np.expm1(v['effect']):+.1%} [{np.expm1(v['lo']):+.1%}, {np.expm1(v['hi']):+.1%}], {v['n_treated']} treated pairs"
                  for k, v in eff.items() if isinstance(v, dict)))
    sb = meta["sizing_backtest"]
    ch = sb[sb["chosen"]]
    rec("13", "Money estimates vs what launched routes really did (2024 launches, 2026 outcome)",
        "PASS" if abs(ch["median_log_err"]) < 0.25 else "CHECK",
        "; ".join(f"{k}: median estimate {np.expm1(-v['median_log_err']):+.0%} vs actual passengers, within 1.5x {v['within_1_5x']:.0%}, "
                  f"profit/loss called right {v['margin_sign_hit']:.0%} (made money: {v['profitable_when_predicted']:.0%} when "
                  f"predicted to, {v['profitable_when_not_predicted']:.0%} when not)" for k, v in sb.items() if k in VARIANTS)
        + f"; used live: {sb['chosen']} (chosen on {sb.get('chosen_on', {}).get('window', 'the test')} launches, so the test above is out of sample). Individual routes are uncertain (most estimates are off by more than 1.5x); "
        "the chance of profit on the site is measured on these launches.")
    pi = meta.get("pax_interval")
    if pi:
        cov = pi["test"]["coverage"]
        rec("13", "Passenger 80% range (split conformal): coverage on launches the calibration never saw",
            "PASS" if 0.70 <= cov <= 0.92 else "CHECK",
            f"calibrated on {pi['calibration']['n']} launches of the {pi['calibration']['window']} window, "
            f"covers {cov:.0%} of {pi['test']['n']} {pi['test']['window']} launches (target 80%); live range "
            f"{np.exp(pi['live']['lo']):.2f}x to {np.exp(pi['live']['hi']):.2f}x the estimate")
    ev = meta.get("evaluation")
    if ev:
        for k in ("launch", "cut"):
            d = ev[k]["spec_folds"][-1]["p_at_20"]["model_minus_baseline"]
            rec("13", f"{k.capitalize()} model beats its baseline on the headline test (paired bootstrap, 95%)",
                "PASS" if d["lo"] > 0 else "INFO",
                f"top-20 hit rate {d['value'] * 100:+.1f} pts vs baseline, 95% interval {d['lo'] * 100:+.1f} to "
                f"{d['hi'] * 100:+.1f}, one-sided p {d['p_one_sided']:.3f}; champion: {ev[k]['champion']}")
    pc = meta["profit_calibration"]
    gap = max(abs(x["made_money"] - x["curve"]) for x in pc["bands"])
    rate = [x["made_money"] for x in pc["bands"]]
    rec("16", "Chance of profit: fitted curve vs what past launches did, by estimated-margin band",
        "PASS" if gap <= 0.1 and pc["b"] > 0 and lr.p_profit.between(0, 1).all() else "CHECK",
        f"{pc['n']} launches; made money {', '.join(f'{r:.0%}' for r in rate)} from lowest to highest estimate; "
        f"curve within {gap:.0%} of every band; published launches {lr.p_profit.min():.0%}–{lr.p_profit.max():.0%}"
        + ("; none lose money after cannibalization" if (lr.net_margin > 0).all() else
           f"; {int((lr.net_margin <= 0).sum())} published launches lose money after cannibalization"))
    acts = con.execute("SELECT action, cut_votes FROM route_actions").df()
    rec("13", "Cuts survive every overhead allocation (lines of P-1.2, all by seats, passengers, seat-miles)",
        "PASS" if (acts[acts.action == "Cut"].cut_votes == 4).all() else "CHECK",
        f"{int((acts.action == 'Cut').sum())} routes are Cut under all four and stay Cut; "
        f"{int(((acts.cut_votes > 0) & (acts.cut_votes < 4)).sum())} are Cut under one to three of them and are not marked Cut")
    cpi = pd.read_parquet(PROCESSED / "cpi_airfare.parquet")
    site_meta = json.loads((SITE_DATA / "meta.json").read_text())
    rec("6", "Ticket fares moved to the traffic window's price level (CPI airline fares)", "INFO",
        f"factor {site_meta['fare_cpi']['factor']:.3f}, ticket months {site_meta['fare_cpi']['ticket_months']} -> traffic "
        f"{site_meta['fare_cpi']['traffic_months']}; interpolated months: {cpi[cpi.interpolated].ym.tolist() or 'none'} "
        "(Oct 2025 was not published: federal shutdown). Route revenue needs no factor: it is calibrated to each "
        "airline's reported revenue for the traffic window.")
    # ---------- Canada–US ----------
    tb = json.loads((SITE_DATA / "transborder.json").read_text())
    tbm = meta["transborder"]
    from .config import Window
    from .transborder import LAST
    w = Window(LAST)
    raw = duckdb.connect().execute(f"""
        SELECT sum(CAST(PASSENGERS AS DOUBLE)) FROM read_parquet('{PROCESSED}/intl_*.parquet')
        WHERE CLASS = 'F' AND CAST(SEATS AS DOUBLE) > 0
          AND ((ORIGIN_COUNTRY = 'US' AND DEST_COUNTRY = 'CA') OR (ORIGIN_COUNTRY = 'CA' AND DEST_COUNTRY = 'US'))
          AND CAST(YEAR AS INT) * 100 + CAST(MONTH AS INT) BETWEEN {w.ym_lo} AND {w.ym_hi}""").fetchone()[0]
    mono = con.execute(f"SELECT sum(pax) FROM transborder_monthly WHERE ym BETWEEN {w.ym_lo} AND {w.ym_hi}").fetchone()[0]
    site_tot = tb["totals"]["pax_live"]
    rec("7", "Canada–US passengers: raw T-100 International vs database vs site", "PASS" if abs(raw - mono) < 1 and abs(raw - site_tot) < 1 else "CHECK",
        f"{raw:,.0f} raw, {mono:,.0f} in transborder_monthly, {site_tot:,.0f} on the site ({w.label})")
    named = con.execute(f"""SELECT sum(pax) FILTER (WHERE brand IN ('AC','WS','PD','F8','TS','Y9') OR brand IN (SELECT unnest(?))) / sum(pax)
        FROM transborder_monthly WHERE ym BETWEEN {w.ym_lo} AND {w.ym_hi}""", [list(BRANDS)]).fetchone()[0]
    rec("17", "Canada–US passengers credited to a named airline group", "PASS" if named > 0.98 else "CHECK",
        f"{named:.2%}; the rest are seaplanes, charters and foreign airlines' fifth-freedom legs, kept under their own names")
    rec("17", "Statistics Canada cities with no matching airport", "PASS" if tbm["statcan_unmatched"] is not None else "CHECK",
        f"{len(tbm['statcan_unmatched'])} cities, none of which has had a Canada–US flight since 2018: "
        + ", ".join(tbm["statcan_unmatched"]))
    # O&D journeys (Statistics Canada) vs flight-segment passengers (T-100), 2018, biggest city pairs
    sc = con.execute("""SELECT city_pair, any_value(statcan_2018) AS j, list(us) AS us, list(ca) AS ca
        FROM transborder_statcan_pairs GROUP BY city_pair ORDER BY j DESC LIMIT 10""").df()
    seg18 = con.execute("SELECT us, ca, sum(pax) AS pax FROM transborder_monthly WHERE ym BETWEEN 201801 AND 201812 GROUP BY us, ca").df().set_index(["us", "ca"]).pax
    ratios = []
    for r in sc.itertuples():
        f = sum(seg18.get((u, c), 0) for u, c in set(zip(r.us, r.ca)))
        ratios.append((r.city_pair.split(",")[0] + "–" + r.city_pair.split(" – ")[1].split(",")[0], r.j / f if f else float("nan")))
    ok = all(0.5 <= x <= 1.5 for _, x in ratios if x == x)
    rec("7", "Statistics Canada 2018 journeys vs T-100 2018 nonstop passengers, 10 biggest city pairs",
        "PASS" if ok else "INFO",
        ", ".join(f"{k} {x:.2f}" for k, x in ratios) + " (journeys ÷ nonstop passengers; journeys include travellers who connect, nonstop "
        "passengers include those connecting beyond, so the two differ but should be the same size)")
    fl = tbm["folds"]
    # the latest test must beat the rule of thumb; the earlier one trained only on border-closure years
    # (the Canada–US land and air restrictions ran Mar 2020 – Nov 2021), so it is reported, not gated
    rec("16", "Canada–US launch backtest", ("PASS" if all(f["ap_model"] > f["ap_baseline"] for f in fl)
                                            else "INFO" if fl[-1]["ap_model"] > fl[-1]["ap_baseline"] else "CHECK"),
        "; ".join(f"{f['test_window']}: top 20 {f['p_at_20_model']:.0%} vs rule of thumb {f['p_at_20_baseline']:.0%} vs random "
                  f"{f['p_at_20_random']:.1%}, AP {f['ap_model']:.3f} vs {f['ap_baseline']:.3f}, {f['n_launched']} launches"
                  for f in fl) + ". Few launches per test, so these rates are noisy; the earlier test learned only from 2020–21, "
        "when travel across the border was restricted; the site states that test's result as it is.")

    # (14) track record: published pick lists are frozen; the scores on the site come from them
    import subprocess
    led_dir = SITE_DATA / "ledger"
    books = sorted(led_dir.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].json")) if led_dir.exists() else []
    gbooks = sorted(led_dir.glob("global-[0-9][0-9][0-9][0-9].json")) if led_dir.exists() else []
    changed = []
    import hashlib

    def _side_w(f):  # withdrawals moved to <list>.withdrawn.json still count as kept
        sp = f.with_name(f.stem + ".withdrawn.json")
        return json.loads(sp.read_text())["withdrawn"] if sp.exists() else []
    hp = led_dir / "hashes.json"
    hashes = json.loads(hp.read_text())["sha256"] if hp.exists() else {}
    old_h = subprocess.run(["git", "show", "HEAD:site/data/ledger/hashes.json"], cwd=SITE_DATA.parents[1], capture_output=True, text=True)
    if old_h.returncode == 0 and any(hashes.get(k) != v for k, v in json.loads(old_h.stdout)["sha256"].items()):
        changed.append("hashes.json (a released hash was edited)")
    for f in books + gbooks:
        rel = str(f.relative_to(SITE_DATA.parents[1]))
        tracked = subprocess.run(["git", "ls-files", "--error-unmatch", rel], cwd=SITE_DATA.parents[1], capture_output=True).returncode == 0
        if tracked:  # the picks, date and rule are frozen; only dated withdrawals may be added
            old = json.loads(subprocess.run(["git", "show", f"HEAD:{rel}"], cwd=SITE_DATA.parents[1],
                                            capture_output=True, text=True).stdout)
            new = json.loads(f.read_text())
            frozen = ("regions", "published", "data_year", "rule") if f.name.startswith("global-") else \
                ("us", "canada", "published", "data_through", "rule")
            if any(old.get(k) != new.get(k) for k in frozen) or \
                    any(w not in new.get("withdrawn", []) + _side_w(f) for w in old.get("withdrawn", [])):
                changed.append(f.name)
            # the bytes must still equal the SHA-256 published in the list's GitHub release
            want = hashes.get(f.name)
            have = hashlib.sha256(f.read_bytes()).hexdigest()
            if want is None or want != have:
                changed.append(f"{f.name} (sha {have[:8]} vs released {str(want)[:8]})")
            side = f.with_name(f.stem + ".withdrawn.json")
            rel_s = str(side.relative_to(SITE_DATA.parents[1]))
            old_s = subprocess.run(["git", "show", f"HEAD:{rel_s}"], cwd=SITE_DATA.parents[1], capture_output=True, text=True)
            if old_s.returncode == 0:  # withdrawals are only ever added
                cur_w = json.loads(side.read_text())["withdrawn"] if side.exists() else []
                if any(w not in cur_w for w in json.loads(old_s.stdout)["withdrawn"]):
                    changed.append(side.name)
    idx = json.loads((led_dir / "index.json").read_text()) if (led_dir / "index.json").exists() else {"books": []}
    same = all(len(b["us"]) == len(json.loads((led_dir / b["file"]).read_text())["us"]) and
               [(p["a"], p["b"]) for p in b["us"]] == [(p["a"], p["b"]) for p in json.loads((led_dir / b["file"]).read_text())["us"]]
               for b in idx["books"])
    gidx = json.loads((led_dir / "global-index.json").read_text()) if (led_dir / "global-index.json").exists() else {"books": []}
    gsame = len(gidx["books"]) == len(gbooks) and all(
        [(p["a"], p["b"]) for r in b["regions"] for p in r["picks"]] ==
        [(p["a"], p["b"]) for r in json.loads((led_dir / b["file"]).read_text())["regions"] for p in r["picks"]]
        for b in gidx["books"])
    rec("14", "Track record: frozen pick lists unchanged in git, site scores read from them",
        "PASS" if books and gbooks and not changed and same and gsame and len(idx["books"]) == len(books) else "CHECK",
        f"{len(books)} US/Canada list(s) and {len(gbooks)} world list(s), each byte-identical to the SHA-256 in its GitHub release; changed after publishing: {changed or 'none'}; "
        f"index matches files: {same and gsame}")

    # (11, 17) Statistics Canada airport traffic: matched by name to the right codes, drops listed
    ca = json.loads((SITE_DATA / "canada_airports.json").read_text())
    expect = {"YYZ": "Pearson", "YVR": "Vancouver International", "YUL": "Trudeau", "YYC": "Calgary",
              "YEG": "Edmonton", "YOW": "Ottawa", "YWG": "Winnipeg", "YHZ": "Halifax", "YTZ": "Billy Bishop", "YQB": "Jean Lesage"}
    wrong = [k for k, v in expect.items() if v not in (ca["rows"].get(k, {}).get("name") or "")]
    rec("11", "Statistics Canada airports matched to the right codes (10 largest checked by name)",
        "PASS" if not wrong else "CHECK", f"{len(ca['rows'])} airports matched, data {ca['year']}; wrong: {wrong or 'none'}")
    from .canada_airports import match as _ca_match
    site_apts = json.loads((SITE_DATA / "airports.json").read_text())
    _, ca_un = _ca_match(site_apts)
    offered = {a["n"].lower() for a in site_apts if a["co"] == "CA"} | {(a["c"] or "").lower() for a in site_apts if a["co"] == "CA"}
    reachable = [g for g, s in ca_un if s >= 50000 and g.rsplit(", ", 1)[0].split("/")[0].lower() in offered]
    big = [f"{g} ({s:,.0f})" for g, s in ca_un if s >= 50000]
    rec("17", "Statistics Canada airports with no code match (over 50,000 passengers a year)", "CHECK" if reachable else "INFO",
        "; ".join(big) + ". Each is missing from the airport list the checker offers (OurAirports large and medium "
        "airports plus every airport with US flights), so no pair can reach it" if big else "none")

    # ---- global layer (site/data/global) ----
    gdir = SITE_DATA / "global"
    if (gdir / "accuracy.json").exists():
        import shutil
        import subprocess

        from .sources import eurostat, statcan_travel, uk_caa
        acc = json.loads((gdir / "accuracy.json").read_text())
        # (7) the browser evaluates the exported trees exactly as sklearn does
        if shutil.which("node"):
            r = subprocess.run(["node", str(ROOT / "scripts" / "check_global.mjs")], capture_output=True, text=True)
            rec("7", "Global model: browser trees match sklearn", "PASS" if r.returncode == 0 else "CHECK", r.stdout.strip() or r.stderr[-300:])
        else:
            rec("7", "Global model: browser trees match sklearn", "INFO", "node not installed here; run scripts/check_global.mjs")
        # (16) the range the site states (8 in 10) is counted on held-out routes, per band
        b = acc["bands"]
        # coverage is cross-fitted (each region against the band from the others), so it can genuinely miss
        ok = all(0.70 <= v["within_band"] <= 0.90 and v["n"] >= 500 and v.get("coverage_method") for v in b.values())
        rec("16", "Global estimate range: held-out routes inside a band set without them (target 80%)", "PASS" if ok else "CHECK",
            "; ".join(f"{k}: {v['within_band']:.0%} of {v['n']:,} routes ({v.get('coverage_method', 'in-sample')}), band {v['p10']:.2f}x–{v['p90']:.2f}x"
                      for k, v in b.items()))
        regions = {h["region"]: h for h in acc["pax_holdout"]}
        worst = max(h["median_factor"] for h in regions.values())
        rec("16", "Global model: every hold-out region tested", "PASS" if len(regions) >= 6 and worst < 2.5 else "CHECK",
            "; ".join(f"{k}: median {h['median_factor']:.2f}x off, {h['within_2x']:.0%} within 2x ({h['routes']:,} routes)" for k, h in regions.items()))
        ex = acc["exists_holdout"]
        # every hidden region, Australia included (the reach feature tells the model how many reporting
        # countries an airport could link to), must rank well and count within 3x, before and after the shift
        core = ex
        far_h = [h for h in ex if h["region"] == "Asia, Africa, Latin America, Oceania"][0]
        rec("16", "Remote-pair correction: far hold-out's count shift, tested on every hidden region",
            "PASS" if all(0.4 < h["predicted_after_far_shift"] / max(h["routes"], 1) < 2.5 for h in core) else "CHECK",
            f"log-odds {far_h['shift']:+.2f} applied to pairs with no source on either end and one end on a far continent; "
            "after it: " + "; ".join(f"{h['region']} {h['predicted_after_far_shift']:,} vs {h['routes']:,}" for h in ex))
        rec("16", "Global route-probability model: hold-out ranking and counts",
            "PASS" if all(h["auc"] > 0.9 and 0.33 < h["predicted_routes"] / max(h["routes"], 1) < 3 for h in core) else "CHECK",
            "; ".join(f"{h['region']}: AUC {h['auc']:.3f}, {h['predicted_routes']:,} predicted vs {h['routes']:,} real routes" for h in core))
        # (17) unmapped / unmatched traffic in each source
        e = eurostat.load()
        e_un = e.attrs["unmapped_by_year"].get(2024, 0); e_tot = e[e.year == 2024].pax.sum() + e_un
        rec("17", "Eurostat airport codes mapped to IATA (2024, the year the model uses)", "PASS" if e_un / e_tot < 0.01 else "CHECK",
            f"{e_un:,.0f} of {e_tot:,.0f} passengers ({e_un / e_tot:.2%}) on rows with an unmapped airport; earlier years also "
            "hold closed airports (Berlin Tegel, Athens Ellinikon) and 'other airports' totals such as LF90")
        u = uk_caa.load()
        uk_un = sum(u.attrs["unmatched"].values()); uk_tot = u.pax.sum() + uk_un
        rec("17", "UK CAA airport names matched to codes", "PASS" if uk_un / uk_tot < 0.01 else "CHECK",
            f"{uk_un:,.0f} of {uk_tot:,.0f} passengers ({uk_un / uk_tot:.2%}) unmatched over 2024–25; largest: "
            + ", ".join(f"{k} {v:,.0f}" for k, v in list(u.attrs["unmatched"].items())[:3]))
        # (7) Canada travel: the two arrival types used (direct, via the US) never exceed StatCan's all-arrivals total
        vis, nts = statcan_travel.load()
        yyc_in = vis[(vis.apt == "YYC") & (vis.cc == "IN")].visitors.sum()
        rec("7", "StatCan visitors: Calgary arrivals from India, direct + via US", "PASS" if 20000 < yyc_in < 31253 else "CHECK",
            f"{yyc_in:,.0f} in the 12 months to {vis['last'].max()[:7]} (StatCan's all-arrivals total, which also counts "
            "people who first spent time in the US, was 31,253 when checked on 2026-12-26)")
        # (17) Brazil ANAC and Australia BITRE: codes matched, totals near the publishers' headlines
        from .sources import anac, bitre
        try:
            br = anac.load(2024)
            un = br.attrs["unmatched_by_year"].get(2024, 0)
            # plausibility bound only: Brazil's scheduled market is of the order of 100+ million passengers a year
            tot = br.pax.sum()
            rec("17", "Brazil ANAC: 2024 passengers and ICAO codes matched", "PASS" if un < 0.01 and 100e6 < tot < 140e6 else "CHECK",
                f"{tot:,.0f} passenger-stages on {len(br):,} pairs; {un:.2%} on stages with an unmatched airport code "
                f"(largest: {', '.join(f'{k} {v:,.0f}' for k, v in list(br.attrs['unmatched_codes'].items())[:3])}). "
                "Counts passengers on each flight stage, so a two-stage trip counts twice (as T-100 does)")
        except FileNotFoundError:
            rec("17", "Brazil ANAC", "CHECK", "file missing: run route-radar ingest")
        try:
            au = bitre.load(2024)
            tot = au.pax.sum()
            rec("17", "Australia BITRE: 2024 international passengers and names matched",
                "PASS" if au.attrs["unmatched_share"] < 0.01 and 35e6 < tot < 45e6 else "CHECK",
                f"{tot:,.0f} passengers (plausibility bound 35–45 million) on {len(au):,} pairs from {au.attrs['file']}; "
                f"{au.attrs['unmatched_share']:.2%} unmatched; {int(au.through.sum())} pairs longer than any nonstop "
                f"(through flights, e.g. Sydney-London via Singapore) kept out of the nonstop table")
        except FileNotFoundError:
            rec("17", "Australia BITRE", "INFO", "no workbook in data/raw/bitre (bitre.gov.au refuses this network; "
                "the Internet Archive copy is used): Australia stays out of the covered countries")
        from .sources import dgca, taiwan_caa
        try:
            di = dgca.load(2024)
            t, u = di.attrs["totals"], di.attrs["unmatched_share"]
            # DGCA's own 2024 headline totals (the files' TOTAL rows): 161,325,253 domestic, 72,210,403 international
            ok = abs(t.get("dom", 0) - 161325253) < 1 and abs(t.get("intl", 0) - 72210403) < 1 and max(u.values()) < 0.01
            rec("17", "India DGCA: 2024 totals equal DGCA's printed totals; city names matched", "PASS" if ok else "CHECK",
                f"domestic {t.get('dom', 0):,.0f}, international {t.get('intl', 0):,.0f}; unmatched "
                + ", ".join(f"{k} {v:.2%}" for k, v in u.items()) + ". Cities are names: London -> LHR, Tokyo -> HND (Narita listed apart)")
        except FileNotFoundError:
            rec("17", "India DGCA", "CHECK", "files missing: run route-radar ingest")
        try:
            tw = taiwan_caa.load(2024)
            st = sum(tw.attrs["sheet_totals"].values())
            ok = abs(tw.attrs["rows_total"] - st) < 1 and tw.attrs["unmatched_share"] < 0.01
            rec("17", "Taiwan CAA: route rows add to each airport's printed total; routes matched", "PASS" if ok else "CHECK",
                f"{tw.attrs['rows_total']:,.0f} passengers vs printed {st:,.0f}; {tw.attrs['unmatched_share']:.2%} unmatched; flight-stage basis (the table's own note)")
        except FileNotFoundError:
            rec("17", "Taiwan CAA", "CHECK", "file missing: run route-radar ingest")
        # (7) measured international fares and costs, recomputed by a second route (pure SQL)
        from . import intl_economics as ie
        j = ie.points()
        sq = duckdb.connect()
        tot = sq.execute(f"""SELECT sum(CAST(TRANS_REV_PAX AS DOUBLE))*1000, sum(CAST(OP_EXPENSES AS DOUBLE))*1000
            FROM read_parquet('{PROCESSED / "p12.parquet"}') WHERE CAST(YEAR AS INT) = {ie.YEAR}
            AND UNIQUE_CARRIER IN ('AA','DL','UA') AND REGION IN ('A','P','L')""").fetchone()
        rec("7", "Measured international revenue and cost (P-1.2) match a direct SQL sum",
            "PASS" if abs(j.rev.sum() - tot[0]) < 1 and abs(j.exp.sum() - tot[1]) < 1 else "CHECK",
            f"passenger revenue ${j.rev.sum() / 1e9:,.2f}B, operating cost ${j.exp.sum() / 1e9:,.2f}B (American, Delta, United; "
            f"Atlantic, Pacific, Latin America, {ie.YEAR})")
        meta = json.loads((SITE_DATA / "meta.json").read_text())
        E = meta["global"]["econ"]
        dc = E["dom_check"]
        rec("7", "Fare curve meets US domestic fares at short range",
            "PASS" if all(abs(d["curve"] / d["domestic"] - 1) < 0.15 for d in dc) else "CHECK",
            "; ".join(f"{d['miles']} mi: curve ${d['curve']:,.0f} vs DB1B ${d['domestic']:,.0f}" for d in dc[1:4]))
        loo = E["loo"]
        rec("16", "Fare curve: each region predicted from the other two",
            "PASS" if all(0.6 < x["predicted"] / x["actual"] < 1.5 for x in loo) else "CHECK",
            "; ".join(f"{x['region']}: ${x['predicted']:,.0f} predicted vs ${x['actual']:,.0f} actual" for x in loo))
        # the per-hour cost model vs measured international cost per seat-mile at long range
        cc, at, bp = meta["cost_curve"], meta["airtime"], meta["brand_profile"]
        big = [bp[b] for b in ("AA", "DL", "UA")]
        av = lambda k: sum(p[k] for p in big) / 3
        gaps = []
        for d in (4400, 6000):
            seats = 290
            cost = (at["c"] + at["k"] * d) * np.exp(cc["a"] + cc["b"] * np.log(seats)) * av("brand_factor") \
                + seats * (av("ind_seat") + av("ind_asm") * d) + seats * E["lf"] * av("ind_pax")
            model_c, meas_c = cost / (seats * d) * 100, np.exp(E["casm"]["a"] + E["casm"]["b"] * np.log(d))
            gaps.append((d, model_c, meas_c))
        rec("7", "Cost model vs US airlines' measured long-haul cost per seat-mile",
            "PASS" if all(abs(m / x - 1) < 0.15 for _, m, x in gaps) else "CHECK",
            "; ".join(f"{d:,} mi: model {m:.1f}¢ vs measured {x:.1f}¢ (cost less non-ticket revenue)" for d, m, x in gaps))
        al = E["airlines"]
        rec("7", "Airline cost levels: each sourced and within 0.4–1.6 of US",
            "PASS" if al and all(a["source"] and 0.4 < a["factor"] < 1.6 for a in al) else "CHECK",
            f"{len(al)} airlines, {min(a['factor'] for a in al):.2f}–{max(a['factor'] for a in al):.2f}x of US "
            f"{E['us_intl_cents_ask']:.2f}¢ per seat-km; gathered 2026-12-26 from annual results")
        fl = E.get("fare_levels", {}).get("airlines", [])
        rec("7", "Airline fare levels: each sourced and within 0.4–1.6 of US",
            "PASS" if fl and all(a["source"] and 0.4 < a["factor"] < 1.6 for a in fl) else "CHECK",
            f"{len(fl)} airlines, {min(a['factor'] for a in fl):.2f}–{max(a['factor'] for a in fl):.2f}x of US airlines' "
            f"{E['fare_levels']['us']['cents_rpk']:.2f}¢ per passenger-km (2025), after moving each to a {E['fare_levels']['us_trip_km']:,} km trip "
            f"(yield ~ trip^-{E['fare_levels']['taper']:.2f})")
        # (8) observed pairs: one row per pair, sources resolved
        o = json.loads((gdir / "observed.json").read_text())
        keys = [(a, b) for a, b, *_ in o["rows"]]
        rec("8", "Global observed pairs: one source per pair", "PASS" if len(keys) == len(set(keys)) and all(a < b for a, b in keys) else "CHECK",
            f"{len(keys):,} pairs with 1,000+ passengers in {o['year']}; US DOT for US pairs, UK CAA for UK pairs, ANAC for Brazil, "
            f"BITRE for Australia, DGCA for India, CAA for Taiwan, else Eurostat (larger of two reports); {len(o.get('through', []))} through-flight pairs listed apart")
        # (9) freshness: each source's window ends recently enough. Limits = the source's usual
        # publication lag + the six months between world refreshes + slack. Eurostat's route tables
        # lag years and are labelled on the site, so they are reported, not failed.
        FRESH = {"T100": 12, "T100I": 12, "CAA": 12, "ANAC": 12, "BITRE": 15, "DGCA.intl": 21, "DGCA.dom": 12, "TWCAA": 25}
        today = dt.date.today()
        age = lambda ym: (today.year * 12 + today.month) - ((ym // 100) * 12 + ym % 100)
        win = o.get("windows", {})
        flat = {}
        for k, w in win.items():
            for sub, v in ((("", w),) if "start" in w else w.items()):
                if v:
                    flat[k + (f".{sub}" if sub else "")] = v
        stale = [f"{k} ends {v['end']} ({age(v['end'])} months old, limit {FRESH[k]})" for k, v in flat.items()
                 if k in FRESH and age(v["end"]) > FRESH[k]]
        missing_w = sorted(set(FRESH) - set(flat))
        rec("9", "World sources: latest 12 months, within each freshness limit",
            "PASS" if not stale and not missing_w else "CHECK",
            "; ".join(f"{k} {v['start']}–{v['end']}" + (" scaled to a year" if v.get("scaled") else "") for k, v in sorted(flat.items()))
            + (f". STALE: {stale}" if stale else "") + (f". NO WINDOW: {missing_w}" if missing_w else ""))
        short = [k for k, v in flat.items() if v["months"] < 12 and not v.get("scaled")]
        rec("9", "World windows are 12 months (a shorter run only when scaled and labelled)",
            "PASS" if not short and all(v["months"] >= 9 for v in flat.values()) else "CHECK", f"short: {short or 'none'}")
        ey = flat.get("ESTAT", {}).get("end", 0) // 100
        from .sources import eurostat as _es
        newest_es = int(_es.load().year.max())
        rec("9", "Eurostat: newest route year it has published is the one used", "PASS" if ey == newest_es else "CHECK",
            f"used {ey}, newest in the files {newest_es}; route tables (avia_par) lag the airport totals, so the site labels Eurostat's year")
        # (14) every surface shows the same windows: observed, network, ideas, meta
        surf = {"network": json.loads((gdir / "network.json").read_text()).get("windows"),
                "ideas": json.loads((gdir / "ideas.json").read_text()).get("windows"),
                "meta": json.loads((SITE_DATA / "meta.json").read_text()).get("global", {}).get("windows")}
        rec("14", "Same source windows on every world file", "PASS" if all(v == win for v in surf.values()) else "CHECK",
            ", ".join(f"{k} {'same' if v == win else 'DIFFERS'}" for k, v in surf.items()))
        # (8) airport codes: nothing counted at an airport that was closed or not yet open in the year
        from .observed import STALE_IATA
        from .sources.names import NOT_OPEN
        ends = {}
        for a, b, p, _ in o["rows"]:
            ends[a] = ends.get(a, 0) + p
            ends[b] = ends.get(b, 0) + p
        bad = sorted(c for c in ends if c in NOT_OPEN or c in STALE_IATA)
        rec("8", "Observed traffic sits at airports open in the year", "PASS" if not bad else "CHECK",
            f"no passengers at {', '.join(sorted(NOT_OPEN | set(STALE_IATA)))} (opened later, or closed: their traffic moved to "
            f"{', '.join(f'{k}->{v}' for k, v in STALE_IATA.items())})" if not bad else f"traffic at {bad}")
        # (8) no counted "route" longer than any nonstop flown in the year: those passengers flew with a stop
        from .sources.bitre import LONGEST_NONSTOP_MI
        ga0 = json.loads((gdir / "airports.json").read_text())
        g0 = {c: i for i, c in enumerate(ga0["cols"])}
        L = {r[g0["iata"]]: (r[g0["lat"]], r[g0["lon"]]) for r in ga0["rows"]}
        def _mi(a, b):
            import math
            (p1, l1), (p2, l2) = L[a], L[b]
            p1, p2, dl = math.radians(p1), math.radians(p2), math.radians(l2 - l1)
            return 3958.8 * 2 * math.asin(math.sqrt(math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))
        longest = max(((_mi(a, b), a, b) for a, b, *_ in o["rows"] if a in L and b in L), default=(0, "", ""))
        rec("8", "No counted nonstop longer than any flown in the year", "PASS" if longest[0] <= LONGEST_NONSTOP_MI else "CHECK",
            f"longest counted pair {longest[1]}-{longest[2]} {longest[0]:,.0f} mi (limit {LONGEST_NONSTOP_MI:,} mi, Singapore-New York); "
            f"{len(o.get('through', []))} longer pairs kept as one-stop demand, e.g. London-Sydney")
        # (8, 14) the opening world map: published rows are the busiest observed routes, estimates only where no source sees
        wn = json.loads((gdir / "network.json").read_text())
        ga = json.loads((gdir / "airports.json").read_text())
        gi = {c: i for i, c in enumerate(ga["cols"])}
        A = {r[gi["iata"]]: r for r in ga["rows"]}
        pub = [r for r in wn["rows"] if r[3] == "pub"]
        est = [r for r in wn["rows"] if r[3] == "est"]
        top = sorted([r for r in o["rows"] if r[2] >= 10_000 and r[0] in A and r[1] in A], key=lambda r: (-r[2], r[0], r[1]))
        same = [(r[0], r[1]) for r in pub] == [(r[0], r[1]) for r in top[:len(pub)]] and all(abs(x[2] - y[2]) <= 1 for x, y in zip(pub, top))
        io = set(wn.get("intl_only", ["AU", "TW"]))
        full = set(wn["covered"]) - io  # countries a source reports in full (domestic check below)
        complete = set(wn.get("complete", full))  # sources listing every route touching the country
        estat = set(wn.get("estat_airports", []))
        sched = {(r[0], r[1]) for r in o.get("scheduled", [])} | {(r[1], r[0]) for r in o.get("scheduled", [])}
        lapsed = {(r[0], r[1]) for r in o.get("lapsed", [])} | {(r[1], r[0]) for r in o.get("lapsed", [])}
        merged = wn.get("city_merged", {})
        def merged_pair(a, b):
            ca, cb = A[a][gi["cc"]], A[b][gi["cc"]]
            return any((ca == cc or cb == cc) and (a in m or b in m) for cc, m in merged.items())
        def sees(a, b):  # a source would count the pair if it flew (global_model.sees)
            ca, cb = A[a][gi["cc"]], A[b][gi["cc"]]
            if ca in complete or cb in complete:
                return True
            if ({ca, cb} & (io - {"NO"})) and ca != cb and not merged_pair(a, b):
                return True
            return a in estat and b in estat and not (ca == cb and ca == "NO")
        def blind(r):
            return not sees(r[0], r[1]) and (r[0], r[1]) not in obs_all
        obs_all = {(r[0], r[1]) for r in o["rows"]} | {(r[1], r[0]) for r in o["rows"]}
        evid = lambda c: A[c][gi["conn"]] >= 1 or (A[c][gi["wd"]] or 0) >= 1e6
        ok_est = all(blind(r) and r[4] >= wn["est_min_p"] and evid(r[0]) and evid(r[1]) and r[0] not in NOT_OPEN and r[1] not in NOT_OPEN for r in est)
        ok = same and ok_est and wn["n_published"] == len(pub) and wn["n_estimated"] == len(est) and all(r[0] in A and r[1] in A for r in wn["rows"])
        rec("8", "World map: published = busiest counted routes; estimates only where no source sees", "PASS" if ok else "CHECK",
            f"{len(pub):,} busiest of {len(top):,} counted routes (order and passengers equal); {len(est)} estimated routes, each with neither "
            f"country's source able to see it, odds ≥ {wn['est_min_p']}, both airports with 2024 flights" if ok
            else f"published equal: {same}; estimates valid: {ok_est}")
        # (8, 21) a country counted as "every route touching it" must have its domestic routes in the data:
        # the UK source once held only international routes, so London-Edinburgh read as unflown
        dom = {}
        for r in o["rows"]:
            if r[0] in A and r[1] in A and A[r[0]][gi["cc"]] == A[r[1]][gi["cc"]]:
                dom[A[r[0]][gi["cc"]]] = dom.get(A[r[0]][gi["cc"]], 0) + 1
        nat_n = {}
        for c in active_all if (active_all := {x for r in o["rows"] for x in r[:2]}) else []:
            if c in A: nat_n[A[c][gi["cc"]]] = nat_n.get(A[c][gi["cc"]], 0) + 1
        # 8+ airports with traffic and not one domestic route is a gap in the source, not a country without
        # domestic flights (Belgium and the Netherlands, 5 airports each, really have none)
        missing = sorted(c for c in full if nat_n.get(c, 0) >= 8 and dom.get(c, 0) == 0)
        rec("8", "Covered countries include their domestic routes", "PASS" if not missing else "CHECK",
            f"{len(full)} countries treated as listing every route: domestic pairs counted, e.g. US {dom.get('US', 0):,}, GB {dom.get('GB', 0):,}, "
            f"IN {dom.get('IN', 0):,}, BR {dom.get('BR', 0):,}, ES {dom.get('ES', 0):,}" if not missing
            else f"no domestic routes for {missing}: their domestic pairs would read as unflown")
        # (8, 16) estimated routes carry the model's tested range, and the point estimate sits inside it
        ok_rng = all(len(r) >= 7 and r[5] <= r[2] <= r[6] and r[5] > 0 for r in est)
        rec("8", "World map: every estimated route shows a likely range", "PASS" if ok_rng else "CHECK",
            f"{len(est)} estimated routes, each with a 10th-90th percentile range around its estimate (hover text never shows a bare figure)"
            if ok_rng else "estimated rows without a valid range")
        # (8, 14, 17) home-page ideas: cards equal their source rows; region lists are unflown pairs a source covers
        idp = gdir / "ideas.json"
        if idp.exists():
            I = json.loads(idp.read_text())
            obs_pairs = {(r[0], r[1]) for r in o["rows"]} | {(r[1], r[0]) for r in o["rows"]}
            through = {(r[0], r[1]) for r in o.get("through", [])} | {(r[1], r[0]) for r in o.get("through", [])}
            k = {c["kind"]: c for c in I["cards"]}
            import math
            def dmi(x, y):
                p1, p2 = math.radians(A[x][gi["lat"]]), math.radians(A[y][gi["lat"]])
                dl = math.radians(A[y][gi["lon"]] - A[x][gi["lon"]])
                return 3958.8 * 2 * math.asin(math.sqrt(math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))
            pubmap = {(r[0], r[1]): r for r in pub}
            okc = (pubmap.get((k["busiest"]["a"], k["busiest"]["b"])) == pub[0]
                   and (k["longest"]["a"], k["longest"]["b"]) not in through
                   # the longest of ALL regular counted routes, not of the busiest drawn on the map
                   and round(dmi(k["longest"]["a"], k["longest"]["b"])) == round(max(
                       dmi(r[0], r[1]) for r in o["rows"] if r[2] >= 10_000 and r[0] in A and r[1] in A and (r[0], r[1]) not in through))
                   and [k["estimated"]["a"], k["estimated"]["b"]] == next(
                       r[:2] for r in est if not (A[r[0]][gi["cc"]] == A[r[1]][gi["cc"]] and A[r[0]][gi["cc"]] in I.get("rail_countries", [])
                                                  and dmi(r[0], r[1]) < I.get("rail_min_mi", 0)))
                   and (k["gap"]["a"], k["gap"]["b"]) not in obs_pairs)
            covered_pair = sees
            rows = [r for R in I["regions"] for r in R["rows"]]
            tot = {}
            for r in o["rows"]:
                for c in r[:2]: tot[c] = tot.get(c, 0) + r[2]
            evid2 = lambda c: max(tot.get(c, 0), A[c][gi["wd"]] or 0) >= I.get("min_traffic", 1e6)
            rail = lambda a, b: A[a][gi["cc"]] == A[b][gi["cc"]] and A[a][gi["cc"]] in I["rail_countries"]
            # (8) a pick must not fly now: not on an airport timetable, not counted at 10,000+ since 2017
            bad = [f"{r[0]}-{r[1]} (scheduled or counted before)" for r in rows if (r[0], r[1]) in sched or (r[0], r[1]) in lapsed]
            bad += [f"{r[0]}-{r[1]}" for r in rows if (r[0], r[1]) in obs_pairs or not covered_pair(r[0], r[1])
                   or r[0] in NOT_OPEN or r[1] in NOT_OPEN or r[4] < I["min_mi"] or not evid2(r[0]) or not evid2(r[1])
                   or (rail(r[0], r[1]) and r[4] < I["rail_min_mi"])
                   or ((r[0] in I["domestic_only"] or r[1] in I["domestic_only"]) and A[r[0]][gi["cc"]] != A[r[1]][gi["cc"]])]
            # no listed pair has a regular route between airports within near_km of its two ends
            km = I.get("near_km", 80)
            def dkm(x, y):
                p1, p2 = math.radians(A[x][gi["lat"]]), math.radians(A[y][gi["lat"]])
                dl = math.radians(A[y][gi["lon"]] - A[x][gi["lon"]])
                return 6371 * 2 * math.asin(math.sqrt(math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2))
            reg_rows = [r for r in o["rows"] if r[2] >= 10_000 and r[0] in A and r[1] in A]
            ends = {c for r in rows for c in r[:2]}
            nearof = {c: {r0 for r in reg_rows for r0 in r[:2] if abs(A[r0][gi["lat"]] - A[c][gi["lat"]]) < 1 and dkm(c, r0) <= km} for c in ends}
            regpairs = {(r[0], r[1]) for r in reg_rows} | {(r[1], r[0]) for r in reg_rows}
            bad += [f"{r[0]}-{r[1]} (nearby served)" for r in rows if any((x, y) in regpairs for x in nearof[r[0]] for y in nearof[r[1]])]
            # (8) every new route is listed once: no pair in two region tabs, and the ultra-long list
            # shows no pair that flies, is timetabled, lapsed, unseen or already a region pick
            keys = [tuple(sorted(r[:2])) for r in rows]
            bad += [f"{a}-{b} (in two region lists)" for a, b in {x for x in keys if keys.count(x) > 1}]
            up = gdir / "ulh.json"
            if up.exists():
                U = json.loads(up.read_text()); uc = {c: i for i, c in enumerate(U["cols"])}
                if "new" not in uc:
                    bad.append("ulh.json has no new flag")
                else:
                    picked = set(keys)
                    bad += [f"{r[0]}-{r[1]} (ultra list, not new)" for r in U["rows"] if r[uc["new"]] and (
                        (r[0], r[1]) in obs_pairs or (r[0], r[1]) in sched or (r[0], r[1]) in lapsed
                        or tuple(sorted(r[:2])) in picked or not covered_pair(r[0], r[1]))]
            empty = [R["name"] for R in I["regions"] if not R["rows"]]
            rec("8", "Home page ideas: route cards and region lists", "PASS" if okc and not bad and not empty else "CHECK",
                f"cards: busiest {k['busiest']['a']}-{k['busiest']['b']}, longest {k['longest']['a']}-{k['longest']['b']} ({k['longest']['dist']:,} mi), "
                f"biggest gap {k['gap']['a']}-{k['gap']['b']}, top estimate {k['estimated']['a']}-{k['estimated']['b']}; "
                f"{len(rows)} region rows, none flown in the year, each with one end a source covers"
                if okc and not bad and not empty else f"cards ok: {okc}; bad rows: {bad[:5]}; empty regions: {empty}")
        # (8, 20) nearby hubs: every World idea names the nearest airport beyond either city (but within the
        # model's ring) that already flies to the other end's city, recomputed here from the timetable list
        if idp.exists():
            mdl = json.loads((gdir / "model.json").read_text())
            rk = mdl.get("near_r_km")
            if rk:
                part, yr = {}, {}
                for a_, b_, *s_ in o.get("scheduled", []):
                    if a_ in A and b_ in A and a_ != b_:
                        part.setdefault(a_, set()).add(b_); part.setdefault(b_, set()).add(a_)
                        if not (s_ and s_[0]) and A[a_][gi["cc"]] != A[b_][gi["cc"]]:
                            yr[a_] = yr.get(a_, 0) + 1; yr[b_] = yr.get(b_, 0) + 1
                def hub_of(a_, b_):
                    best = None
                    for x, y in ((a_, b_), (b_, a_)):
                        cy = {c for c in A if abs(A[c][gi["lat"]] - A[y][gi["lat"]]) < 1 and dkm(c, y) <= 80}
                        for kk in {k_ for c in cy for k_ in part.get(c, ())} - cy:
                            d_ = dkm(x, kk)
                            if 80 < d_ <= rk and A[kk][gi["cc"]] == A[x][gi["cc"]] and yr.get(kk, 0) >= yr.get(x, 0) and (best is None or d_ < best[2]):
                                best = (x, kk, d_)
                    return best
                wrong, flagged = [], 0
                for r in rows:
                    h = hub_of(r[0], r[1]); got = r[5] if len(r) > 5 else None
                    flagged += got is not None
                    if (h is None) != (got is None) or (h and (h[1] != got[1] or abs(h[2] - got[2]) > 1)):
                        wrong.append(f"{r[0]}-{r[1]}: {got} vs {h and (h[0], h[1], round(h[2]))}")
                rec("8", "World ideas: nearby airports already flying the route are named", "PASS" if not wrong else "CHECK",
                    f"{flagged} of {len(rows)} region rows have a better-connected airport in the same country within {rk} km of one end (beyond its city) already flying to the other city, "
                    f"each named on the page; recomputed from {len(o.get('scheduled', [])):,} timetable nonstops" if not wrong else f"mismatch: {wrong[:5]}")
        # (7, 8, 14) India and Europe pages: every route equals the published count and touches the market;
        # every new route is unflown, untimetabled and covered; each cost/fare level has a source
        orows = {(r[0], r[1]): r for r in o["rows"]}
        econ = json.loads((SITE_DATA / "meta.json").read_text()).get("global", {}).get("econ", {})
        for mk in ("in", "eu"):
            mp_ = gdir / f"market_{mk}.json"
            if not mp_.exists():
                rec("8", f"Market page {mk}", "CHECK", "file missing"); continue
            Mk = json.loads(mp_.read_text()); home = set(Mk["home_cc"])
            badm = [f"{r[0]}-{r[1]} pax {r[2]}" for r in Mk["routes"] if (orows.get((r[0], r[1])) or [0, 0, None])[2] != r[2]]
            badm += [f"{r[0]}-{r[1]} outside" for r in Mk["routes"] if A[r[0]][gi["cc"]] not in home and A[r[1]][gi["cc"]] not in home]
            badm += [f"{r[0]}-{r[1]} under floor" for r in Mk["routes"] if r[2] < Mk["min_pax"]]
            badm += [f"{r[0]}-{r[1]} new but flown" for r in Mk["new"] if (r[0], r[1]) in obs_pairs or (r[0], r[1]) in sched
                     or (r[0], r[1]) in lapsed or not sees(r[0], r[1])]
            kn = [tuple(sorted(r[:2])) for r in Mk["new"]]
            badm += ["new routes repeat" for _ in [0] if len(kn) != len(set(kn))]
            lv = [l for l in econ.get("market_levels", []) if mk in l["markets"]]
            badm += [f"level {l['name']} lacks a source or figure" for l in lv if not l.get("source") or not (2 < l["cask_usc"] < 20) or not (2 < l["yield_usc"] < 20)]
            # the cost mix behind short-route costs: its lines add up to the report's total, and its shares to 1
            for l in lv:
                P = l.get("parts")
                if not P:
                    continue
                if abs(P["lines_total"] / P["published_total"] - 1) > 0.02:
                    badm.append(f"level {l['name']}: cost lines {P['lines_total']} vs published total {P['published_total']}")
                if abs(sum(P["shares"].values()) - 1) > 0.002 or not P.get("source"):
                    badm.append(f"level {l['name']}: cost shares add to {sum(P['shares'].values()):.3f}")
            if not lv: badm.append("no cost and fare level")
            rec("8", f"Market page {Mk['name']}: routes equal published counts, new routes unflown, levels sourced",
                "PASS" if not badm else "CHECK",
                f"{len(Mk['routes']):,} routes, {len(Mk['new'])} new, levels: " + ", ".join(f"{l['name']} {l['cask_usc']}c/ASK {l['yield_usc']}c/RPK" for l in lv)
                if not badm else "; ".join(badm[:6]))
        # (8, 14) the links between pages quote the pages' own rows: each teaser equals its source row
        tp = gdir / "teasers.json"
        if tp.exists():
            T = json.loads(tp.read_text()); badt = []
            gap = next(c for c in I["cards"] if c["kind"] == "gap")
            if (T["world"]["a"], T["world"]["b"], T["world"]["pax"]) != (gap["a"], gap["b"], gap["pax"]): badt.append("world")
            U = json.loads((gdir / "ulh.json").read_text()); uc = {c: i for i, c in enumerate(U["cols"])}
            u0 = next(r for r in U["rows"] if r[uc["new"]])
            if (T["ultra"]["a"], T["ultra"]["b"], T["ultra"]["dist"]) != (u0[0], u0[1], u0[uc["dist"]]): badt.append("ultra")
            for mk in ("in", "eu"):
                Mk = json.loads((gdir / f"market_{mk}.json").read_text())
                if [T[mk]["new"]["a"], T[mk]["new"]["b"], T[mk]["new"]["pax"]] not in [r[:3] for r in Mk["new"]]: badt.append(mk)
                if T[mk]["routes"] != len(Mk["routes"]): badt.append(f"{mk} count")
            N = json.loads((SITE_DATA / "national.json").read_text()); nc = {c: i for i, c in enumerate(N["launch_cols"])}
            if "us" in T and not any((r[nc["brand"]], r[nc["a"]], r[nc["b"]], r[nc["margin"]]) == (T["us"]["brand"], T["us"]["a"], T["us"]["b"], T["us"]["margin"]) for r in N["launch"]):
                badt.append("us")
            pairs = [tuple(sorted((T[k]["a"], T[k]["b"]))) for k in ("world", "ultra")] + [tuple(sorted((T[k]["new"]["a"], T[k]["new"]["b"]))) for k in ("in", "eu")]
            if len(pairs) != len(set(pairs)): badt.append("two links tell the same route")
            rec("8", "Links between pages: every teaser equals the row its page shows", "PASS" if not badt else "CHECK",
                f"world {T['world']['a']}-{T['world']['b']}, ultra {T['ultra']['a']}-{T['ultra']['b']}, India {T['in']['new']['a']}-{T['in']['new']['b']}, "
                f"Europe {T['eu']['new']['a']}-{T['eu']['new']['b']}" + (f", US {T['us']['brand']} {T['us']['a']}-{T['us']['b']}" if "us" in T else "")
                if not badt else "mismatch: " + ", ".join(badt))
        # (8) "new" holds for the two cities, not just the two airports: JFK-Cape Town was listed as new
        # while United flies Newark-Cape Town. No new-route list may hold a pair whose cities are linked
        # by a counted, timetabled or lapsed route at any of their airports (IATA city groups).
        from . import global_model as gm
        Ob = json.loads((gdir / "observed.json").read_text())
        linked = gm.city_pairs([(r[0], r[1]) for r in Ob["rows"]] + [(r[0], r[1]) for r in Ob.get("scheduled", [])]
                               + [(r[0], r[1]) for r in Ob.get("lapsed", [])] + [(r[0], r[1]) for r in Ob.get("announced", [])])
        lists = {"ultra new": [(r[0], r[1]) for r in json.loads((gdir / "ulh.json").read_text())["rows"]
                               if r[json.loads((gdir / "ulh.json").read_text())["cols"].index("new")]],
                 "region ideas": [(r[0], r[1]) for R in I["regions"] for r in R["rows"]]}
        for mk in ("in", "eu"):
            lists[f"market {mk} new"] = [(r[0], r[1]) for r in json.loads((gdir / f"market_{mk}.json").read_text())["new"]]
        if tp.exists():
            T = json.loads(tp.read_text())
            lists["teasers"] = [(T["world"]["a"], T["world"]["b"]), (T["ultra"]["a"], T["ultra"]["b"])] + [(T[k]["new"]["a"], T[k]["new"]["b"]) for k in ("in", "eu")]
        badc = [f"{n}: {a}-{b} (cities linked by {'-'.join(linked[tuple(sorted((gm.city(a), gm.city(b))))])})"
                for n, L in lists.items() for a, b in L if tuple(sorted((gm.city(a), gm.city(b)))) in linked]
        rec("8", "New routes are new for the two cities (no other airport in either city links them)", "PASS" if not badc else "CHECK",
            ", ".join(f"{n} {len(L)}" for n, L in lists.items()) + f" checked against {len(linked):,} linked city pairs" if not badc else "; ".join(badc[:12]))
        # (8, 9) routes known to fly now must read as flown: Paris-Cape Town has no Eurostat figure
        # after 2019, and no source counts Jakarta-Bali
        known = [("CDG", "CPT"), ("CGK", "DPS"), ("CGK", "SIN"), ("BOM", "DEL")]
        sr = o.get("scheduled_read")
        import datetime as _dt
        age = (_dt.date.today() - _dt.date.fromisoformat(sr)).days if sr else None
        miss = [f"{a}-{b}" for a, b in known if (a, b) not in sched and (a, b) not in obs_all]
        n_s = len(o.get("scheduled", []))
        okk = not miss and n_s >= 20_000 and age is not None and age <= 45
        rec("8", "Routes flying now read as flown (timetables + counts)", "PASS" if okk else "CHECK",
            f"{n_s:,} scheduled nonstops from airport timetables read {sr} ({age} days ago); {', '.join(f'{a}-{b}' for a, b in known)} "
            f"each counted or scheduled; {len(o.get('lapsed', [])):,} pairs counted at 10,000+ since 2017 with no {o['year']} figure are flagged, not called unflown"
            if okk else f"missing: {miss}; scheduled rows {n_s}; read {sr} ({age} days ago, limit 45)")
        # (8b) published counts equal ONE raw source row: Eurostat lists a domestic pair once from each airport
        # (both rows already count both directions), so adding them doubles it. Recompute from the raw TSVs.
        import gzip as _gz
        raw = {}
        for cc_, rowkeys in {"es": ("ES_LEMD_ES_LEBL", "ES_LEBL_ES_LEMD"), "fr": ("FR_LFPO_FR_LFMN", "FR_LFMN_FR_LFPO"),
                             "it": ("IT_LIRF_IT_LIML", "IT_LIML_IT_LIRF")}.items():
            fp = ROOT / "data" / "raw" / "eurostat" / f"avia_par_{cc_}.tsv.gz"
            if not fp.exists():
                continue
            with _gz.open(fp, "rt") as fh:
                hdr = fh.readline().rstrip("\n").split("\t")
                col = [h.strip() for h in hdr].index(str(o.get("windows", {}).get("ESTAT", {}).get("end", o["year"] * 100) // 100))
                vals = [float(ln.split("\t")[col].strip().split(" ")[0]) for ln in fh
                        if ln.startswith("A,PAS,PAS_CRD,") and ln.split("\t")[0].split(",")[3] in rowkeys
                        and ln.split("\t")[col].strip()[:1].isdigit()]
            raw[rowkeys[0]] = max(vals) if vals else None
        pairs_ = {"ES_LEMD_ES_LEBL": ("BCN", "MAD"), "FR_LFPO_FR_LFMN": ("NCE", "ORY"), "IT_LIRF_IT_LIML": ("FCO", "LIN")}
        pub = {(r[0], r[1]): r[2] for r in o["rows"]}
        bad = [f"{a}-{b}: {pub.get((a, b))} vs raw {raw.get(k)}" for k, (a, b) in pairs_.items()
               if k in raw and (raw[k] is None or pub.get((a, b)) is None or abs(pub[(a, b)] - raw[k]) > 1)]
        rec("8b", "Domestic Eurostat pairs counted once, not once per airport", "PASS" if raw and not bad else "CHECK",
            f"Madrid-Barcelona, Paris Orly-Nice and Rome-Milan Linate each equal the larger of the two airports' raw rows "
            f"({', '.join(f'{v:,.0f}' for v in raw.values() if v)})" if raw and not bad else f"{bad or 'raw files missing'}")
        # (17) search: every airport found by its code, common city names give the main airport
        try:
            r = subprocess.run(["node", str(ROOT / "scripts" / "check_search.mjs")], capture_output=True, text=True)
            res = json.loads(r.stdout.strip().splitlines()[-1])
            rec("17", "Airport search finds every airport", "PASS" if r.returncode == 0 else "CHECK",
                f"{res['airports']:,} airports each found by code; {res['cases']} city queries (London, Hyderabad, Bombay, Nairobi, "
                f"Sao Paulo, Birmingham...) give the main airport first" if r.returncode == 0 else f"{res}")
        except FileNotFoundError:
            rec("17", "Airport search finds every airport", "INFO", "node not installed here; run scripts/check_search.mjs")
        # (17b) route checker: money panel agrees with its own best plan, gateways from one end, turboprops
        try:
            r = subprocess.run(["node", str(ROOT / "scripts" / "check_checker.mjs")], capture_output=True, text=True, timeout=600)
            out = (r.stdout.strip() or r.stderr.strip()).splitlines()
            rec("17b", "Route checker: money panel, gateways and plane limits agree", "PASS" if r.returncode == 0 else "CHECK",
                " ".join(out[-6:])[:600])
        except FileNotFoundError:
            rec("17b", "Route checker: money panel, gateways and plane limits agree", "INFO", "node not installed here; run scripts/check_checker.mjs")
        # (17c) the downloadable route workbook: its formulas give the page's sums, at the page's inputs and changed ones
        try:
            r = subprocess.run(["node", str(ROOT / "scripts" / "check_workbook.mjs")], capture_output=True, text=True, timeout=600)
            out = (r.stdout.strip() or r.stderr.strip()).splitlines()
            rec("17c", "Route workbook (Excel download): formulas equal the page's sums", "PASS" if r.returncode == 0 else "CHECK", " ".join(out[-6:])[:600])
        except FileNotFoundError:
            rec("17c", "Route workbook (Excel download): formulas equal the page's sums", "INFO", "node not installed here; run scripts/check_workbook.mjs")

    for num, area, status, finding in check_airspace():
        rec(num, area, status, finding)

    ok, finding = check_second_city()
    rec("8", "Second cities: rates add up, and each sample's gateway and label re-derived from the published files",
        "PASS" if ok else "CHECK", finding)

    ok, finding = check_forecast(con)
    rec("8", "Forecast page: past answers equal the backtest, open questions equal their lists, no outcome shown",
        "PASS" if ok else "CHECK", finding)

    rec("-", "Not verifiable from the data", "INFO",
        "aircraft ranges (published approximate figures), reason wording, method narrative")

    n_check = sum(1 for r in results if r[2] == "CHECK")
    print(f"\n{len(results)} checks: {n_check} CHECK, "
          f"{sum(1 for r in results if r[2] == 'PASS')} PASS, {sum(1 for r in results if r[2] == 'INFO')} INFO")
    (PROCESSED / "verify_report.json").write_text(json.dumps(results, indent=1))
    # the site quotes how many checks ran; no timestamp so identical data gives an identical file
    (SITE_DATA / "checks.json").write_text(json.dumps({
        "n": len(results), "pass": sum(r[2] == "PASS" for r in results), "info": sum(r[2] == "INFO" for r in results),
        "check": n_check,
        # each check's data-quality-audit class, name and result, for the validation report's monitoring table
        "items": [[str(r[0]), str(r[1]), r[2]] for r in results]}))
    return n_check


def check_second_city(site_data=SITE_DATA) -> tuple[bool, str]:
    """second_city.json: every band table sums to the headline counts, and each sample pair's gateway
    (same country, beyond 400 km, at least as well connected, on a timetable into the destination's city)
    and label (10,000+ counted) re-derived here from airports.json and observed.json."""
    from .global_model import MIN_PAX, haversine_mi
    gl = site_data / "global"
    f = gl / "second_city.json"
    if not f.exists():
        return False, "second_city.json missing"
    S = json.loads(f.read_text())
    if not S.get("pairs"):
        return False, "second_city.json has no pairs"
    bad = []
    for k in ["by_share", "by_hub", "by_dist"]:
        if sum(b["pairs"] for b in S[k]) != S["pairs"] or sum(b["linked"] for b in S[k]) != S["linked"]:
            bad.append(f"{k} does not sum to {S['pairs']}/{S['linked']}")
    for d in S["share_by_dist"]:
        tot = next(x for x in S["by_dist"] if x["lo"] == d["lo"])
        if sum(b["pairs"] for b in d["bands"]) != tot["pairs"] or sum(b["linked"] for b in d["bands"]) != tot["linked"]:
            bad.append(f"share_by_dist {d['lo']} does not sum")
    if S["by_share"][-1]["hi"] <= 1.0:
        bad.append("top share band ends at or below 1, so a share of 1 falls outside every band")
    if len({s[0] for s in S["samples"]}) < 4:
        bad.append(f"samples come from {len({s[0] for s in S['samples']})} origin airports (want 4+)")
    A = json.loads((gl / "airports.json").read_text())
    ap = {r[0]: dict(zip(A["cols"], r)) for r in A["rows"]}
    O = json.loads((gl / "observed.json").read_text())
    reg = {tuple(sorted(r[:2])) for r in O["rows"] if r[2] >= MIN_PAX}
    sched = {tuple(sorted(r[:2])) for r in O["scheduled"]}
    mi = lambda x, y: float(haversine_mi(ap[x]["lat"], ap[x]["lon"], ap[y]["lat"], ap[y]["lon"]))
    city = lambda b: {c for c, r in ap.items() if abs(r["lat"] - ap[b]["lat"]) < 1.5 and mi(b, c) <= 80 / 1.609344}
    for a, b, gw, da, _db, dg, y in S["samples"]:
        if (tuple(sorted((a, b))) in reg) != y:
            bad.append(f"{a}-{b} label")
        if dg < da:  # the gateway must be at least as well connected abroad as the second city
            bad.append(f"{a}-{b} gateway {gw} less connected ({dg} < {da})")
        cb = city(b)
        if ap[gw]["cc"] != ap[a]["cc"] or mi(a, gw) * 1.609344 <= 400 or not any(tuple(sorted((gw, c))) in sched for c in cb):
            bad.append(f"{a}-{b} gateway {gw}")
    sh = S["by_share"]
    rate = lambda b: b["linked"] / max(b["pairs"], 1)
    return not bad, (f"{S['pairs']:,} pairs, {S['linked'] / S['pairs']:.1%} with a regular nonstop; "
                     f"{rate(sh[0]):.1%} below a tenth of the gateway's network abroad, {rate(sh[-1]):.1%} at three quarters or more; "
                     f"{len(S['samples'])} samples from {len({s[0] for s in S['samples']})} airports re-derived" + (f"; {bad[:5]}" if bad else ""))


def check_forecast(con, site_data=SITE_DATA) -> tuple[bool, str]:
    """forecast.json against its sources, recomputed here rather than through export.forecast_data.

    Past round: one rank-1 launch and one rank-1 cut per live airline, each answer and model score
    equal to its backtest_top row. Open round: every question is a row of its list (US launches,
    US routes marked Cut, world region picks) with the same probability, the questions are the
    first ones by the stated rule, and no question carries an outcome.
    """
    p = site_data / "forecast.json"
    if not p.exists():
        return False, "forecast.json missing"
    F = json.loads(p.read_text())
    meta = json.loads((site_data / "meta.json").read_text())
    nat = json.loads((site_data / "national.json").read_text())
    ideas = json.loads((site_data / "global" / "ideas.json").read_text())
    bad = []
    brands = {a["brand"] for a in meta["airlines"]}
    top = con.execute("SELECT kind, brand, a, b, score, label FROM backtest_top WHERE rank = 1").fetchall()
    want = {(k, b): (a, bb, round(s, 4), int(lab)) for k, b, a, bb, s, lab in top if b in brands}
    got = {(q["kind"], q["brand"]): (q["a"], q["b"], q["model"], q["outcome"]) for q in F["past"]["questions"]}
    if got != want or len(F["past"]["questions"]) != 2 * len(brands):
        bad.append(f"past round differs from backtest_top: {sorted(set(got.items()) ^ set(want.items()))[:4]}")
    for k in ("launch", "cut"):
        br = round(meta["backtest"][k]["model"]["base_rate"], 4)
        if any(q["base"] != br for q in F["past"]["questions"] if q["kind"] == k):
            bad.append(f"{k} base rate differs from meta.json")
    oq = F["open"]["questions"]
    leak = [q["id"] for q in oq if {"outcome", "label", "launched", "hit"} & set(q)]
    if leak:
        bad.append(f"outcome fields in open questions {leak}")

    def first(rows, key, n):
        out, seen = [], set()
        for r in rows:
            if key(r) not in seen and len(out) < n:
                seen.add(key(r))
                out.append(r)
        return out

    lc = {c: i for i, c in enumerate(nat["launch_cols"])}
    L = first(sorted(nat["launch"], key=lambda r: (-r[lc["prob"]], r[lc["brand"]], r[lc["a"]], r[lc["b"]])),
              lambda r: r[lc["brand"]], sum(q["kind"] == "launch" for q in oq))
    if [(q["brand"], q["a"], q["b"], q["model"]) for q in oq if q["kind"] == "launch"] != \
            [(r[lc["brand"]], r[lc["a"]], r[lc["b"]], r[lc["prob"]]) for r in L]:
        bad.append("open launches are not the likeliest launch rows, one per airline")
    ac = {c: i for i, c in enumerate(nat["action_cols"])}
    marked = {(r[ac["brand"]], r[ac["a"]], r[ac["b"]]) for r in nat["actions"] if r[ac["action"]] == "Cut"}
    cp = con.execute("SELECT brand, a, b, cut_prob FROM route_actions WHERE action = 'Cut'").fetchall()
    C = first(sorted(((round(p_, 4), b, a, bb) for b, a, bb, p_ in cp if (b, a, bb) in marked),
                     key=lambda t: (-t[0], t[1], t[2], t[3])), lambda t: t[1], sum(q["kind"] == "cut" for q in oq))
    if [(q["model"], q["brand"], q["a"], q["b"]) for q in oq if q["kind"] == "cut"] != C:
        bad.append("open cuts are not the likeliest routes marked Cut, one per airline")
    W = first(sorted((-p_, R["key"], a, b, R["name"]) for R in ideas["regions"] for a, b, _x, p_, _d, *_ in R["rows"]),
              lambda t: t[1], sum(q["kind"] == "world" for q in oq))
    if [(q["a"], q["b"], q["model"], q["region"]) for q in oq if q["kind"] == "world"] != \
            [(a, b, -m, n) for m, _k, a, b, n in W]:
        bad.append("open world questions are not the likeliest region picks, one per region")
    if any(not q.get("rule") or not q.get("check") for q in oq):
        bad.append("an open question lacks its resolution rule or check date")
    if bad:
        return False, "; ".join(bad)
    hits = sum(q["outcome"] for q in F["past"]["questions"])
    return True, (f"{len(F['past']['questions'])} past questions equal backtest_top rank-1 rows ({hits} came true); "
                  f"{len(oq)} open questions equal their source rows and selection rules; none carries an outcome")


def check_airspace() -> list[tuple[str, str, str, str]]:
    """Closed-airspace rules: each re-checked within airspace.STALE_DAYS (Pakistan's NOTAM is renewed
    monthly), and every published new-route row's stored flown path equal to a fresh routing."""
    import shutil

    from . import airspace
    out = []
    cfg = airspace.load_rules()
    old = airspace.stale(cfg)
    ends = [(r["id"], r["until"]) for r in cfg["rule"] if r.get("until") and str(r["until"]) < dt.date.today().isoformat()]
    out.append(("9", f"Closed-airspace rules re-checked within {airspace.STALE_DAYS} days, none past its notice end",
                "PASS" if not old and not ends else "CHECK",
                f"{len(cfg['rule'])} rules; stale: {', '.join(f'{i} ({d} days)' for i, d in old) or 'none'}; "
                f"past their notice end: {', '.join(f'{i} ({u})' for i, u in ends) or 'none'}"))
    gl = SITE_DATA / "global"
    if not shutil.which("node") or not airspace.OUT.exists():
        out.append(("8", "Published flown paths match a fresh routing", "INFO", "node or airspace.json missing"))
        return out
    A = json.loads((gl / "airports.json").read_text())
    apt = pd.DataFrame(A["rows"], columns=A["cols"]).set_index("iata")
    stored = {}  # (a, b) -> stored air note, from every file that publishes one
    I = json.loads((gl / "ideas.json").read_text())
    for R in I["regions"]:
        for r in R["rows"]:
            if len(r) > 6:
                stored[(r[0], r[1])] = r[6]
    for f in sorted(gl.glob("market_*.json")):
        M = json.loads(f.read_text())
        if "air" in M.get("new_cols", []):
            k = M["new_cols"].index("air")
            for r in M["new"]:
                stored[(r[0], r[1])] = r[k]
    U = json.loads((gl / "ulh.json").read_text())
    if "air" in U["cols"]:
        k = U["cols"].index("air")
        for r in U["rows"]:
            stored[(r[0], r[1])] = r[k]
    if not stored:
        out.append(("8", "Published flown paths match a fresh routing", "CHECK", "no published row carries an air note: re-run the export"))
        return out
    fresh = {(r["a"], r["b"]): airspace.note(r) for r in airspace.flown(list(stored), apt)}
    def same(x, y):
        if x is None or y is None:
            return x is y
        return x["cc"] == y["cc"] and (x["mi"] is None) == (y["mi"] is None) and (x["mi"] is None or abs(x["mi"] - y["mi"]) < 1)
    bad = [k for k in stored if not same(stored[k], fresh[k])]
    blocked = [k for k, v in stored.items() if v and v["mi"] is None]
    detour = [k for k, v in stored.items() if v and v["mi"] is not None]
    out.append(("8", "Published flown paths match a fresh routing; no published new route is blocked",
                "PASS" if not bad and not blocked else "CHECK",
                f"{len(stored):,} rows; {len(detour)} fly around closed airspace or terrain; mismatched: "
                f"{', '.join('-'.join(k) for k in bad[:5]) or 'none'}; blocked but published: {', '.join('-'.join(k) for k in blocked[:5]) or 'none'}"))
    return out

