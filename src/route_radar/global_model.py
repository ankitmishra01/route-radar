"""Global estimate: yearly passengers a nonstop between two airports would carry, learned from
every observed 2024 route (US, UK, Europe) with features that exist for every airport on Earth.

It is a gravity model (Poisson regression on logs): bigger, richer catchments trade more,
distance and borders trade less. It estimates traffic *if a nonstop runs*, because every
training pair is a flown route. Its honest error comes from hiding whole regions and predicting
them (see holdout()).
"""
from __future__ import annotations

import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingRegressor

from . import features_global as fg, observed
from .config import RAW
from .sources.airport_codes import IATA_FIX
from .sources.names import airports

FEATURES = ["lreach_lo", "lreach_hi", "lpop_lo", "lpop_hi", "lgdp_lo", "lgdp_hi", "lwd_lo", "lwd_hi", "large_n",
            "ldist", "same_country", "lconn_lo", "lconn_hi", "lnat"]
HOLDOUT = {  # region name -> test whether a pair touches it
    "United Kingdom": lambda c: c.isin(["GB", "JE", "GG", "IM"]),
    "Canada (transborder)": lambda c: c.eq("CA"),
    "Southern Europe (ES, IT, PT, GR)": lambda c: c.isin(["ES", "IT", "PT", "GR"]),
    "Brazil": lambda c: c.eq("BR"),
    "Australia": lambda c: c.eq("AU"),
    "India": lambda c: c.eq("IN"),
    "Asia, Africa, Latin America, Oceania": None,  # any pair with one end on those continents
}


def airport_table() -> pd.DataFrame:
    a = airports().rename(columns={"iata_code": "iata"})
    raw = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False,
                      usecols=["iata_code", "latitude_deg", "longitude_deg"]).rename(
        columns={"iata_code": "iata", "latitude_deg": "lat", "longitude_deg": "lon"})
    raw["iata"] = raw.iata.replace(IATA_FIX)
    a = a.merge(raw.drop_duplicates("iata"), on="iata")
    a = a[a.type.isin(["large_airport", "medium_airport"])].drop_duplicates("iata")
    apt = fg.airport_features(a[["iata", "name", "municipality", "lat", "lon", "iso_country", "type"]]).set_index("iata")
    return add_connectivity(apt, observed.build())


def haversine_mi(lat1, lon1, lat2, lon2):
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(lon2 - lon1)
    h = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(dl / 2) ** 2
    return 3958.8 * 2 * np.arcsin(np.sqrt(h))


def covered_set(obs: pd.DataFrame) -> set:
    """Countries whose sources list every route touching them."""
    return COVERED | ({"AU"} if obs.source.eq("Australia BITRE").any() else set()) \
        | ({"TW"} if obs.source.eq("Taiwan CAA").any() else set())


# Countries whose source lists their international routes but not their domestic ones. Norway:
# Eurostat marks every Norwegian domestic route confidential, so none is published.
INTL_ONLY_ALWAYS = {"NO"}


# Australia's BITRE names foreign ports by city, which we file under the main airport, so a pair with
# a city's other airport is invisible to it (Sydney-Haneda flies, but BITRE counts it as "Tokyo").
# Airport -> the airport its traffic is filed under. Melbourne's Avalon is the same on the Australian side.
CITY_MERGED = {"AU": {"HND": "NRT", "GMP": "ICN", "PKX": "PEK", "SHA": "PVG", "DMK": "BKK", "HLP": "CGK",
                      "ITM": "KIX", "SAW": "IST", "ORY": "CDG", "DWC": "DXB", "AVV": "MEL"}}


