"""Route cost model, built from what airlines report to the DOT.

Direct flying cost
    Each route-month's airborne hours (T-100, by operator and aircraft type) times that
    operator's cost per airborne hour for the type (Form 41 Schedule P-5.2: fuel, crew,
    maintenance, aircraft ownership). Regional legs use the regional operator's own
    filing. Missing cells fall back to the type's industry average, then to a cost curve
    by aircraft size fitted on P-5.2 itself (log cost/hour on log seats).

Everything else
    The airline's reported domestic operating expense (P-1.2) minus its direct flying
    cost, split with P-1.2's own expense lines: aircraft and traffic servicing (landing
    fees, ground handling) per seat flown; passenger service and sales per passenger;
    general and administrative costs per seat-mile. (Landing fees are charged by aircraft weight and
    handling scales with aircraft size, so the servicing pool is split per seat flown, not per
    departure: per departure, a 9-seat Cessna would carry the same overhead as an A321.)

Route costs therefore add up exactly to each airline's reported domestic operating
expense. Short flights cost more per mile because per-departure costs are spread over
fewer miles, a result of the data rather than an assumed exponent.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from .db import DETERMINISTIC
from .config import BRANDS, PROCESSED, Window

# P-5.2 reports expenses in $000s and airborne hours in thousands (checked 12-25: P-5.2 hours are
# within 1-2% of T-100 AIR_TIME for WN, DL, AA, OO; expenses are 95-99% of P-1.2 flying + maintenance
# + depreciation), so expenses / hours is dollars per airborne hour.
MIN_TYPE_HOURS = 0.5  # thousand airborne hours in 4 quarters before a carrier x type rate is trusted


def _last4(w: Window) -> tuple[int, int]:
    """yq range of the 4 quarters ending with the window (Oct Y-1 .. Sep Y = Q4..Q3)."""
    return (w.year - 1) * 10 + 4, w.year * 10 + 3


def p52_rates(w: Window, seats_by_type: pd.DataFrame) -> dict:
    """Cost per airborne hour by (carrier, type) and by type, plus the size curve.

    seats_by_type: actype, seats_per_dep, hours (from T-100 in the window, all carriers).
    """
    lo, hi = _last4(w)
    con = duckdb.connect(config=DETERMINISTIC)
    df = con.execute(
        f"""
        SELECT UNIQUE_CARRIER AS op, AIRCRAFT_TYPE AS actype,
               sum(TRY_CAST(TOT_AIR_OP_EXPENSES AS DOUBLE)) AS exp,
               sum(TRY_CAST(TOTAL_AIR_HOURS AS DOUBLE)) AS hours
        FROM '{PROCESSED}/p52.parquet'
        WHERE CAST(YEAR AS INT) * 10 + CAST(QUARTER AS INT) BETWEEN {lo} AND {hi}
          AND REGION = 'D'
        GROUP BY ALL
        HAVING sum(TRY_CAST(TOTAL_AIR_HOURS AS DOUBLE)) > 0
        """
    ).df()
    df = df[df.exp > 0]
    ct = df[df.hours >= MIN_TYPE_HOURS].assign(cph=lambda d: d.exp / d.hours)
    t = df.groupby("actype")[["exp", "hours"]].sum().reset_index()
    t = t[t.hours >= MIN_TYPE_HOURS].assign(cph=lambda d: d.exp / d.hours)
    # size curve: log(cost per hour) = a + b log(seats per departure), weighted by hours
    fit = t.merge(seats_by_type[["actype", "seats_per_dep"]], on="actype")
    fit = fit[fit.seats_per_dep >= 5]
    b, a = np.polyfit(np.log(fit.seats_per_dep), np.log(fit.cph), 1, w=np.sqrt(fit.hours))
    return {
        "carrier_type": ct.set_index(["op", "actype"]).cph,
        "type": t.set_index("actype").cph,
        "curve": (float(a), float(b)),
        "n_types_fit": int(len(fit)),
    }


def curve_cph(curve: tuple[float, float], seats: float | np.ndarray) -> np.ndarray:
    a, b = curve
    return np.exp(a + b * np.log(np.maximum(seats, 5)))


def direct_costs(hours: pd.DataFrame, rates: dict) -> pd.DataFrame:
    """Per hours row (brand, a, b, ym, op, actype): direct cost and the rate source used."""
    h = hours.copy()
    ct = rates["carrier_type"].rename("cph_ct").reset_index()
    ty = rates["type"].rename("cph_t").reset_index()
    h = h.merge(ct, on=["op", "actype"], how="left").merge(ty, on="actype", how="left")
    spd = h.seats / h.deps.where(h.deps > 0)
    h["cph_curve"] = curve_cph(rates["curve"], spd.fillna(100))
    h["cph"] = h.cph_ct.fillna(h.cph_t).fillna(h.cph_curve)
    h["rate_source"] = np.where(h.cph_ct.notna(), "carrier", np.where(h.cph_t.notna(), "type", "curve"))
    h["direct"] = h.air_hours * h.cph
    return h


def expense_pools(w: Window) -> pd.DataFrame:
    """Per brand: reported domestic op expense and the P-1.2 lines used to split overheads.
    Same quarters as economics.carrier_pl: the brand's latest 4 filed quarters at or before the
    window end, so revenue and cost come from one P&L."""
    con = duckdb.connect(config=DETERMINISTIC)
    cols = ["OP_EXPENSES", "AIRCFT_SERVICES", "PAX_SERVICE", "PROMOTION_SALES", "GENERAL_SERVICES",
            "GENERAL_ADMIN"]
    sums = ", ".join(f"sum(coalesce(TRY_CAST({c} AS DOUBLE), 0)) * 1000 AS {c.lower()}" for c in cols)  # $000s
    df = con.execute(
        f"""
        SELECT UNIQUE_CARRIER AS brand, CAST(YEAR AS INT) * 10 + CAST(QUARTER AS INT) AS yq, {sums}
        FROM '{PROCESSED}/p12.parquet'
        WHERE REGION = 'D' AND UNIQUE_CARRIER IN {tuple(BRANDS)}
        GROUP BY ALL
        """
    ).df()
    df = df[df.yq <= w.year * 10 + 3].sort_values(["brand", "yq"])
    last4 = df.groupby("brand").tail(4)
    n = last4.groupby("brand").size()
    out = last4.drop(columns="yq").groupby("brand").sum().reset_index()
    return out[out.brand.map(n) == 4].reset_index(drop=True)


def allocate(routes: pd.DataFrame, direct_by_route: pd.Series, pools: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Route cost = direct + overhead pools by departure, passenger and seat-mile.

    routes: brand, a, b, deps (round trips), seats, pax, asm. Returns (routes with cost columns,
    per-brand parameters for sizing new routes).
    """
    r = routes.copy()
    r["direct"] = direct_by_route.reindex(pd.MultiIndex.from_frame(r[["brand", "a", "b"]])).fillna(0).values
    r["deps_ow"] = 2 * r.deps  # one-way departures
    params = []
    for b, g in r.groupby("brand"):
        p = pools[pools.brand == b]
        direct = g.direct.sum()
        if not len(p) or not np.isfinite(p.op_expenses.iloc[0]):
            params.append({"brand": b, "has_pl": False, "direct": direct})
            continue
        p = p.iloc[0]
        resid = p.op_expenses - direct
        w_dep = p.aircft_services
        w_pax = p.pax_service + p.promotion_sales
        w_asm = p.general_services + p.general_admin
        tot_w = w_dep + w_pax + w_asm
        scale = 1.0
        if resid < 0:  # direct exceeds the P&L: scale direct to the P&L, no overhead left
            scale, resid = p.op_expenses / direct, 0.0
        params.append({
            "brand": b, "has_pl": True, "op_exp": p.op_expenses, "direct": direct, "direct_scale": scale,
            "resid": resid, "resid_share": resid / p.op_expenses,
            "ind_seat": resid * w_dep / tot_w / g.seats.sum(),
            "ind_pax": resid * w_pax / tot_w / g.pax.sum(),
            "ind_asm": resid * w_asm / tot_w / g.asm.sum(),
        })
    prm = pd.DataFrame(params)
    # airlines without a P&L: median overhead rates of those with one
    med = prm[prm.has_pl][["ind_seat", "ind_pax", "ind_asm"]].median()
    for c in ("ind_seat", "ind_pax", "ind_asm"):
        prm[c] = prm[c].fillna(med[c]) if c in prm else med[c]
    prm["direct_scale"] = prm.get("direct_scale", pd.Series(1.0, index=prm.index)).fillna(1.0)
    r = r.merge(prm[["brand", "direct_scale", "ind_seat", "ind_pax", "ind_asm"]], on="brand", how="left")
    r["direct"] = r.direct * r.direct_scale
    r["overhead"] = r.seats * r.ind_seat + r.pax * r.ind_pax + r.asm * r.ind_asm
    r["cost"] = r.direct + r.overhead
    return r.drop(columns=["deps_ow"]), prm


