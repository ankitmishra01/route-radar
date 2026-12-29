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

from . import features_global as fg
from . import observed
from .config import RAW
from .sources.airport_codes import IATA_FIX
from .sources.names import airports

BASE_FEATURES = ["lreach_lo", "lreach_hi", "lpop_lo", "lpop_hi", "lgdp_lo", "lgdp_hi", "lwd_lo", "lwd_hi", "large_n",
                 "ldist", "same_country", "lconn_lo", "lconn_hi", "lnat"]
# Nearby hubs: how many other airports within NEAR_R_KM of one end fly nonstop to the other end's city
# (airport timetables, so it is known everywhere and hides nothing in the region hold-outs), and how
# far the nearest is. Ottawa-Delhi: Montreal (160 km) and Toronto (350 km) already fly to Delhi.
NEAR_FEATURES = ["lnear_n_lo", "lnear_n_hi", "lnear_mi_lo", "lnear_mi_hi"]
# Onward network: year-round nonstop destinations abroad on each end's timetable (the pair's own route left out). A
# Delhi flight to Paris fills with people connecting on to the Americas; one to Nice has few onward flights.
ONWARD_FEATURES = ["ldeg_lo", "ldeg_hi"]
# The passenger model's inputs. Tested on hidden regions (2026-12-28), the onward network improved or
# held every region (median error UK 1.97x -> 1.89x, Canada 1.86 -> 1.71, Australia 2.14 -> 1.99,
# Brazil 2.10 -> 2.10); adding the nearby-hub features as well made Brazil (2.12x) and Australia
# (2.19x) worse, so nearby hubs are a stated rule on the site (checker, World page), not a model input.
FEATURES = BASE_FEATURES + ONWARD_FEATURES
# The route-odds model keeps its inputs: with the onward network it ranked pairs no better on hidden
# regions (AUC 0.992-0.999 either way) and its route counts drifted further from the real ones
# (Brazil 527 -> 252 of 485, India 593 -> 408 of 915)
EX_FEATURES = list(BASE_FEATURES)
NEAR_R_KM = 400
CITY_KM = 80  # airports this close count as one city (servedNearby on the site)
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
    apt = add_connectivity(apt, observed.build())
    init_near(apt)
    return apt


_NEAR: dict | None = None


def init_near(apt: pd.DataFrame, r_km: float | None = None, links: set | None = None) -> dict:
    """For every ordered airport pair (a, b): N = how many airports within r_km of a (not a itself, not
    in b's city) have a timetable nonstop to an airport in b's city (within CITY_KM of b); K = miles to
    the nearest of them (inf if none). Distances in miles with the site's own formula, so the browser
    (global.js nearFeatures) gets the same answer."""
    global _NEAR
    from .sources import wiki_routes
    r_mi = (NEAR_R_KM if r_km is None else r_km) / 1.609344
    codes = apt.index.to_numpy()
    idx = {c: i for i, c in enumerate(codes)}
    lat, lon = apt.lat.to_numpy(float), apt.lon.to_numpy(float)
    cc = apt.iso_country.to_numpy()
    n = len(codes)
    D = np.empty((n, n), dtype=np.float64)
    for i in range(n):
        D[i] = haversine_mi(lat[i], lon[i], lat, lon)
    city = D <= CITY_KM / 1.609344
    W = np.zeros((n, n), dtype=np.float32)
    Y = np.zeros((n, n), dtype=bool)  # year-round only: Europe's airport pages list many seasonal holiday
    # routes and Brazil's few, so counting those made the same-sized hub look 1.8x bigger in France than Brazil
    L = wiki_routes.load() if links is None else links
    for a, b in L:
        if a in idx and b in idx and a != b:
            W[idx[a], idx[b]] = W[idx[b], idx[a]] = 1
            # onward network = year-round INTERNATIONAL destinations: a domestic count reads differently
            # by country (Brazil's few, fat domestic routes vs Europe's many thin ones: Brazil's hold-out
            # error rose from 2.10x to 2.54x with all destinations counted)
            if not (L[(a, b)] if isinstance(L, dict) else 0) and cc[idx[a]] != cc[idx[b]]:
                Y[idx[a], idx[b]] = Y[idx[b], idx[a]] = True
    T = (W @ city.astype(np.float32)) > 0  # T[k, b]: k flies to some airport in b's city
    T &= ~city                              # ... and k is not itself in b's city
    np.fill_diagonal(D, np.inf)             # a never counts as its own neighbour
    N = np.zeros((n, n), dtype=np.int16)
    K = np.full((n, n), np.inf, dtype=np.float64)
    for b in range(n):
        ks = np.nonzero(T[:, b])[0]
        if not len(ks):
            continue
        sub = D[:, ks]
        inside = sub <= r_mi
        N[:, b] = inside.sum(axis=1)
        K[:, b] = np.where(inside, sub, np.inf).min(axis=1)
    np.fill_diagonal(D, 0)
    _NEAR = {"idx": idx, "N": N, "K": K, "W": W > 0, "Y": Y, "deg": Y.sum(axis=1), "r_km": NEAR_R_KM if r_km is None else r_km}
    return _NEAR