# Cities served by more than one airport, as IATA groups them under one city code (Wikipedia, "IATA airport
# code", metropolitan-area codes; read 2026-12-28), passenger airports only. A pair is a new route only if no
# airport in either city already links the two: JFK-Cape Town is not new while United flies Newark-Cape Town.
# Airports IATA files under different city names (Oakland, Burbank, Fort Lauderdale) stay separate cities.
METRO = {
    "NYC": "JFK EWR LGA", "LON": "LHR LGW STN LTN LCY SEN", "PAR": "CDG ORY BVA", "TYO": "HND NRT",
    "WAS": "IAD DCA BWI", "CHI": "ORD MDW", "MIL": "MXP LIN BGY", "ROM": "FCO CIA", "MOW": "SVO DME VKO",
    "SAO": "GRU CGH VCP", "RIO": "GIG SDU", "BUE": "EZE AEP", "STO": "ARN BMA NYO", "SEL": "ICN GMP",
    "SHA": "PVG SHA", "BJS": "PEK PKX", "BKK": "BKK DMK", "IST": "IST SAW", "YTO": "YYZ YTZ", "DXB": "DXB DWC",
    "JKT": "CGK HLP", "OSA": "KIX ITM UKB", "HOU": "IAH HOU", "DFW": "DFW DAL", "TPE": "TPE TSA",
    "BUH": "OTP BBU", "TCI": "TFN TFS", "CTU": "CTU TFU", "MEX": "MEX NLU", "BOM": "BOM NMI", "GOI": "GOI GOX",
    "KUL": "KUL SZB", "TLV": "TLV SDV", "CMB": "CMB RML",
}
CITY_OF = {a: k for k, v in METRO.items() for a in v.split()}

# Nonstops announced and on sale but not flying yet, which no source counts or timetables until they start.
# Found by checking the site's top "new" picks against route trackers and airline news; each is sourced, and
# a pair leaves the "new" lists from the day it is announced.
ANNOUNCED = {
    ("CPT", "SYD"): ("Qantas", "2027-10-19", "3 a week, seasonal to Mar 2028",
                     "https://centreforaviation.com/news/qantas-airways-to-launch-sydney-cape-town-service-in-oct-2027-1378850"),
    ("BRS", "FRA"): ("Discover Airlines", "2027-05-17", "twice a week, summer",
                     "https://newsroom-en.discover-airlines.com/pressreleases/discover-airlines-expands-short-haul-offering-and-flies-to-great-britain-for-the-first-time-in-summer-2027-3462665"),
}


def city(code: str) -> str:
    return CITY_OF.get(code, code)


def city_pairs(pairs) -> dict:
    """{(city, city) sorted: (airport, airport)} for every pair given: which airports link two cities."""
    out = {}
    for a, b in pairs:
        k = tuple(sorted((city(a), city(b))))
        if k[0] != k[1]:
            out.setdefault(k, (a, b))
    return out


def merged_unseen(ca, cb, a, b) -> np.ndarray:
    """Pairs a city-level source cannot see: one end in its country and either end filed under another airport."""
    out = np.zeros(len(a), dtype=bool)
    for cc, m in CITY_MERGED.items():
        out |= ((np.asarray(ca) == cc) | (np.asarray(cb) == cc)) & (np.isin(a, list(m)) | np.isin(b, list(m)))
    return out


# Sources that list every route touching their country (a missing pair is a real "no route").
# Eurostat is not one: it lists each reporting airport's main partner airports only.
COMPLETE = {"US", "GB", "BR", "IN"}
_ESTAT_APTS: set | None = None


