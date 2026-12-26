"""Measured international fares and costs, from US airlines' own filings.

Form 41 P-1.2 splits each airline's passenger revenue and operating expenses by region
(Atlantic, Pacific, Latin America). T-100 International gives the same airlines' passengers,
seats and distance by route. Dividing one by the other gives, per airline and region:
average fare per passenger, revenue per passenger-mile, and all-in cost per seat-mile.
These replace assumptions for long-haul routes anywhere: a fare curve and a cost curve by
trip length, fitted on 9 airline-region points (American, Delta, United x 3 regions).
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from .config import PROCESSED, RAW
from .global_model import continents

CARRIERS = ("AA", "DL", "UA")
YEAR = 2024
REGION_NAME = {"A": "Atlantic", "P": "Pacific", "L": "Latin America"}


def _region(fc: str, fa: str, cont: dict, lon: pd.Series) -> str:
    """P-1.2 entity of a route by its foreign end: Europe, Africa, Middle East and South Asia
    west of 80E are Atlantic; the rest of Asia and Oceania Pacific; Mexico, Caribbean, Central
    and South America Latin. Canada is left out (it is not one of the three entities)."""
    if fc == "CA":
        return "CA"
    k = cont.get(fc, "")
    if k in ("EU", "AF"):
        return "A"
    if k == "AS":
        return "A" if float(lon.get(fa, 100) or 100) < 80 else "P"
    if k == "OC":
        return "P"
    if k in ("SA", "NA"):
        return "L"
    return "?"


def points(year: int = YEAR) -> pd.DataFrame:
    con = duckdb.connect()
    t = con.execute(f"""SELECT UNIQUE_CARRIER c, ORIGIN, DEST, ORIGIN_COUNTRY oc, DEST_COUNTRY dc,
        CAST(DISTANCE AS DOUBLE) d, sum(CAST(PASSENGERS AS DOUBLE)) pax, sum(CAST(SEATS AS DOUBLE)) seats
        FROM read_parquet('{PROCESSED / f"intl_{year}.parquet"}') WHERE CLASS = 'F' AND UNIQUE_CARRIER IN {CARRIERS}
        AND (ORIGIN_COUNTRY = 'US') <> (DEST_COUNTRY = 'US') GROUP BY ALL""").df()
    cont = continents()
    lon = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False, usecols=["iata_code", "longitude_deg"]
                      ).drop_duplicates("iata_code").set_index("iata_code").longitude_deg
    t["r"] = [_region(dc, b, cont, lon) if oc == "US" else _region(oc, a, cont, lon)
              for oc, dc, a, b in zip(t.oc, t.dc, t.ORIGIN, t.DEST)]
    t["rpm"], t["asm"] = t.pax * t.d, t.seats * t.d
    g = t[t.r.isin(list(REGION_NAME))].groupby(["c", "r"], as_index=False)[["pax", "rpm", "asm"]].sum()
    p = con.execute(f"""SELECT UNIQUE_CARRIER c, REGION r, sum(CAST(TRANS_REV_PAX AS DOUBLE)) * 1000 rev,
        sum(CAST(OP_EXPENSES AS DOUBLE)) * 1000 exp, sum(CAST(OP_REVENUES AS DOUBLE)) * 1000 oprev
        FROM read_parquet('{PROCESSED / "p12.parquet"}') WHERE CAST(YEAR AS INT) = {year}
        AND UNIQUE_CARRIER IN {CARRIERS} AND REGION IN ('A', 'P', 'L') GROUP BY ALL""").df()  # Form 41 is in $000
    j = g.merge(p, on=["c", "r"])
    # cost the tickets must cover: all operating cost less cargo, mail, bag fees and other non-ticket revenue
    j["net"] = j.exp - (j.oprev - j.rev)
    j["fare"], j["stage"] = j.rev / j.pax, j.rpm / j.pax
    j["yield_c"], j["casm_c"], j["lf"] = j.rev / j.rpm * 100, j.exp / j.asm * 100, j.rpm / j.asm
    j["ncasm_c"] = j.net / j.asm * 100
    return j


def _fit(x, y, w):
    X = np.c_[np.ones(len(x)), np.log(x)]
    W = np.diag(w / w.sum())
    b = np.linalg.solve(X.T @ W @ X, X.T @ W @ np.log(y))
    return float(b[0]), float(b[1])


DOM_MI = (400, 700, 1000, 1500, 2000, 2500)  # where the domestic ticket curve anchors the short end


def domestic_anchor(meta: dict) -> pd.DataFrame:
    """US network airlines' average one-way domestic fare by distance (DB1B fare curves in meta)."""
    bp = meta["brand_profile"]
    rows = [{"stage": d, "fare": float(np.mean([np.exp(bp[b]["fare_c"] + bp[b]["fare_e"] * np.log(d)) * bp[b]["k_rev"]
                                                for b in CARRIERS if b in bp]))} for d in DOM_MI]
    return pd.DataFrame(rows)