def nearby_hubs(a: str, b: str, apt: pd.DataFrame, beyond_km: float = CITY_KM) -> list:
    """Airports in the same country as one end, beyond its city (beyond_km) but within the ring, with a timetable nonstop
    to the other end's city: [(end, hub, km)], nearest first. The names behind the lnear features."""
    if _NEAR is None:
        return []
    idx, W, r_mi = _NEAR["idx"], _NEAR["W"], _NEAR["r_km"] / 1.609344
    codes = list(idx)
    lat, lon = apt.lat.reindex(codes).to_numpy(float), apt.lon.reindex(codes).to_numpy(float)
    cc = apt.iso_country.reindex(codes).to_numpy()
    out = []
    for x, y in ((a, b), (b, a)):
        if x not in idx or y not in idx:
            continue
        # a substitute is one travellers reach by road or a domestic flight: same country, so no
        # Larnaca for Antalya across the sea or Almeria for Oran across the Mediterranean
        dx = haversine_mi(lat[idx[x]], lon[idx[x]], lat, lon)
        dy = haversine_mi(lat[idx[y]], lon[idx[y]], lat, lon)
        city_y = dy <= CITY_KM / 1.609344
        to_city = W[:, city_y].any(axis=1) & ~city_y
        # ...and at least as well connected abroad (year-round international nonstops): travellers move
        # from a small airport to a bigger hub, not from Barcelona to Palma or Athens to Heraklion
        big = _NEAR["deg"] >= _NEAR["deg"][idx[x]]
        for k in np.nonzero(to_city & (dx <= r_mi) & (dx > beyond_km / 1.609344) & (cc == cc[idx[x]]) & big)[0]:
            out.append((x, codes[k], round(float(dx[k]) * 1.609344)))
    return sorted(out, key=lambda t: t[2])


def near_lookup(a_codes, b_codes):
    """(count, miles) arrays for each ordered pair; airports outside the table count no neighbours."""
    if _NEAR is None:
        return np.zeros(len(a_codes)), np.full(len(a_codes), np.inf)
    idx = _NEAR["idx"]
    ia = np.array([idx.get(c, -1) for c in a_codes]); ib = np.array([idx.get(c, -1) for c in b_codes])
    ok = (ia >= 0) & (ib >= 0)
    n = np.zeros(len(ia)); k = np.full(len(ia), np.inf)
    n[ok] = _NEAR["N"][ia[ok], ib[ok]]; k[ok] = _NEAR["K"][ia[ok], ib[ok]]
    return n, k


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
        **near_cols(A, B),
    })


def degree(a_codes, b_codes) -> np.ndarray:
    """Year-round international timetable nonstop destinations of each a, not counting b (so a flown pair never gives itself away)."""
    if _NEAR is None:
        return np.zeros(len(a_codes))
    idx = _NEAR["idx"]
    ia = np.array([idx.get(c, -1) for c in a_codes]); ib = np.array([idx.get(c, -1) for c in b_codes])
    out = np.zeros(len(ia))
    ok = ia >= 0
    out[ok] = _NEAR["deg"][ia[ok]]
    both = ok & (ib >= 0)
    out[both] -= _NEAR["Y"][ia[both], ib[both]]
    return out


def near_cols(A: pd.DataFrame, B: pd.DataFrame) -> dict:
    ac = A["iata"].to_numpy() if "iata" in A else np.array([""] * len(A))
    bc = B["iata"].to_numpy() if "iata" in B else np.array([""] * len(B))
    na, ka = near_lookup(ac, bc)   # neighbours of A flying to B's city
    nb, kb = near_lookup(bc, ac)   # neighbours of B flying to A's city
    lka = np.where(np.isfinite(ka), np.log(np.maximum(ka, 1.0)), np.nan)
    lkb = np.where(np.isfinite(kb), np.log(np.maximum(kb, 1.0)), np.nan)
    da, db = degree(ac, bc), degree(bc, ac)
    return {"ldeg_lo": np.log1p(np.minimum(da, db)), "ldeg_hi": np.log1p(np.maximum(da, db)),
            "lnear_n_lo": np.log1p(np.minimum(na, nb)), "lnear_n_hi": np.log1p(np.maximum(na, nb)),
            "lnear_mi_lo": np.fmin(lka, lkb), "lnear_mi_hi": np.fmax(lka, lkb)}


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
    return m.fit(P[EX_FEATURES].to_numpy(float), P.y.to_numpy())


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
        p = m.predict_proba(te[EX_FEATURES].to_numpy(float))[:, 1]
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
