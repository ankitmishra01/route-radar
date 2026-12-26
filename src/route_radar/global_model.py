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
            "ldist", "same_country", "lconn_lo", "lconn_hi"]
HOLDOUT = {  # region name -> test whether a pair touches it
    "United Kingdom": lambda c: c.isin(["GB", "JE", "GG", "IM"]),
    "Canada (transborder)": lambda c: c.eq("CA"),
    "Southern Europe (ES, IT, PT, GR)": lambda c: c.isin(["ES", "IT", "PT", "GR"]),
    "Brazil": lambda c: c.eq("BR"),
    "Australia": lambda c: c.eq("AU"),
    "Asia, Africa, Latin America, Oceania": None,  # any pair with one end on those continents
}


def airport_table() -> pd.DataFrame:
    a = airports().rename(columns={"iata_code": "iata"})
    raw = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False,
                      usecols=["iata_code", "latitude_deg", "longitude_deg"]).rename(
        columns={"iata_code": "iata", "latitude_deg": "lat", "longitude_deg": "lon"})
    a = a.merge(raw.drop_duplicates("iata"), on="iata")
    a = a[a.type.isin(["large_airport", "medium_airport"])].drop_duplicates("iata")
    apt = fg.airport_features(a[["iata", "name", "municipality", "lat", "lon", "iso_country", "type"]]).set_index("iata")
    return add_connectivity(apt, observed.build())


def haversine_mi(lat1, lon1, lat2, lon2):
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(lon2 - lon1)
    h = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 3958.8 * 2 * np.arcsin(np.sqrt(h))


def add_connectivity(apt: pd.DataFrame, obs: pd.DataFrame) -> pd.DataFrame:
    """How many countries each airport has a regular route to, in the sources (count of partner
    countries), plus the countries reached by exactly one route, so a pair's own route can be left
    out of its airports' counts (otherwise the feature would give away the answer)."""
    reg = obs[obs.pax >= MIN_PAX]
    ctry = apt.iso_country
    e = pd.concat([pd.DataFrame({"x": reg.a, "c": reg.b.map(ctry)}), pd.DataFrame({"x": reg.b, "c": reg.a.map(ctry)})]).dropna()
    n = e.groupby(["x", "c"]).size()
    apt = apt.copy()
    apt["conn_n"] = n.groupby(level=0).size().reindex(apt.index).fillna(0).astype(int)
    single = n[n == 1].reset_index().groupby("x").c.agg(lambda v: ",".join(sorted(v)))
    apt["conn_single"] = single.reindex(apt.index).fillna("")
    return apt


def regular_set(obs: pd.DataFrame) -> set:
    r = obs[obs.pax >= MIN_PAX]
    return set(zip(r.a, r.b))


def _conn(A, B, reg) -> np.ndarray:
    n = A.conn_n.to_numpy(float) if "conn_n" in A else np.zeros(len(A))
    if reg is None or "conn_single" not in A:
        return np.log1p(n)
    ia, ib = A["iata"].to_numpy(), B["iata"].to_numpy()
    own = np.array([bool(sa) and (min(x, y), max(x, y)) in reg and cb in sa.split(",")
                    for x, y, cb, sa in zip(ia, ib, B.iso_country.to_numpy(), A.conn_single.to_numpy())], dtype=bool)
    return np.log1p(np.maximum(n - own, 0))


def pair_features(A: pd.DataFrame, B: pd.DataFrame, reg: set | None = None) -> pd.DataFrame:
    """A, B: airport rows aligned by position. Symmetric features (lo/hi order). reg: the set of
    regular observed pairs (a < b), to leave a pair's own route out of the connectivity counts."""
    pa, pb = np.log1p(A.catch_pop.to_numpy()), np.log1p(B.catch_pop.to_numpy())
    ga = np.log(A.gdp_pc.astype(float).fillna(15000).to_numpy())
    gb = np.log(B.gdp_pc.astype(float).fillna(15000).to_numpy())
    wa, wb = np.log1p(A.wd_pax.astype(float).to_numpy()), np.log1p(B.wd_pax.astype(float).to_numpy())  # NaN = unknown
    d = haversine_mi(A.lat.to_numpy(), A.lon.to_numpy(), B.lat.to_numpy(), B.lon.to_numpy())
    ld = np.log(np.maximum(d, 50))
    ca, cb = _conn(A, B, reg), _conn(B, A, reg)
    return pd.DataFrame({
        "lconn_lo": np.minimum(ca, cb), "lconn_hi": np.maximum(ca, cb),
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
    X = pair_features(apt.loc[o.a].reset_index(), apt.loc[o.b].reset_index(), regular_set(o))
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
COVERED = {"US", "GB", "BR"} | {("GR" if c == "el" else c.upper()) for c in REPORTERS if c != "cz"}
# Australia's source counts international routes only, so its airports join when BITRE is loaded:
# their domestic pairs stay out of the "no route" examples (see all_pairs).


def all_pairs(apt: pd.DataFrame, obs: pd.DataFrame) -> pd.DataFrame:
    """Every pair between an active covered airport and any scheduled large/medium airport,
    labelled 1 when a regular route (MIN_PAX+) was observed in 2024."""
    active = set(obs.a) | set(obs.b)
    sched = apt[apt["size"] >= 3] if "size" in apt else apt
    covered = COVERED | ({"AU"} if obs.source.eq("Australia BITRE").any() else set())
    cov = [i for i in apt.index if apt.at[i, "iso_country"] in covered and i in active]
    part = list(sched.index)
    a = np.repeat(cov, len(part)); b = np.tile(part, len(cov))
    keep = a != b
    a, b = a[keep], b[keep]
    lo, hi = np.where(a < b, a, b), np.where(a < b, b, a)
    P = pd.DataFrame({"a": lo, "b": hi}).drop_duplicates().reset_index(drop=True)
    ctry = apt.iso_country
    # Australian domestic pairs are not in BITRE (international only): not evidence of no route
    P = P[~(ctry.reindex(P.a).eq("AU").to_numpy() & ctry.reindex(P.b).eq("AU").to_numpy())].reset_index(drop=True)
    reg = regular_set(obs)
    P["y"] = [int((x, y) in reg) for x, y in zip(P.a, P.b)]
    X = pair_features(apt.loc[P.a].reset_index(), apt.loc[P.b].reset_index(), reg)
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
