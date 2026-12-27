"""Write the global layer for the site (site/data/global/): every large and medium airport with
its features, both models as plain decision trees the browser evaluates, the held-out accuracy
that sets every estimate's range, observed 2024 traffic, and Canada's travel counts."""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import global_model as g, observed
from .config import ROOT
from .sources import statcan_travel
from .sources.names import NOT_OPEN, airports

OUT = ROOT / "site" / "data" / "global"


def _trees(m, link: str) -> dict:
    trees = []
    for (pred,) in m._predictors:
        n = pred.nodes
        # sklearn uses an infinite threshold for "missing vs everything else" splits; JSON has no Infinity,
        # and the largest finite double sends every real value left just the same
        trees.append([[int(r["feature_idx"]), min(float(r["num_threshold"]), 1.7976931348623157e308), int(r["missing_go_to_left"]),
                       int(r["left"]), int(r["right"]), float(r["value"]), int(r["is_leaf"])] for r in n])
    base = float(np.ravel(m._baseline_prediction)[0])
    return {"link": link, "baseline": base, "trees": trees}


def _r(x, k=0):
    return None if x is None or (isinstance(x, float) and np.isnan(x)) else round(float(x), k)


ULH_MIN, ULH_MAX = 7500, 10580  # longest planned route (Sunrise, Sydney-London great-circle 10,576 mi)
SUNRISE_SEATS = 238


def ultra_long(apt, mp, me, obs, bands, shift: float = 0.0, covered: set | None = None) -> dict:
    """Every pair of large airports from 7,500 mi to Sunrise's reach, with both model outputs and
    the passengers a daily 238-seat flight needs at 80% full."""
    big = apt[apt.large == 1]
    ids = big.index.to_numpy()
    i, j = np.triu_indices(len(ids), 1)
    d = g.haversine_mi(big.lat.to_numpy()[i], big.lon.to_numpy()[i], big.lat.to_numpy()[j], big.lon.to_numpy()[j])
    k = (d >= ULH_MIN) & (d <= ULH_MAX)
    a, b = ids[i[k]], ids[j[k]]
    lo_, hi_ = np.where(a < b, a, b), np.where(a < b, b, a)
    X = g.pair_features(apt.loc[lo_].reset_index(), apt.loc[hi_].reset_index(), g.regular_set(obs))
    pax = g.predict(mp, X)
    ex = me.predict_proba(X[g.FEATURES].to_numpy(float))[:, 1]
    rm = g.remote_mask(apt.iso_country.reindex(lo_).reset_index(drop=True), apt.iso_country.reindex(hi_).reset_index(drop=True), covered or g.COVERED)
    ex = np.where(rm, g.shift_p(ex, shift), ex)
    cont = g.continents()
    o = obs.set_index(["a", "b"]).pax
    need = SUNRISE_SEATS * 2 * 365 * 0.8
    rows = []
    for x, y, dd, p, e in zip(lo_, hi_, X.dist_mi, pax, ex):
        far = cont.get(apt.at[x, "iso_country"]) in {"AS", "AF", "SA", "OC"} or cont.get(apt.at[y, "iso_country"]) in {"AS", "AF", "SA", "OC"}
        bd = bands["far" if far else "near"]
        rows.append([x, y, int(dd), int(round(p, -2)), round(float(e), 4), int(round(p * bd["p10"], -2)),
                     int(round(p * bd["p90"], -2)), int(o.get((x, y), 0))])
    # ranked by how often comparable pairs have a nonstop: the passenger figure assumes a nonstop
    # runs and is not reliable for pairs unlike any route flown today
    # Every pair a source counts as flown is kept (Perth-London was missing when only the top 300
    # by model probability were kept); then the likeliest unflown pairs fill the list.
    rows.sort(key=lambda r: (r[7] == 0, -r[4]))
    flown = [r for r in rows if r[7] > 0]
    rest = sorted([r for r in rows if r[7] == 0], key=lambda r: -r[4])[:max(300 - len(flown), 150)]
    rows = sorted(flown + rest, key=lambda r: -r[4])
    return {"cols": ["a", "b", "dist", "pax", "exists", "lo", "hi", "observed"], "rows": rows,
            "pairs": len(rows), "need_daily": int(need), "min_mi": ULH_MIN, "max_mi": ULH_MAX, "seats": SUNRISE_SEATS}


