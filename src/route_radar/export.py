"""Write the static site's JSON from the DuckDB database."""
from __future__ import annotations

import datetime as dt
import json

import numpy as np
import pandas as pd

from . import canada_airports, db, ledger
from .config import (
    AIRPORT_RULES,
    BRANDS,
    CUT_LF_GAP,
    CUT_PROB_Q,
    DB1B_QUARTERS,
    LIVE_YEAR,
    MIN_WEEKLY_RT,
    PERIMETER,
    PROCESSED,
    SITE_DATA,
    SLOT_AIRPORTS,
    TEST_YEAR,
    TURBOPROPS,
    Window,
    canon_src,
)

# Approximate maximum published ranges (statute miles, typical 2-class
# configuration). Real-world range with full payload is lower; the checker
# applies a 10% reserve.
# Typical range in statute miles (manufacturer nmi x 1.151) and typical US-config seats.
AIRCRAFT = [
    {"type": "Embraer E175", "range": 2500, "seats": 76, "kind": "regional"},
    {"type": "Airbus A220-300", "range": 3900, "seats": 140, "kind": "narrowbody"},
    {"type": "Boeing 737 MAX 8", "range": 4100, "seats": 172, "kind": "narrowbody"},
    {"type": "Airbus A321neo", "range": 4000, "seats": 196, "kind": "narrowbody"},
    {"type": "Airbus A321LR", "range": 4600, "seats": 190, "kind": "narrowbody"},
    {"type": "Airbus A321XLR", "range": 5400, "seats": 180, "kind": "narrowbody"},
    {"type": "Boeing 767-300ER", "range": 6900, "seats": 211, "kind": "widebody"},
    {"type": "Boeing 787-8", "range": 8400, "seats": 242, "kind": "widebody"},
    {"type": "Airbus A330-900neo", "range": 8300, "seats": 287, "kind": "widebody"},
    {"type": "Boeing 787-9", "range": 8700, "seats": 290, "kind": "widebody"},
    {"type": "Boeing 777-300ER", "range": 8500, "seats": 350, "kind": "widebody"},
    {"type": "Airbus A350-900", "range": 9300, "seats": 315, "kind": "widebody"},
    {"type": "Airbus A350-1000", "range": 10000, "seats": 350, "kind": "widebody"},
    {"type": "Boeing 777-200LR", "range": 9800, "seats": 300, "kind": "widebody"},
    {"type": "Airbus A350-900ULR", "range": 11100, "seats": 161, "kind": "ultra-long-haul",
     "cabins": {"J": 67, "W": 94}, "hull_seats": 315},
    # Qantas Project Sunrise (from Oct 2027): 6 First, 52 Business, 40 Premium Economy, 140 Economy;
    # built (extra fuel tank) for Sydney-London and Sydney-New York, up to 22 hours. Airbus publishes
    # no range for this variant, so its usable range is its planned longest route, Sydney-London
    # great-circle (10,576 mi, rounded up to 10,580), with the reserve already inside that plan ("usable" skips the 10% cut).
    {"type": "Airbus A350-1000ULR (Qantas Project Sunrise)", "range": 10580, "usable": 10580, "seats": 238,
     "kind": "ultra-long-haul", "cabins": {"F": 6, "J": 52, "W": 40, "Y": 140}, "from": "2027-10",
     # an aircraft costs what its airframe costs: hourly cost is that of the standard A350-1000
     "hull_seats": 350},
]


def _r(x, n=0):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return None
    return round(float(x), n) if n else int(round(float(x)))


def _clean(o):
    """NaN/inf -> None recursively (pandas fills missing text with float NaN)."""
    if isinstance(o, float):
        return o if np.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, np.generic):
        return _clean(o.item())
    if o is pd.NA or o is pd.NaT:
        return None
    return o


def _write(name: str, obj) -> int:
    p = SITE_DATA / name
    p.parent.mkdir(parents=True, exist_ok=True)
    # allow_nan=False: fail the export rather than ship invalid JSON
    txt = json.dumps(_clean(obj), separators=(",", ":"), default=lambda o: None, allow_nan=False)
    p.write_text(txt)
    return len(txt)


