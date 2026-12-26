"""Route economics: estimated revenue, cost and margin per brand x route, by month.

Airlines do not publish route profitability, so this is an estimate built from
public data and calibrated to each airline's reported domestic P&L:

revenue  = T-100 passengers x average prorated fare on that leg (DB1B)
           x calibration factor k_rev (so routes sum to the airline's reported
           domestic operating revenue, Form 41 P-1.2: fares + bags, seats,
           loyalty and other passenger-related income)
cost     = seat-miles x the airline's cost per seat-mile (CASM), adjusted for
           stage length (shorter flights cost more per mile: CASM ~ stage^-0.4)
           and normalised so routes sum to the airline's domestic operating expenses
margin   = revenue - cost
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from .config import BRANDS, PROCESSED, Window

STAGE_ELASTICITY = -0.4
MIN_LEG_SAMPLE = 300  # scaled passengers; below this, use the brand fare curve


def carrier_pl(w: Window) -> pd.DataFrame:
    """Brand domestic P&L for the 4 latest quarters at or before the window end."""
    con = duckdb.connect()
    df = con.execute(
        f"""
        SELECT UNIQUE_CARRIER AS brand, CAST(YEAR AS INT) AS y, CAST(QUARTER AS INT) AS q,
               sum(CAST(TRANS_REV_PAX AS DOUBLE)) AS pax_rev,
               sum(CAST(PROP_BAG AS DOUBLE)) AS bag_rev,
               sum(CAST(RES_CANCEL_FEES AS DOUBLE)) AS fee_rev,
               sum(CAST(OP_REVENUES AS DOUBLE)) * 1000 AS op_rev,  -- P-1.2 is in $000s
               sum(CAST(OP_EXPENSES AS DOUBLE)) * 1000 AS op_exp
        FROM '{PROCESSED}/p12.parquet'
        WHERE REGION = 'D' AND UNIQUE_CARRIER IN {tuple(BRANDS)}
        GROUP BY ALL
        """
    ).df()
    df["yq"] = df.y * 10 + df.q
    end = w.year * 10 + 3
    df = df[df.yq <= end]
    out = []
    for b, g in df.groupby("brand"):
        g = g.sort_values("yq").tail(4)
        if len(g) < 4:
            continue
        out.append({
            "brand": b, "pl_quarters": f"{g.yq.min()}–{g.yq.max()}",
            "pax_rev": g.pax_rev.sum(), "anc_rev": g.bag_rev.sum() + g.fee_rev.sum(),
            "op_rev": g.op_rev.sum(), "op_exp": g.op_exp.sum(),
        })
    return pd.DataFrame(out)


def fare_curve(legs: pd.DataFrame, routes: pd.DataFrame) -> dict[str, tuple[float, float]]:
    """Per brand: log(fare per pax) = c + e * log(distance), fit on well-sampled legs."""
    d = legs.merge(routes[["brand", "a", "b", "dist"]], on=["brand", "a", "b"])
    d = d[(d.leg_pax >= MIN_LEG_SAMPLE) & (d.dist > 0)]
    curves = {}
    for b, g in d.groupby("brand"):
        x, y = np.log(g.dist), np.log(g.leg_rev / g.leg_pax)
        wts = g.leg_pax
        e, c = np.polyfit(x, y, 1, w=np.sqrt(wts))
        curves[b] = (c, e)
    return curves


def route_economics(routes: pd.DataFrame, legs: pd.DataFrame, w: Window) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Add revenue/cost/margin columns (annual + monthly) to window routes.

    Returns (routes_with_econ, brand_calibration).
    """
    r = routes[routes.deps > 0].copy()
    r = r.merge(legs, on=["brand", "a", "b"], how="left").fillna({"leg_pax": 0, "leg_rev": 0})
    curves = fare_curve(legs, r[r.regular])
    def curve_fare(row):
        c, e = curves.get(row.brand, (np.log(150), 0.3))
        return float(np.exp(c + e * np.log(max(row.dist, 50))))
    r["fare_curve"] = r.apply(curve_fare, axis=1)
    r["fare_sample"] = np.where(r.leg_pax >= MIN_LEG_SAMPLE, r.leg_rev / r.leg_pax.where(r.leg_pax > 0), np.nan)
    r["fare_source"] = np.where(r.fare_sample.notna(), "tickets", "curve")
    r["fare_raw"] = r.fare_sample.fillna(r.fare_curve)

    pl = carrier_pl(w)
    cal = []
    for b, g in r.groupby("brand"):
        p = pl[pl.brand == b]
        raw_rev = (g.pax * g.fare_raw).sum()
        stage = g.asm.sum() / g.seats.sum()
        cost_w = g.asm * (g.dist / stage) ** STAGE_ELASTICITY
        if len(p):
            p = p.iloc[0]
            # calibrate to total domestic operating revenue so that route margins add
            # up to the airline's reported domestic operating profit
            k_rev = p.op_rev / raw_rev if raw_rev > 0 else np.nan
            casm = p.op_exp / g.asm.sum()
            k_cost = p.op_exp / cost_w.sum()
            src = f"Form 41 P-1.2 {p.pl_quarters}"
        else:  # no P&L filed: assume revenue = fares, costs from industry median later
            k_rev, casm, k_cost, src = 1.0, np.nan, np.nan, "no P-1.2"
        cal.append({"brand": b, "k_rev": k_rev, "casm": casm, "k_cost": k_cost,
                    "stage": stage, "asm": g.asm.sum(), "pl_source": src,
                    "reported_rev": None if not len(pl[pl.brand == b]) else float(pl[pl.brand == b].op_rev.iloc[0]),
                    "reported_exp": None if not len(pl[pl.brand == b]) else float(pl[pl.brand == b].op_exp.iloc[0])})
    cal = pd.DataFrame(cal)
    med_casm = cal.casm.median()
    for i, row in cal.iterrows():
        if np.isnan(row.k_cost):
            g = r[r.brand == row.brand]
            cal.loc[i, "casm"] = med_casm
            cal.loc[i, "k_cost"] = med_casm * g.asm.sum() / (g.asm * (g.dist / row.stage) ** STAGE_ELASTICITY).sum()
    r = r.merge(cal[["brand", "k_rev", "k_cost", "stage"]], on="brand")
    r["fare"] = r.fare_raw * r.k_rev  # all-in revenue per passenger
    r["revenue"] = r.pax * r.fare
    r["cost_per_asm"] = r.k_cost * (r.dist / r.stage) ** STAGE_ELASTICITY
    r["cost"] = r.asm * r.cost_per_asm
    r["margin"] = r.revenue - r.cost
    r["margin_pct"] = r.margin / r.revenue.where(r.revenue > 0)
    # monthly economics for the seasonality view
    for mth in range(1, 13):
        pm, sm = f"pax_m{mth:02d}", f"seats_m{mth:02d}"
        r[f"margin_m{mth:02d}"] = r[pm] * r.fare - r[sm] * r.dist * r.cost_per_asm
        r[f"lf_m{mth:02d}"] = r[pm] / r[sm].where(r[sm] > 0)
    return r.drop(columns=["k_rev", "k_cost", "stage"]), cal


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _month_ranges(months: list[int]) -> str:
    """[12, 1, 2, 3] -> 'Dec–Mar' (wrapping across the year)."""
    if not months:
        return ""
    s = set(months)
    starts = [m for m in sorted(s) if ((m - 2) % 12) + 1 not in s]
    if not starts:
        return "year-round"
    parts = []
    for st in starts:
        end = st
        while (end % 12) + 1 in s:
            end = (end % 12) + 1
        parts.append(MONTHS[st - 1] if st == end else f"{MONTHS[st - 1]}–{MONTHS[end - 1]}")
    return ", ".join(parts)


