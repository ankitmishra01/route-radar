"""Interpretable route models: standardised logistic regression + per-row reasons.

Logistic regression is deliberately simple: every recommendation can be
explained as "these features pushed the probability up/down", and the same
coefficients run in the browser for the Route Checker.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score

from .config import BRANDS


@dataclass
class RouteModel:
    features: list[str]
    use_brand_fe: bool = True
    alpha: float = 2.0  # L2 strength, fixed; evaluation._alpha_search reports how much other strengths would change
    mean_: pd.Series | None = None
    std_: pd.Series | None = None
    clf: LogisticRegression | None = None
    columns_: list[str] = field(default_factory=list)

    def _fitted(self) -> tuple[pd.Series, pd.Series, LogisticRegression]:
        if self.mean_ is None or self.std_ is None or self.clf is None:
            raise RuntimeError("RouteModel used before fit()")
        return self.mean_, self.std_, self.clf

    def _design(self, df: pd.DataFrame, fit: bool = False) -> pd.DataFrame:
        X = df[self.features].astype(float).replace([np.inf, -np.inf], np.nan)
        if fit:
            self.mean_ = X.mean()
            self.std_ = X.std().replace(0, 1)
        assert self.mean_ is not None and self.std_ is not None
        X = ((X - self.mean_) / self.std_).fillna(0).clip(-5, 5)
        if self.use_brand_fe:
            for b in BRANDS:
                X[f"brand_{b}"] = (df.brand == b).astype(float)
        if fit:
            self.columns_ = list(X.columns)
        return X[self.columns_]

    def fit(self, df: pd.DataFrame, y: pd.Series) -> RouteModel:
        X = self._design(df, fit=True)
        self.clf = LogisticRegression(alpha=self.alpha, max_iter=2000)
        self.clf.fit(X, y)
        return self

    def predict(self, df: pd.DataFrame) -> np.ndarray:
        _, _, clf = self._fitted()
        return np.asarray(clf.predict_proba(self._design(df))[:, 1], dtype=float)

    def contributions(self, df: pd.DataFrame) -> pd.DataFrame:
        """Per-row feature contributions to the log-odds (coef x standardised value)."""
        X = self._design(df)
        coef = pd.Series(self._fitted()[2].coef_[0], index=self.columns_)
        return X[self.features] * coef[self.features]

    def to_json(self) -> dict[str, Any]:
        mean, std, clf = self._fitted()
        coef = dict(zip(self.columns_, clf.coef_[0].round(5).tolist()))
        return {
            "intercept": float(clf.intercept_[0]),
            "features": self.features,
            "mean": mean.round(5).to_dict(),
            "std": std.round(5).to_dict(),
            "coef": coef,
        }


def gbm_benchmark(train: pd.DataFrame, ytr: pd.Series, test: pd.DataFrame, feats: list[str]) -> np.ndarray:
    """Gradient-boosted trees as a robustness check against the linear model."""
    def X(d: pd.DataFrame) -> pd.DataFrame:
        x = d[feats].astype(float).replace([np.inf, -np.inf], np.nan)
        for b in BRANDS:
            x[f"brand_{b}"] = (d.brand == b).astype(float)
        return x
    m = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.05, max_leaf_nodes=31,
                                       l2_regularization=1.0, random_state=0)
    m.fit(X(train), ytr)
    return np.asarray(m.predict_proba(X(test))[:, 1], dtype=float)


def metrics(y: np.ndarray, score: np.ndarray) -> dict[str, float | None]:
    if len(np.unique(y)) < 2:
        return {"auc": None, "ap": None, "base_rate": float(np.mean(y))}
    return {"auc": float(roc_auc_score(y, score)), "ap": float(average_precision_score(y, score)),
            "base_rate": float(np.mean(y))}


def precision_at_k(df: pd.DataFrame, score_col: str, label_col: str, k: int) -> pd.DataFrame:
    """Per brand: share of the top-k scored routes that actually happened."""
    rows = []
    for b, g in df.groupby("brand"):
        top = g.nlargest(k, score_col)
        rows.append({"brand": b, "k": k, "hits": int(top[label_col].sum()), "picks": len(top),
                     "precision": float(top[label_col].mean()) if len(top) else np.nan,
                     "n_candidates": len(g), "n_positive": int(g[label_col].sum())})
    return pd.DataFrame(rows)


LAUNCH_PHRASES = {
    "log_od": ("big existing passenger flow", "little passenger demand today"),
    "log_mkt_od": ("large city-pair market", "small city-pair market"),
    "log_grav": ("demand model expects strong nonstop traffic", "demand model expects weak traffic"),
    "brand_od_share": ("airline already carries these passengers via connections", "passengers fly other airlines"),
    "log_brand_od": ("airline already sells many tickets here", "airline sells few tickets here"),
    "log_dist": ("longer flight", "short flight"),
    "dist_ratio": ("long flight for this fleet", "comfortably within the fleet's range"),
    "fare_per_mile": ("high fares per mile", "low fares per mile"),
    "n_comp_all": ("market already proven by other airlines", "no one else flies it"),
    "log_comp_seats": ("rivals fly lots of seats", "little rival capacity"),
    "hub_big": ("anchored at one of the airline's big bases", "no strong base at either end"),
    "hub_small": ("airline is strong at both ends", "weak presence at the smaller end"),
    "both_stations": ("airline already serves both airports", "would need a new station"),
    "prev_served": ("airline flew it recently (resumption)", "never flown recently"),
    "brand_growth": ("airline is growing", "airline is shrinking"),
    "nonstop_share": ("travellers here already fly nonstop", "travellers mostly connect today"),
}
EXIT_PHRASES = {
    "lf": ("planes fly full", "planes fly emptier"),
    "lf_gap": ("load factor above the airline's norm", "load factor below the airline's norm"),
    "log_pax": ("busy route", "thin route"),
    "pax_yoy": ("passengers growing", "passengers falling"),
    "deps_yoy": ("frequency added", "frequency cut"),
    "new_route": ("new route (still proving itself)", "established route"),
    "months_frac": ("flown year-round", "seasonal only"),
    "late_share": ("flying rising through the year", "flying already winding down"),
    "n_comp": ("many rivals", "few rivals"),
    "comp_seat_share": ("rivals hold most seats", "airline dominates the seats"),
    "brand_od_share": ("airline owns the market", "airline has a small market share"),
    "log_od": ("large market", "small market"),
    "log_dist": ("long route", "short route"),
    "dist_ratio": ("near fleet's range limit", "well within range"),
    "hub_big": ("connects to a big base", "no big base"),
    "hub_small": ("strong at both ends", "weak at the smaller end"),
    "brand_growth": ("airline is growing", "airline is shrinking"),
    "margin_pct": ("estimated margin is healthy", "estimated margin is poor"),
    "prev_served": ("long-standing route", "recent addition"),
}


# +1: a high value should raise the modelled outcome; -1: lower it; 0: either reads fine.
# Correlated features can carry "backwards" coefficients inside the model; a driver
# whose direction would read as nonsense ("serves both airports" as a reason against)
# is left out of the reasons. Mirrored in site/js/util.js.
LAUNCH_INTUITION = {
    "log_od": 1, "log_mkt_od": 1, "log_grav": 1, "brand_od_share": 1, "log_brand_od": 1, "log_dist": 0,
    "dist_ratio": -1, "fare_per_mile": 1, "n_comp_all": 0, "log_comp_seats": 0, "hub_big": 1, "hub_small": 1,
    "both_stations": 1, "prev_served": 1, "brand_growth": 1, "nonstop_share": 0,
}
EXIT_INTUITION = {  # outcome = route gets cut
    "lf": -1, "lf_gap": -1, "log_pax": -1, "pax_yoy": -1, "deps_yoy": -1, "new_route": 1, "months_frac": -1,
    "late_share": -1, "n_comp": 1, "comp_seat_share": 1, "brand_od_share": -1, "log_od": -1, "log_dist": 0,
    "dist_ratio": 1, "hub_big": -1, "hub_small": -1, "brand_growth": -1, "margin_pct": -1, "prev_served": -1,
}


def reasons(model: RouteModel, df: pd.DataFrame, phrases: dict[str, tuple[str, str]], n: int = 3,
            intuition: dict[str, int] | None = None) -> list[list[str]]:
    """Top-n plain-English drivers per row (features that raise the probability)."""
    intuition = intuition or {}
    contrib = model.contributions(df)
    X = df[model.features].astype(float)
    mean, sd, _ = model._fitted()
    std = (X - mean) / sd
    out = []
    for i in range(len(df)):
        row = contrib.iloc[i].sort_values(ascending=False)
        rs: list[str] = []
        for f, v in row.items():
            f = str(f)
            if v <= 0.05 or len(rs) >= n:
                break
            high = std.iloc[i][f] > 0
            d = intuition.get(f, 0)
            if d and (high != (d > 0)):
                continue  # direction would read backwards
            hi, lo = phrases.get(f, (f, f))
            rs.append(hi if high else lo)
        out.append(rs)
    return out
