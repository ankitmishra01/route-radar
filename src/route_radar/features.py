"""Candidate tables and model features for launches and cuts."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import BRANDS, Window

FOCUS_SHARE = 0.01  # an airport with >=1% of a brand's departures counts as a launch base


def haversine_miles(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    h = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 3958.8 * 2 * np.arcsin(np.sqrt(h))


def _pair_competition(routes: pd.DataFrame) -> pd.DataFrame:
    reg = routes[routes.regular]
    return reg.groupby(["a", "b"]).agg(n_brands=("brand", "nunique"), pair_seats=("seats", "sum")).reset_index()


def _brand_growth(cur: pd.DataFrame, prev: pd.DataFrame) -> pd.Series:
    c = cur.groupby("brand").deps.sum()
    p = prev.groupby("brand").deps.sum()
    return (c / p - 1).rename("brand_growth")


def launch_candidates(
    w: Window,
    routes: pd.DataFrame,
    prev1: pd.DataFrame,
    prev2: pd.DataFrame,
    apts_by_brand: pd.DataFrame,
    od: pd.DataFrame,
    od_brand: pd.DataFrame,
    airports: pd.DataFrame,
) -> pd.DataFrame:
    """Every (brand, pair) the brand does not fly today but plausibly could."""
    active_apts = sorted(set(routes[routes.regular].a) | set(routes[routes.regular].b))
    geo = airports.set_index("iata").reindex(active_apts)[["lat", "lon"]].dropna()
    comp = _pair_competition(routes)
    growth = _brand_growth(routes, prev1)
    served = routes[~routes.absent][["brand", "a", "b"]]
    from .config import MERGED_INTO
    served = pd.concat([served, served[served.brand.isin(list(MERGED_INTO))].assign(brand=lambda d: d.brand.map(MERGED_INTO))])
    served = served.drop_duplicates().assign(served=True)
    prev_reg = pd.concat([prev1[prev1.regular], prev2[prev2.regular]])[["brand", "a", "b"]].drop_duplicates()
    prev_reg["prev_served"] = 1

    frames = []
    for brand in BRANDS:
        ab = apts_by_brand[apts_by_brand.brand == brand]
        if ab.empty:
            continue
        focus = ab[(ab.share >= FOCUS_SHARE) & ab.apt.isin(geo.index)].apt  # verify.py lists any dropped
        maxd = routes[(routes.brand == brand) & routes.regular].dist.max()
        f = pd.DataFrame([(x, y) for x in focus for y in geo.index if x != y], columns=["x", "y"])
        f["a"] = f[["x", "y"]].min(axis=1)
        f["b"] = f[["x", "y"]].max(axis=1)
        f = f.drop_duplicates(["a", "b"])[["a", "b"]]
        f["dist"] = haversine_miles(geo.loc[f.a, "lat"].to_numpy(), geo.loc[f.a, "lon"].to_numpy(),
                                    geo.loc[f.b, "lat"].to_numpy(), geo.loc[f.b, "lon"].to_numpy())
        f = f[(f.dist >= 150) & (f.dist <= maxd * 1.05)]
        f["brand"] = brand
        f["brand_max_dist"] = maxd
        frames.append(f)
    c = pd.concat(frames, ignore_index=True)
    c = c.merge(served, on=["brand", "a", "b"], how="left")
    c = c[c.served.isna()].drop(columns="served")
    # perimeter rules: these launches are not the airline's choice (see config.PERIMETER)
    from .config import breaks_perimeter
    c = c[~np.array([breaks_perimeter(a, b, d) for a, b, d in zip(c.a, c.b, c.dist)], dtype=bool)]
    return _common_features(c, routes, apts_by_brand, od, od_brand, comp, growth, prev_reg)


def exit_candidates(
    w: Window,
    routes: pd.DataFrame,
    prev1: pd.DataFrame,
    prev2: pd.DataFrame,
    apts_by_brand: pd.DataFrame,
    od: pd.DataFrame,
    od_brand: pd.DataFrame,
) -> pd.DataFrame:
    """Every regular route a brand flies in the window."""
    comp = _pair_competition(routes)
    growth = _brand_growth(routes, prev1)
    c = routes[routes.regular].copy()
    maxd = c.groupby("brand").dist.max().rename("brand_max_dist")
    c = c.merge(maxd, on="brand")
    p = prev1[["brand", "a", "b", "pax", "deps", "regular"]].rename(
        columns={"pax": "pax_prev", "deps": "deps_prev", "regular": "regular_prev"})
    c = c.merge(p, on=["brand", "a", "b"], how="left")
    c["new_route"] = (~c.regular_prev.fillna(False).astype(bool)).astype(int)
    c["pax_yoy"] = np.log((c.pax + 100) / (c.pax_prev.fillna(0) + 100))
    c["deps_yoy"] = np.log((c.deps + 10) / (c.deps_prev.fillna(0) + 10))
    med_lf = c.groupby("brand").lf.transform("median")
    c["lf_gap"] = c.lf - med_lf
    c["months_frac"] = c.months_active / 12
    c["log_pax"] = np.log1p(c.pax)
    c["late_share"] = c.late_share.fillna(0.5)
    prev_reg = prev2[prev2.regular][["brand", "a", "b"]].assign(prev_served=1)
    c = _common_features(c, routes, apts_by_brand, od, od_brand, comp, growth, prev_reg)
    # competition excluding self
    c["n_comp"] = (c.n_brands - 1).clip(lower=0)
    c["comp_seat_share"] = 1 - c.seats / c.pair_seats.where(c.pair_seats > 0)
    c["comp_seat_share"] = c.comp_seat_share.fillna(0).clip(0, 1)
    return c


def _common_features(c, routes, apts_by_brand, od, od_brand, comp, growth, prev_reg):
    c = c.merge(od[["a", "b", "od_pax", "mkt_od_pax", "od_fare", "nonstop_share", "grav_ns"]],
                on=["a", "b"], how="left")
    c = c.merge(od_brand, on=["brand", "a", "b"], how="left")
    c = c.merge(comp, on=["a", "b"], how="left")
    c = c.merge(growth, left_on="brand", right_index=True, how="left")
    c = c.merge(prev_reg, on=["brand", "a", "b"], how="left")
    hub = apts_by_brand[["brand", "apt", "deps"]]
    c = c.merge(hub.rename(columns={"apt": "a", "deps": "deps_at_a"}), on=["brand", "a"], how="left")
    c = c.merge(hub.rename(columns={"apt": "b", "deps": "deps_at_b"}), on=["brand", "b"], how="left")
    for col in ["od_pax", "mkt_od_pax", "brand_od_pax", "n_brands", "pair_seats", "prev_served",
                "deps_at_a", "deps_at_b", "grav_ns", "brand_growth", "nonstop_share"]:
        c[col] = c[col].fillna(0)
    c["od_fare"] = c.od_fare.fillna(c.od_fare.median())
    c["hub_big"] = np.log1p(np.maximum(c.deps_at_a, c.deps_at_b))
    c["hub_small"] = np.log1p(np.minimum(c.deps_at_a, c.deps_at_b))
    c["both_stations"] = ((c.deps_at_a > 0) & (c.deps_at_b > 0)).astype(int)
    c["log_od"] = np.log1p(c.od_pax)
    c["log_mkt_od"] = np.log1p(c.mkt_od_pax)
    c["log_grav"] = np.log1p(c.grav_ns)
    c["brand_od_share"] = c.brand_od_pax / c.od_pax.where(c.od_pax > 0)
    c["brand_od_share"] = c.brand_od_share.fillna(0)
    c["log_brand_od"] = np.log1p(c.brand_od_pax)
    c["log_dist"] = np.log(np.maximum(c.dist, 50))  # a few T-100 rows report distance 0
    c["dist_ratio"] = c.dist / c.brand_max_dist
    c["fare_per_mile"] = np.log(np.maximum(c.od_fare, 1) / np.maximum(c.dist, 100))
    c["n_comp_all"] = c.n_brands
    c["log_comp_seats"] = np.log1p(c.pair_seats)
    c["brand_growth"] = c.brand_growth.clip(-0.5, 1.0)
    return c


LAUNCH_FEATURES = [
    "log_od", "log_mkt_od", "log_grav", "brand_od_share", "log_brand_od", "log_dist", "dist_ratio",
    "fare_per_mile", "n_comp_all", "log_comp_seats", "hub_big", "hub_small", "both_stations",
    "prev_served", "brand_growth", "nonstop_share",
]
EXIT_FEATURES = [
    "lf", "lf_gap", "log_pax", "pax_yoy", "deps_yoy", "new_route", "months_frac", "late_share",
    "n_comp", "comp_seat_share", "brand_od_share", "log_od", "log_dist", "dist_ratio",
    "hub_big", "hub_small", "brand_growth", "margin_pct", "prev_served",
]
