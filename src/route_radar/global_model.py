"""Global estimate: yearly passengers a nonstop between two airports would carry, learned from
every observed 2024 route (US, UK, Europe) with features that exist for every airport on Earth.

It is a gravity model (Poisson regression on logs): bigger, richer catchments trade more,
distance and borders trade less. It estimates traffic *if a nonstop runs*, because every
training pair is a flown route. Its honest error comes from hiding whole regions and predicting
them (see holdout()).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from . import features_global as fg, observed
from .config import RAW
from .sources.names import airports

FEATURES = ["lpop_lo", "lpop_hi", "lgdp_lo", "lgdp_hi", "lwd_lo", "lwd_hi", "large_n",
            "ldist", "same_country"]
HOLDOUT = {  # region name -> test whether a pair touches it
    "United Kingdom": lambda c: c.isin(["GB", "JE", "GG", "IM"]),
    "Canada (transborder)": lambda c: c.eq("CA"),
    "Southern Europe (ES, IT, PT, GR)": lambda c: c.isin(["ES", "IT", "PT", "GR"]),
    "Asia, Africa, Latin America, Oceania": None,  # any pair with one end on those continents
}


def airport_table() -> pd.DataFrame:
    a = airports().rename(columns={"iata_code": "iata"})
    raw = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False,
                      usecols=["iata_code", "latitude_deg", "longitude_deg"]).rename(
        columns={"iata_code": "iata", "latitude_deg": "lat", "longitude_deg": "lon"})
    a = a.merge(raw.drop_duplicates("iata"), on="iata")
    a = a[a.type.isin(["large_airport", "medium_airport"])].drop_duplicates("iata")
    return fg.airport_features(a[["iata", "name", "municipality", "lat", "lon", "iso_country", "type"]]).set_index("iata")


def haversine_mi(lat1, lon1, lat2, lon2):
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(lon2 - lon1)
    h = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 3958.8 * 2 * np.arcsin(np.sqrt(h))


def pair_features(A: pd.DataFrame, B: pd.DataFrame) -> pd.DataFrame:
    """A, B: airport rows aligned by position. Symmetric features (lo/hi order)."""
    pa, pb = np.log1p(A.catch_pop.to_numpy()), np.log1p(B.catch_pop.to_numpy())
    ga = np.log(A.gdp_pc.astype(float).fillna(15000).to_numpy())
    gb = np.log(B.gdp_pc.astype(float).fillna(15000).to_numpy())
    wa, wb = np.log1p(A.wd_pax.astype(float).to_numpy()), np.log1p(B.wd_pax.astype(float).to_numpy())  # NaN = unknown
    d = haversine_mi(A.lat.to_numpy(), A.lon.to_numpy(), B.lat.to_numpy(), B.lon.to_numpy())
    ld = np.log(np.maximum(d, 50))
    return pd.DataFrame({
        "lpop_lo": np.minimum(pa, pb), "lpop_hi": np.maximum(pa, pb),
        "lgdp_lo": np.minimum(ga, gb), "lgdp_hi": np.maximum(ga, gb),
        "lwd_lo": np.fmin(wa, wb), "lwd_hi": np.fmax(wa, wb),
        "large_n": A.large.to_numpy() + B.large.to_numpy(),
        "ldist": ld,
        "same_country": (A.iso_country.to_numpy() == B.iso_country.to_numpy()).astype(int),
        "dist_mi": d,
    })


MIN_PAX = 10_000  # a regular route: about 3 weekly round trips on a 70-seat plane carries ~17k a year.
# US DOT counts every charter and air-taxi pair (70% under 10k); Eurostat lists none under 10k.
# The same floor on every source keeps the regions comparable and matches what we estimate:
# traffic on a regular nonstop.


def training(apt: pd.DataFrame) -> pd.DataFrame:
    o = observed.build()
    o = o[o.a.isin(apt.index) & o.b.isin(apt.index) & (o.a != o.b) & (o.pax >= MIN_PAX)].reset_index(drop=True)
    X = pair_features(apt.loc[o.a].reset_index(), apt.loc[o.b].reset_index())
    return pd.concat([o[["a", "b", "pax", "source", "ca", "cb"]], X], axis=1)


def fit(df: pd.DataFrame):
    m = HistGradientBoostingRegressor(loss="poisson", max_iter=400, learning_rate=0.05, max_leaf_nodes=31,
                                      min_samples_leaf=40, l2_regularization=1.0, random_state=0)
    return m.fit(df[FEATURES].to_numpy(float), df.pax.to_numpy())


def predict(m, X: pd.DataFrame) -> np.ndarray:
    return m.predict(X[FEATURES].to_numpy(float))


def continents() -> dict[str, str]:
    c = pd.read_csv(RAW / "ourairports" / "countries.csv", keep_default_na=False)
    return dict(zip(c.code, c.continent))


def holdout(df: pd.DataFrame, residuals: list | None = None) -> pd.DataFrame:
    rows = []
    cont = continents()
    for name, test in HOLDOUT.items():
        if test is None:
            far = {"AS", "AF", "SA", "OC"}
            mask = df.ca.map(cont).isin(far) | df.cb.map(cont).isin(far)
        else:
            mask = test(df.ca) | test(df.cb)
        tr, te = df[~mask], df[mask]
        m = fit(tr)
        p = predict(m, te)
        f = np.exp(np.abs(np.log(np.maximum(p, 1) / te.pax.to_numpy())))
        if residuals is not None:
            residuals.append(pd.DataFrame({"region": name, "ratio": te.pax.to_numpy() / np.maximum(p, 1)}))
        rows.append({"region": name, "routes": int(len(te)), "median_factor": float(np.median(f)),
                     "within_2x": float((f <= 2).mean()), "within_3x": float((f <= 3).mean()),
                     "bias": float(np.exp(np.median(np.log(np.maximum(p, 1) / te.pax.to_numpy()))))})
    return pd.DataFrame(rows)


# ---- part 2: how often do comparable pairs have a regular nonstop at all? ----
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from .sources.eurostat import REPORTERS  # noqa: E402

# Countries whose sources list every route from their airports, so a missing pair means no route.
COVERED = {"US", "GB"} | {("GR" if c == "el" else c.upper()) for c in REPORTERS if c != "cz"}


def all_pairs(apt: pd.DataFrame, obs: pd.DataFrame) -> pd.DataFrame:
    """Every pair between an active covered airport and any scheduled large/medium airport,
    labelled 1 when a regular route (MIN_PAX+) was observed in 2024."""
    active = set(obs.a) | set(obs.b)
    sched = apt[apt["size"] >= 3] if "size" in apt else apt
    cov = [i for i in apt.index if apt.at[i, "iso_country"] in COVERED and i in active]
    part = list(sched.index)
    a = np.repeat(cov, len(part)); b = np.tile(part, len(cov))
    keep = a != b
    a, b = a[keep], b[keep]
    lo, hi = np.where(a < b, a, b), np.where(a < b, b, a)
    P = pd.DataFrame({"a": lo, "b": hi}).drop_duplicates().reset_index(drop=True)
    reg = set(zip(obs.a[obs.pax >= MIN_PAX], obs.b[obs.pax >= MIN_PAX]))
    P["y"] = [int((x, y) in reg) for x, y in zip(P.a, P.b)]
    X = pair_features(apt.loc[P.a].reset_index(), apt.loc[P.b].reset_index())
    P = pd.concat([P, X], axis=1)
    P["ca"], P["cb"] = apt.iso_country.reindex(P.a).to_numpy(), apt.iso_country.reindex(P.b).to_numpy()
    return P


def fit_exists(P: pd.DataFrame):
    m = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.08, max_leaf_nodes=31,
                                       min_samples_leaf=100, l2_regularization=1.0, random_state=0)
    return m.fit(P[FEATURES].to_numpy(float), P.y.to_numpy())


def holdout_exists(P: pd.DataFrame) -> pd.DataFrame:
    cont = continents()
    rows = []
    for name, test in HOLDOUT.items():
        if test is None:
            far = {"AS", "AF", "SA", "OC"}
            mask = P.ca.map(cont).isin(far) | P.cb.map(cont).isin(far)
        else:
            mask = test(P.ca) | test(P.cb)
        m = fit_exists(P[~mask])
        te = P[mask]
        p = m.predict_proba(te[FEATURES].to_numpy(float))[:, 1]
        rows.append({"region": name, "pairs": int(len(te)), "routes": int(te.y.sum()),
                     "predicted_routes": round(float(p.sum())), "auc": float(roc_auc_score(te.y, p))})
    return pd.DataFrame(rows)
