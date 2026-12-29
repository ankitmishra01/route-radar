"""Model evaluation with uncertainty: bootstrap intervals, paired tests, calibration,
ablations, regularisation choice and a champion/challenger comparison.

Everything here is out of time: a model is trained only on windows whose outcomes were
known before its test window (train year + HORIZON <= test year), and scored on the test
window's real outcomes. Run inside `pipeline.build` (results go to meta["evaluation"]) or on
its own with `route-radar evaluate`, which reads the candidate tables from DuckDB.

Intervals are percentile bootstraps (B draws, fixed seed so the published numbers repeat):
- precision@k resamples airlines (the unit a reader cares about), then picks within each
  airline (two-stage cluster bootstrap);
- AUC, AP and calibration resample candidate routes, stratified by label so every draw has
  positives;
- model-vs-baseline differences are paired: the same resampled airlines (or rows) for both
  scores, so the interval is on the difference itself, with a one-sided bootstrap p-value.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

import duckdb
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.isotonic import IsotonicRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from .config import BRANDS, HORIZON
from .model import EXIT_INTUITION, LAUNCH_INTUITION, RouteModel

B_DEFAULT = 1000
SEED = 20261228
Json = dict[str, Any]
ALPHAS = (0.1, 0.3, 1.0, 2.0, 5.0, 10.0, 30.0)

# Feature groups for ablation (drop one group, refit, re-score). Airline fixed effects are a group too.
GROUPS = {
    "launch": {
        "demand": ["log_od", "log_mkt_od", "log_brand_od", "brand_od_share", "nonstop_share"],
        "gravity model": ["log_grav"],
        "geography and fleet": ["log_dist", "dist_ratio"],
        "fares": ["fare_per_mile"],
        "competition": ["n_comp_all", "log_comp_seats"],
        "network": ["hub_big", "hub_small", "both_stations", "prev_served"],
        "airline growth": ["brand_growth"],
    },
    "cut": {
        "load factor": ["lf", "lf_gap"],
        "traffic trend": ["log_pax", "pax_yoy", "deps_yoy", "new_route", "months_frac", "late_share"],
        "competition": ["n_comp", "comp_seat_share", "brand_od_share"],
        "market and geography": ["log_od", "log_dist", "dist_ratio"],
        "network": ["hub_big", "hub_small", "prev_served"],
        "airline growth": ["brand_growth"],
        "economics": ["margin_pct"],
    },
}


# ---------------------------------------------------------------- folds

def expanding_folds(labelled: Sequence[int], horizon: int = HORIZON) -> list[tuple[list[int], int]]:
    """Rolling-origin folds: each test window trains on every labelled window whose outcome
    was already known at the test window (year + horizon <= test year)."""
    ys = sorted(labelled)
    out = []
    for t in ys:
        tr = [y for y in ys if y + horizon <= t]
        if tr:
            out.append((tr, t))
    return out


# ---------------------------------------------------------------- point metrics

def p_at_k(df: pd.DataFrame, score: str, k: int = 20) -> float:
    """Pooled precision@k: hits in every airline's top k over all picks."""
    hits = n = 0
    for _, g in df.groupby("brand"):
        top = g.nlargest(k, score)
        hits += int(top.label.sum())
        n += len(top)
    return hits / n if n else float("nan")


def _hits_by_brand(df: pd.DataFrame, score: str, k: int) -> dict[str, np.ndarray]:
    return {str(b): g.nlargest(k, score).label.to_numpy(dtype=float) for b, g in df.groupby("brand")}


