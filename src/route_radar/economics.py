"""Route economics: estimated revenue, cost and margin per brand x route, by month.

Airlines do not publish route profitability, so this is an estimate built from
public data and calibrated to each airline's reported domestic P&L:

revenue  = T-100 passengers x average prorated fare on that leg (DB1B)
           x calibration factor k_rev (so routes sum to the airline's reported
           domestic operating revenue excluding public-service subsidies, Form 41
           P-1.2: fares + bags, seats, loyalty and other passenger-related income)
cost     = see costs.py: direct flying cost from P-5.2 rates by operator and aircraft
           type, plus overheads split by departure, passenger and seat-mile using
           P-1.2's own expense lines; sums to the reported domestic operating expense
subsidy  = DOT Essential Air Service payments on the contracted routes (live window)
margin   = revenue - cost (before subsidy); margin_after_subsidy adds the subsidy
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from . import costs
from .config import BRANDS, PROCESSED, Window
from .db import DETERMINISTIC

MIN_LEG_SAMPLE = 300  # scaled passengers; below this, use the brand fare curve


def carrier_pl(w: Window) -> pd.DataFrame:
    """Brand domestic P&L for the 4 latest quarters at or before the window end."""
    con = duckdb.connect(config=DETERMINISTIC)
    df = con.execute(
        f"""
        SELECT UNIQUE_CARRIER AS brand, CAST(YEAR AS INT) AS y, CAST(QUARTER AS INT) AS q,
               sum(CAST(TRANS_REV_PAX AS DOUBLE)) AS pax_rev,
               sum(CAST(PROP_BAG AS DOUBLE)) AS bag_rev,
               sum(CAST(RES_CANCEL_FEES AS DOUBLE)) AS fee_rev,
               sum(CAST(OP_REVENUES AS DOUBLE)) * 1000 AS op_rev,  -- P-1.2 is in $000s
               sum(coalesce(TRY_CAST(PUB_SVC_REVENUE AS DOUBLE), 0)) * 1000 AS pub_svc,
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
            "op_rev": g.op_rev.sum(), "pub_svc": g.pub_svc.sum(), "op_exp": g.op_exp.sum(),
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