N_PUB = 1800
EST_QUOTA = {"AS": 330, "AF": 110, "NA": 110, "SA": 60, "OC": 50, "EU": 40}  # estimated routes per region
EST_MIN_P, EST_MIN_MI = 0.5, 100


def _score(apt, a, b, mp, me, obs, covered, shift):
    X = g.pair_features(apt.loc[a].reset_index(), apt.loc[b].reset_index(), g.regular_set(obs))
    pax = g.predict(mp, X)
    ex = me.predict_proba(X[g.FEATURES].to_numpy(float))[:, 1]
    rm = g.remote_mask(apt.iso_country.reindex(a).reset_index(drop=True), apt.iso_country.reindex(b).reset_index(drop=True), covered)
    return X.dist_mi.to_numpy(), pax, np.where(rm, g.shift_p(ex, shift), ex)


def world_network(apt, mp, me, obs, covered: set, shift: float) -> dict:
    """The opening world map. Published: the busiest routes any source counts (2024). Estimated: the
    busiest likely routes where no source can see them (neither airport in a country whose source
    lists every route touching it, plus Australian and Taiwanese domestic pairs, which their
    international-only sources leave out), drawn dashed on the page."""
    o = obs[obs.pax >= g.MIN_PAX].sort_values(["pax", "a", "b"], ascending=[False, True, True])
    o = o[o.a.isin(apt.index) & o.b.isin(apt.index)]
    short = {"US DOT T-100 Domestic": "T100", "US DOT T-100 International": "T100I", "UK CAA": "CAA", "Eurostat": "ESTAT",
             "Brazil ANAC": "ANAC", "Australia BITRE": "BITRE", "India DGCA": "DGCA", "Taiwan CAA": "TWCAA"}
    pub = [[a, b, int(p), "pub", short[s]] for a, b, p, s in o.head(N_PUB)[["a", "b", "pax", "source"]].itertuples(index=False)]

    # candidates: scheduled airports where the sources are blind, largest first
    ctry = apt.iso_country
    # evidence of scheduled flights in the data year: a route to a reporting country, or a
    # published airport passenger total (an airport opened since has neither)
    sched = apt[(apt["size"] >= 3) & ((apt.conn_n >= 1) | (apt.wd_pax.fillna(0) >= 1e6)) & ~apt.index.isin(NOT_OPEN)]
    blind = sched[~sched.iso_country.isin(covered) | sched.iso_country.isin({"AU", "TW"})]
    ids = blind.index.to_numpy()
    i, j = np.triu_indices(len(ids), 1)
    a, b = ids[i], ids[j]
    ca, cb = ctry.reindex(a).to_numpy(), ctry.reindex(b).to_numpy()
    # a source sees the pair if either end is in a covered country (Australia and Taiwan: international only)
    full = list(covered - {"AU", "TW"})
    one_cov = np.isin(ca, full) | np.isin(cb, full)
    au_tw_intl = (np.isin(ca, ["AU", "TW"]) | np.isin(cb, ["AU", "TW"])) & (ca != cb)
    k = ~one_cov & ~au_tw_intl
    a, b = a[k], b[k]
    n_blind = int(k.sum())
    lo, hi = np.where(a < b, a, b), np.where(a < b, b, a)
    dist, pax, ex = _score(apt, lo, hi, mp, me, obs, covered, shift)
    keep = (ex >= EST_MIN_P) & (dist >= EST_MIN_MI)
    E = pd.DataFrame({"a": lo[keep], "b": hi[keep], "pax": pax[keep], "p": ex[keep]})
    E["score"] = E.pax * E.p
    # busiest per region, so the blind regions all show (China alone would fill the list)
    cont = g.continents()
    E["cont"] = ctry.reindex(E.a).map(cont).to_numpy()
    E = E.sort_values(["score", "a", "b"], ascending=[False, True, True])
    E = pd.concat([E[E.cont == c].head(n) for c, n in EST_QUOTA.items()]).sort_values(["score", "a", "b"], ascending=[False, True, True])
    est = [[a, b, int(round(p, -2)), "est", round(float(e), 3)] for a, b, p, e in E[["a", "b", "pax", "p"]].itertuples(index=False)]
    return {"year": observed.YEAR, "cols": ["a", "b", "pax", "kind", "src_or_p"], "rows": pub + est,
            "n_published": len(pub), "n_estimated": len(est), "n_published_all": int(len(o)),
            "sources": sorted({short[x] for x in obs.source.unique()}),
            "n_blind_pairs": n_blind, "est_min_p": EST_MIN_P, "est_quota": EST_QUOTA,
            "covered": sorted(covered)}