def estat_airports() -> set:
    global _ESTAT_APTS
    if _ESTAT_APTS is None:
        from .sources.eurostat import reporting_airports
        _ESTAT_APTS = reporting_airports(observed.build().attrs["windows"]["Eurostat"]["end"] // 100)
    return _ESTAT_APTS


def sees(ca, cb, a, b, obs: pd.DataFrame) -> np.ndarray:
    """True where a published source would count the pair if it flew, so a missing count means no
    regular route: one end in a country whose source lists every route (Australia and Taiwan:
    international pairs only), or both airports reporting to Eurostat themselves (not a Norwegian
    domestic pair, which Eurostat keeps confidential)."""
    ca, cb, a, b = (np.asarray(x) for x in (ca, cb, a, b))
    io_extra = ({"AU"} if obs.source.eq("Australia BITRE").any() else set()) | ({"TW"} if obs.source.eq("Taiwan CAA").any() else set())
    full = list(COMPLETE)
    s = np.isin(ca, full) | np.isin(cb, full)
    s |= (np.isin(ca, list(io_extra)) | np.isin(cb, list(io_extra))) & (ca != cb) & ~merged_unseen(ca, cb, a, b)
    ea = list(estat_airports())
    s |= np.isin(a, ea) & np.isin(b, ea) & ~((ca == cb) & np.isin(ca, list(INTL_ONLY_ALWAYS)))
    return s


def intl_only(obs: pd.DataFrame) -> set:
    """Covered countries whose domestic pairs no source lists (a missing domestic pair is unknown, not unflown)."""
    return INTL_ONLY_ALWAYS | ({"AU"} if obs.source.eq("Australia BITRE").any() else set()) \
        | ({"TW"} if obs.source.eq("Taiwan CAA").any() else set())


def add_connectivity(apt: pd.DataFrame, obs: pd.DataFrame, covered: set | None = None) -> pd.DataFrame:
    """Which reporting countries each airport has a regular route to (countries whose sources list
    every route touching them): conn_n = how many, conn_partners = which. The pair features then
    count them leaving out the pair's own two countries (see _conn). A route to a reporting country
    is visible wherever the airport is, so this is measured the same way for every airport in the
    world, and the pair's own route can never give the answer away."""
    covered = covered_set(obs) if covered is None else covered
    reg = obs[obs.pax >= MIN_PAX]
    ctry = apt.iso_country
    e = pd.concat([pd.DataFrame({"x": reg.a, "c": reg.b.map(ctry)}), pd.DataFrame({"x": reg.b, "c": reg.a.map(ctry)})]).dropna()
    e = e[e.c.isin(covered)].drop_duplicates()
    part = e.groupby("x").c.agg(lambda v: ",".join(sorted(v)))
    apt = apt.copy()
    apt["conn_partners"] = part.reindex(apt.index).fillna("")
    apt["conn_n"] = apt.conn_partners.map(lambda v: len(v.split(",")) if v else 0).astype(int)
    apt["reach"] = reach(apt, set(obs.a) | set(obs.b), covered)
    return apt


REACH_MI = 6000


def reach(apt: pd.DataFrame, active: set, covered: set) -> np.ndarray:
    """How many reporting countries (other than its own) have an active airport within REACH_MI.
    Most reporting countries are European, so an airport far from Europe links to few of them
    whatever its size; this tells the model how many it could link to."""
    lat, lon = np.radians(apt.lat.to_numpy(float)), np.radians(apt.lon.to_numpy(float))
    own = apt.iso_country.to_numpy()
    n = np.zeros(len(apt), dtype=int)
    for c in sorted(covered):
        s = apt[(apt.iso_country == c) & apt.index.isin(active)]
        if s.empty:
            continue
        la, lo = np.radians(s.lat.to_numpy(float))[None, :], np.radians(s.lon.to_numpy(float))[None, :]
        h = np.sin((la - lat[:, None]) / 2) ** 2 + np.cos(lat[:, None]) * np.cos(la) * np.sin((lo - lon[:, None]) / 2) ** 2
        n += ((3958.8 * 2 * np.arcsin(np.sqrt(np.clip(h, 0, 1)))).min(axis=1) < REACH_MI) & (own != c)
    return n


def regular_set(obs: pd.DataFrame) -> set:
    r = obs[obs.pax >= MIN_PAX]
    return set(zip(r.a, r.b))


def _conn(A, B, reg=None) -> np.ndarray:
    """log(1 + reporting countries A links to, other than A's and B's own countries)."""
    n = A.conn_n.to_numpy(float) if "conn_n" in A else np.zeros(len(A))
    if "conn_partners" not in A:
        return np.log1p(n)
    own = np.array([(ca in ps.split(",")) + (cb != ca and cb in ps.split(",")) if ps else 0
                    for ps, ca, cb in zip(A.conn_partners.to_numpy(), A.iso_country.to_numpy(), B.iso_country.to_numpy())], dtype=float)
    return np.log1p(np.maximum(n - own, 0))


_NAT: dict | None = None


def nat_airports() -> dict:
    """Scheduled-service large and medium airports per country, from OurAirports (no traffic source,
    so a hidden region's value is the same as when it is seen). Tells a domestic pair how big its
    country's network is: Brazil and India have similar populations but very different domestic maps."""
    global _NAT
    if _NAT is None:
        raw = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False,
                          usecols=["iso_country", "type", "scheduled_service"])
        n = raw[(raw.scheduled_service == "yes") & raw.type.isin(["large_airport", "medium_airport"])].groupby("iso_country").size()
        _NAT = {k: int(v) for k, v in n.items()}
    return _NAT


