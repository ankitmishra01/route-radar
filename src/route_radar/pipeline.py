"""Build everything: networks, economics, candidates, models, backtest, live scores.

All outputs land in one DuckDB file, data/route_radar.duckdb (see db.py for the
table dictionary).
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import conformal, costs, db, demand, economics, effects, evaluation, features, network, transborder
from .config import (
    BRANDS,
    FOLDS,
    HORIZON,
    LIVE_YEAR,
    MIN_WEEKLY_RT,
    PROCESSED,
    RECAPTURE_RESALE,
    TEST_YEAR,
    TRAIN_YEARS,
    Window,
)
from .model import (
    EXIT_INTUITION,
    EXIT_PHRASES,
    LAUNCH_INTUITION,
    LAUNCH_PHRASES,
    RouteModel,
    gbm_benchmark,
    metrics,
    precision_at_k,
    reasons,
)


def _fingerprint() -> dict:
    """The input-data fingerprint from data/processed/manifest.json (written by ingest), refreshed if stale."""
    from .ingest import write_manifest

    m = write_manifest()
    return {"sha256": m["fingerprint"], "n_files": m["n_files"]}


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


def _calibration(score: pd.Series, label: pd.Series, bins: int = 10) -> list[dict]:
    """Predicted vs observed rate by score decile (test set)."""
    d = pd.DataFrame({"s": score.to_numpy(), "y": label.to_numpy()})
    d["bin"] = pd.qcut(d.s.rank(method="first"), bins, labels=False)
    g = d.groupby("bin").agg(pred=("s", "mean"), obs=("y", "mean"), n=("y", "size"), hits=("y", "sum"))
    return [{"decile": int(i) + 1, "pred": float(r.pred), "obs": float(r.obs), "n": int(r.n), "hits": int(r.hits)}
            for i, r in g.iterrows()]


def _apply_pax_model(pm: dict, c: pd.DataFrame) -> np.ndarray:
    z = pm["intercept"] + sum(pm["coef"][f] * c[f].astype(float) for f in pm["features"])
    z = z + c.brand.map(pm["brand"]).fillna(0)
    return np.exp(z)


def build() -> None:
    airports = pd.read_parquet(PROCESSED / "airports.parquet")
    _log("monthly routes (T-100, regionals credited to brands)")
    monthly = network.monthly_routes()
    hours = network.monthly_hours()
    labelled = sorted({y for tr, te in FOLDS for y in tr + [te]})  # every window with a known outcome
    feat_years = labelled + [LIVE_YEAR]
    years = sorted({y - k for y in feat_years for k in (0, 1, 2)} | {y + HORIZON for y in labelled})
    win = {y: network.window_routes(monthly, Window(y)) for y in years}
    leg_dist = monthly.groupby(["a", "b"]).dist.mean().rename("dist").reset_index()

    launch_rows, exit_rows, econ_rows, cal_rows, grav = [], [], [], [], {}
    od_all, odb_all, curve_all = {}, {}, {}
    live_od = live_od_brand = live_apts = None
    for y in feat_years:
        w = Window(y)
        _log(f"window {w.label}: demand, economics, candidates")
        od, od_brand = demand.od_pairs(y)
        od = demand.gravity(od)
        grav[y] = od.attrs["gravity_coefs"]
        legs = demand.leg_fares(y, leg_dist)
        routes = win[y]
        hw = hours[(hours.ym >= w.ym_lo) & (hours.ym <= w.ym_hi)]
        econ, cal = economics.route_economics(routes, legs, hw, w)
        od_all[y], odb_all[y], curve_all[y] = od, od_brand, cal.attrs["curve"]
        if y == LIVE_YEAR:
            econ["subsidy"] = economics.eas_subsidy(econ)
            econ["margin_after_subsidy"] = econ.margin + econ.subsidy
            live_curve, live_types = cal.attrs["curve"], cal.attrs["n_types_fit"]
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
    for y in labelled:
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

    # ---------- backtest: every fold; the headline fold (TEST_YEAR) feeds the site ----------
    bt = {}
    pak_rows = []
    scored_rows = []
    for kind, df, feats, base_col, base_sign in [
        ("launch", L, features.LAUNCH_FEATURES, "log_od", 1),
        ("cut", E, features.EXIT_FEATURES, "lf", -1),
    ]:
        folds = []
        for train_years, test_year in FOLDS:
            tr = df[df.window.isin(train_years)]
            te = df[df.window == test_year].copy()
            m = RouteModel(feats).fit(tr, tr.label)
            te["score"] = m.predict(te)
            te["score_gbm"] = gbm_benchmark(tr, tr.label, te, feats)
            te["score_base"] = base_sign * te[base_col].astype(float)
            te["score_rand"] = np.random.default_rng(0).random(len(te))
            f = {
                "train_windows": [Window(y).label for y in train_years],
                "test_window": Window(test_year).label,
                "outcome_window": Window(test_year + HORIZON).label,
                "test_year": test_year,
                "n_train": int(len(tr)), "n_test": int(len(te)), "positives_test": int(te.label.sum()),
                "model": metrics(te.label, te.score),
                "gbm": metrics(te.label, te.score_gbm),
                "baseline": metrics(te.label, te.score_base),
                "baseline_name": "largest unserved market" if kind == "launch" else "lowest load factor",
                "random": metrics(te.label, te.score_rand),
                "calibration": _calibration(te.score, te.label),
            }
            fold_pak = []
            for k in (10, 20):
                for col, name in [("score", "model"), ("score_base", "baseline"), ("score_rand", "random")]:
                    p = precision_at_k(te, col, "label", k)
                    p["kind"], p["method"], p["test_year"] = kind, name, test_year
                    fold_pak.append(p)
            pk = pd.concat(fold_pak)
            for name in ("model", "baseline", "random"):
                s20 = pk[(pk.method == name) & (pk.k == 20)]
                f[f"p_at_20_{name}"] = float(s20.hits.sum() / s20.picks.sum()) if s20.picks.sum() else None
            pak_rows += fold_pak
            folds.append(f)
            if test_year == TEST_YEAR:
                keep = ["brand", "a", "b", "dist", "score", "score_base", "label"]
                top = te.sort_values("score", ascending=False).groupby("brand").head(50)[keep].copy()
                top["kind"] = kind
                top["rank"] = top.groupby("brand").score.rank(ascending=False, method="first").astype(int)
                scored_rows.append(top)
            _log(f"  backtest {kind} test {test_year}: AP model {f['model']['ap']:.3f} vs baseline "
                 f"{f['baseline']['ap']:.3f} vs random {f['random']['ap']:.3f}; P@20 {f['p_at_20_model']:.1%}")
        head = next(f for f in folds if f["test_year"] == TEST_YEAR)
        bt[kind] = {**head, "folds": folds,
                    "mean_p_at_20": {n: float(np.mean([f[f"p_at_20_{n}"] for f in folds]))
                                     for n in ("model", "baseline", "random")},
                    "mean_ap": {n: float(np.mean([f[n]["ap"] for f in folds]))
                                for n in ("model", "baseline", "random", "gbm")}}
    pak = pd.concat(pak_rows, ignore_index=True)

    # ---------- evaluation with uncertainty (evaluation.py): intervals, calibration, ablations, challenger ----------
    _log("evaluation: bootstrap intervals, calibration, ablations, challenger")
    evaluation_res = evaluation.evaluate(L, E, labelled)

    # ---------- live: train on all labelled windows, score LIVE_YEAR ----------
    models = {}
    live = {}
    for kind, df, feats, phrases in [
        ("launch", L, features.LAUNCH_FEATURES, LAUNCH_PHRASES),
        ("cut", E, features.EXIT_FEATURES, EXIT_PHRASES),
    ]:
        lab = df[df.window.isin(labelled)]
        m = RouteModel(feats).fit(lab, lab.label)
        models[kind] = m
        cur = df[df.window == LIVE_YEAR].copy()
        cur["prob"] = m.predict(cur)
        live[kind] = (cur, m, phrases)

    # ---------- market effects measured from history (effects.py) ----------
    eff_spans = [(2021, 2023), (2022, 2024), (2024, 2026)]
    eff = effects.measure(od_all, win, eff_spans)
    eff_diag = effects.diagnostics(od_all, win, eff_spans)
    if eff_diag["pre_trend"]:
        pt = eff_diag["pre_trend"]
        _log(f"  pre-trend ({pt['lead_span']} for pairs treated in {pt['span']}): stimulation lead "
             f"{pt['stimulation_lead']['effect']:+.3f}, fare lead {pt['entry_fares_lead']['effect']:+.3f}; "
             f"permutation p {eff_diag['permutation_p']}")
    _log("  market effects: " + "; ".join(f"{k} {v['effect']:+.3f} [{v['lo']:+.3f}, {v['hi']:+.3f}] n={v['n_treated']}"
                                         for k, v in eff.items() if isinstance(v, dict)))

    def window_params(y: int, E_w: pd.DataFrame) -> dict:
        ew = econ[econ.window == y]
        reg = win[y][win[y].regular]
        return {
            "pm": _pax_model(E_w),
            "cal": cal[cal.window == y].set_index("brand"),
            "curves": economics.fare_curve(ew[["brand", "a", "b", "leg_pax", "leg_rev"]], ew[ew.regular]),
            "med_lf": ew[ew.regular].groupby("brand").lf.median(),
            "gauge": reg.groupby("brand").apply(lambda g: g.seats.sum() / (2 * g.deps.sum())),
            "airtime": costs.airtime_fit(None, monthly[(monthly.ym >= Window(y).ym_lo) & (monthly.ym <= Window(y).ym_hi)]),
            "curve": curve_all[y],
            "od_brand": odb_all[y],
        }

    # Backtests must not see the test launches' outcomes: their effects come only from spans that end
    # by the test window (2021->2023, 2022->2024), never 2024->2026, which is the test outcome period.
    eff_bt = effects.measure(od_all, win, [s for s in eff_spans if s[1] <= TEST_YEAR])

    def size(cur: pd.DataFrame, P: dict, demand_adj: bool, fare_adj: bool, ef: dict | None = None) -> pd.DataFrame:
        """Passengers, schedule, fare, cost and margin of each candidate if its airline launched it.
        Mirrored in site/js/util.js sizeRoute + routeCost. ef: the measured effects to apply (live: all spans)."""
        ef = eff if ef is None else ef
        cur = cur.copy()
        cur["n_comp"] = cur.n_comp_all  # for candidates every airline on the pair is a rival
        x = cur.copy()
        if demand_adj:  # O&D after the launch: measured growth from a first nonstop / one more airline
            x["log_od"] = x.log_od + np.where(x.n_comp_all > 0, ef["entry_pax_any"]["effect"],
                                              ef["stimulation"]["effect"])
        cur["est_pax"] = _apply_pax_model(P["pm"], x)
        # the airline's typical aircraft on a real schedule, never fewer than MIN_WEEKLY_RT a week
        g_b = cur.brand.map(P["gauge"])
        lf_b = cur.brand.map(P["med_lf"])
        cur["est_weekly_rt"] = np.maximum(cur.est_pax / (2 * 52 * g_b * lf_b), MIN_WEEKLY_RT)
        cur["est_seats"] = cur.est_weekly_rt * 52 * 2 * g_b
        cur["est_lf"] = cur.est_pax / cur.est_seats
        c_e = cur.brand.map(lambda b: P["curves"].get(b, (np.log(150), 0.3)))
        curve_fare = np.exp([c + e * np.log(max(d, 50)) for (c, e), d in zip(c_e, cur.dist)])
        cur["est_fare"] = curve_fare * cur.brand.map(P["cal"].k_rev).fillna(1)
        if fare_adj:  # one more airline on an already served pair lowers fares (measured)
            cur["est_fare"] *= np.where(cur.n_comp_all > 0, np.exp(ef["entry_fares_any"]["effect"]), 1.0)
        prof = {k: cur.brand.map(P["cal"][k]).to_numpy() for k in ("brand_factor", "ind_seat", "ind_pax", "ind_asm")}
        nc = costs.new_route_cost(prof, P["curve"], P["airtime"], cur.dist.to_numpy(), g_b.to_numpy(),
                                  cur.est_seats.to_numpy(), cur.est_pax.to_numpy())
        cur["est_cost"] = nc["cost"]
        cur["est_seat_cost_per_seat"] = nc["seat_cost_per_seat"]  # flying the seat, full or empty
        cur["est_pax_cost"] = nc["pax_cost_per_pax"]  # service + sales per passenger carried
        cur["est_air_hours"] = nc["air_hours_per_dep"] * cur.est_seats / g_b
        cur["est_cost_per_seat"] = cur.est_cost / cur.est_seats
        cur["est_revenue"] = cur.est_pax * cur.est_fare
        cur["est_margin"] = cur.est_revenue - cur.est_cost
        cur["est_margin_pct"] = cur.est_margin / cur.est_revenue
        cur["breakeven_lf"] = cur.est_seat_cost_per_seat / (cur.est_fare - cur.est_pax_cost)
        cur["breakeven_fare"] = cur.est_seat_cost_per_seat / lf_b + cur.est_pax_cost
        cur["est_daily_rt"] = cur.est_weekly_rt / 7
        cur["margin_per_hour"] = cur.est_margin / cur.est_air_hours
        # network effect: what the airline already earns from these travellers on connections
        ob = P["od_brand"][["brand", "a", "b", "brand_od_rev"]]
        cur = cur.drop(columns=["brand_od_rev"], errors="ignore").merge(ob, on=["brand", "a", "b"], how="left")
        cur["cannibalized_rev"] = cur.brand_od_rev.fillna(0) * cur.brand.map(P["cal"].k_rev).fillna(1)
        cur["net_margin"] = cur.est_margin - (1 - RECAPTURE_RESALE) * cur.cannibalized_rev
        return cur

    # ---------- backtest of the money estimates (item: are $ figures right?) ----------
    P_test = window_params(TEST_YEAR, E[E.window == TEST_YEAR])
    launched = L[(L.window == TEST_YEAR) & (L.label == 1)]
    actual = econ[(econ.window == TEST_YEAR + HORIZON) & econ.regular][["brand", "a", "b", "pax", "margin", "fare"]]
    sizing_bt = {}
    for name, da, fa in [("plain", False, False), ("demand_adj", True, False), ("demand_fare_adj", True, True)]:
        z = size(launched, P_test, da, fa, eff_bt).merge(actual, on=["brand", "a", "b"], suffixes=("", "_act"))
        err = np.log(z.pax / z.est_pax)
        sizing_bt[name] = {
            "n": int(len(z)), "median_log_err": float(err.median()), "mdape_pax": float((z.est_pax / z.pax - 1).abs().median()),
            "within_1_5x": float((err.abs() <= np.log(1.5)).mean()),
            "fare_median_ratio": float((z.est_fare / z.fare).median()),
            "margin_sign_hit": float(((z.est_margin > 0) == (z.margin > 0)).mean()),
            "profitable_when_predicted": float((z.margin[z.est_margin > 0] > 0).mean()) if (z.est_margin > 0).any() else None,
            "profitable_when_not_predicted": float((z.margin[z.est_margin <= 0] > 0).mean()) if (z.est_margin <= 0).any() else None,
            "pax_err_quantiles": [float(q) for q in err.quantile(np.linspace(0.05, 0.95, 19))],
        }
        _log(f"  sizing backtest {name}: n={len(z)}, median log error {err.median():+.2f}, "
             f"within 1.5x {sizing_bt[name]['within_1_5x']:.0%}, margin sign right {sizing_bt[name]['margin_sign_hit']:.0%}")
    # Choose the variant on the calibration window's launches (sized with that window's data, checked
    # two years later), so the test window above stays a clean out-of-sample report: least-biased
    # passenger estimates; among variants within 0.02 of the best, the one that gets the most
    # profit/loss calls right.
    cal_year = TEST_YEAR - HORIZON
    P_cal = window_params(cal_year, E[E.window == cal_year])
    actual_cal = econ[(econ.window == cal_year + HORIZON) & econ.regular][["brand", "a", "b", "pax", "margin"]]
    launched_cal = L[(L.window == cal_year) & (L.label == 1)]
    # effects for the choice come from spans starting before the selection window, so the launches it
    # is scored on are not the ones the growth effect was measured on (else the adjusted variants fit by construction)
    sel_spans = [s for s in eff_spans if s[0] < cal_year]
    eff_sel = effects.measure(od_all, win, sel_spans) if sel_spans else eff_bt
    sel = {}
    for name, dav, fav in [("plain", False, False), ("demand_adj", True, False), ("demand_fare_adj", True, True)]:
        z = size(launched_cal, P_cal, dav, fav, eff_sel).merge(actual_cal, on=["brand", "a", "b"], suffixes=("", "_act"))
        sel[name] = (abs(float(np.log(z.pax / z.est_pax).median())), float(((z.est_margin > 0) == (z.margin > 0)).mean()))
    bmin = min(v[0] for v in sel.values())
    near = [k for k, v in sel.items() if v[0] <= bmin + 0.02]
    best_var = max(near, key=lambda k: (sel[k][1], k))
    sizing_bt["chosen_on"] = {"window": cal_year, "effect_spans": [f"{a}->{b}" for a, b in (sel_spans or eff_spans)], **{k: {"abs_median_log_err": v[0], "margin_sign_hit": v[1]} for k, v in sel.items()}}
    sizing_bt["chosen"] = best_var
    da, fa = {"plain": (False, False), "demand_adj": (True, False), "demand_fare_adj": (True, True)}[best_var]
    _log(f"  sizing variant used live: {best_var}")

    # ---------- split-conformal passenger range (conformal.py) ----------
    # Calibrate on the launches of an earlier window (sized with that window's data, checked against
    # what they carried two years later), then measure coverage on the test window's launches, which
    # the calibration never saw. The live range pools both windows.
    def size_errors(y: int) -> np.ndarray:
        P_y = window_params(y, E[E.window == y])
        got = econ[(econ.window == y + HORIZON) & econ.regular][["brand", "a", "b", "pax"]]
        z_y = size(L[(L.window == y) & (L.label == 1)], P_y, da, fa, eff_bt).merge(got, on=["brand", "a", "b"], suffixes=("", "_act"))
        return np.log(z_y.pax / z_y.est_pax).to_numpy()

    e_cal, e_test = size_errors(cal_year), size_errors(TEST_YEAR)
    q_lo, q_hi = conformal.band(e_cal, 0.8)
    l_lo, l_hi = conformal.band(np.r_[e_cal, e_test], 0.8)
    pax_interval = {
        "target": 0.8, "method": "split conformal, equal tails, (n+1) finite-sample correction, on log(actual/estimate)",
        "calibration": {"window": cal_year, "n": int(np.isfinite(e_cal).sum()), "lo": q_lo, "hi": q_hi},
        "test": {"window": TEST_YEAR, "n": int(np.isfinite(e_test).sum()), "coverage": conformal.covered(e_test, q_lo, q_hi)},
        "live": {"n": int(np.isfinite(e_cal).sum() + np.isfinite(e_test).sum()), "lo": l_lo, "hi": l_hi},
    }
    _log(f"  passenger range: calibrated on {cal_year} launches [{q_lo:+.2f}, {q_hi:+.2f}] log error; "
         f"covers {pax_interval['test']['coverage']:.0%} of {TEST_YEAR} launches (target 80%)")

    E_live = E[E.window == LIVE_YEAR]
    P_live = window_params(LIVE_YEAR, E_live)
    pm, cal_live, curves, med_lf = P_live["pm"], P_live["cal"], P_live["curves"], P_live["med_lf"]
    reg_gauge = P_live["gauge"]
    airtime = P_live["airtime"]
    econ_live = econ[econ.window == LIVE_YEAR]
    sidx = economics.seasonal_index(monthly, Window(LIVE_YEAR))
    cur, m, phrases = live["launch"]
    cur = size(cur, P_live, da, fa)
    # Chance of making money, measured not simulated: a logistic curve fitted on 2024-window
    # launches, from their estimated margin (% of revenue, clipped) to whether they made money in
    # 2026. The sextile bands are kept beside it as a check on the curve.
    from sklearn.linear_model import LogisticRegression
    zb = size(launched, P_test, da, fa).merge(actual, on=["brand", "a", "b"], suffixes=("", "_act"))
    CLIP = (-0.25, 0.25)  # beyond ±25% the estimate says little more about the sign
    xb = zb.est_margin_pct.clip(*CLIP).to_numpy()[:, None]
    lr = LogisticRegression(C=1e6).fit(xb, (zb.margin > 0).astype(int))
    edges = [float(e) for e in np.quantile(zb.est_margin_pct, np.linspace(0, 1, 7))[1:-1]]
    band = np.searchsorted(edges, zb.est_margin_pct, side="right")
    profit_cal = {
        "a": float(lr.intercept_[0]), "b": float(lr.coef_[0][0]), "clip": list(CLIP), "n": int(len(zb)),
        "bands": [{"from": None if k == 0 else edges[k - 1], "n": int((band == k).sum()),
                   "made_money": float((zb.margin[band == k] > 0).mean()),
                   "curve": float(lr.predict_proba(xb[band == k])[:, 1].mean())} for k in range(len(edges) + 1)],
    }
    _log(f"  chance of profit = logistic(a + b*margin%): a={profit_cal['a']:.3f}, b={profit_cal['b']:.3f}; bands (observed vs curve): "
         + ", ".join(f"{x['made_money']:.0%}/{x['curve']:.0%}" for x in profit_cal["bands"]))
    cur["p_profit"] = lr.predict_proba(cur.est_margin_pct.clip(*CLIP).to_numpy()[:, None])[:, 1]
    # Publish the most likely launches among routes estimated to make money: the
    # backtest scores the raw likelihood ranking, the list adds the profit screen.
    top_launch = (cur[cur.net_margin > 0].sort_values("prob", ascending=False)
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

    # one action per flown route
    cut_prob = cur_e.set_index(["brand", "a", "b"]).prob
    econ_act = econ_live[econ_live.regular & econ_live.brand.isin(live_brands)]  # regular routes of live airlines
    actions = economics.route_action(econ_act, cut_prob, med_lf)
    # robustness: a Cut must survive every other way of splitting overheads
    votes = pd.Series(0, index=actions.index)
    for mode in ("dep", "pax", "asm"):
        alt = economics.route_action(economics.reallocate(econ_live, cal_live.reset_index(), mode), cut_prob, med_lf)
        alt = actions[["brand", "a", "b"]].merge(alt, on=["brand", "a", "b"], how="left")
        votes += (alt.action.to_numpy() == "Cut").astype(int)
    actions["cut_votes"] = votes + (actions.action == "Cut").astype(int)  # of 4 allocations
    fragile = (actions.action == "Cut") & (actions.cut_votes < 4)
    _log(f"  cuts robust to overhead allocation: {int(((actions.action == 'Cut') & ~fragile).sum())} "
         f"of {int((actions.action == 'Cut').sum())}; the rest become Watch")
    actions.loc[fragile, "action"] = "Watch"
    actions = actions.merge(econ_act[["brand", "a", "b", "pax", "lf", "revenue", "cost", "margin", "subsidy",
                                       "beyond_rev", "conn_share", "dist", "margin_per_hour"]], on=["brand", "a", "b"])
    actions = actions.sort_values(["brand", "action", "margin"]).reset_index(drop=True)
    ct = actions.pivot_table(index="brand", columns="action", values="a", aggfunc="count", fill_value=0)
    _log("  route actions per airline:\n" + ct.to_string())
    eas = pd.read_parquet(PROCESSED / "eas.parquet")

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
            "k_rev": float(cal_live.loc[b, "k_rev"]), "casm": float(cal_live.loc[b, "casm"]),
            "brand_factor": float(cal_live.loc[b, "brand_factor"]), "ind_seat": float(cal_live.loc[b, "ind_seat"]),
            "ind_pax": float(cal_live.loc[b, "ind_pax"]), "ind_asm": float(cal_live.loc[b, "ind_asm"]),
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
        "cost_curve": {"a": live_curve[0], "b": live_curve[1], "n_types": live_types,
                       "note": "direct cost per airborne hour = exp(a + b*ln(seats per departure)), Form 41 P-5.2"},
        "airtime": {"c": airtime[0], "k": airtime[1], "note": "airborne hours per departure = c + k*miles"},
        "effects": eff,
        "effects_diagnostics": eff_diag,
        "sizing_backtest": sizing_bt,
        "pax_interval": pax_interval,
        "profit_calibration": profit_cal,
        "recapture_resale": RECAPTURE_RESALE,
        "folds": [{"train": [Window(y).label for y in tr], "test": Window(te).label} for tr, te in FOLDS],
        "windows": {"train": [Window(y).label for y in TRAIN_YEARS], "test": Window(TEST_YEAR).label,
                    "live": Window(LIVE_YEAR).label, "horizon_years": HORIZON},
        "gravity": {str(k): {kk: float(vv) for kk, vv in v.items()} for k, v in grav.items()},
        "pax_model": pm,
        "models": {k: v.to_json() for k, v in models.items()},
        "backtest": bt,
        "evaluation": evaluation_res,
        "data_fingerprint": _fingerprint(),
        "live_brands": live_brands,
        "ended_brands": {b: int(last_month.get(b, 0)) for b in ended},
    }
    _log("Canada–US routes")
    tb_meta, tb_tables = transborder.build(network.regional_map()[1])
    meta["transborder"] = tb_meta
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
        route_actions=actions,
        eas_contracts=eas,
        seasonal_index=sidx.reset_index().rename(columns={i: f"m{i:02d}" for i in range(1, 13)}),
        precision_at_k=pak,
        backtest_top=pd.concat(scored_rows, ignore_index=True),
        live_pairs=live_od,
        live_pair_brand=live_od_brand,
        live_brand_airports=live_apts,
        live_prev_served=prev_served,
        **tb_tables,
        meta=meta,
    )
    _log("done")
