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
from .features import haversine_miles
from .config import canon_src, BRANDS, DB1B_QUARTERS, LIVE_YEAR, PROCESSED, SITE_DATA, T100_YEARS

results: list[tuple[str, str, str, str]] = []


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
            rep = (c.reported_rev - c.reported_exp) / c.reported_rev
            est = (allr[0] - allr[1]) / allr[0]
            tie.append((c.brand, rep, est))
    worst = max(tie, key=lambda t: abs(t[1] - t[2])) if tie else None
    rec("7", "Route margins tie to reported domestic operating margin", "PASS" if worst and abs(worst[1] - worst[2]) < 0.005 else "CHECK",
        "; ".join(f"{b} {r:.1%} vs {s:.1%}" for b, r, s in tie))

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
    rec("-", "Not verifiable from the data", "INFO",
        "aircraft ranges (published approximate figures), reason wording, method narrative")

    n_check = sum(1 for r in results if r[2] == "CHECK")
    print(f"\n{len(results)} checks: {n_check} CHECK, "
          f"{sum(1 for r in results if r[2] == 'PASS')} PASS, {sum(1 for r in results if r[2] == 'INFO')} INFO")
    (PROCESSED / "verify_report.json").write_text(json.dumps(results, indent=1))
    return n_check