def route_economics(routes: pd.DataFrame, legs: pd.DataFrame, hours: pd.DataFrame,
                    w: Window) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Add revenue/cost/margin columns (annual + monthly) to window routes.

    hours: network.monthly_hours() rows inside the window.
    Returns (routes_with_econ, brand_calibration).
    """
    r = routes[routes.deps > 0].copy()
    r = r.merge(legs, on=["brand", "a", "b"], how="left").fillna(
        {"leg_pax": 0, "leg_rev": 0, "beyond_rev": 0, "conn_pax": 0})
    curves = fare_curve(legs, r[r.regular])
    def curve_fare(row):
        c, e = curves.get(row.brand, (np.log(150), 0.3))
        return float(np.exp(c + e * np.log(max(row.dist, 50))))
    r["fare_curve"] = r.apply(curve_fare, axis=1)
    r["fare_sample"] = np.where(r.leg_pax >= MIN_LEG_SAMPLE, r.leg_rev / r.leg_pax.where(r.leg_pax > 0), np.nan)
    r["fare_source"] = np.where(r.fare_sample.notna(), "tickets", "curve")
    r["fare_raw"] = r.fare_sample.fillna(r.fare_curve)

    # ---- revenue calibration: routes sum to reported domestic revenue excl. subsidies
    pl = carrier_pl(w)
    cal = []
    for b, g in r.groupby("brand"):
        p = pl[pl.brand == b]
        raw_rev = (g.pax * g.fare_raw).sum()
        if len(p):
            p = p.iloc[0]
            target = p.op_rev - p.pub_svc
            k_rev = target / raw_rev if raw_rev > 0 else np.nan
            src = f"Form 41 P-1.2 {p.pl_quarters}"
            rep_rev, rep_exp, pub = float(p.op_rev), float(p.op_exp), float(p.pub_svc)
        else:  # no P&L filed: revenue = sampled fares
            k_rev, src, rep_rev, rep_exp, pub = 1.0, "no P-1.2", None, None, None
        cal.append({"brand": b, "k_rev": k_rev, "pl_source": src, "reported_rev": rep_rev,
                    "reported_exp": rep_exp, "reported_pub_svc": pub,
                    "stage": g.asm.sum() / g.seats.sum(), "asm": g.asm.sum()})
    cal = pd.DataFrame(cal)
    r = r.merge(cal[["brand", "k_rev"]], on="brand")
    r["fare"] = r.fare_raw * r.k_rev  # all-in revenue per passenger
    r["revenue"] = r.pax * r.fare
    # connecting revenue fed to other legs, scaled like the fare (sampled pax -> T-100 pax, k_rev)
    scale = (r.pax / r.leg_pax.where(r.leg_pax > 0)).clip(upper=5).fillna(0) * r.k_rev
    r["beyond_rev"] = r.beyond_rev * scale
    r["conn_share"] = (r.conn_pax / r.leg_pax.where(r.leg_pax > 0)).fillna(0)

    # ---- costs (costs.py)
    sbt = (hours.groupby("actype")[["seats", "deps", "air_hours"]].sum()
           .assign(seats_per_dep=lambda d: d.seats / d.deps.where(d.deps > 0)).reset_index()
           .rename(columns={"air_hours": "hours"}))
    rates = costs.p52_rates(w, sbt)
    hd = costs.direct_costs(hours, rates)
    direct_by_route = hd.groupby(["brand", "a", "b"]).direct.sum()
    pools = costs.expense_pools(w)
    rc, prm = costs.allocate(r[["brand", "a", "b", "deps", "seats", "pax", "asm"]], direct_by_route, pools)
    r = r.merge(rc[["brand", "a", "b", "direct", "overhead", "cost", "ind_seat", "ind_pax", "ind_asm"]],
                on=["brand", "a", "b"], how="left")
    # brand cost factor vs the industry size curve (used to cost new routes and other aircraft)
    hd["curve_cost"] = hd.air_hours * hd.cph_curve
    bf = hd.groupby("brand").agg(direct=("direct", "sum"), curve_cost=("curve_cost", "sum"),
                                 hours=("air_hours", "sum"))
    src_share = hd.pivot_table(index="brand", columns="rate_source", values="air_hours", aggfunc="sum",
                               fill_value=0)
    src_share = src_share.div(src_share.sum(axis=1), axis=0).add_prefix("hours_rate_")
    prm = prm.merge(bf[["curve_cost"]].reset_index(), on="brand", how="left").merge(
        src_share.reset_index(), on="brand", how="left")
    prm["brand_factor"] = prm.direct * prm.direct_scale / prm.curve_cost
    cal = cal.merge(prm.rename(columns={"direct": "direct_cost"}), on="brand", how="left")
    cal["casm"] = cal.brand.map(r.groupby("brand").cost.sum()) / cal.asm
    cal.attrs["curve"] = rates["curve"]
    cal.attrs["n_types_fit"] = rates["n_types_fit"]

    r["cost_per_asm"] = r.cost / r.asm
    r["margin"] = r.revenue - r.cost
    r["margin_pct"] = r.margin / r.revenue.where(r.revenue > 0)
    # monthly economics for the seasonality view: direct cost follows airborne hours,
    # overheads follow seats, passengers and seat-miles
    hshare_den = r.air_hours.where(r.air_hours > 0)
    for mth in range(1, 13):
        k = f"{mth:02d}"
        direct_m = (r.direct * r[f"air_hours_m{k}"] / hshare_den).fillna(r.direct * r[f"seats_m{k}"] / r.seats)
        over_m = r[f"seats_m{k}"] * r.ind_seat + r[f"pax_m{k}"] * r.ind_pax + r[f"seats_m{k}"] * r.dist * r.ind_asm
        r[f"margin_m{k}"] = r[f"pax_m{k}"] * r.fare - direct_m - over_m
        r[f"lf_m{k}"] = r[f"pax_m{k}"] / r[f"seats_m{k}"].where(r[f"seats_m{k}"] > 0)
    r["margin_per_hour"] = r.margin / r.air_hours.where(r.air_hours > 0)  # aircraft time is the scarce input
    r["pax_cost"] = r.pax * r.ind_pax  # per-passenger overhead (service, sales): varies with passengers
    return r.drop(columns=["k_rev", "ind_seat", "ind_pax", "ind_asm"]), cal


def eas_subsidy(r: pd.DataFrame) -> pd.Series:
    """Annual DOT Essential Air Service subsidy per route: each passenger contract line is
    split across the routes between the EAS airport and its contracted hub(s) by seats. Contracts
    held by commuter carriers outside the 13 airlines (Cape Air, Contour, Grant...) attach to no route.
    Freighter lines are left out (they pay for cargo, not passenger seats)."""
    eas = pd.read_parquet(PROCESSED / "eas.parquet")
    eas = eas[~eas.community.str.contains("freighter", case=False) & (eas.seats.str.strip() != "0")]
    sub = pd.Series(0.0, index=r.index)
    for _, e in eas.iterrows():
        hubs = [h.strip() for h in e.hubs.replace(",", "/").split("/") if h.strip()]
        # only the contracted airport-hub routes: other airlines at the same airport (Allegiant at
        # Plattsburgh, Delta at Macon) fly unsubsidized and must not receive the contract's money
        m = (((r.a == e.iata) & r.b.isin(hubs)) | ((r.b == e.iata) & r.a.isin(hubs)))
        if m.any() and r.loc[m, "seats"].sum() > 0:
            sub.loc[m] += e.subsidy * r.loc[m, "seats"] / r.loc[m, "seats"].sum()
    return sub


def route_action(r: pd.DataFrame, cut_prob: pd.Series, med_lf: pd.Series) -> pd.DataFrame:
    """One action per flown route (live window). Rules, in order (thresholds in config):

    EAS       the route carries a DOT Essential Air Service subsidy
    Cut       loses money in every month flown, break-even load factor >= filled + CUT_LF_GAP,
              connecting revenue it feeds < its loss, and cut score >= the CUT_PROB_Q quantile
    Reprice   loses money over the year while filling at least the airline's median load factor
              (the seats sell; the fare is too low for the cost)
    Trim      profitable over the year but loses money in some months flown
    Watch     loses money over the year, none of the above
    Keep      profitable in every month flown
    """
    from .config import CUT_LF_GAP, CUT_PROB_Q
    d = r.copy()
    mm = d[[f"margin_m{i:02d}" for i in range(1, 13)]]
    flown = d[[f"seats_m{i:02d}" for i in range(1, 13)]].to_numpy() > 0
    neg = (mm.to_numpy() < 0) & flown
    d["months_flown"] = flown.sum(axis=1)
    d["months_losing"] = neg.sum(axis=1)
    # seats that must sell: seat-driven cost / (fare - per-passenger cost); mirrors util.js breakEvenLf
    seats = d.pax / d.lf.where(d.lf > 0)
    per_pax = d.pax_cost / d.pax.where(d.pax > 0)
    d["breakeven_lf"] = (d.cost - d.pax_cost) / seats / (d.fare - per_pax)
    p = d.set_index(["brand", "a", "b"]).index.map(cut_prob).astype(float)
    d["cut_prob"] = p
    q = d.groupby("brand").cut_prob.transform(lambda s: s.quantile(CUT_PROB_Q))
    mlf = d.brand.map(med_lf)
    sub = d.get("subsidy", pd.Series(0.0, index=d.index)).fillna(0)
    act = np.select(
        [sub > 0,
         (d.months_losing == d.months_flown) & (d.months_flown > 0) & (d.breakeven_lf >= d.lf + CUT_LF_GAP)
         & (d.beyond_rev < -d.margin) & (d.cut_prob >= q),
         (d.margin < 0) & (d.lf >= mlf),
         (d.margin >= 0) & (d.months_losing > 0),
         d.margin < 0],
        ["EAS", "Cut", "Reprice", "Trim", "Watch"], default="Keep")
    d["action"] = act
    return d[["brand", "a", "b", "action", "months_flown", "months_losing", "breakeven_lf", "cut_prob"]]


def reallocate(r: pd.DataFrame, cal: pd.DataFrame, mode: str) -> pd.DataFrame:
    """Route economics with all overhead split by one driver (dep, pax or asm) instead of the
    P-1.2 expense-line mix. Brand totals are unchanged; used to test whether actions are
    robust to the allocation choice."""
    d = r.copy()
    c = cal.set_index("brand")
    drv = {"dep": 2 * d.deps, "pax": d.pax, "asm": d.asm}[mode]
    over_tot = d.groupby("brand").overhead.transform("sum")
    k = over_tot / drv.groupby(d.brand).transform("sum")
    new_over = drv * k
    d["cost"] = d.cost - d.overhead + new_over
    d["margin"] = d.revenue - d.cost
    d["pax_cost"] = d.pax_cost if mode != "pax" else new_over  # per-passenger part of cost
    if mode in ("dep", "asm"):
        d["pax_cost"] = 0.0
    for mth in range(1, 13):
        m2 = f"{mth:02d}"
        base_over = (d[f"seats_m{m2}"] * d.brand.map(c.ind_seat) + d[f"pax_m{m2}"] * d.brand.map(c.ind_pax)
                     + d[f"seats_m{m2}"] * d.dist * d.brand.map(c.ind_asm))
        drv_m = {"dep": 2 * d[f"deps_m{m2}"], "pax": d[f"pax_m{m2}"], "asm": d[f"seats_m{m2}"] * d.dist}[mode]
        d[f"margin_m{m2}"] = d[f"margin_m{m2}"] + base_over - drv_m * k
    return d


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
