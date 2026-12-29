"""Write the global layer for the site (site/data/global/): every large and medium airport with
its features, both models as plain decision trees the browser evaluates, the held-out accuracy
that sets every estimate's range, observed 2024 traffic, and Canada's travel counts."""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd

from . import airspace, observed
from . import global_model as g
from .config import ROOT
from .sources import statcan_travel, wiki_routes
from .sources.names import NOT_OPEN, airports

OUT = ROOT / "site" / "data" / "global"


def _trees(m, link: str, feats: list | None = None) -> dict:
    """feats: the model's own inputs, when a subset of g.FEATURES; their positions are mapped onto
    g.FEATURES, the one input vector the browser builds for both models."""
    pos = [g.FEATURES.index(f) for f in feats] if feats else None
    trees = []
    for (pred,) in m._predictors:
        n = pred.nodes
        # sklearn uses an infinite threshold for "missing vs everything else" splits; JSON has no Infinity,
        # and the largest finite double sends every real value left just the same
        trees.append([[int(r["feature_idx"]) if pos is None or r["is_leaf"] else pos[int(r["feature_idx"])], min(float(r["num_threshold"]), 1.7976931348623157e308), int(r["missing_go_to_left"]),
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
    ex = me.predict_proba(X[g.EX_FEATURES].to_numpy(float))[:, 1]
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
    AIR = _CAND["router"].get([(r[0], r[1]) for r in rows])
    for r in rows:
        r.append(airspace.note(AIR[(r[0], r[1])]))
    return {"cols": ["a", "b", "dist", "pax", "exists", "lo", "hi", "observed", "air"], "rows": rows,
            "pairs": len(rows), "need_daily": int(need), "min_mi": ULH_MIN, "max_mi": ULH_MAX, "seats": SUNRISE_SEATS}


_CAND: dict = {}
MARKETS = {"in": "India", "eu": "Europe"}
N_MARKET_NEW = 100


def market(key: str, apt, obs, through: set) -> dict:
    """One country or region's page: every regular route touching it that a source counts (passengers,
    source, distance) and its likeliest new nonstops (the same ranked candidates as the region lists).
    No source here says which airline flies a route, so there is no airline split."""
    cont = g.continents()
    ctry = apt.iso_country
    inm = (lambda c: c == "IN") if key == "in" else (lambda c: region_of(c, cont) == "eu")
    o = obs[(obs.pax >= g.MIN_PAX) & obs.a.isin(apt.index) & obs.b.isin(apt.index)]
    ca, cb = ctry.reindex(o.a).to_numpy(), ctry.reindex(o.b).to_numpy()
    m = np.array([inm(x) or inm(y) for x, y in zip(ca, cb)])
    o, ca, cb = o[m], ca[m], cb[m]
    d = g.haversine_mi(apt.lat.reindex(o.a).to_numpy(), apt.lon.reindex(o.a).to_numpy(), apt.lat.reindex(o.b).to_numpy(), apt.lon.reindex(o.b).to_numpy())
    routes = [[a, b, int(p_), SHORT[s_], int(round(dd)), int(x == y), int((a, b) in through)]
              for a, b, p_, s_, dd, x, y in zip(o.a, o.b, o.pax, o.source, d, ca, cb)]
    routes.sort(key=lambda r: -r[2])
    I = _CAND["I"]
    ia, ib = ctry.reindex(I.a).to_numpy(), ctry.reindex(I.b).to_numpy()
    J = I[np.array([inm(x) or inm(y) for x, y in zip(ia, ib)])].head(N_MARKET_NEW + 40)
    AIR = _CAND["router"].get(list(zip(J.a, J.b)))
    J = J[[not AIR[(x, y)]["blocked"] for x, y in zip(J.a, J.b)]].head(N_MARKET_NEW)
    new = [[r.a, r.b, int(round(r.pax, -3 if r.pax >= 1e5 else -2)), round(float(r.p), 3), int(round(r.dist)),
            airspace.note(AIR[(r.a, r.b)])] for r in J.itertuples()]
    home = sorted({c for c in ctry.dropna().unique() if inm(c)})
    return {"key": key, "name": MARKETS[key], "home_cc": home, "year": obs_year(obs), "windows": windows(obs),
            "route_cols": ["a", "b", "pax", "src", "dist", "domestic", "through"], "routes": routes,
            "new_cols": ["a", "b", "pax", "p", "dist", "air"], "new": new, "min_pax": int(g.MIN_PAX)}


def teasers(apt, idx: dict, ulh: dict) -> dict:
    """One headline finding per page, for the links between pages: each straight from the data the
    page shows (its top row), so a link never promises what the page doesn't say."""
    def city(c):
        for col in ("city", "municipality", "name"):
            if col in apt.columns and isinstance(apt.at[c, col], str) and apt.at[c, col]:
                return re.sub(r"\s*\(.*?\)", "", apt.at[c, col]).strip()  # "Sydney (Mascot)" -> "Sydney"
        return c
    pair = lambda a, b, **k: {"a": a, "b": b, "ca": city(a), "cb": city(b), **k}
    out = {}
    g_ = next(c for c in idx["cards"] if c["kind"] == "gap")
    out["world"] = pair(g_["a"], g_["b"], pax=g_["pax"], n=sum(len(R["rows"]) for R in idx["regions"]))
    uc = {c: i for i, c in enumerate(ulh["cols"])}
    u = next(r for r in ulh["rows"] if r[uc["new"]])
    out["ultra"] = pair(u[0], u[1], pax=u[uc["pax"]], dist=u[uc["dist"]], n=ulh["n_new"])
    # each market's biggest new route by passengers (the order its page opens in), not one already
    # used above, so no two links on a page tell the same story
    used = {tuple(sorted((out[x]["a"], out[x]["b"]))) for x in ("world", "ultra")}
    for k in MARKETS:
        Mk = json.loads((OUT / f"market_{k}.json").read_text())
        top = Mk["routes"][0]
        nw = max((r for r in Mk["new"] if tuple(sorted(r[:2])) not in used), key=lambda r: (r[2], r[0], r[1]))
        used.add(tuple(sorted(nw[:2])))
        out[k] = {"routes": len(Mk["routes"]), "top": pair(top[0], top[1], pax=top[2]), "new": pair(nw[0], nw[1], pax=nw[2]),
                  "home_cc": Mk["home_cc"]}
    nat = ROOT / "site" / "data" / "national.json"
    if nat.exists():
        N = json.loads(nat.read_text()); c = {x: i for i, x in enumerate(N["launch_cols"])}
        likely = [r for r in N["launch"] if r[c["prob"]] >= 0.5] or N["launch"]
        b = max(likely, key=lambda r: r[c["margin"]])
        out["us"] = pair(b[c["a"]], b[c["b"]], brand=b[c["brand"]], margin=b[c["margin"]], prob=b[c["prob"]], n=len(N["launch"]))
    out["airports"] = int(len(apt))
    return out


def ulh_new(ulh: dict, apt, obs, idx: dict) -> None:
    """Mark the ultra-long pairs that are new routes: no count of 1,000+ in the data year, none of
    10,000+ since 2017, on no airport timetable, a source that would count them if they flew, and not
    already a pick in the region lists (Los Angeles-Melbourne is flown and was shown as a candidate)."""
    from .sources import wiki_routes
    o1k = obs[obs.pax >= 1000]
    flown = {(a, b) for a, b in zip(o1k.a, o1k.b)} | {(a, b) for a, b in wiki_routes.load()}
    flown |= {(r[0], r[1]) for r in lapsed(o1k)} | set(g.ANNOUNCED)
    picked = {(r[0], r[1]) for R in idx["regions"] for r in R["rows"]}
    flown |= {(b, a) for a, b in flown}
    picked |= {(b, a) for a, b in picked}
    cflown = g.city_pairs(flown)  # New York-Cape Town flies via Newark, so JFK-Cape Town is not new
    a = [r[0] for r in ulh["rows"]]; b = [r[1] for r in ulh["rows"]]
    seen = g.sees(apt.iso_country.reindex(a).to_numpy(), apt.iso_country.reindex(b).to_numpy(), a, b, obs)
    ulh["cols"] = ulh["cols"] + ["new"]
    for r, s_ in zip(ulh["rows"], seen):
        blocked = bool(r[8] and r[8]["mi"] is None)  # no home airline may fly it (closed airspace)
        r.append(int(bool(s_) and not blocked and (r[0], r[1]) not in flown and (r[0], r[1]) not in picked
                     and tuple(sorted((g.city(r[0]), g.city(r[1])))) not in cflown))
    ulh["n_new"] = sum(r[-1] for r in ulh["rows"])


def ulh_places(ulh: dict, apt, sched_read) -> None:
    """Each listed airport's place name and country, and the date the timetables were read, so the
    world page's ultra list names its airports without loading the global model files (about
    3.5 MB). The place is the airport's town, or its name where the town is blank: what
    site/js/ultra.js showed from airports.json (city || name)."""
    def place(c):
        m = apt.at[c, "municipality"]
        return m if isinstance(m, str) and m else apt.at[c, "name"]
    codes = sorted({c for r in ulh["rows"] for c in r[:2]})
    ulh["places"] = {c: [place(c), apt.at[c, "iso_country"]] for c in codes}
    ulh["sched_read"] = sched_read


N_PUB = 1800
EST_QUOTA = {"AS": 330, "AF": 110, "NA": 110, "SA": 60, "OC": 50, "EU": 40}  # estimated routes per region
EST_MIN_P, EST_MIN_MI = 0.5, 100


def _score(apt, a, b, mp, me, obs, covered, shift):
    X = g.pair_features(apt.loc[a].reset_index(), apt.loc[b].reset_index(), g.regular_set(obs))
    pax = g.predict(mp, X)
    ex = me.predict_proba(X[g.EX_FEATURES].to_numpy(float))[:, 1]
    rm = g.remote_mask(apt.iso_country.reindex(a).reset_index(drop=True), apt.iso_country.reindex(b).reset_index(drop=True), covered)
    return X.dist_mi.to_numpy(), pax, np.where(rm, g.shift_p(ex, shift), ex)


LAPSE_FROM, LAPSE_MIN = 2017, 10000
INTL_MERGED_IN = ["GOX", "NMI"]
SHORT = {"US DOT T-100 Domestic": "T100", "US DOT T-100 International": "T100I", "UK CAA": "CAA", "Eurostat": "ESTAT",
         "Brazil ANAC": "ANAC", "Australia BITRE": "BITRE", "India DGCA": "DGCA", "Taiwan CAA": "TWCAA"}


_WIN: dict = {}  # set in run(): filtered copies of the table may drop .attrs


def windows(obs: pd.DataFrame) -> dict:
    """Each source's months, by its short code: {"start": YYYYMM, "end": YYYYMM, "months": n} (India
    has "intl" and "dom" windows; "scaled": a short run scaled to a year)."""
    return {SHORT[k]: v for k, v in (obs.attrs.get("windows") or _WIN.get("windows", {})).items()}


def obs_year(obs: pd.DataFrame) -> int:
    return int(obs.attrs.get("year") or _WIN.get("year") or observed.YEAR)


def lapsed(o: pd.DataFrame) -> list:
    """[a, b, last year, passengers, source] for pairs a source counted at LAPSE_MIN+ in LAPSE_FROM or
    later but not (1,000+) in the data year. Eurostat and UK CAA keep their earlier years."""
    from .sources import eurostat, uk_caa
    now = set(zip(o.a, o.b))
    out = []
    for _name, src, df in (("Eurostat", "ESTAT", eurostat.load()), ("UK CAA", "CAA", uk_caa.load())):
        # any year since LAPSE_FROM: a pair still counted in the current table is excluded below
        y = df[df.year >= LAPSE_FROM].groupby(["a", "b", "year"], as_index=False).pax.max()
        y = y[y.pax >= LAPSE_MIN].sort_values("year").groupby(["a", "b"]).tail(1)
        out += [[a, b, int(yr), int(px), src] for a, b, yr, px in y[["a", "b", "year", "pax"]].itertuples(index=False)
                if (a, b) not in now]
    seen, res = set(), []
    for r in sorted(out, key=lambda r: (-r[2], -r[3])):
        if (r[0], r[1]) not in seen:
            seen.add((r[0], r[1])); res.append(r)
    return sorted(res)


def world_network(apt, mp, me, obs, covered: set, shift: float, bands: dict) -> dict:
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
    blind = sched[~sched.iso_country.isin(g.COMPLETE)]
    ids = blind.index.to_numpy()
    i, j = np.triu_indices(len(ids), 1)
    a, b = ids[i], ids[j]
    ca, cb = ctry.reindex(a).to_numpy(), ctry.reindex(b).to_numpy()
    # pairs no source would count if they flew (see global_model.sees); counted routes are drawn solid
    flown = set(zip(obs.a, obs.b)) | set(zip(obs.b, obs.a))
    k = ~g.sees(ca, cb, a, b, obs) & np.array([(x, y) not in flown for x, y in zip(a, b)])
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
    # the model's tested range (10th-90th percentile of real/estimated on held-out regions)
    far = {"AS", "AF", "SA", "OC"}
    bk = np.where(E.cont.isin(far) | ctry.reindex(E.b).map(cont).isin(far).to_numpy(), "far", "near")
    E["lo"] = [p * bands[k]["p10"] for p, k in zip(E.pax, bk)]
    E["hi"] = [p * bands[k]["p90"] for p, k in zip(E.pax, bk)]
    est = [[a, b, int(round(p, -2)), "est", round(float(e), 3), int(round(lo, -2)), int(round(hi, -2))]
           for a, b, p, e, lo, hi in E[["a", "b", "pax", "p", "lo", "hi"]].itertuples(index=False)]
    return {"year": obs_year(obs), "windows": windows(obs), "cols": ["a", "b", "pax", "kind", "src_or_p", "lo", "hi"], "rows": pub + est,
            "n_published": len(pub), "n_estimated": len(est), "n_published_all": int(len(o)),
            "sources": sorted({short[x] for x in obs.source.unique()}),
            "n_blind_pairs": n_blind, "est_min_p": EST_MIN_P, "est_quota": EST_QUOTA,
            "covered": sorted(covered), "complete": sorted(g.COMPLETE), "estat_airports": sorted(g.estat_airports()),
            "intl_only": sorted(g.intl_only(obs)), "city_merged": g.CITY_MERGED}


SOUTH_ASIA = {"IN", "PK", "BD", "LK", "NP", "MV", "BT", "AF"}
MIDDLE_EAST = {"AE", "SA", "QA", "KW", "BH", "OM", "IR", "IQ", "JO", "IL", "LB", "SY", "YE", "PS"}
REGIONS = [("af", "Africa"), ("sas", "South Asia"), ("me", "Middle East"), ("eas", "East and South-East Asia"),
           ("eu", "Europe"), ("lat", "Latin America"), ("nam", "US and Canada"), ("oc", "Oceania")]
N_IDEAS = 10
IDEA_MIN_MI = 150
# where fast trains carry the short trips, a same-country pair under this is a rail market, not a gap
RAIL_COUNTRIES = {"IT", "ES", "FR", "DE", "GB", "NL", "BE", "AT", "CH", "JP", "CN", "KR", "TW"}
RAIL_MIN_MI = 450
DOMESTIC_ONLY = {"ITM"}  # Osaka Itami: international flights barred by rule
NEAR_KM = 80  # a regular route between airports this close to each end already links the two cities


def served_nearby(apt: pd.DataFrame, obs: pd.DataFrame, km: float = NEAR_KM) -> set:
    """Airport pairs whose two neighbourhoods (within km) are already linked by a regular counted route
    (Barcelona-Tenerife North flies, so Barcelona-Tenerife South is not a gap)."""
    reg = obs[obs.pax >= g.MIN_PAX]
    act = sorted((set(reg.a) | set(reg.b)) & set(apt.index))
    lat, lon = np.radians(apt.lat.reindex(act).to_numpy(float)), np.radians(apt.lon.reindex(act).to_numpy(float))
    near = {}
    every = apt.index.to_numpy()
    la_all, lo_all = np.radians(apt.lat.to_numpy(float)), np.radians(apt.lon.to_numpy(float))
    for i, c in enumerate(act):
        h = np.sin((la_all - lat[i]) / 2) ** 2 + np.cos(lat[i]) * np.cos(la_all) * np.sin((lo_all - lon[i]) / 2) ** 2
        near[c] = every[6371 * 2 * np.arcsin(np.sqrt(h)) <= km]
    out = set()
    for a, b in zip(reg.a, reg.b):
        if a in near and b in near:
            for x in near[a]:
                for y in near[b]:
                    out.add((x, y)); out.add((y, x))
    return out


def region_of(cc: str, cont: dict) -> str:
    c = cont.get(cc, "")
    if cc in SOUTH_ASIA: return "sas"
    if cc in MIDDLE_EAST: return "me"
    if cc in {"TR", "CY", "GE", "AM", "AZ"} or c == "EU": return "eu"
    if c == "AS": return "eas"
    if c == "AF": return "af"
    if c == "OC": return "oc"
    if cc in {"US", "CA", "PR", "VI", "GU", "GL", "BM", "PM"}: return "nam"
    return "lat" if c in {"NA", "SA"} else ""


def ideas(apt, mp, me, obs, covered: set, shift: float, wn: dict, through: set) -> dict:
    """Home page: four route cards and, per world region, the likeliest new nonstops that a published
    source would count if they flew (one end in a covered country) and that it shows unflown in the
    data year. Pairs no source covers are left out: they may already fly."""
    cont = g.continents()
    ctry = apt.iso_country
    o1k = obs[obs.pax >= 1000][["a", "b", "pax"]].copy()  # the same floor as the published observed.json
    o1k.attrs = {}
    active = set(o1k.a) | set(o1k.b)
    # evidence of scheduled flights in the year: a route some source counts, or a published passenger
    # total of 1M+ (airport type alone is not evidence: Subic Bay and Kadena are "large" with no airline)
    # and at least 1M passengers a year (counted routes or a published total): an almost unused airport
    # beside a big city (San Bernardino, 15M people) is not a gap airlines have missed
    tot = pd.concat([o1k[["a", "pax"]].rename(columns={"a": "x"}), o1k[["b", "pax"]].rename(columns={"b": "x"})]).groupby("x").pax.sum()
    traffic = np.fmax(tot.reindex(apt.index).fillna(0).to_numpy(), apt.wd_pax.fillna(0).to_numpy())
    ok = (apt["size"] >= 3) & ~apt.index.isin(NOT_OPEN) & (traffic >= 1e6)
    # an airport in a country whose source lists every route is flying only if that source shows it
    ok &= ~ctry.isin(g.COMPLETE) | apt.index.isin(active)
    ids = np.array(sorted(apt.index[ok]))
    i, j = np.triu_indices(len(ids), 1)
    a, b = ids[i], ids[j]
    ca, cb = ctry.reindex(a).to_numpy(), ctry.reindex(b).to_numpy()
    seen = g.sees(ca, cb, a, b, obs)
    flown = set(zip(obs.a, obs.b)) | set(zip(obs.b, obs.a))
    served = served_nearby(apt, obs)
    # already scheduled (airport pages) or counted at 10,000+ since 2017: not a new route
    from .sources import wiki_routes
    sched = wiki_routes.load()
    gone = {(r[0], r[1]) for r in lapsed(o1k)}
    flown |= set(sched) | {(b_, a_) for a_, b_ in sched} | gone | {(b_, a_) for a_, b_ in gone}
    flown |= set(g.ANNOUNCED) | {(b_, a_) for a_, b_ in g.ANNOUNCED}
    cflown = g.city_pairs(flown)  # and no other airport in either city links the two
    keep = seen & np.array([(x, y) not in flown and (x, y) not in served and tuple(sorted((g.city(x), g.city(y)))) not in cflown
                            and g.city(x) != g.city(y) for x, y in zip(a, b)])
    # DGCA's international tables file Mopa (GOX) under Goa and Navi Mumbai (NMI) under Mumbai, so an
    # international pair at either is not proven unflown (its domestic tables count them apart)
    keep &= ~((np.isin(a, INTL_MERGED_IN) | np.isin(b, INTL_MERGED_IN)) & (ca != cb))
    keep &= ~((np.isin(a, list(DOMESTIC_ONLY)) | np.isin(b, list(DOMESTIC_ONLY))) & (ca != cb))
    a, b = a[keep], b[keep]
    dist, pax, ex = _score(apt, a, b, mp, me, obs, covered, shift)
    I = pd.DataFrame({"a": a, "b": b, "dist": dist, "pax": pax, "p": ex})
    same_rail = (ctry.reindex(I.a).to_numpy() == ctry.reindex(I.b).to_numpy()) & ctry.reindex(I.a).isin(RAIL_COUNTRIES).to_numpy()
    I = I[(I.dist >= IDEA_MIN_MI) & ~(same_rail & (I.dist < RAIL_MIN_MI))]
    I["score"] = I.pax * I.p
    I = I.sort_values(["score", "a", "b"], ascending=[False, True, True])
    I["ra"] = ctry.reindex(I.a).map(lambda c: region_of(c, cont)).to_numpy()
    I["rb"] = ctry.reindex(I.b).map(lambda c: region_of(c, cont)).to_numpy()
    def hub(a_, b_):  # the nearest airport beyond either city already flying to the other end: [end, hub, km]
        h = g.nearby_hubs(a_, b_, apt)
        return list(h[0]) if h else None
    # closed airspace and terrain (data/airspace.toml): a pair neither end's airlines may fly is no
    # idea; the rest carry the flown distance where a home airline must detour
    AIR = _CAND["router"].get(list(zip(I.a.head(3000), I.b.head(3000))))
    blocked = [k for k, v in AIR.items() if v["blocked"]]
    _CAND["blocked_ideas"] = blocked
    I = I[[not AIR.get((x, y), {"blocked": False})["blocked"] for x, y in zip(I.a, I.b)]]
    air = lambda a_, b_: airspace.note(AIR[(a_, b_)]) if (a_, b_) in AIR else None
    row = lambda r: [r.a, r.b, int(round(r.pax, -3 if r.pax >= 1e5 else -2)), round(float(r.p), 3), int(round(r.dist)), hub(r.a, r.b), air(r.a, r.b)]
    # each pair is listed once: a pair spanning two regions goes to the one with fewer picks so far
    # (Bogota-Los Angeles was in both Latin America and US and Canada)
    picks = {k: [] for k, _ in REGIONS}
    for r in I.itertuples():
        opts = [k for k in dict.fromkeys((r.ra, r.rb)) if k in picks and len(picks[k]) < N_IDEAS]
        if opts:
            picks[min(opts, key=lambda k: len(picks[k]))].append(row(r))
        if all(len(v) >= N_IDEAS for v in picks.values()):
            break
    regions = [{"key": k, "name": n, "rows": picks[k]} for k, n in REGIONS]

    # cards
    lat, lon = apt.lat, apt.lon
    def mi(x, y):
        p1, p2, dl = np.radians(lat[x]), np.radians(lat[y]), np.radians(lon[y] - lon[x])
        return float(3958.8 * 2 * np.arcsin(np.sqrt(np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2)))
    pub = [r for r in wn["rows"] if r[3] == "pub"]
    busiest = pub[0]
    # every regular counted route, not only the busiest drawn on the map (Singapore-New York carried
    # 152,564 but is not among the 1,800 busiest)
    short = {"US DOT T-100 Domestic": "T100", "US DOT T-100 International": "T100I", "UK CAA": "CAA", "Eurostat": "ESTAT",
             "Brazil ANAC": "ANAC", "Australia BITRE": "BITRE", "India DGCA": "DGCA", "Taiwan CAA": "TWCAA"}
    big = [[a, b, int(p_), "pub", short[s_]] for a, b, p_, s_ in obs[obs.pax >= g.MIN_PAX][["a", "b", "pax", "source"]].itertuples(index=False)
           if a in apt.index and b in apt.index and (a, b) not in through]
    longest = max(big, key=lambda r: (mi(r[0], r[1]), r[0], r[1]))
    # the busiest estimate outside fast-rail domestic corridors (Tokyo-Osaka is a bullet-train market)
    cc = apt["iso_country"]
    est = [r for r in wn["rows"] if r[3] == "est" and not (cc[r[0]] == cc[r[1]] and cc[r[0]] in RAIL_COUNTRIES
                                                         and mi(r[0], r[1]) < RAIL_MIN_MI)][0]
    gap = I.iloc[0]
    cards = [
        {"kind": "gap", "a": gap.a, "b": gap.b, "pax": row(gap)[2], "p": row(gap)[3], "dist": row(gap)[4]},
        {"kind": "busiest", "a": busiest[0], "b": busiest[1], "pax": busiest[2], "src": busiest[4], "dist": round(mi(busiest[0], busiest[1]))},
        {"kind": "longest", "a": longest[0], "b": longest[1], "pax": longest[2], "src": longest[4], "dist": round(mi(longest[0], longest[1]))},
        {"kind": "estimated", "a": est[0], "b": est[1], "pax": est[2], "lo": est[5], "hi": est[6], "dist": round(mi(est[0], est[1]))},
    ]
    _CAND["I"] = I  # every ranked candidate, for the India and Europe pages
    return {"year": obs_year(obs), "windows": windows(obs), "cards": cards, "regions": regions, "min_mi": IDEA_MIN_MI, "rail_min_mi": RAIL_MIN_MI,
            "rail_countries": sorted(RAIL_COUNTRIES), "domestic_only": sorted(DOMESTIC_ONLY), "min_traffic": 1_000_000, "near_km": NEAR_KM,
            "n_candidates": int(len(I))}


def econ_meta(meta: dict) -> dict:
    """Measured international fares and costs (US airlines) + published foreign airline unit costs."""
    from . import airline_costs as ac
    from . import intl_economics as ie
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
    f["market_levels"] = ac.market_levels()  # short-haul airlines for the India and Europe pages
    return f


def run() -> dict:
    OUT.mkdir(parents=True, exist_ok=True)
    apt = g.airport_table()
    sz = airports().drop_duplicates("iata_code").set_index("iata_code")["size"]
    apt["size"] = sz.reindex(apt.index)
    obs = observed.build()
    _WIN.update(windows=obs.attrs["windows"], year=obs.attrs["year"])
    airspace.build(apt)
    _CAND["router"] = airspace.Router(apt)
    df = g.training(apt)
    P = g.all_pairs(apt, obs)

    res: list = []
    h_pax = g.holdout(df, res)
    h_ex = g.holdout_exists(P, apt, obs)
    R = pd.concat(res)
    far_name = [k for k, v in g.HOLDOUT.items() if v is None][0]
    def band(r, groups, method):
        """10th/50th/90th percentiles of held-out ratios (used live), and coverage measured out of sample:
        each group's ratios against the band set from the other groups' (within_band), so it can miss 80%."""
        q = np.quantile(r, [0.1, 0.5, 0.9])
        inside = np.zeros(len(r), dtype=bool)
        for gk in np.unique(groups):
            m = groups == gk
            lo, hi = np.quantile(r[~m], [0.1, 0.9])
            inside[m] = (r[m] >= lo) & (r[m] <= hi)
        return {"p10": round(float(q[0]), 3), "p50": round(float(q[1]), 3), "p90": round(float(q[2]), 3),
                "within_band": round(float(inside.mean()), 3), "n": int(len(r)), "coverage_method": method}
    Rf, Rn = R[R.region == far_name], R[R.region != far_name]
    bands = {"far": band(Rf.ratio.to_numpy(), np.random.default_rng(0).integers(0, 5, len(Rf)),
                         "5-fold: each fifth scored against the band from the other four"),
             "near": band(Rn.ratio.to_numpy(), Rn.region.to_numpy(), "each region scored against the band from the other regions")}

    covered = g.covered_set(obs)
    remote_shift = float(h_ex.loc[h_ex.region == g.FAR_REGION, "shift"].iloc[0])
    mp, me = g.fit(df), g.fit_exists(P)
    model = {"features": g.FEATURES, "min_pax": g.MIN_PAX, "pax": _trees(mp, "exp"), "exists": _trees(me, "logit", g.EX_FEATURES),
             "covered": sorted(covered), "complete": sorted(g.COMPLETE), "estat_airports": sorted(g.estat_airports()), "intl_only": sorted(g.intl_only(obs)), "nat": g.nat_airports(), "city_merged": g.CITY_MERGED, "gdp_default": 15000, "remote_shift": remote_shift, "near_r_km": g._NEAR["r_km"]}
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
        {"year": obs_year(obs), "windows": windows(obs), "cols": ["a", "b", "pax", "src"],
         "rows": [[a, b, int(p), short[s]] for a, b, p, s in zip(o.a, o.b, o.pax, o.source)],
         # passengers on flights that stop on the way (BITRE counts where they board and leave)
         "through": [[a, b, int(p), short[s]] for a, b, p, s in obs.attrs.get("through", pd.DataFrame(columns=["a", "b", "pax", "source"]))[["a", "b", "pax", "source"]].itertuples(index=False)],
         # counted at 10,000+ in a recent year but with no figure in the data year: the route may have
         # stopped, or the source left it out (Paris-Cape Town still flies seasonally)
         "lapsed": lapsed(o),
         # nonstops scheduled now per Wikipedia airport pages: [a, b, seasonal]; no passenger figure
         "scheduled": [[a, b, int(v)] for (a, b), v in sorted(wiki_routes.load().items())],
         "scheduled_read": wiki_routes.read_date(),
         "announced": [[a, b, *v] for (a, b), v in sorted(g.ANNOUNCED.items())]},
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

    wn = world_network(apt, mp, me, obs, covered, remote_shift, bands)
    (OUT / "network.json").write_text(json.dumps(wn, separators=(",", ":"), allow_nan=False))
    th = obs.attrs.get("through", pd.DataFrame(columns=["a", "b"]))
    idx = ideas(apt, mp, me, obs, covered, remote_shift, wn, set(zip(th.a, th.b)) | set(zip(th.b, th.a)))
    (OUT / "ideas.json").write_text(json.dumps(idx, separators=(",", ":"), allow_nan=False, default=str))
    thr = set(zip(th.a, th.b)) | set(zip(th.b, th.a))
    for k in MARKETS:
        (OUT / f"market_{k}.json").write_text(json.dumps(market(k, apt, obs, thr), separators=(",", ":"), allow_nan=False))
    ulh = ultra_long(apt, mp, me, obs, bands, remote_shift, covered)
    ulh_new(ulh, apt, obs, idx)
    ulh_places(ulh, apt, wiki_routes.read_date())
    (OUT / "ulh.json").write_text(json.dumps(ulh, separators=(",", ":"), allow_nan=False))
    (OUT / "teasers.json").write_text(json.dumps(teasers(apt, idx, ulh), separators=(",", ":"), allow_nan=False, ensure_ascii=False))

    # reference predictions from sklearn itself, so the browser's tree evaluator can be checked
    rng = np.random.default_rng(7)
    ids = apt.index.to_numpy()
    sa, sb = rng.choice(ids, 200), rng.choice(ids, 200)
    keep = sa != sb
    A, B = apt.loc[sa[keep]].reset_index(), apt.loc[sb[keep]].reset_index()
    X = g.pair_features(A, B, g.regular_set(obs))
    samples = [[a, b, round(float(p), 3), round(float(e), 6)] for a, b, p, e in zip(
        sa[keep], sb[keep], g.predict(mp, X), me.predict_proba(X[g.EX_FEATURES].to_numpy(float))[:, 1])]

    acc = {"samples": samples, "pax_holdout": h_pax.round(3).to_dict("records"), "exists_holdout": h_ex.round(3).to_dict("records"),
           "bands": bands, "training_routes": int(len(df)), "pairs_scored": int(len(P)),
           "sources": df.source.value_counts().to_dict(), "year": obs_year(obs), "windows": windows(obs)}
    (OUT / "accuracy.json").write_text(json.dumps(acc, indent=1))
    # the page's text quotes these, so they come from here, not typed by hand
    meta_f = ROOT / "site" / "data" / "meta.json"
    meta = json.loads(meta_f.read_text())
    meta["global"] = {"training_routes": acc["training_routes"], "year": acc["year"], "bands": bands, "windows": windows(obs),
                      "regions": [h["region"] for h in acc["pax_holdout"]]}
    meta["global"]["econ"] = econ_meta(meta)
    meta_f.write_text(json.dumps(meta, separators=(",", ":"), allow_nan=False))
    from . import capitals
    capitals.build()  # needs airports.json and observed.json, written above
    from . import second_city
    second_city.build()  # needs airports.json, observed.json and model.json, written above
    return acc