BLEND = (2500, 3500)  # miles: domestic fare curve below, international above, log-blend between


def fare_at(f: dict, d: float) -> float:
    lo, hi = f["blend"]
    dom = np.exp(f["fare_dom"]["a"] + f["fare_dom"]["b"] * np.log(d))
    intl = np.exp(f["fare_intl"]["a"] + f["fare_intl"]["b"] * np.log(d))
    t = min(1.0, max(0.0, (d - lo) / (hi - lo)))
    return float(np.exp((1 - t) * np.log(dom) + t * np.log(intl)))


def fit(j: pd.DataFrame, meta: dict) -> dict:
    """fare = exp(a + b ln stage); cost per seat-mile the tickets must cover (cents) = exp(c + d ln stage)."""
    dom = domestic_anchor(meta)
    da, db = _fit(dom.stage.to_numpy(), dom.fare.to_numpy(), np.ones(len(dom)))
    fa, fb = _fit(j.stage.to_numpy(), j.fare.to_numpy(), j.rpm.to_numpy())
    F = {"fare_dom": {"a": da, "b": db}, "fare_intl": {"a": fa, "b": fb}, "blend": list(BLEND)}
    ca, cb = _fit(j.stage.to_numpy(), j.ncasm_c.to_numpy(), j.asm.to_numpy())
    # leave one region out: predict each region's average fare from the other two
    loo = []
    for r in REGION_NAME:
        tr, te = j[j.r != r], j[j.r == r]
        a, b = _fit(tr.stage.to_numpy(), tr.fare.to_numpy(), tr.rpm.to_numpy())
        ff = {"fare_dom": {"a": da, "b": db}, "fare_intl": {"a": a, "b": b}, "blend": BLEND}
        pred = np.array([fare_at(ff, x) for x in te.stage])
        loo.append({"region": REGION_NAME[r], "actual": float((te.rev.sum() / te.pax.sum())),
                    "predicted": float((pred * te.pax).sum() / te.pax.sum())})
    lf = float(j.rpm.sum() / j.asm.sum())
    resid = np.log(j.fare / np.array([fare_at(F, x) for x in j.stage]))
    dom_check = [{"miles": int(d), "domestic": float(f), "curve": fare_at(F, d)} for d, f in zip(dom.stage, dom.fare)]
    return {"dom_check": dom_check, "year": YEAR, "carriers": list(CARRIERS), **F, "casm": {"a": ca, "b": cb},
            "lf": lf, "fare_spread": [float(np.exp(resid.min())), float(np.exp(resid.max()))], "loo": loo,
            "points": j.assign(region=j.r.map(REGION_NAME))[["c", "region", "pax", "stage", "fare", "yield_c", "casm_c", "ncasm_c", "lf"]]
            .round(3).to_dict("records")}