def season_advice_existing(row: pd.Series) -> dict:
    """For a flown route: which months lose money and should be trimmed."""
    flown = [m for m in range(1, 13) if row[f"seats_m{m:02d}"] > 0]
    losing = [m for m in flown if row[f"margin_m{m:02d}"] < 0]
    if not flown:
        return {"season": "", "trim_months": ""}
    if not losing:
        verdict = "profitable every month flown"
    elif len(losing) == len(flown):
        verdict = "loses money every month"
    else:
        verdict = f"trim {_month_ranges(losing)}"
    return {"season": verdict, "trim_months": _month_ranges(losing),
            "flown_months": _month_ranges(flown)}


def seasonal_index(monthly: pd.DataFrame, w: Window) -> pd.DataFrame:
    """Airport x calendar month passenger index (1.0 = average month), all carriers."""
    m = monthly[(monthly.ym >= w.ym_lo) & (monthly.ym <= w.ym_hi)]
    long = pd.concat([m[["a", "ym", "pax"]].rename(columns={"a": "apt"}),
                      m[["b", "ym", "pax"]].rename(columns={"b": "apt"})])
    long["mon"] = long.ym % 100
    p = long.groupby(["apt", "mon"]).pax.sum().unstack(fill_value=0)
    p = p.reindex(columns=range(1, 13), fill_value=0)
    days = np.array([31, 28.25, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31])
    p = p / days  # per day
    return p.div(p.mean(axis=1), axis=0)


def season_advice_new(a: str, b: str, sidx: pd.DataFrame) -> dict:
    """For a candidate route: when demand at the two ends peaks."""
    if a not in sidx.index or b not in sidx.index:
        return {"season": "year-round", "peak_months": ""}
    # leisure-heavy ends swing more; the pair index is the geometric mean
    idx = np.sqrt(sidx.loc[a].clip(lower=0.05) * sidx.loc[b].clip(lower=0.05))
    idx = idx / idx.mean()
    peak = [m for m in range(1, 13) if idx[m] >= 1.0]
    trough = idx.min()
    if trough >= 0.8:
        return {"season": "year-round", "peak_months": _month_ranges(peak)}
    strong = [m for m in range(1, 13) if idx[m] >= 0.95]
    return {"season": f"seasonal: {_month_ranges(strong)}", "peak_months": _month_ranges(peak)}