def brier(y: np.ndarray, p: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def log_loss(y: np.ndarray, p: np.ndarray) -> float:
    p = np.clip(p, 1e-7, 1 - 1e-7)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    """Expected calibration error with equal-mass bins (rare events make equal-width bins empty)."""
    order = np.argsort(p)
    err = 0.0
    for idx in np.array_split(order, bins):
        if len(idx):
            err += len(idx) / len(p) * abs(p[idx].mean() - y[idx].mean())
    return float(err)


def reliability(y: np.ndarray, p: np.ndarray, bins: int = 10) -> list[Json]:
    order = np.argsort(p)
    return [{"predicted": float(p[i].mean()), "observed": float(y[i].mean()), "n": int(len(i))}
            for i in np.array_split(order, bins) if len(i)]


# ---------------------------------------------------------------- bootstrap

def _ci(draws: np.ndarray, point: float) -> Json:
    d = draws[np.isfinite(draws)]
    lo, hi = (np.percentile(d, [2.5, 97.5]) if len(d) else (np.nan, np.nan))
    return {"value": float(point), "lo": float(lo), "hi": float(hi)}


def p_at_k_ci(df: pd.DataFrame, scores: Sequence[str], k: int = 20, B: int = B_DEFAULT,
              seed: int = SEED, versus: str | None = None) -> Json:
    """Two-stage cluster bootstrap of pooled precision@k for several score columns.
    With `versus`, also the paired difference (score - versus) and a one-sided p-value
    P(diff <= 0)."""
    rng = np.random.default_rng(seed)
    hits = {s: _hits_by_brand(df, s, k) for s in scores}
    brands = sorted(hits[scores[0]])
    draws = {s: np.empty(B) for s in scores}
    for i in range(B):
        bs = rng.choice(brands, size=len(brands), replace=True)
        # one pick-resampling index per airline draw, shared across scores (paired); an airline with
        # fewer than k candidates has fewer picks, the same count for every score (as p_at_k counts them)
        idx = [rng.integers(0, max(len(hits[scores[0]][b]), 1), size=len(hits[scores[0]][b])) for b in bs]
        for s in scores:
            num = den = 0.0
            for b, ix in zip(bs, idx):
                h = hits[s][b]
                if len(h) == 0:
                    continue
                sel = h[ix]
                num += sel.sum()
                den += len(sel)
            draws[s][i] = num / den if den else np.nan
    out = {s: _ci(draws[s], p_at_k(df, s, k)) for s in scores}
    if versus:
        for s in scores:
            if s == versus:
                continue
            d = draws[s] - draws[versus]
            out[f"{s}_minus_{versus}"] = {**_ci(d, out[s]["value"] - out[versus]["value"]),
                                          "p_one_sided": float(np.mean(d <= 0))}
    return out


def row_metric_ci(y: np.ndarray, scores: dict[str, np.ndarray], fn: Callable[[np.ndarray, np.ndarray], float],
                  B: int = B_DEFAULT, seed: int = SEED, versus: str | None = None) -> Json:
    """Stratified (by label) row bootstrap of a metric for several scores, paired."""
    rng = np.random.default_rng(seed)
    pos, neg = np.flatnonzero(y == 1), np.flatnonzero(y == 0)
    draws = {s: np.empty(B) for s in scores}
    for i in range(B):
        ix = np.concatenate([rng.choice(pos, len(pos)), rng.choice(neg, len(neg))])
        for s, v in scores.items():
            draws[s][i] = fn(y[ix], v[ix])
    out = {s: _ci(draws[s], fn(y, v)) for s, v in scores.items()}
    if versus:
        for s in scores:
            if s != versus:
                d = draws[s] - draws[versus]
                out[f"{s}_minus_{versus}"] = {**_ci(d, out[s]["value"] - out[versus]["value"]),
                                              "p_one_sided": float(np.mean(d <= 0))}
    return out


# ---------------------------------------------------------------- challenger

class MonotoneGBM:
    """Gradient-boosted trees with monotone constraints taken from the same intuition maps
    the explanations use (a feature that should raise the outcome can only raise it), plus
    airline indicators. The constraint keeps the trees' answers explainable in the same
    direction as the logistic model's reasons."""

    def __init__(self, features: list[str], intuition: dict[str, int], seed: int = 0):
        self.features = features
        self.cst = [int(intuition.get(f, 0)) for f in features] + [0] * len(BRANDS)
        self.clf = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
                                                  l2_regularization=1.0, monotonic_cst=self.cst,
                                                  random_state=seed)

    def _X(self, d: pd.DataFrame) -> pd.DataFrame:
        x = d[self.features].astype(float).replace([np.inf, -np.inf], np.nan)
        for b in BRANDS:
            x[f"brand_{b}"] = (d.brand == b).astype(float)
        return x

    def fit(self, d: pd.DataFrame, y: pd.Series) -> MonotoneGBM:
        self.clf.fit(self._X(d), y)
        return self

    def predict(self, d: pd.DataFrame) -> np.ndarray:
        return np.asarray(self.clf.predict_proba(self._X(d))[:, 1], dtype=float)

    def importance(self, d: pd.DataFrame, y: np.ndarray, B: int = 5, seed: int = SEED) -> dict[str, float]:
        """Permutation importance on held-out data: drop in AP when a feature is shuffled."""
        rng = np.random.default_rng(seed)
        X = self._X(d)
        base = average_precision_score(y, self.clf.predict_proba(X)[:, 1])
        out = {}
        for f in self.features:
            drops = []
            for _ in range(B):
                Xp = X.copy()
                Xp[f] = rng.permutation(Xp[f].to_numpy())
                drops.append(base - average_precision_score(y, self.clf.predict_proba(Xp)[:, 1]))
            out[f] = float(np.mean(drops))
        return dict(sorted(out.items(), key=lambda kv: -kv[1]))


