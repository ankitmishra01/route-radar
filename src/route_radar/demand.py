"""Passenger demand and fares from the DB1B 10% ticket sample.

* od_pairs: annual origin-destination passengers per airport pair (both
  directions), how many already fly nonstop, average fare, and how many of
  those passengers each brand already carries (usually via a connection).
* leg_fares: each ticket's fare split across its flight legs in proportion to
  leg distance (standard mileage proration), giving average revenue per
  passenger for every brand x leg.
* gravity: a Poisson (PPML) gravity model of O&D demand with airport fixed
  effects, used to estimate demand on a pair *if* it had nonstop service.
"""
from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
import duckdb
from scipy import sparse
from sklearn.linear_model import PoissonRegressor

from .db import DETERMINISTIC
from .config import canon_sql, canon_src, BRANDS, DB1B_QUARTERS, DB1B_SAMPLE_FACTOR, PROCESSED


def _files(year: int) -> list[str]:
    return [str(PROCESSED / f"db1b_{y}_{q}.parquet") for y, q in DB1B_QUARTERS[year]]


def od_pairs(year: int) -> pd.DataFrame:
    con = duckdb.connect(config=DETERMINISTIC)
    brands = tuple(BRANDS)
    k = DB1B_SAMPLE_FACTOR
    od = con.execute(
        f"""
        WITH m AS (
          SELECT least(Origin, Dest) AS a, greatest(Origin, Dest) AS b,
                 least(o_mkt, d_mkt) AS ma, greatest(o_mkt, d_mkt) AS mb,
                 TkCarrier AS tk, coupons, pax, fare_rev, nonstop_miles
          FROM {canon_src(str(_files(year)), 'Origin', 'Dest')})
        SELECT a, b, min(ma) AS ma, min(mb) AS mb,
               sum(pax) * {k} AS od_pax,
               sum(CASE WHEN coupons = 1 THEN pax ELSE 0 END) / sum(pax) AS nonstop_share,
               sum(fare_rev) / sum(pax) AS od_fare,
               min(nonstop_miles) AS gc_miles
        FROM m GROUP BY a, b
        """
    ).df()
    by_brand = con.execute(
        f"""
        SELECT least(Origin, Dest) AS a, greatest(Origin, Dest) AS b, TkCarrier AS brand,
               sum(pax) * {k} AS brand_od_pax, sum(fare_rev) * {k} AS brand_od_rev
        FROM {canon_src(str(_files(year)), 'Origin', 'Dest')}
        WHERE TkCarrier IN {brands}
        GROUP BY ALL
        """
    ).df()
    mkt = od.groupby(["ma", "mb"]).od_pax.sum().rename("mkt_od_pax").reset_index()
    od = od.merge(mkt, on=["ma", "mb"], how="left")
    # fixed row order: downstream floating-point sums and seeded draws must not depend on it
    od = od.sort_values(["a", "b"]).reset_index(drop=True)
    by_brand = by_brand.sort_values(["a", "b", "brand"]).reset_index(drop=True)
    return od, by_brand


def leg_fares(year: int, leg_dist: pd.DataFrame) -> pd.DataFrame:
    """Brand x leg: sampled passengers and prorated fare revenue (annual, scaled up).

    beyond_rev: for connecting itineraries, the fare prorated to their OTHER legs, i.e.
    revenue this flight feeds to the rest of the network (lost if the leg is cut and those
    passengers do not rebook). conn_pax: passengers on the leg who connect."""
    con = duckdb.connect(config=DETERMINISTIC)
    con.register("ld", leg_dist)  # columns a, b, dist
    brands = tuple(BRANDS)
    k = DB1B_SAMPLE_FACTOR
    return con.execute(
        f"""
        WITH m AS (
          SELECT row_number() OVER () AS mid, string_split(AirportGroup, ':') AS apts,
                 TkCarrier AS brand, pax, fare_rev
          FROM {canon_src(str(_files(year)), 'Origin', 'Dest')}
          WHERE TkCarrier IN {brands}),
        legs AS (
          SELECT mid, brand, pax, fare_rev,
                 least({canon_sql('apts[i]')}, {canon_sql('apts[i + 1]')}) AS a,
                 greatest({canon_sql('apts[i]')}, {canon_sql('apts[i + 1]')}) AS b
          FROM (SELECT *, unnest(range(1, len(apts))) AS i FROM m)),
        legs_d AS (
          SELECT l.*, coalesce(ld.dist, 500) AS dist FROM legs l LEFT JOIN ld USING (a, b)),
        itin AS (
          -- total distance of each itinerary market, to prorate its fare
          SELECT *, sum(dist) OVER (PARTITION BY mid) AS tot, count(*) OVER (PARTITION BY mid) AS nlegs
          FROM legs_d)
        SELECT brand, a, b, sum(pax) * {k} AS leg_pax,
               sum(fare_rev * dist / tot) * {k} AS leg_rev,
               sum(CASE WHEN nlegs > 1 THEN fare_rev * (1 - dist / tot) ELSE 0 END) * {k} AS beyond_rev,
               sum(CASE WHEN nlegs > 1 THEN pax ELSE 0 END) * {k} AS conn_pax
        FROM itin GROUP BY ALL
        """
    ).df().sort_values(["brand", "a", "b"]).reset_index(drop=True)


def gravity(od: pd.DataFrame) -> pd.DataFrame:
    """PPML gravity: od_pax ~ exp(FE_a + FE_b + b1 log(dist) + b2 log(dist)^2 + b3 nonstop_share).

    b3 is an association, not a causal effect: airlines put nonstops where demand
    already is, so it overstates how much a new nonstop would stimulate traffic.

    Returns od with `grav_ns` = predicted annual O&D passengers if the pair had
    full nonstop service (nonstop_share = 1).
    """
    d = od[(od.gc_miles > 0)].copy()
    apts = pd.Index(sorted(set(d.a) | set(d.b)))
    ia, ib = apts.get_indexer(d.a), apts.get_indexer(d.b)
    n = len(d)
    rows = np.r_[np.arange(n), np.arange(n)]
    cols = np.r_[ia, ib]
    fe = sparse.csr_matrix((np.ones(2 * n), (rows, cols)), shape=(n, len(apts)))
    ld = np.log(d.gc_miles.to_numpy())
    ld = (ld - ld.mean()) / ld.std()
    ns = d.nonstop_share.to_numpy()
    X = sparse.hstack([fe, sparse.csr_matrix(np.c_[ld, ld ** 2, ns])]).tocsr()
    y = d.od_pax.to_numpy() / 1000.0  # scale for numerical stability
    model = PoissonRegressor(alpha=1e-6, max_iter=5000, tol=1e-6)
    # lbfgs reports non-convergence on the ~800 fixed effects, but the slope
    # coefficients are identical to 3 decimals at 2,000 vs 20,000 iterations.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model.fit(X, y)
    X_ns = sparse.hstack([fe, sparse.csr_matrix(np.c_[ld, ld ** 2, np.ones(n)])]).tocsr()
    d["grav_ns"] = model.predict(X_ns) * 1000.0
    d["grav_fit"] = model.predict(X) * 1000.0
    coefs = {"log_distance_std": float(model.coef_[-3]), "log_distance_std_sq": float(model.coef_[-2]),
             "nonstop_share": float(model.coef_[-1])}
    d.attrs["gravity_coefs"] = coefs
    out = od.merge(d[["a", "b", "grav_ns", "grav_fit"]], on=["a", "b"], how="left")
    out.attrs["gravity_coefs"] = coefs
    return out