def pair_features(A: pd.DataFrame, B: pd.DataFrame, reg: set | None = None) -> pd.DataFrame:
    """A, B: airport rows aligned by position. Symmetric features (lo/hi order). reg: unused, kept
    for callers (connectivity leaves the pair's own countries out, so its own route never counts)."""
    pa, pb = np.log1p(A.catch_pop.to_numpy()), np.log1p(B.catch_pop.to_numpy())
    ga = np.log(A.gdp_pc.astype(float).fillna(15000).to_numpy())
    gb = np.log(B.gdp_pc.astype(float).fillna(15000).to_numpy())
    wa, wb = np.log1p(A.wd_pax.astype(float).to_numpy()), np.log1p(B.wd_pax.astype(float).to_numpy())  # NaN = unknown
    d = haversine_mi(A.lat.to_numpy(), A.lon.to_numpy(), B.lat.to_numpy(), B.lon.to_numpy())
    ld = np.log(np.maximum(d, 50))
    ca, cb = _conn(A, B, reg), _conn(B, A, reg)
    ra = np.log1p(A.reach.to_numpy(float)) if "reach" in A else np.zeros(len(A))
    rb = np.log1p(B.reach.to_numpy(float)) if "reach" in B else np.zeros(len(B))
    return pd.DataFrame({
        "lreach_lo": np.minimum(ra, rb), "lreach_hi": np.maximum(ra, rb),
        "lconn_lo": np.minimum(ca, cb), "lconn_hi": np.maximum(ca, cb),
        "lpop_lo": np.minimum(pa, pb), "lpop_hi": np.maximum(pa, pb),
        "lgdp_lo": np.minimum(ga, gb), "lgdp_hi": np.maximum(ga, gb),
        "lwd_lo": np.fmin(wa, wb), "lwd_hi": np.fmax(wa, wb),
        "large_n": A.large.to_numpy() + B.large.to_numpy(),
        "ldist": ld,
        "same_country": (A.iso_country.to_numpy() == B.iso_country.to_numpy()).astype(int),
        # domestic pairs: log of the country's scheduled airports (0 for international pairs)
        "lnat": np.where(A.iso_country.to_numpy() == B.iso_country.to_numpy(),
                         np.log1p(A.iso_country.map(nat_airports()).fillna(0).to_numpy(float)), 0.0),
        "dist_mi": d,
    })


MIN_PAX = 10_000  # a regular route: about 3 weekly round trips on a 70-seat plane carries ~17k a year.
# US DOT counts every charter and air-taxi pair (70% under 10k); Eurostat lists none under 10k.
# The same floor on every source keeps the regions comparable and matches what we estimate:
# traffic on a regular nonstop.


def training(apt: pd.DataFrame) -> pd.DataFrame:
    o = observed.build()
    o = o[o.a.isin(apt.index) & o.b.isin(apt.index) & (o.a != o.b) & (o.pax >= MIN_PAX)].reset_index(drop=True)
    X = pair_features(apt.loc[o.a].reset_index(), apt.loc[o.b].reset_index(), regular_set(o))
    return pd.concat([o[["a", "b", "pax", "source", "ca", "cb"]], X], axis=1)


def fit(df: pd.DataFrame):
    m = HistGradientBoostingRegressor(loss="poisson", max_iter=400, learning_rate=0.05, max_leaf_nodes=31,
                                      min_samples_leaf=40, l2_regularization=1.0, random_state=0)
    return m.fit(df[FEATURES].to_numpy(float), df.pax.to_numpy())


def predict(m, X: pd.DataFrame) -> np.ndarray:
    return m.predict(X[FEATURES].to_numpy(float))


def continents() -> dict[str, str]:
    c = pd.read_csv(RAW / "ourairports" / "countries.csv", keep_default_na=False)
    return dict(zip(c.code, c.continent))


