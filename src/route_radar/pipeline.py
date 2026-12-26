"""Build everything: networks, economics, candidates, models, backtest, live scores.

All outputs land in one DuckDB file, data/route_radar.duckdb (see db.py for the
table dictionary).
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import db, demand, economics, features, network
from .config import MIN_WEEKLY_RT, BRANDS, HORIZON, LIVE_YEAR, PROCESSED, TEST_YEAR, TRAIN_YEARS, Window
from .model import (EXIT_INTUITION, EXIT_PHRASES, LAUNCH_INTUITION, LAUNCH_PHRASES, RouteModel,
                    gbm_benchmark, metrics, precision_at_k, reasons)


def _log(msg: str) -> None:
    print(f"[build] {msg}", flush=True)


def _pax_model(ex: pd.DataFrame) -> dict:
    """OLS: log(route passengers) on demand + network features, fit on flown routes.

    Used to size a hypothetical new route ("routes like this carry ~N passengers").
    """
    feats = ["log_grav", "log_od", "hub_big", "hub_small", "log_dist", "n_comp"]
    d = ex[(ex.months_active >= 10) & (ex.pax > 0)].copy()
    d = d[np.isfinite(d[feats].astype(float)).all(axis=1)]
    X = d[feats].astype(float).to_numpy()
    B = np.column_stack([np.ones(len(d)), X] + [(d.brand == b).astype(float) for b in BRANDS])
    y = np.log(d.pax.to_numpy())
    beta, *_ = np.linalg.lstsq(B, y, rcond=None)
    resid = y - B @ beta
    return {"features": feats, "intercept": float(beta[0]),
            "coef": dict(zip(feats, beta[1:1 + len(feats)].round(5).tolist())),
            "brand": dict(zip(BRANDS, beta[1 + len(feats):].round(5).tolist())),
            "r2": float(1 - resid.var() / y.var())}


def _apply_pax_model(pm: dict, c: pd.DataFrame) -> np.ndarray:
    z = pm["intercept"] + sum(pm["coef"][f] * c[f].astype(float) for f in pm["features"])
    z = z + c.brand.map(pm["brand"]).fillna(0)
    return np.exp(z)


def build() -> None:
    airports = pd.read_parquet(PROCESSED / "airports.parquet")
    _log("monthly routes (T-100, regionals credited to brands)")
    monthly = network.monthly_routes()
    years = sorted({y - k for y in TRAIN_YEARS + [TEST_YEAR, LIVE_YEAR] for k in (0, 1, 2)}
                   | {y + HORIZON for y in TRAIN_YEARS + [TEST_YEAR]})
    win = {y: network.window_routes(monthly, Window(y)) for y in years}
    leg_dist = monthly.groupby(["a", "b"]).dist.mean().rename("dist").reset_index()

    launch_rows, exit_rows, econ_rows, cal_rows, grav = [], [], [], [], {}
    live_od = live_od_brand = live_apts = None
    for y in TRAIN_YEARS + [TEST_YEAR, LIVE_YEAR]:
        w = Window(y)
        _log(f"window {w.label}: demand, economics, candidates")
        od, od_brand = demand.od_pairs(y)
        od = demand.gravity(od)
        grav[y] = od.attrs["gravity_coefs"]
        legs = demand.leg_fares(y, leg_dist)
        routes = win[y]
        econ, cal = economics.route_economics(routes, legs, w)
        econ["window"] = y
        cal["window"] = y
        econ_rows.append(econ)
        cal_rows.append(cal)
        apts = network.brand_airports(routes)
        if y == LIVE_YEAR:
            live_od, live_od_brand, live_apts = od, od_brand, apts
        L = features.launch_candidates(w, routes, win[y - 1], win[y - 2], apts, od, od_brand, airports)
        E = features.exit_candidates(w, routes, win[y - 1], win[y - 2], apts, od, od_brand)
        E = E.merge(econ[["brand", "a", "b", "revenue", "cost", "margin", "margin_pct", "fare", "fare_source"]],
                    on=["brand", "a", "b"], how="left")
        E["margin_pct"] = E.margin_pct.fillna(0).clip(-1, 1)
        if y + HORIZON in win:
            out = win[y + HORIZON][["brand", "a", "b", "regular", "absent"]]
            L = L.merge(out, on=["brand", "a", "b"], how="left")
            L["label"] = L.regular.fillna(False).astype(int)
            E = E.drop(columns=["regular", "absent"], errors="ignore").merge(out, on=["brand", "a", "b"], how="left")
            E["label"] = E.absent.fillna(True).astype(int)  # gone from the data = exited
            L = L.drop(columns=["regular", "absent"])
            E = E.drop(columns=["regular", "absent"])
        L["window"], E["window"] = y, y
        launch_rows.append(L)
        exit_rows.append(E)
        _log(f"  {len(L):,} launch candidates, {len(E):,} flown routes")

    L = pd.concat(launch_rows, ignore_index=True)
    E = pd.concat(exit_rows, ignore_index=True)
    econ = pd.concat(econ_rows, ignore_index=True)
    cal = pd.concat(cal_rows, ignore_index=True)

    # Brands that stop reporting before an outcome window ends (merger into another
    # certificate, shutdown) would turn every route into a fake "exit". Exclude them
    # from that window's labels, and from live recommendations.
    last_month = monthly.groupby("brand").ym.max()
    for y in TRAIN_YEARS + [TEST_YEAR]:
        cutoff = Window(y + HORIZON).ym_hi - 2
        gone = last_month[last_month < cutoff].index.tolist()
        if gone:
            _log(f"  window {y}: excluding {gone} from labels (stopped reporting before {cutoff})")
            L = L[~((L.window == y) & L.brand.isin(gone))]
            E = E[~((E.window == y) & E.brand.isin(gone))]
    live_brands = last_month[last_month >= Window(LIVE_YEAR).ym_hi - 1].index.tolist()
    ended = sorted(set(BRANDS) - set(live_brands))
    _log(f"  live brands: {live_brands}; no recent flights reported: {ended}")
    L = L[(L.window != LIVE_YEAR) | L.brand.isin(live_brands)]
    E = E[(E.window != LIVE_YEAR) | E.brand.isin(live_brands)]

    # ---------- backtest: train on TRAIN_YEARS, test on TEST_YEAR ----------
    bt = {}
    pak_rows = []
    scored_rows = []
    for kind, df, feats, base_col, base_sign in [
        ("launch", L, features.LAUNCH_FEATURES, "log_od", 1),
        ("cut", E, features.EXIT_FEATURES, "lf", -1),
    ]:
        tr = df[df.window.isin(TRAIN_YEARS)]
        te = df[df.window == TEST_YEAR].copy()
        m = RouteModel(feats).fit(tr, tr.label)
        te["score"] = m.predict(te)
        te["score_gbm"] = gbm_benchmark(tr, tr.label, te, feats)
        te["score_base"] = base_sign * te[base_col].astype(float)
        te["score_rand"] = np.random.default_rng(0).random(len(te))
        bt[kind] = {
            "train_windows": [Window(y).label for y in TRAIN_YEARS],
            "test_window": Window(TEST_YEAR).label,
            "outcome_window": Window(TEST_YEAR + HORIZON).label,
            "n_train": int(len(tr)), "n_test": int(len(te)), "positives_test": int(te.label.sum()),
            "model": metrics(te.label, te.score),
            "gbm": metrics(te.label, te.score_gbm),
            "baseline": metrics(te.label, te.score_base),
            "baseline_name": "largest unserved market" if kind == "launch" else "lowest load factor",
            "random": metrics(te.label, te.score_rand),
        }
        keep = ["brand", "a", "b", "dist", "score", "score_base", "label"]
        top = te.sort_values("score", ascending=False).groupby("brand").head(50)[keep].copy()
        top["kind"] = kind
        top["rank"] = top.groupby("brand").score.rank(ascending=False, method="first").astype(int)
        scored_rows.append(top)
        for k in (10, 20):
            for col, name in [("score", "model"), ("score_base", "baseline"), ("score_rand", "random")]:
                p = precision_at_k(te, col, "label", k)
                p["kind"], p["method"] = kind, name
                pak_rows.append(p)
        pk = pd.concat([x for x in pak_rows if x.kind.iloc[0] == kind])
        for name in ("model", "baseline", "random"):
            s = pk[(pk.method == name) & (pk.k == 20)]
            bt[kind][f"p_at_20_{name}"] = float(s.hits.sum() / (20 * len(s))) if len(s) else None
        _log(f"  backtest {kind}: AP model {bt[kind]['model']['ap']:.3f} vs baseline "
             f"{bt[kind]['baseline']['ap']:.3f} vs random {bt[kind]['random']['ap']:.3f}")
    pak = pd.concat(pak_rows, ignore_index=True)

    # ---------- live: train on all labelled windows, score LIVE_YEAR ----------
    models = {}
    live = {}
    for kind, df, feats, phrases in [
        ("launch", L, features.LAUNCH_FEATURES, LAUNCH_PHRASES),
        ("cut", E, features.EXIT_FEATURES, EXIT_PHRASES),
    ]:
        lab = df[df.window.isin(TRAIN_YEARS + [TEST_YEAR])]
        m = RouteModel(feats).fit(lab, lab.label)
        models[kind] = m
        cur = df[df.window == LIVE_YEAR].copy()
        cur["prob"] = m.predict(cur)
        live[kind] = (cur, m, phrases)

    # size and price the launch candidates
    E_live = E[E.window == LIVE_YEAR]
    pm = _pax_model(E_live)
    cal_live = cal[cal.window == LIVE_YEAR].set_index("brand")
    econ_live = econ[econ.window == LIVE_YEAR]
    curves = economics.fare_curve(
        econ_live[["brand", "a", "b", "leg_pax", "leg_rev"]], econ_live[econ_live.regular])
    med_lf = econ_live[econ_live.regular].groupby("brand").lf.median()
    stage = econ_live.groupby("brand").apply(lambda g: g.asm.sum() / g.seats.sum())
    sidx = economics.seasonal_index(monthly, Window(LIVE_YEAR))

    cur, m, phrases = live["launch"]
    # n_comp is defined for flown routes as rivals excluding self; for candidates all brands are rivals
    cur["n_comp"] = cur.n_comp_all
    cur["est_pax"] = _apply_pax_model(pm, cur)
    # A route is flown on a real schedule with the airline's typical aircraft: the
    # schedule demand fills at the airline's usual load factor, but never fewer than
    # MIN_WEEKLY_RT round trips a week (thin markets pay for the empty seats).
    reg_gauge = gauge = (win[LIVE_YEAR][win[LIVE_YEAR].regular].groupby("brand")
                         .apply(lambda g: g.seats.sum() / (2 * g.deps.sum())))
    g_b = cur.brand.map(gauge)
    lf_b = cur.brand.map(med_lf)
    cur["est_weekly_rt"] = np.maximum(cur.est_pax / (2 * 52 * g_b * lf_b), MIN_WEEKLY_RT)
    cur["est_seats"] = cur.est_weekly_rt * 52 * 2 * g_b
    cur["est_lf"] = cur.est_pax / cur.est_seats
    c_e = cur.brand.map(lambda b: curves.get(b, (np.log(150), 0.3)))
    curve_fare = np.exp([c + e * np.log(max(d, 50)) for (c, e), d in zip(c_e, cur.dist)])
    cur["est_fare"] = curve_fare * cur.brand.map(cal_live.k_rev).fillna(1)
    cur["est_cost_per_seat"] = (cur.dist * cur.brand.map(cal_live.k_cost)
                                * (cur.dist / cur.brand.map(stage)) ** economics.STAGE_ELASTICITY)
    cur["est_revenue"] = cur.est_pax * cur.est_fare
    cur["est_cost"] = cur.est_seats * cur.est_cost_per_seat
    cur["est_margin"] = cur.est_revenue - cur.est_cost
    cur["est_margin_pct"] = cur.est_margin / cur.est_revenue
    cur["breakeven_lf"] = cur.est_cost_per_seat / cur.est_fare
    cur["breakeven_fare"] = cur.est_cost_per_seat / lf_b
    cur["est_daily_rt"] = cur.est_weekly_rt / 7
    # Publish the most likely launches among routes estimated to make money: the
    # backtest scores the raw likelihood ranking, the list adds the profit screen.
    top_launch = (cur[cur.est_margin > 0].sort_values("prob", ascending=False)
                  .groupby("brand").head(25).copy())
    top_launch["reasons"] = [json.dumps(r) for r in reasons(m, top_launch, phrases, intuition=LAUNCH_INTUITION)]
    seas = [economics.season_advice_new(a, b, sidx) for a, b in zip(top_launch.a, top_launch.b)]
    top_launch["season"] = [s["season"] for s in seas]
    top_launch["peak_months"] = [s["peak_months"] for s in seas]

    cur_e, m_e, phrases_e = live["cut"]
    top_cut = cur_e.sort_values("prob", ascending=False).groupby("brand").head(25).copy()
    top_cut["reasons"] = [json.dumps(r) for r in reasons(m_e, top_cut, phrases_e, intuition=EXIT_INTUITION)]
    econ_cols = [c for c in econ_live.columns if c.startswith(("margin_m", "lf_m"))]
    top_cut = top_cut.merge(econ_live[["brand", "a", "b"] + econ_cols + [f"seats_m{i:02d}" for i in range(1, 13)]],
                            on=["brand", "a", "b"], how="left", suffixes=("", "_e"))
    adv = [economics.season_advice_existing(r) for _, r in top_cut.iterrows()]
    top_cut["season"] = [a["season"] for a in adv]

    # seasonal trims across the whole live network
    trims = econ_live[econ_live.regular].copy()
    adv = [economics.season_advice_existing(r) for _, r in trims.iterrows()]
    trims["season_verdict"] = [a["season"] for a in adv]
    trims["trim_months"] = [a["trim_months"] for a in adv]
    trims["flown_months"] = [a.get("flown_months", "") for a in adv]

    # brand profiles for the in-browser Route Checker
    growth = (win[LIVE_YEAR].groupby("brand").deps.sum() / win[LIVE_YEAR - 1].groupby("brand").deps.sum() - 1)
    reg_live = win[LIVE_YEAR][win[LIVE_YEAR].regular]
    brand_profile = {}
    for b in live_brands:
        g = reg_live[reg_live.brand == b]
        if g.empty or b not in cal_live.index:
            continue
        c, e = curves.get(b, (np.log(150), 0.3))
        brand_profile[b] = {
            "name": BRANDS[b], "routes": int(len(g)), "max_dist": float(g.dist.max()),
            "growth": float(np.clip(growth.get(b, 0), -0.5, 1.0)), "med_lf": float(med_lf.get(b, 0.8)),
            "stage": float(stage.get(b)), "k_rev": float(cal_live.loc[b, "k_rev"]),
            "k_cost": float(cal_live.loc[b, "k_cost"]), "casm": float(cal_live.loc[b, "casm"]),
            "fare_c": float(c), "fare_e": float(e), "gauge": float(reg_gauge.get(b)),
        }
    prev_served = pd.concat([win[LIVE_YEAR - 1][win[LIVE_YEAR - 1].regular],
                             win[LIVE_YEAR - 2][win[LIVE_YEAR - 2].regular]])[["brand", "a", "b"]].drop_duplicates()
    cand_live = L[L.window == LIVE_YEAR]
    p_cut = live["launch"][0].prob
    thresholds = {"launch_p90": float(p_cut.quantile(0.90)), "launch_p75": float(p_cut.quantile(0.75)),
                  "launch_p99": float(p_cut.quantile(0.99)), "launch_mean": float(p_cut.mean()),
                  "n_candidates": int(len(cand_live)),
                  "quantiles": [float(x) for x in p_cut.quantile(np.linspace(0, 1, 101)).to_numpy()]}

    meta = {
        "brand_profile": brand_profile,
        "thresholds": thresholds,
        "stage_elasticity": economics.STAGE_ELASTICITY,
        "windows": {"train": [Window(y).label for y in TRAIN_YEARS], "test": Window(TEST_YEAR).label,
                    "live": Window(LIVE_YEAR).label, "horizon_years": HORIZON},
        "gravity": {str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in grav.items()},
        "pax_model": pm,
        "models": {k: v.to_json() for k, v in models.items()},
        "backtest": bt,
        "live_brands": live_brands,
        "ended_brands": {b: int(last_month.get(b, 0)) for b in ended},
    }
    _log("writing DuckDB")
    db.write(
        airports=airports,
        monthly=monthly,
        route_economics=econ,
        calibration=cal,
        launch_candidates=L,
        flown_routes=E,
        launch_recs=top_launch,
        cut_recs=top_cut,
        seasonal_trims=trims,
        seasonal_index=sidx.reset_index().rename(columns={i: f"m{i:02d}" for i in range(1, 13)}),
        precision_at_k=pak,
        backtest_top=pd.concat(scored_rows, ignore_index=True),
        live_pairs=live_od,
        live_pair_brand=live_od_brand,
        live_brand_airports=live_apts,
        live_prev_served=prev_served,
        meta=meta,
    )
    _log("done")