# ---------------------------------------------------------------- the full evaluation

def _fold_eval(kind: str, df: pd.DataFrame, feats: list[str], folds: list[tuple[list[int], int]],
               base_col: str, base_sign: int, B: int) -> list[Json]:
    intuition = LAUNCH_INTUITION if kind == "launch" else EXIT_INTUITION
    out = []
    for tr_years, te_year in folds:
        tr = df[df.window.isin(tr_years)]
        te = df[df.window == te_year].copy()
        lr = RouteModel(feats).fit(tr, tr.label)
        gb = MonotoneGBM(feats, intuition).fit(tr, tr.label)
        te["model"] = lr.predict(te)
        te["challenger"] = gb.predict(te)
        te["baseline"] = base_sign * te[base_col].astype(float)
        y = te.label.to_numpy(dtype=float)
        sc = {c: te[c].to_numpy(dtype=float) for c in ("model", "challenger", "baseline")}
        out.append({
            "train": tr_years, "test": te_year, "n_test": int(len(te)), "positives": int(y.sum()),
            "p_at_20": p_at_k_ci(te, ["model", "challenger", "baseline"], 20, B, versus="baseline"),
            "challenger_vs_model_p_at_20": p_at_k_ci(te, ["challenger", "model"], 20, B, versus="model")[
                "challenger_minus_model"],
            "ap": row_metric_ci(y, sc, average_precision_score, B // 4, versus="model"),
            "auc": row_metric_ci(y, sc, roc_auc_score, B // 4, versus="model"),
            "calibration": {
                "brier": row_metric_ci(y, {"model": sc["model"]}, brier, B // 4)["model"],
                "log_loss": row_metric_ci(y, {"model": sc["model"]}, log_loss, B // 4)["model"],
                "ece": row_metric_ci(y, {"model": sc["model"]}, ece, B // 4)["model"],
                "base_rate": float(y.mean()), "mean_predicted": float(sc["model"].mean()),
                "reliability": reliability(y, sc["model"]),
            },
            "challenger_importance": gb.importance(te, y) if te_year == folds[-1][1] else None,
            "_scores": te[["brand", "label", "model"]],
        })
    return out


def _recalibration(folds: list[Json]) -> Json | None:
    """Fit isotonic recalibration on an earlier fold's out-of-time scores, test on the next. A check only:
    the earlier fold's outcomes arrive after the next fold's forecast date, so it is adopted live only if it
    helps, and the published model does not use it unless "adopted"."""
    if len(folds) < 2:
        return None
    a, b = folds[-2]["_scores"], folds[-1]["_scores"]
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0, y_max=1).fit(a.model, a.label)
    y, p = b.label.to_numpy(dtype=float), b.model.to_numpy(dtype=float)
    q = iso.predict(p)
    return {"fit_on": folds[-2]["test"], "tested_on": folds[-1]["test"],
            "ece_before": ece(y, p), "ece_after": ece(y, q), "brier_before": brier(y, p), "brier_after": brier(y, q),
            "adopted": bool(ece(y, q) < ece(y, p) and brier(y, q) <= brier(y, p))}


def _ablation(kind: str, df: pd.DataFrame, feats: list[str], fold: tuple[list[int], int]) -> list[Json]:
    tr = df[df.window.isin(fold[0])]
    te = df[df.window == fold[1]].copy()
    te["full"] = RouteModel(feats).fit(tr, tr.label).predict(te)
    full_p, full_ap = p_at_k(te, "full"), average_precision_score(te.label, te.full)
    rows = [{"dropped": "nothing (full model)", "p_at_20": full_p, "ap": full_ap}]
    variants = [(g, [f for f in feats if f not in cols], True) for g, cols in GROUPS[kind].items()]
    variants.append(("airline fixed effects", feats, False))
    for name, fs, fe in variants:
        te["v"] = RouteModel(fs, use_brand_fe=fe).fit(tr, tr.label).predict(te)
        rows.append({"dropped": name, "p_at_20": p_at_k(te, "v"), "ap": float(average_precision_score(te.label, te.v)),
                     "delta_p_at_20": p_at_k(te, "v") - full_p,
                     "delta_ap": float(average_precision_score(te.label, te.v) - full_ap)})
    return rows


def _alpha_search(df: pd.DataFrame, feats: list[str], folds: list[tuple[list[int], int]]) -> Json | None:
    """Sensitivity of the L2 strength: pick on the earlier fold, report on the last. Not a forecast-time
    choice: the earlier fold's outcomes arrive after the last fold's forecast date (2023 window labels are
    known Sep 2025; the 2024 forecast is made Sep 2024), so the strength in use stays fixed (in_use)."""
    if len(folds) < 2:
        return None
    (tr_a, te_a), (tr_b, te_b) = folds[-2], folds[-1]
    grid = []
    for a in ALPHAS:
        tr, te = df[df.window.isin(tr_a)], df[df.window == te_a].copy()
        te["s"] = RouteModel(feats, alpha=a).fit(tr, tr.label).predict(te)
        tr2, te2 = df[df.window.isin(tr_b)], df[df.window == te_b].copy()
        te2["s"] = RouteModel(feats, alpha=a).fit(tr2, tr2.label).predict(te2)
        grid.append({"alpha": a, "ap_select": float(average_precision_score(te.label, te.s)),
                     "p_at_20_select": p_at_k(te, "s"),
                     "ap_report": float(average_precision_score(te2.label, te2.s)), "p_at_20_report": p_at_k(te2, "s")})
    best = max(grid, key=lambda r: r["ap_select"])
    return {"selected_on": te_a, "reported_on": te_b, "grid": grid, "chosen_alpha": best["alpha"],
            "in_use": float(RouteModel(feats).alpha), "lookahead": te_a + HORIZON > te_b}


def spec_intervals(kind: str, df: pd.DataFrame, feats: list[str], folds: Sequence[tuple[list[int], int]],
                   base_col: str, base_sign: int, B: int) -> list[Json]:
    """Intervals for the pre-specified folds the site's headline uses (config.FOLDS), so the
    published number keeps its original definition and gains an interval."""
    out = []
    for tr_years, te_year in folds:
        tr, te = df[df.window.isin(tr_years)], df[df.window == te_year].copy()
        te["model"] = RouteModel(feats).fit(tr, tr.label).predict(te)
        te["baseline"] = base_sign * te[base_col].astype(float)
        out.append({"train": list(tr_years), "test": te_year,
                    "p_at_20": p_at_k_ci(te, ["model", "baseline"], 20, B, versus="baseline")})
    return out


def evaluate(L: pd.DataFrame, E: pd.DataFrame, labelled: Sequence[int], B: int = B_DEFAULT) -> Json:
    from .config import FOLDS
    from .features import EXIT_FEATURES, LAUNCH_FEATURES

    folds = expanding_folds(labelled)
    res: Json = {"folds": [{"train": tr, "test": te} for tr, te in folds], "bootstrap_draws": B, "seed": SEED,
                 "method": "rolling-origin (expanding window) folds; 95% percentile bootstrap intervals; "
                           "precision@20 resamples airlines then picks; AP/AUC/calibration resample routes "
                           "stratified by outcome; differences are paired"}
    for kind, df, feats, base_col, sign in [("launch", L, LAUNCH_FEATURES, "log_od", 1),
                                            ("cut", E, EXIT_FEATURES, "lf", -1)]:
        df = df[df.window.isin(labelled)]
        fe = _fold_eval(kind, df, feats, folds, base_col, sign, B)
        recal = _recalibration(fe)
        last = fe[-1]
        ch, cm = last["p_at_20"]["challenger"], last["p_at_20"]["model"]
        promote = ch["lo"] > cm["hi"]
        res[kind] = {
            "spec_folds": spec_intervals(kind, df, feats, FOLDS, base_col, sign, B),
            "folds": [{k: v for k, v in f.items() if k != "_scores"} for f in fe],
            "recalibration": recal,
            "ablation": _ablation(kind, df, feats, folds[-1]),
            "alpha_search": _alpha_search(df, feats, folds),
            "champion": "challenger" if promote else "model",
            "champion_rule": "the gradient-boosted challenger replaces the logistic model only if its whole 95% "
                             "precision@20 interval on the latest fold sits above the logistic model's interval",
        }
    return res


def from_duckdb(con: duckdb.DuckDBPyConnection, B: int = B_DEFAULT) -> Json:
    L = con.execute("SELECT * FROM launch_candidates").df().rename(columns={"window_year": "window"})
    E = con.execute("SELECT * FROM flown_routes").df().rename(columns={"window_year": "window"})
    labelled = sorted(int(y) for y in L[L.label.notna()].window.unique())
    return evaluate(L, E, labelled, B)