def holdout(df: pd.DataFrame, residuals: list | None = None) -> pd.DataFrame:
    rows = []
    cont = continents()
    for name, test in HOLDOUT.items():
        if test is None:
            far = {"AS", "AF", "SA", "OC"}
            mask = df.ca.map(cont).isin(far) | df.cb.map(cont).isin(far)
        else:
            mask = test(df.ca) | test(df.cb)
        tr, te = df[~mask], df[mask]
        m = fit(tr)
        p = predict(m, te)
        f = np.exp(np.abs(np.log(np.maximum(p, 1) / te.pax.to_numpy())))
        if residuals is not None:
            residuals.append(pd.DataFrame({"region": name, "ratio": te.pax.to_numpy() / np.maximum(p, 1)}))
        rows.append({"region": name, "routes": int(len(te)), "median_factor": float(np.median(f)),
                     "within_2x": float((f <= 2).mean()), "within_3x": float((f <= 3).mean()),
                     "bias": float(np.exp(np.median(np.log(np.maximum(p, 1) / te.pax.to_numpy()))))})
    return pd.DataFrame(rows)


# ---- part 2: how often do comparable pairs have a regular nonstop at all? ----
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.metrics import roc_auc_score  # noqa: E402

from .sources.eurostat import REPORTERS  # noqa: E402

# Countries whose sources list every route from their airports, so a missing pair means no route.
COVERED = {"US", "GB", "BR", "IN"} | {("GR" if c == "el" else c.upper()) for c in REPORTERS if c != "cz"}
# Australia's source counts international routes only, so its airports join when BITRE is loaded:
# their domestic pairs stay out of the "no route" examples (see all_pairs).


def all_pairs(apt: pd.DataFrame, obs: pd.DataFrame) -> pd.DataFrame:
    """Every pair between an active covered airport and any scheduled large/medium airport,
    labelled 1 when a regular route (MIN_PAX+) was observed in 2024."""
    active = set(obs.a) | set(obs.b)
    sched = apt[apt["size"] >= 3] if "size" in apt else apt
    covered = covered_set(obs)
    cov = [i for i in apt.index if apt.at[i, "iso_country"] in covered and i in active]
    part = list(sched.index)
    a = np.repeat(cov, len(part)); b = np.tile(part, len(cov))
    keep = a != b
    a, b = a[keep], b[keep]
    lo, hi = np.where(a < b, a, b), np.where(a < b, b, a)
    P = pd.DataFrame({"a": lo, "b": hi}).drop_duplicates().reset_index(drop=True)
    ctry = apt.iso_country
    # domestic pairs in international-only countries (Australia, Taiwan, Norway) are not in their sources
    ia, ib = ctry.reindex(P.a).to_numpy(), ctry.reindex(P.b).to_numpy()
    P = P[~((ia == ib) & np.isin(ia, list(intl_only(obs))))].reset_index(drop=True)
    # pairs a city-level source files under another airport: unknown, not unflown
    P = P[~merged_unseen(ctry.reindex(P.a).to_numpy(), ctry.reindex(P.b).to_numpy(), P.a.to_numpy(), P.b.to_numpy())].reset_index(drop=True)
    # Eurostat countries stay in the "no route" examples (most unlisted pairs there are unflown; dropping
    # them all left 3x too many predicted routes on the UK hold-out), except pairs on a timetable now
    reg = regular_set(obs)
    from .sources import wiki_routes
    sched = wiki_routes.load()  # scheduled now but uncounted: not a "no route" example
    P = P[~np.array([(x, y) in sched and (x, y) not in reg for x, y in zip(P.a, P.b)])].reset_index(drop=True)
    P["y"] = [int((x, y) in reg) for x, y in zip(P.a, P.b)]
    X = pair_features(apt.loc[P.a].reset_index(), apt.loc[P.b].reset_index(), reg)
    P = pd.concat([P, X], axis=1)
    P["ca"], P["cb"] = apt.iso_country.reindex(P.a).to_numpy(), apt.iso_country.reindex(P.b).to_numpy()
    return P


