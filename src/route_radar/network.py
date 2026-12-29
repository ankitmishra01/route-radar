"""Airline networks from T-100: monthly brand x route table and window summaries.

Routes are undirected airport pairs (a < b). Departures are expressed as
round trips (sum of both directions / 2). Regional operators (SkyWest, Envoy,
Republic, ...) are credited to the brand that sells their seats, inferred from
which carrier tickets the nonstop passengers in the DB1B sample.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from .config import (
    ABSENT_MAX_DEPS,
    BRANDS,
    CONTRACT_REGIONALS,
    PROCESSED,
    REG_MIN_MONTHS,
    REG_MONTHLY_DEPS,
    Window,
    canon_src,
)
from .db import DETERMINISTIC


def _con() -> duckdb.DuckDBPyConnection:
    return duckdb.connect(config=DETERMINISTIC)


def regional_map() -> pd.DataFrame:
    """(op carrier, a, b) -> brand, from DB1B nonstop tickets across all quarters.

    Also returns op-level fallbacks (row with a = b = NULL) for pairs not seen in the sample.
    """
    con = _con()
    brands = tuple(BRANDS)
    pair = con.execute(
        f"""
        WITH ns AS (
          SELECT OpCarrierGroup AS op, TkCarrier AS brand,
                 least(Origin, Dest) AS a, greatest(Origin, Dest) AS b, sum(pax) AS pax
          FROM {canon_src(f"'{PROCESSED}/db1b_*.parquet'", 'Origin', 'Dest')}
          WHERE coupons = 1 AND TkCarrier IN {brands} AND OpCarrierGroup IN {CONTRACT_REGIONALS}
          GROUP BY ALL)
        SELECT op, a, b, brand, pax FROM ns
        QUALIFY row_number() OVER (PARTITION BY op, a, b ORDER BY pax DESC, brand) = 1  -- brand breaks ties: same result every build
        """
    ).df()
    # fallback 1: brand that dominates the op carrier at each airport
    apt = con.execute(
        f"""
        WITH ns AS (
          SELECT OpCarrierGroup AS op, TkCarrier AS brand, Origin AS apt, pax
          FROM {canon_src(f"'{PROCESSED}/db1b_*.parquet'", 'Origin', 'Dest')}
          WHERE coupons = 1 AND TkCarrier IN {brands} AND OpCarrierGroup IN {CONTRACT_REGIONALS}
          UNION ALL
          SELECT OpCarrierGroup, TkCarrier, Dest, pax
          FROM {canon_src(f"'{PROCESSED}/db1b_*.parquet'", 'Origin', 'Dest')}
          WHERE coupons = 1 AND TkCarrier IN {brands} AND OpCarrierGroup IN {CONTRACT_REGIONALS})
        , agg AS (SELECT op, apt, brand, sum(pax) AS pax FROM ns GROUP BY op, apt, brand)
        SELECT * FROM agg
        QUALIFY row_number() OVER (PARTITION BY op, apt ORDER BY pax DESC, brand) = 1
        """
    ).df()
    return pair, apt


def _attributed(con) -> str:
    """SQL for every scheduled T-100 segment row, credited to the brand that sells it.
    Shared by monthly_routes and monthly_hours so both use the same attribution."""
    pair_map, apt_map = regional_map()
    con.register("pair_map", pair_map)
    con.register("apt_map", apt_map)
    brands = tuple(BRANDS)
    return f"""
        WITH t AS (
          SELECT UNIQUE_CARRIER AS op, AIRCRAFT_TYPE AS actype,
                 least(ORIGIN, DEST) AS a, greatest(ORIGIN, DEST) AS b,
                 ORIGIN AS o, DEST AS d,
                 CAST(YEAR AS INT) * 100 + CAST(MONTH AS INT) AS ym,
                 CAST(DEPARTURES_PERFORMED AS DOUBLE) AS deps,
                 CAST(SEATS AS DOUBLE) AS seats,
                 CAST(PASSENGERS AS DOUBLE) AS pax,
                 CAST(DISTANCE AS DOUBLE) AS dist,
                 coalesce(TRY_CAST(AIR_TIME AS DOUBLE), 0) / 60 AS air_hours
          FROM {canon_src(f"'{PROCESSED}/t100_*.parquet'")}
          WHERE CLASS = 'F' AND CAST(SEATS AS DOUBLE) > 0 AND CAST(DEPARTURES_PERFORMED AS DOUBLE) > 0
            AND ORIGIN <> DEST),  -- same-airport rows are ferry/round-trip operations, not routes
        attributed AS (
          SELECT t.*,
                 CASE WHEN t.op IN {brands} THEN t.op
                      ELSE coalesce(pm.brand, am_o.brand, am_d.brand) END AS brand,
                 t.op NOT IN {brands} AS is_regional
          FROM t
          LEFT JOIN pair_map pm ON pm.op = t.op AND pm.a = t.a AND pm.b = t.b
          LEFT JOIN apt_map am_o ON am_o.op = t.op AND am_o.apt = t.o
          LEFT JOIN apt_map am_d ON am_d.op = t.op AND am_d.apt = t.d)
    """


def monthly_routes() -> pd.DataFrame:
    """Brand x route x month: round-trip departures, seats, passengers, distance, airborne hours."""
    con = _con()
    df = con.execute(
        _attributed(con) + """
        SELECT brand, a, b, ym,
               sum(deps) / 2 AS deps, sum(seats) AS seats, sum(pax) AS pax,
               sum(seats * dist) AS asm, sum(pax * dist) AS rpm,
               sum(deps * dist) / sum(deps) AS dist,
               sum(air_hours) AS air_hours,
               sum(CASE WHEN is_regional THEN deps ELSE 0 END) / sum(deps) AS regional_share,
               sum(CASE WHEN is_regional THEN 0 ELSE pax END) AS mainline_pax,
               sum(CASE WHEN is_regional THEN pax ELSE 0 END) AS regional_pax
        FROM attributed
        WHERE brand IS NOT NULL
        GROUP BY ALL
        """
    ).df()
    return df.sort_values(["brand", "a", "b", "ym"]).reset_index(drop=True)  # fixed order across builds


def monthly_hours() -> pd.DataFrame:
    """Brand x route x month x operator x aircraft type: airborne hours, departures, seats.
    Input to the cost model (each operator's own cost per airborne hour by type, P-5.2)."""
    con = _con()
    df = con.execute(
        _attributed(con) + """
        SELECT brand, a, b, ym, op, actype,
               sum(air_hours) AS air_hours, sum(deps) AS deps, sum(seats) AS seats
        FROM attributed
        WHERE brand IS NOT NULL
        GROUP BY ALL
        """
    ).df()
    return df.sort_values(["brand", "a", "b", "ym", "op", "actype"]).reset_index(drop=True)


def window_routes(monthly: pd.DataFrame, w: Window) -> pd.DataFrame:
    """One row per brand x route for a 12-month window, with a 12-month profile."""
    m = monthly[(monthly.ym >= w.ym_lo) & (monthly.ym <= w.ym_hi)].copy()
    m["active"] = m.deps >= REG_MONTHLY_DEPS
    m["mon"] = m.ym % 100
    g = m.groupby(["brand", "a", "b"])
    out = g.agg(
        deps=("deps", "sum"), seats=("seats", "sum"), pax=("pax", "sum"),
        asm=("asm", "sum"), rpm=("rpm", "sum"), dist=("dist", "mean"), air_hours=("air_hours", "sum"),
        months_active=("active", "sum"), regional_share=("regional_share", "mean"),
    ).reset_index()
    # deps in the last 6 months vs the first 6 (is the airline already pulling back?)
    late = m[m.ym > (w.year * 100 + 3)].groupby(["brand", "a", "b"]).deps.sum().rename("deps_late")
    out = out.merge(late, on=["brand", "a", "b"], how="left").fillna({"deps_late": 0})
    out["late_share"] = out.deps_late / out.deps.where(out.deps > 0)
    out["lf"] = out.pax / out.seats
    out["regular"] = out.months_active >= REG_MIN_MONTHS
    out["absent"] = out.deps <= ABSENT_MAX_DEPS
    # monthly profiles (calendar month 1..12) for seasonality
    for col in ("pax", "seats", "deps", "air_hours"):
        prof = m.pivot_table(index=["brand", "a", "b"], columns="mon", values=col, aggfunc="sum", fill_value=0)
        prof.columns = [f"{col}_m{c:02d}" for c in prof.columns]
        out = out.merge(prof.reset_index(), on=["brand", "a", "b"], how="left")
    for col in ("pax", "seats", "deps", "air_hours"):
        for c in range(1, 13):
            k = f"{col}_m{c:02d}"
            if k not in out:
                out[k] = 0.0
    out["window"] = w.year
    return out


def brand_airports(routes: pd.DataFrame) -> pd.DataFrame:
    """Departures by brand x airport within a window (regular routes only)."""
    r = routes[routes.regular]
    long = pd.concat([r[["brand", "a", "deps"]].rename(columns={"a": "apt"}),
                      r[["brand", "b", "deps"]].rename(columns={"b": "apt"})])
    out = long.groupby(["brand", "apt"]).deps.sum().reset_index()
    tot = out.groupby("brand").deps.transform("sum")
    out["share"] = out.deps / tot
    return out