def econ_meta(meta: dict) -> dict:
    """Measured international fares and costs (US airlines) + published foreign airline unit costs."""
    from . import airline_costs as ac, intl_economics as ie
    j = ie.points()
    f = ie.fit(j, meta)
    us_cask = float(j.exp.sum() / (j.asm.sum() * 1.609344) * 100)
    f["us_intl_cents_ask"] = round(us_cask, 3)
    f["airlines"] = ac.factors(us_cask)
    f["cabin"] = ac.CABIN_MULTIPLES
    f["premium_seat_share"] = ac.US_PREMIUM_SEAT_SHARE
    # fare levels: taper = how fast yield falls with trip length, from the fare curve 1,000 -> 6,000 mi
    lo, hi = ie.fare_at(f, 1000), ie.fare_at(f, 6000)
    taper = 1 - float(np.log(hi / lo) / np.log(6))
    us_trip_km = float(j.rpm.sum() / j.pax.sum() * 1.609344)
    f["fare_levels"] = {"taper": round(taper, 4), "us_trip_km": round(us_trip_km), "us": ac.US_INTL_YIELD_2025,
                        "airlines": ac.fare_factors(us_trip_km, taper)}
    return f


def run() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    apt = g.airport_table()
    sz = airports().drop_duplicates("iata_code").set_index("iata_code")["size"]
    apt["size"] = sz.reindex(apt.index)
    obs = observed.build()
    df = g.training(apt)
    P = g.all_pairs(apt, obs)

    res: list = []
    h_pax = g.holdout(df, res)
    h_ex = g.holdout_exists(P, apt, obs)
    R = pd.concat(res)
    far_name = [k for k, v in g.HOLDOUT.items() if v is None][0]
    def band(r):
        q = np.quantile(r, [0.1, 0.5, 0.9])
        return {"p10": round(float(q[0]), 3), "p50": round(float(q[1]), 3), "p90": round(float(q[2]), 3),
                "within_band": round(float(((r >= q[0]) & (r <= q[2])).mean()), 3), "n": int(len(r))}
    bands = {"far": band(R[R.region == far_name].ratio.to_numpy()),
             "near": band(R[R.region != far_name].ratio.to_numpy())}

    covered = g.covered_set(obs)
    remote_shift = float(h_ex.loc[h_ex.region == g.FAR_REGION, "shift"].iloc[0])
    mp, me = g.fit(df), g.fit_exists(P)
    model = {"features": g.FEATURES, "min_pax": g.MIN_PAX, "pax": _trees(mp, "exp"), "exists": _trees(me, "logit"),
             "covered": sorted(covered), "gdp_default": 15000, "remote_shift": remote_shift}
    (OUT / "model.json").write_text(json.dumps(model, separators=(",", ":")))

    cont = g.continents()
    # full precision on model inputs: a rounded value can land on the other side of a tree split
    rows = [[i, r["name"], r["municipality"], r["iso_country"], float(r["lat"]), float(r["lon"]), _r(r["catch_pop"]),
             _r(r["gdp_pc"], 6), _r(r["wd_pax"]), int(r["large"]), cont.get(r["iso_country"], ""),
             int(r["conn_n"]), r["conn_partners"], int(r["reach"])] for i, r in apt.iterrows()]
    (OUT / "airports.json").write_text(json.dumps(
        {"cols": ["iata", "name", "city", "cc", "lat", "lon", "pop", "gdp", "wd", "large", "cont", "conn", "partners", "reach"], "rows": rows},
        separators=(",", ":"), ensure_ascii=False))

    o = obs[obs.pax >= 1000]
    short = {"US DOT T-100 Domestic": "T100", "US DOT T-100 International": "T100I", "UK CAA": "CAA", "Eurostat": "ESTAT",
             "Brazil ANAC": "ANAC", "Australia BITRE": "BITRE", "India DGCA": "DGCA", "Taiwan CAA": "TWCAA"}
    (OUT / "observed.json").write_text(json.dumps(
        {"year": observed.YEAR, "cols": ["a", "b", "pax", "src"],
         "rows": [[a, b, int(p), short[s]] for a, b, p, s in zip(o.a, o.b, o.pax, o.source)],
         # passengers on flights that stop on the way (BITRE counts where they board and leave)
         "through": [[a, b, int(p), short[s]] for a, b, p, s in obs.attrs.get("through", pd.DataFrame(columns=["a", "b", "pax", "source"]))[["a", "b", "pax", "source"]].itertuples(index=False)]},
        separators=(",", ":")))

    vis, nts = statcan_travel.load()
    nat = nts[nts.province == "Canada"].dropna(subset=["cc", "visits"]).set_index("cc").visits
    tot_vis = vis.groupby("cc").visitors.sum()
    ca = {}
    for r in vis.dropna(subset=["cc"]).itertuples():
        share = r.visitors / tot_vis[r.cc] if tot_vis.get(r.cc, 0) > 0 else 0
        canadians = nat.get(r.cc, np.nan) * share
        ca.setdefault(r.apt, {})[r.cc] = [int(r.visitors), _r(canadians)]
    (OUT / "canada_travel.json").write_text(json.dumps(
        {"visitors_period": f"12 months to {vis['last'].max()[:7]}", "canadians_quarters": nts.attrs["quarters"],
         "airports": ca}, separators=(",", ":")))

    ulh = ultra_long(apt, mp, me, obs, bands, remote_shift, covered)
    (OUT / "ulh.json").write_text(json.dumps(ulh, separators=(",", ":"), allow_nan=False))
    wn = world_network(apt, mp, me, obs, covered, remote_shift)
    (OUT / "network.json").write_text(json.dumps(wn, separators=(",", ":"), allow_nan=False))

    # reference predictions from sklearn itself, so the browser's tree evaluator can be checked
    rng = np.random.default_rng(7)
    ids = apt.index.to_numpy()
    sa, sb = rng.choice(ids, 200), rng.choice(ids, 200)
    keep = sa != sb
    A, B = apt.loc[sa[keep]].reset_index(), apt.loc[sb[keep]].reset_index()
    X = g.pair_features(A, B, g.regular_set(obs))
    samples = [[a, b, round(float(p), 3), round(float(e), 6)] for a, b, p, e in zip(
        sa[keep], sb[keep], g.predict(mp, X), me.predict_proba(X[g.FEATURES].to_numpy(float))[:, 1])]

    acc = {"samples": samples, "pax_holdout": h_pax.round(3).to_dict("records"), "exists_holdout": h_ex.round(3).to_dict("records"),
           "bands": bands, "training_routes": int(len(df)), "pairs_scored": int(len(P)),
           "sources": df.source.value_counts().to_dict(), "year": observed.YEAR}
    (OUT / "accuracy.json").write_text(json.dumps(acc, indent=1))
    # the page's text quotes these, so they come from here, not typed by hand
    meta_f = ROOT / "site" / "data" / "meta.json"
    meta = json.loads(meta_f.read_text())
    meta["global"] = {"training_routes": acc["training_routes"], "year": acc["year"], "bands": bands,
                      "regions": [h["region"] for h in acc["pax_holdout"]]}
    meta["global"]["econ"] = econ_meta(meta)
    meta_f.write_text(json.dumps(meta, separators=(",", ":"), allow_nan=False))
    return acc