def fit_exists(P: pd.DataFrame):
    # large leaves and strong L2: with min_samples_leaf=100 the hidden-region counts swung 2x when a few
    # hundred of 3.7M training pairs changed (Brazil 378 -> 795 routes); 1,000 / 5.0 is stable and ranks
    # every hidden region better (UK AUC 0.92 -> 0.99)
    m = HistGradientBoostingClassifier(max_iter=300, learning_rate=0.08, max_leaf_nodes=31,
                                       min_samples_leaf=1000, l2_regularization=5.0, random_state=0)
    return m.fit(P[FEATURES].to_numpy(float), P.y.to_numpy())


def with_conn(P: pd.DataFrame, apt: pd.DataFrame, obs: pd.DataFrame, covered: set) -> pd.DataFrame:
    """P with its connectivity features recomputed as if only `covered` countries reported."""
    a2 = add_connectivity(apt, obs, covered)
    A, B = a2.loc[P.a].reset_index(), a2.loc[P.b].reset_index()
    ca, cb = _conn(A, B), _conn(B, A)
    ra, rb = np.log1p(A.reach.to_numpy(float)), np.log1p(B.reach.to_numpy(float))
    P = P.copy()
    P["lconn_lo"], P["lconn_hi"] = np.minimum(ca, cb), np.maximum(ca, cb)
    P["lreach_lo"], P["lreach_hi"] = np.minimum(ra, rb), np.maximum(ra, rb)
    return P


def holdout_exists(P: pd.DataFrame, apt: pd.DataFrame | None = None, obs: pd.DataFrame | None = None) -> pd.DataFrame:
    """Hide each region in turn. With apt and obs given, the hidden region also stops counting as a
    reporting country in everyone's connectivity, as a truly silent region would."""
    cont = continents()
    covered = covered_set(obs) if obs is not None else set()
    rows, ps = [], []
    for name, test in HOLDOUT.items():
        if test is None:
            far = {"AS", "AF", "SA", "OC"}
            mask = P.ca.map(cont).isin(far) | P.cb.map(cont).isin(far)
            hidden = {c for c in covered if cont.get(c) in far}
        else:
            mask = test(P.ca) | test(P.cb)
            hidden = {c for c in covered if test(pd.Series([c])).iloc[0]}
        Q = with_conn(P, apt, obs, covered - hidden) if apt is not None and hidden else P
        m = fit_exists(Q[~mask])
        te = Q[mask]
        p = m.predict_proba(te[FEATURES].to_numpy(float))[:, 1]
        ps.append(p)
        rows.append({"region": name, "pairs": int(len(te)), "routes": int(te.y.sum()),
                     "predicted_routes": round(float(p.sum())), "auc": float(roc_auc_score(te.y, p)),
                     "shift": count_shift(p, int(te.y.sum()))})
    out = pd.DataFrame(rows)
    # the shift measured on the far hold-out, applied to every hidden region: how well would it have
    # corrected them? (the site applies it to remote pairs with no source on either end)
    fs = float(out.loc[out.region == FAR_REGION, "shift"].iloc[0])
    out["predicted_after_far_shift"] = [round(float(shift_p(p, fs).sum())) for p in ps]
    return out


FAR_REGION = "Asia, Africa, Latin America, Oceania"


def shift_p(p: np.ndarray, d: float) -> np.ndarray:
    """Move probabilities by d on the log-odds scale."""
    p = np.clip(p, 1e-9, 1 - 1e-9)
    return 1 / (1 + np.exp(-(np.log(p / (1 - p)) + d)))


def count_shift(p: np.ndarray, routes: int) -> float:
    """Log-odds shift that makes the predicted route count equal the real count (bisection)."""
    lo, hi = -5.0, 5.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if shift_p(p, mid).sum() < routes:
            lo = mid
        else:
            hi = mid
    return round((lo + hi) / 2, 4)


def remote_mask(ca: pd.Series, cb: pd.Series, covered: set) -> np.ndarray:
    """Pairs the route odds were never trained on: neither airport in a country whose source lists
    every route, and at least one on a far continent (the region the far hold-out measured)."""
    cont = continents()
    far = {"AS", "AF", "SA", "OC"}
    return (~ca.isin(covered) & ~cb.isin(covered) & (ca.map(cont).isin(far) | cb.map(cont).isin(far))).to_numpy()