def airtime_fit(_unused, monthly: pd.DataFrame) -> tuple[float, float]:
    """Airborne hours per one-way departure = c + k * distance (all brands, live window)."""
    m = monthly[(monthly.air_hours > 0) & (monthly.deps > 0)]
    x = m.dist.values
    y = (m.air_hours / (2 * m.deps)).values
    wts = np.sqrt(m.deps.values)
    k, c = np.polyfit(x, y, 1, w=wts)
    return float(c), float(k)


def new_route_cost(prof: dict, curve: tuple[float, float], airtime: tuple[float, float],
                   dist: float, seats_per_dep: float, seats_year: float, pax_year: float) -> dict:
    """Annual cost of a new route (scalars or numpy arrays). Mirrored in site/js/util.js (routeCost).

    prof: brand_factor, ind_seat, ind_pax, ind_asm. Seat-driven cost (flying + per seat +
    per seat-mile overhead) is paid full or empty; per-passenger cost only for passengers carried.
    """
    hrs = airtime[0] + airtime[1] * dist
    deps_ow = seats_year / seats_per_dep
    direct = deps_ow * hrs * curve_cph(curve, seats_per_dep) * prof["brand_factor"]
    seat_cost = direct + seats_year * prof["ind_seat"] + seats_year * dist * prof["ind_asm"]
    pax_cost = pax_year * prof["ind_pax"]
    return {"cost": seat_cost + pax_cost, "seat_cost_per_seat": seat_cost / seats_year,
            "pax_cost_per_pax": prof["ind_pax"], "air_hours_per_dep": hrs}