def run() -> None:
    con = db.connect()
    meta = db.meta()
    q = lambda sql: con.execute(sql).df()

    econ = q(f"SELECT * FROM route_economics WHERE window_year = {LIVE_YEAR} AND regular")
    trims = q("SELECT brand, a, b, season_verdict, trim_months, flown_months FROM seasonal_trims")
    econ = econ.merge(trims, on=["brand", "a", "b"], how="left")
    actions = q("SELECT * FROM route_actions")
    econ = econ.merge(actions[["brand", "a", "b", "action", "breakeven_lf"]], on=["brand", "a", "b"], how="left")
    launch = q("SELECT * FROM launch_recs")
    cut = q("SELECT * FROM cut_recs")
    cal = q(f"SELECT * FROM calibration WHERE window_year = {LIVE_YEAR}")
    sidx = q("SELECT * FROM seasonal_index")
    airports = q("SELECT * FROM airports")
    pairs = q("SELECT * FROM live_pairs")
    pair_brand = q("SELECT * FROM live_pair_brand")
    bapts = q("SELECT * FROM live_brand_airports")
    prev = q("SELECT * FROM live_prev_served")
    bt_top = q("SELECT * FROM backtest_top")
    pak = q("SELECT * FROM precision_at_k")

    live_brands = [b for b in meta["live_brands"] if b in meta["brand_profile"]]
    used_apts: set[str] = set()

    # ---------- per-airline files ----------
    index = []
    for b in live_brands:
        g = econ[econ.brand == b].sort_values("pax", ascending=False)
        routes = []
        for _, r in g.iterrows():
            used_apts.update([r.a, r.b])
            routes.append({
                "a": r.a, "b": r.b, "deps": _r(r.deps), "pax": _r(r.pax), "seats": _r(r.seats),
                "lf": _r(r.lf, 3), "dist": _r(r.dist), "fare": _r(r.fare), "rev": _r(r.revenue),
                "cost": _r(r.cost), "margin": _r(r.margin), "mpct": _r(r.margin_pct, 3),
                "src": r.fare_source, "months": _r(r.months_active), "reg": _r(r.regional_share, 2),
                "pax_m": [_r(r[f"pax_m{m:02d}"]) for m in range(1, 13)],
                "lf_m": [_r(r[f"lf_m{m:02d}"], 3) for m in range(1, 13)],
                "margin_m": [_r(r[f"margin_m{m:02d}"]) for m in range(1, 13)],
                "season": r.season_verdict, "trim": r.trim_months,
                "act": r.action, "cv": None if pd.isna(r.get("cut_votes")) else int(r.cut_votes), "be": _r(r.breakeven_lf, 3), "sub": _r(r.subsidy),
                "dir": _r(r.direct), "ovh": _r(r.overhead), "pxc": _r(r.pax_cost), "hrs": _r(r.air_hours, 1),
                "asm": _r(r.asm), "seats_m": [_r(r[f"seats_m{m:02d}"]) for m in range(1, 13)],
                "bey": _r(r.beyond_rev), "conn": _r(r.conn_share, 3), "mph": _r(r.margin_per_hour),
            })
        lr = launch[launch.brand == b].sort_values("prob", ascending=False)
        launches = []
        for _, r in lr.iterrows():
            used_apts.update([r.a, r.b])
            launches.append({
                "a": r.a, "b": r.b, "dist": _r(r.dist), "prob": _r(r.prob, 4),
                "reasons": json.loads(r.reasons), "od": _r(r.od_pax), "grav": _r(r.grav_ns),
                "comp": _r(r.n_comp_all), "pax": _r(r.est_pax), "seats": _r(r.est_seats),
                "fare": _r(r.est_fare), "rev": _r(r.est_revenue), "cost": _r(r.est_cost),
                "margin": _r(r.est_margin), "mpct": _r(r.est_margin_pct, 3),
                "weekly": _r(r.est_weekly_rt, 1), "lf": _r(r.est_lf, 3), "cps": _r(r.est_cost_per_seat, 2),
                "be_lf": _r(r.breakeven_lf, 3), "be_fare": _r(r.breakeven_fare),
                "season": r.season, "peak": r.peak_months, "resume": bool(r.prev_served),
                "gauge": _r(r.est_seats / (2 * 52 * r.est_weekly_rt), 1), "seat_cps": _r(r.est_seat_cost_per_seat, 2),
                "pax_cost": _r(r.est_pax_cost, 2), "p_profit": _r(r.p_profit, 2), "mph": _r(r.margin_per_hour),
                "cann": _r(r.cannibalized_rev), "net": _r(r.net_margin), "slot": bool(r.a in SLOT_AIRPORTS or r.b in SLOT_AIRPORTS),
            })
        cr = cut[cut.brand == b].sort_values("prob", ascending=False)
        cuts = []
        for _, r in cr.iterrows():
            cuts.append({
                "a": r.a, "b": r.b, "dist": _r(r.dist), "prob": _r(r.prob, 4),
                "reasons": json.loads(r.reasons), "pax": _r(r.pax), "lf": _r(r.lf, 3),
                "rev": _r(r.revenue), "cost": _r(r.cost), "margin": _r(r.margin),
                "mpct": _r(r.margin_pct, 3), "yoy": _r(r.pax_yoy, 3), "comp": _r(r.n_comp),
                "season": r.season,
            })
        c = cal[cal.brand == b].iloc[0]
        summary = {
            "brand": b, "name": BRANDS[b], "routes": len(routes),
            "pax": _r(g.pax.sum()), "rev": _r(g.revenue.sum()), "cost": _r(g.cost.sum()),
            "margin": _r(g.margin.sum()), "reported_rev": _r(c.reported_rev), "reported_exp": _r(c.reported_exp),
            "pl_source": c.pl_source, "casm": _r(c.casm * 100, 2), "losing_routes": int((g.margin < 0).sum()),
            "seasonal_trims": int(g.trim_months.fillna("").ne("").sum()),
        }
        hits = bt_top[(bt_top.brand == b)].sort_values(["kind", "rank"])
        backtest = {
            kind: [{"a": r.a, "b": r.b, "rank": int(r["rank"]), "hit": bool(r.label)}
                   for _, r in hits[(hits.kind == kind) & (hits["rank"] <= 20)].iterrows()]
            for kind in ("launch", "cut")
        }
        _write(f"brands/{b}.json", {"summary": summary, "routes": routes, "launch": launches,
                                    "cut": cuts, "backtest": backtest})
        index.append(summary)

    # ---------- fare level: DB1B fares lag the traffic window; move them to its price level ----------
    cpi_m = pd.read_parquet(PROCESSED / "cpi_airfare.parquet").set_index("ym").cpi
    tq = [y * 100 + (q - 1) * 3 + k for y, q in DB1B_QUARTERS[LIVE_YEAR] for k in (1, 2, 3)]
    wl = Window(LIVE_YEAR)
    tw = [ym for ym in cpi_m.index if wl.ym_lo <= ym <= wl.ym_hi]
    missing = [ym for ym in tq if ym not in cpi_m.index] + ([] if len(tw) == 12 else ["traffic window incomplete"])
    if missing:
        raise RuntimeError(f"CPI airline fares missing for {missing}")
    cpi = {"factor": float(cpi_m.loc[tw].mean() / cpi_m.loc[tq].mean()), "ticket_months": [tq[0], tq[-1]],
           "traffic_months": [tw[0], tw[-1]], "series": "BLS CUUR0000SETG01 (CPI-U airline fares, NSA)"}
    print(f"[export] market fares scaled by {cpi['factor']:.3f} (CPI airline fares, ticket quarters -> traffic window)")

    # ---------- airports: profit of the routes at each airport, and how many travellers must connect ----------
    ends = pd.concat([econ[["brand", "a", "pax", "margin"]].rename(columns={"a": "apt"}),
                      econ[["brand", "b", "pax", "margin"]].rename(columns={"b": "apt"})])
    ag = ends.groupby("apt").agg(routes=("pax", "size"), airlines=("brand", "nunique"), pax=("pax", "sum"),
                                 margin=("margin", "sum"))
    topb = ends.groupby(["apt", "brand"]).pax.sum().reset_index().sort_values("pax").groupby("apt").tail(1).set_index("apt").brand
    pe = pd.concat([pairs[["a", "od_pax", "nonstop_share"]].rename(columns={"a": "apt"}),
                    pairs[["b", "od_pax", "nonstop_share"]].rename(columns={"b": "apt"})])
    pe["conn"] = pe.od_pax * (1 - pe.nonstop_share)
    pod = pe.groupby("apt").agg(od=("od_pax", "sum"), conn=("conn", "sum"))
    ag = ag.join(pod, how="left").join(topb.rename("top"))
    ag["conn_share"] = ag.conn / ag.od
    ag = ag[ag.od.fillna(0) >= 50000].sort_values("od", ascending=False)
    airport_rows = [[a, int(r.routes), int(r.airlines), _r(r.pax), _r(r.margin), _r(r.od), _r(r.conn_share, 3), r.top]
                    for a, r in ag.iterrows()]

    # ---------- network.json: today's network for the opening map (busiest pairs, all airlines) ----------
    nw = (econ[econ.brand.isin(live_brands)].groupby(["a", "b"]).agg(pax=("pax", "sum"), n=("brand", "nunique"))
          .reset_index().sort_values(["pax", "a", "b"], ascending=[False, True, True]))
    network = {"cols": ["a", "b", "pax", "airlines"], "n_routes": int(len(nw)),
               "rows": [[r.a, r.b, _r(r.pax), int(r.n)] for r in nw.head(1500).itertuples()]}

    # ---------- national leaderboards (all airlines) ----------
    nl = launch.sort_values("prob", ascending=False)
    na = actions[actions.action != "Keep"].sort_values("margin")
    national = {
        "launch_cols": ["brand", "a", "b", "prob", "margin", "mpct", "fare", "be_lf", "weekly", "dist", "p_profit",
                        "mph", "net"],
        "launch": [[r.brand, r.a, r.b, _r(r.prob, 4), _r(r.est_margin), _r(r.est_margin_pct, 3), _r(r.est_fare),
                    _r(r.breakeven_lf, 3), _r(r.est_weekly_rt, 1), _r(r.dist), _r(r.p_profit, 2),
                    _r(r.margin_per_hour), _r(r.net_margin)] for _, r in nl.iterrows()],
        "action_cols": ["brand", "a", "b", "action", "margin", "lf", "be_lf", "pax", "sub", "beyond", "losing", "flown", "mph",
                        "cut_votes"],
        "actions": [[r.brand, r.a, r.b, r.action, _r(r.margin), _r(r.lf, 3), _r(r.breakeven_lf, 3), _r(r.pax),
                     _r(r.subsidy), _r(r.beyond_rev), int(r.months_losing), int(r.months_flown),
                     _r(r.margin_per_hour), int(r.cut_votes)]
                    for _, r in na.iterrows()],
        "action_counts": actions.groupby("action").size().to_dict(),
        "airport_cols": ["apt", "routes", "airlines", "pax", "margin", "od", "conn_share", "top"],
        "airports": airport_rows,
    }
    for r in national["launch"] + national["actions"]:
        used_apts.update([r[1], r[2]])

    # ---------- airports ----------
    apts = airports.set_index("iata")
    active = set(bapts.apt) | used_apts
    sidx = sidx.set_index("apt")
    apt_rows = []
    for a in sorted(active):
        if a not in apts.index:
            continue
        r = apts.loc[a]
        apt_rows.append({
            "i": a, "n": r["name"], "c": r.city, "r": r.region, "co": r.country,
            "lat": _r(r.lat, 3), "lon": _r(r.lon, 3),
            "s": [_r(sidx.loc[a, f"m{m:02d}"], 2) for m in range(1, 13)] if a in sidx.index else None,
        })

    # ---------- international (T-100 International Segment, live window) ----------
    w = Window(LIVE_YEAR)
    intl = con.execute(
        f"""
        WITH t AS (
          SELECT CASE WHEN ORIGIN_COUNTRY = 'US' THEN ORIGIN ELSE DEST END AS us,
                 CASE WHEN ORIGIN_COUNTRY = 'US' THEN DEST ELSE ORIGIN END AS fx,
                 CASE WHEN ORIGIN_COUNTRY = 'US' THEN DEST_COUNTRY ELSE ORIGIN_COUNTRY END AS cc,
                 CASE WHEN ORIGIN_COUNTRY = 'US' THEN DEST_COUNTRY_NAME ELSE ORIGIN_COUNTRY_NAME END AS country,
                 CASE WHEN ORIGIN_COUNTRY = 'US' THEN DEST_CITY_NAME ELSE ORIGIN_CITY_NAME END AS city,
                 UNIQUE_CARRIER AS car, CARRIER_NAME AS car_name,
                 CAST(PASSENGERS AS DOUBLE) AS pax, CAST(SEATS AS DOUBLE) AS seats,
                 CAST(DEPARTURES_PERFORMED AS DOUBLE) AS deps, CAST(DISTANCE AS DOUBLE) AS dist
          FROM {canon_src(f"'{PROCESSED}/intl_*.parquet'")}
          WHERE CLASS = 'F' AND CAST(SEATS AS DOUBLE) > 0
            AND (ORIGIN_COUNTRY = 'US') <> (DEST_COUNTRY = 'US')
            AND CAST(YEAR AS INT) * 100 + CAST(MONTH AS INT) BETWEEN {w.ym_lo} AND {w.ym_hi})
        SELECT us, fx, min(cc) AS cc, min(country) AS country, min(city) AS city,
               sum(pax) AS pax, sum(seats) AS seats, sum(deps) / 2 AS deps, avg(dist) AS dist,
               string_agg(DISTINCT car_name, '; ' ORDER BY car_name) AS carriers
        FROM t GROUP BY us, fx HAVING sum(deps) >= 20
        ORDER BY us, fx
        """
    ).df()
    intl_rows = [[r.us, r.fx, r.cc, r.country, _r(r.pax), _r(r.seats), _r(r.deps), _r(r.dist), r.carriers]
                 for _, r in intl.iterrows()]
    for fx in sorted(set(intl.fx) - {a["i"] for a in apt_rows}):
        if fx in apts.index:
            r = apts.loc[fx]
            apt_rows.append({"i": fx, "n": r["name"], "c": r.city, "r": r.region, "co": r.country,
                             "lat": _r(r.lat, 3), "lon": _r(r.lon, 3), "s": None})
    # every other large/medium airport worldwide, so any pair can be checked
    world = airports[airports.type.isin(["large_airport", "medium_airport"])]
    have = {a["i"] for a in apt_rows}
    for _, r in world[~world.iata.isin(have)].iterrows():
        apt_rows.append({"i": r.iata, "n": r["name"], "c": r.city, "r": r.region, "co": r.country,
                         "lat": _r(r.lat, 3), "lon": _r(r.lon, 3), "s": None, "x": 1})

    # ---------- pair stats for the in-browser Route Checker ----------
    served = econ[["brand", "a", "b", "deps", "pax", "lf", "margin_pct", "season_verdict", "fare", "seats", "cost"]]
    sp = set(zip(served.a, served.b))
    keep = pairs[(pairs.od_pax >= 1000) | pairs.apply(lambda r: (r.a, r.b) in sp, axis=1)]
    keep = keep[keep.a.isin(active) & keep.b.isin(active)]
    comp = served.groupby(["a", "b"]).agg(nb=("brand", "nunique")).reset_index()
    seats = econ.groupby(["a", "b"]).seats.sum().rename("ps").reset_index()
    keep = keep.merge(comp, on=["a", "b"], how="left").merge(seats, on=["a", "b"], how="left").fillna({"nb": 0, "ps": 0})
    pb = pair_brand[pair_brand.brand.isin(live_brands)]
    pb = pb.merge(keep[["a", "b", "od_pax"]], on=["a", "b"])
    pb = pb[pb.brand_od_pax >= 0.01 * pb.od_pax]
    pbd: dict[str, dict] = {}
    for _, r in pb.iterrows():
        pbd.setdefault(f"{r.a}-{r.b}", {})[r.brand] = [_r(r.brand_od_pax), _r(r.brand_od_rev)]  # ticket-sample $
    srv: dict[str, list] = {}
    for _, r in served.iterrows():
        srv.setdefault(f"{r.a}-{r.b}", []).append([r.brand, _r(r.deps), _r(r.pax), _r(r.lf, 3),
                                                  _r(r.margin_pct, 3), r.season_verdict, _r(r.fare),
                                                  _r(r.cost / r.seats if r.seats else None, 2),
                                                  _r(r.seats / (2 * r.deps) if r.deps else None)])
    pair_obj = {
        "cols": ["a", "b", "od", "mkt", "ns", "fare", "gc", "grav", "nb", "ps"],
        "rows": [[r.a, r.b, _r(r.od_pax), _r(r.mkt_od_pax), _r(r.nonstop_share, 3), _r(r.od_fare * cpi["factor"]),
                  _r(r.gc_miles), _r(r.grav_ns), _r(r.nb), _r(r.ps)] for _, r in keep.iterrows()],
        "brand_od": pbd,
        "served": srv,
        "brand_apts": {b: {r.apt: _r(r.deps) for _, r in bapts[bapts.brand == b].iterrows()} for b in live_brands},
        "prev": {b: sorted(f"{r.a}-{r.b}" for _, r in prev[prev.brand == b].iterrows()) for b in live_brands},
    }

    # ---------- meta ----------
    pk20 = pak[(pak.k == 20) & (pak.test_year == TEST_YEAR)].groupby(["kind", "method"]).apply(
        lambda d: d.hits.sum() / (20 * len(d))).unstack().round(3).to_dict(orient="index")
    out_meta = {
        "generated": dt.date.today().isoformat(),
        "windows": meta["windows"],
        "backtest": meta["backtest"],
        "evaluation": meta.get("evaluation"),
        "data_fingerprint": meta.get("data_fingerprint"),
        "p_at_20": pk20,
        "models": meta["models"],
        "pax_model": meta["pax_model"],
        "gravity": meta["gravity"],
        "brand_profile": meta["brand_profile"],
        "thresholds": meta["thresholds"],
        "cost_curve": meta["cost_curve"],
        "airtime": meta["airtime"],
        "folds": meta["folds"],
        "fare_cpi": cpi,
        "effects": meta["effects"],
        "effects_diagnostics": meta.get("effects_diagnostics"),
        "sizing_backtest": meta["sizing_backtest"],
        "pax_interval": meta.get("pax_interval"),
        "profit_calibration": meta["profit_calibration"],
        "recapture_resale": meta["recapture_resale"],
        "slot_airports": sorted(SLOT_AIRPORTS),
        "perimeter": {k: [v[0], sorted(v[1])] for k, v in PERIMETER.items()},
        "action_rules": {"cut_lf_gap": CUT_LF_GAP, "cut_prob_q": CUT_PROB_Q},
        "ended_brands": meta["ended_brands"],
        "airlines": index,
        "aircraft": AIRCRAFT,
        "turboprops": TURBOPROPS,
        "airport_rules": AIRPORT_RULES,
        "min_weekly_rt": MIN_WEEKLY_RT,
        # IATA city groups (several airports, one city): a pair is new only if no airport in either city links them
        "metro": __import__("route_radar.global_model", fromlist=["METRO"]).METRO,
        # each airline's top 10 backtest launch picks and whether they happened (Does it work? section)
        "bt_top10": {b: [[r.a, r.b, int(r.label)] for r in g.sort_values("rank").head(10).itertuples()]
                     for b, g in bt_top[(bt_top.kind == "launch") & bt_top.brand.isin([x["brand"] for x in index])].groupby("brand")},
    }
    # ---------- Canada–US ----------
    tbm = meta["transborder"]
    tb_routes = q("SELECT * FROM transborder_routes ORDER BY pax DESC, us, ca")
    tb_rb = q("SELECT * FROM transborder_route_brand ORDER BY us, ca, pax DESC, brand")
    # airlines with a real share of the route (drops diversions and one-off fifth-freedom legs)
    carriers = {k: [[r.brand_name, _r(r.pax)] for r in g.itertuples() if r.pax >= max(1000, 0.01 * g.pax.sum())]
                for k, g in tb_rb.groupby(["us", "ca"], sort=True)}
    tb_launch = q("SELECT * FROM transborder_launch ORDER BY p DESC, us, ca")
    sc_city = q("SELECT us, ca, any_value(city_pair) AS city_pair FROM transborder_statcan_pairs GROUP BY us, ca").set_index(["us", "ca"]).city_pair
    bname = dict(zip(q("SELECT brand, brand_name FROM transborder_brands").brand, q("SELECT brand, brand_name FROM transborder_brands").brand_name))
    lost = q("SELECT * FROM transborder_lost ORDER BY pax DESC, us, ca")
    transborder = {
        "windows": tbm["windows"], "totals": tbm["totals"], "coef": tbm["coef"], "feature_text": tbm["feature_text"],
        "statcan_unmatched": tbm["statcan_unmatched"],
        "folds": [dict(f.items()) for f in tbm["folds"]],
        "brands": [[r.brand, r.brand_name, _r(r._3), _r(r._4)] for r in
                   q("SELECT * FROM transborder_brands").itertuples()],
        "routes": {"cols": ["us", "ca", "pax", "seats", "lf", "months", "pax_before", "dist", "carriers"],
                   "rows": [[r.us, r.ca, _r(r.pax), _r(r.seats), _r(r.pax / r.seats, 3) if r.seats else None, int(r.months),
                             _r(r.pax_2019), _r(r.dist), carriers.get((r.us, r.ca), [])] for r in tb_routes.itertuples()]},
        "lost": {"cols": ["us", "ca", "pax_before", "pax_now", "dist"],
                 "rows": [[r.us, r.ca, _r(r.pax), _r(r.pax_now), _r(r.dist)] for r in lost.itertuples()]},
        "picks": {"cols": ["us", "ca", "p", "best", "reasons", "hist_pax", "statcan_2018", "city_pair", "dist"],
                  "rows": [[r.us, r.ca, _r(r.p, 4), bname.get(r.best, r.best) if r.best else None, r.reasons.split(";") if r.reasons else [],
                            _r(r.hist_pax), _r(r.statcan_2018), sc_city.get((r.us, r.ca)), _r(r.dist)]
                           for r in tb_launch.head(40).itertuples()]},
        # every live candidate's score, for the Route Checker
        "scores": {f"{r.us}-{r.ca}": [_r(r.p, 4), r.reasons.split(";") if r.reasons else [], _r(r.hist_pax), _r(r.statcan_2018)]
                   for r in tb_launch.itertuples()},
    }
    # Statistics Canada traffic by airport, for Canadian pairs with no US end
    ca_rows, ca_unmatched = canada_airports.match(apt_rows)
    ca_year = int(pd.read_parquet(PROCESSED / "statcan_airports.parquet").year.max())
    sizes = {
        "transborder.json": _write("transborder.json", transborder),
        "meta.json": _write("meta.json", out_meta),
        "airports.json": _write("airports.json", apt_rows),
        "pairs.json": _write("pairs.json", pair_obj),
        "intl.json": _write("intl.json", intl_rows),
        "canada_airports.json": _write("canada_airports.json", {"year": ca_year, "rows": ca_rows}),
        "national.json": _write("national.json", national),
        "network.json": _write("network.json", network),
    }
    led = ledger.run(con, SITE_DATA, national, transborder)
    print(f"[export] ledger: {len(led['books'])} dated pick lists, latest data {led['latest_data_label']}")
    for k, v in sizes.items():
        print(f"[export] {k}: {v / 1e6:.2f} MB")
    print(f"[export] {len(index)} airline files, {len(pair_obj['rows']):,} pairs, {len(intl_rows):,} intl routes")
    from . import export_global
    acc = export_global.run()
    gled = ledger.run_global(SITE_DATA)
    from . import model_cards

    model_cards.write()
    print(f"[export] global ledger: {sum(b['n'] for b in gled['books'])} frozen region picks, "
          f"{'pending' if gled['books'] and gled['books'][0]['pending'] else 'scored'}")
    print(f"[export] global: {acc['training_routes']:,} training routes, {acc['pairs_scored']:,} pairs scored")
    write_forecast(con=con)  # after ideas.json and the ledgers: it reads both


# ---------- forecast page: a past round scored at once, an open round still to resolve ----------
FC_OPEN_LAUNCH = 8  # likeliest US launches, at most one per airline
FC_OPEN_CUT = 6  # likeliest US cuts (routes marked Cut), at most one per airline
FC_OPEN_WORLD = 6  # likeliest world picks, at most one per region


def _fc_cities(site_data) -> dict:
    """City name for every airport code the site knows (US file first, then the world table)."""
    city = {a["i"]: a.get("c") or a.get("n") for a in json.loads((site_data / "airports.json").read_text())}
    g = json.loads((site_data / "global" / "airports.json").read_text())
    gi = {c: i for i, c in enumerate(g["cols"])}
    for r in g["rows"]:
        city.setdefault(r[gi["iata"]], r[gi["city"]] or r[gi["name"]])
    return city


def _one_each(rows, key, n):
    """The first n rows with a new value of key(row): at most one per airline or region."""
    out, seen = [], set()
    for r in rows:
        k = key(r)
        if k not in seen and len(out) < n:
            seen.add(k)
            out.append(r)
    return out


def forecast_data(con, site_data=SITE_DATA) -> dict:
    """forecast.json: questions chosen by fixed rules from the backtest, the US lists and the world lists.

    Past round: for each live airline, its rank-1 launch and rank-1 cut pick in the backtest's test
    window (table backtest_top), with what happened in the outcome window. Open round: the likeliest
    US launches and cuts and world picks today, with no outcome (none is known yet).
    """
    from .config import ABSENT_MAX_DEPS, HORIZON, REG_MIN_MONTHS, REG_MONTHLY_DEPS
    from .ledger import GLOBAL_MIN_PAX
    meta = json.loads((site_data / "meta.json").read_text())
    national = json.loads((site_data / "national.json").read_text())
    ideas = json.loads((site_data / "global" / "ideas.json").read_text())
    led_idx = json.loads((site_data / "ledger" / "index.json").read_text())
    city = _fc_cities(site_data)
    names = {b: p["name"] for b, p in meta["brand_profile"].items()}
    brands = [a["brand"] for a in meta["airlines"]]
    bt = meta["backtest"]
    test_w, out_w = bt["launch"]["test_window"], bt["launch"]["outcome_window"]
    pair = lambda a, b: {"a": a, "b": b, "ca": city.get(a, a), "cb": city.get(b, b)}

    # ----- past round -----
    top = con.execute("SELECT brand, a, b, dist, score, label, kind FROM backtest_top WHERE rank = 1").df()
    top = top[top.brand.isin(brands)]
    base = {k: bt[k]["model"]["base_rate"] for k in ("launch", "cut")}
    past = []
    for kind in ("launch", "cut"):
        for r in top[top.kind == kind].sort_values("brand").itertuples():
            past.append({"id": f"{kind[0].upper()}-{r.brand}-{r.a}-{r.b}", "kind": kind, "brand": r.brand,
                         "airline": names.get(r.brand, r.brand), **pair(r.a, r.b), "dist": _r(r.dist),
                         "model": _r(r.score, 4), "base": _r(base[kind], 4), "outcome": int(r.label)})
    past_rules = {
        "launch": f"Yes if the airline (with the regional partners flying under its name) flew the pair at least "
                  f"{REG_MONTHLY_DEPS} times a month in at least {REG_MIN_MONTHS} months of {out_w}. "
                  f"It had flown it {ABSENT_MAX_DEPS} or fewer times in {test_w}.",
        "cut": f"Yes if the airline (with the regional partners flying under its name) flew the pair {ABSENT_MAX_DEPS} "
               f"or fewer times in all of {out_w}. It had flown it regularly in {test_w}.",
    }

    # ----- open round -----
    target = Window(LIVE_YEAR + HORIZON).label  # the window the live model's probabilities are for
    book = max(led_idx["books"], key=lambda b: b["data_through"])
    us_rule = json.loads((site_data / "ledger" / book["file"]).read_text())["rule"]
    open_q = []
    lc = {c: i for i, c in enumerate(national["launch_cols"])}
    rows = sorted(national["launch"], key=lambda r: (-r[lc["prob"]], r[lc["brand"]], r[lc["a"]], r[lc["b"]]))
    for r in _one_each(rows, lambda r: r[lc["brand"]], FC_OPEN_LAUNCH):
        b = r[lc["brand"]]
        open_q.append({"id": f"L-{b}-{r[lc['a']]}-{r[lc['b']]}", "kind": "launch", "brand": b, "airline": names.get(b, b),
                       **pair(r[lc["a"]], r[lc["b"]]), "model": r[lc["prob"]],
                       "rule": f"Yes if the airline's flights on the pair meet the frozen rule of the "
                               f"{book['data_through_label']} pick list: {us_rule}.",
                       "check": f"Checked with each monthly US DOT release. The model's probability is for "
                                f"regular service in {target}."})
    ac = {c: i for i, c in enumerate(national["action_cols"])}
    cut_keys = [(r[ac["brand"]], r[ac["a"]], r[ac["b"]]) for r in national["actions"] if r[ac["action"]] == "Cut"]
    cp = {(r.brand, r.a, r.b): float(r.cut_prob)
          for r in con.execute("SELECT brand, a, b, cut_prob FROM route_actions WHERE action = 'Cut'").df().itertuples()}
    cuts = sorted(((round(cp[k], 4), *k) for k in cut_keys if k in cp), key=lambda t: (-t[0], t[1], t[2], t[3]))
    for p, b, a, bb in _one_each(cuts, lambda t: t[1], FC_OPEN_CUT):
        open_q.append({"id": f"C-{b}-{a}-{bb}", "kind": "cut", "brand": b, "airline": names.get(b, b), **pair(a, bb),
                       "model": p,
                       "rule": f"Yes if the airline flies the pair {ABSENT_MAX_DEPS} or fewer times in all of {target} "
                               "(the backtest's rule for a dropped route).",
                       "check": f"Checked when US DOT data through {target.split('– ')[-1]} is out."})
    wq = sorted(((-p, R["key"], a, b, R["name"], pax, p) for R in ideas["regions"] for a, b, pax, p, _d, *_ in R["rows"]))
    wrule = (f"a covering source counts at least {GLOBAL_MIN_PAX:,} passengers a year on the pair, "
             f"in a year after {ideas['year']}")
    for _, _key, a, b, rname, pax, p in _one_each(wq, lambda t: t[1], FC_OPEN_WORLD):
        open_q.append({"id": f"W-{a}-{b}", "kind": "world", "region": rname, **pair(a, b), "model": p, "pax": pax,
                       "rule": f"Yes if {wrule} (the rule the world pick lists are frozen with).",
                       "check": f"Checked when a source publishes passenger counts for {ideas['year'] + 1} or later. "
                                "The model's figure is how often comparable pairs have a regular nonstop."})
    return {
        "past": {"test_window": test_w, "outcome_window": out_w, "rules": past_rules,
                 "selection": "For each US airline the site follows, the backtest's top-ranked new route and its "
                              f"top-ranked route to drop, scored on data from {test_w} only.",
                 "base_rate": base, "questions": past},
        "open": {"target_window": target,
                 "selection": f"The {FC_OPEN_LAUNCH} likeliest US launches (one per airline), the {FC_OPEN_CUT} likeliest "
                              f"routes marked Cut (one per airline) and the {FC_OPEN_WORLD} likeliest new routes in "
                              "the world lists (one per region).",
                 "questions": open_q},
    }


def write_forecast(db_path=None, site_data=SITE_DATA, con=None) -> int:
    """Write site/data/forecast.json. Standalone, it opens the database read-only (db_path, else
    data/route_radar.duckdb): uv run python -c "from route_radar.export import write_forecast; write_forecast()"."""
    import duckdb
    own = con is None
    if own:
        con = duckdb.connect(str(db_path), read_only=True) if db_path else db.connect()
    try:
        obj = forecast_data(con, site_data)
    finally:
        if own:
            con.close()
    txt = json.dumps(_clean(obj), separators=(",", ":"), allow_nan=False)
    (site_data / "forecast.json").write_text(txt)
    print(f"[export] forecast.json: {len(obj['past']['questions'])} past, {len(obj['open']['questions'])} open questions")
    return len(txt)
