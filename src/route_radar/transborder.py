"""Canada–US (transborder) routes: who flies what, what was lost since 2019, and where the next
nonstop is likely, with a backtest.

Sources: BTS T-100 International Segment (every airline, US and Canadian, reports each
Canada–US flight to the US DOT) and Statistics Canada table 23-10-0256-01 (Canada–US journeys
by city pair, published to 2018 only, used as a labelled pre-COVID demand signal).

No fares or costs: Canadian airlines file no Form 41 and the DB1B ticket sample covers US
airlines only, so this layer reports traffic and launch likelihood, never margins.
"""
from __future__ import annotations

import re
import unicodedata

import duckdb
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, roc_auc_score
from sklearn.preprocessing import StandardScaler

from .config import (
    ABSENT_MAX_DEPS,
    AIRPORT_RULES,
    BRANDS,
    PERIMETER,
    PROCESSED,
    REG_MIN_MONTHS,
    REG_MONTHLY_DEPS,
    TURBOPROPS,
    Window,
    canon_src,
)
from .db import DETERMINISTIC

# Canadian airline groups: regional and leisure arms credited to the brand that sells the seats.
CA_BRANDS = {
    "AC": ("Air Canada", {"AC", "QK", "RV", "ZX", "EV", "8P"}),
    "WS": ("WestJet", {"WS", "WR", "WO", "WG"}),
    "PD": ("Porter Airlines", {"PD", "P3"}),
    "F8": ("Flair Airlines", {"07Q", "F8"}),
    "TS": ("Air Transat", {"TS"}),
    "Y9": ("Lynx Air", {"Y9"}),
}
US_NAMES = dict(BRANDS)
FIRST, LAST = 2019, 2026          # windows with full T-100 International history (Oct 2018 on)
FOLDS = [((2020, 2021), 2023), ((2020, 2021, 2022), 2024)]  # train windows -> test window (labels +2y)
LIVE_TRAIN = (2020, 2021, 2022, 2023, 2024)
HORIZON = 2
FEATURES = ["log_us_tb", "log_ca_tb", "log_us_dom", "log_dist", "log_hist", "log_statcan", "sun", "partial"]
FEATURE_TEXT = {
    "log_us_tb": ("the US airport already has many Canada flights", "few Canada flights at the US airport"),
    "log_ca_tb": ("the Canadian airport already has many US flights", "few US flights at the Canadian airport"),
    "log_us_dom": ("a big US airport", "a small US airport"),
    "log_dist": ("a longer trip, where a nonstop saves more time", "a short trip"),
    "log_hist": ("flown regularly in the last three years", "not flown recently"),
    "log_statcan": ("many trips between the two cities before COVID (Statistics Canada)", "few trips between the cities before COVID"),
    "sun": ("a sun destination Canadians fly to in winter", "not a sun destination"),
    "partial": ("some flights already this year", "no flights this year"),
}
SUN_STATES = {"FL", "AZ", "NV", "HI", "PR"}
STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
    "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC", "Florida": "FL", "Georgia": "GA",
    "Hawaii": "HI", "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS",
    "Kentucky": "KY", "Louisiana": "LA", "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA",
    "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS", "Missouri": "MO", "Montana": "MT",
    "Nebraska": "NE", "Nevada": "NV", "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM",
    "New York": "NY", "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK",
    "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC", "South Dakota": "SD",
    "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT", "Virginia": "VA", "Washington": "WA",
    "West Virginia": "WV", "Wisconsin": "WI", "Wyoming": "WY", "Puerto Rico": "PR", "Virgin Islands": "VI",
}
PROVINCES = {"Alberta", "British Columbia", "Manitoba", "New Brunswick", "Newfoundland and Labrador",
             "Nova Scotia", "Ontario", "Prince Edward Island", "Quebec", "Saskatchewan", "Yukon",
             "Northwest Territories", "Nunavut"}


def _log(msg: str) -> None:
    print(f"[transborder] {msg}", flush=True)


def _plain(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def segments(regional_apt: pd.DataFrame) -> pd.DataFrame:
    """Every scheduled Canada–US segment month, credited to a brand. us/ca = airport codes."""
    con = duckdb.connect(config=DETERMINISTIC)
    df = con.execute(f"""
        SELECT UNIQUE_CARRIER AS op, any_value(CARRIER_NAME) AS op_name,
               CASE WHEN ORIGIN_COUNTRY = 'US' THEN ORIGIN ELSE DEST END AS us,
               CASE WHEN ORIGIN_COUNTRY = 'US' THEN DEST ELSE ORIGIN END AS ca,
               any_value(CASE WHEN ORIGIN_COUNTRY = 'US' THEN ORIGIN_CITY_NAME ELSE DEST_CITY_NAME END) AS us_city,
               any_value(CASE WHEN ORIGIN_COUNTRY = 'US' THEN DEST_CITY_NAME ELSE ORIGIN_CITY_NAME END) AS ca_city,
               CAST(YEAR AS INT) * 100 + CAST(MONTH AS INT) AS ym,
               sum(CAST(DEPARTURES_PERFORMED AS DOUBLE)) AS deps, sum(CAST(SEATS AS DOUBLE)) AS seats,
               sum(CAST(PASSENGERS AS DOUBLE)) AS pax, avg(CAST(DISTANCE AS DOUBLE)) AS dist
        FROM {canon_src(f"'{PROCESSED}/intl_*.parquet'")}
        WHERE CLASS = 'F' AND CAST(SEATS AS DOUBLE) > 0
          AND ((ORIGIN_COUNTRY = 'US' AND DEST_COUNTRY = 'CA') OR (ORIGIN_COUNTRY = 'CA' AND DEST_COUNTRY = 'US'))
        GROUP BY op, us, ca, ym
        ORDER BY op, us, ca, ym""").df()
    op2ca = {op: b for b, (_, ops) in CA_BRANDS.items() for op in ops}
    apt = regional_apt.rename(columns={"apt": "us", "brand": "reg_brand"})[["op", "us", "reg_brand"]]
    df = df.merge(apt, on=["op", "us"], how="left")
    # an op flying for one US brand everywhere else: its most common brand
    op_main = regional_apt.groupby(["op", "brand"]).pax.sum().reset_index().sort_values(
        ["op", "pax", "brand"], ascending=[True, False, True]).drop_duplicates("op").set_index("op").brand
    df["brand"] = np.where(df.op.isin(op2ca.keys()), df.op.map(op2ca),
                  np.where(df.op.isin(BRANDS.keys()), df.op,
                           df.reg_brand.fillna(df.op.map(op_main))))
    df["brand"] = df.brand.fillna(df.op)  # foreign fifth-freedom and small operators keep their own code
    df["brand_name"] = df.brand.map({**US_NAMES, **{b: n for b, (n, _) in CA_BRANDS.items()}}).fillna(df.op_name)
    df["dist"] = df.groupby(["us", "ca"]).dist.transform("mean")
    return df.drop(columns=["reg_brand"])


def windows(seg: pd.DataFrame) -> pd.DataFrame:
    """Pair x window: traffic, and whether any airline flew it regularly."""
    rows = []
    for y in range(FIRST, LAST + 1):
        w = Window(y)
        s = seg[(seg.ym >= w.ym_lo) & (seg.ym <= w.ym_hi)].copy()
        s["rt"] = s.deps / 2
        reg = (s.groupby(["brand", "us", "ca", "ym"]).rt.sum() >= REG_MONTHLY_DEPS).groupby(["brand", "us", "ca"]).sum()
        reg_pairs = set(reg[reg >= REG_MIN_MONTHS].reset_index()[["us", "ca"]].itertuples(index=False, name=None))
        g = s.groupby(["us", "ca"]).agg(pax=("pax", "sum"), seats=("seats", "sum"), deps=("deps", "sum"),
                                        dist=("dist", "mean"), months=("ym", "nunique")).reset_index()
        g["window"] = y
        g["regular"] = [(a, b) in reg_pairs for a, b in zip(g.us, g.ca)]
        rows.append(g)
    return pd.concat(rows, ignore_index=True)


def statcan_pairs(seg: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Statistics Canada 2018 city-pair journeys mapped to airport pairs. Returns (us, ca,
    journeys, city pair) and the city names that matched no airport."""
    sc = pd.read_parquet(PROCESSED / "statcan_transborder.parquet")
    sc = sc[sc.year == 2018]
    # GEO lists the two cities alphabetically; the Canadian one carries a province
    first_ca = sc.us_city.str.split(", ").str[-1].isin(PROVINCES)
    us_city = np.where(first_ca, sc.ca_city, sc.us_city)
    ca_city = np.where(first_ca, sc.us_city, sc.ca_city)
    sc = pd.DataFrame({"us_city": us_city, "ca_city": ca_city, "journeys": sc.journeys.to_numpy()})
    # airports by plain city name: US "Newark, NJ", Canada "Montreal, Canada"
    us_apts = seg.groupby("us").us_city.first().reset_index()
    us_apts["toks"] = us_apts.us_city.str.rsplit(", ", n=1).str[0].map(lambda n: {_plain(t) for t in re.split(r"[-/]", n)})
    us_apts["st"] = us_apts.us_city.str.rsplit(", ", n=1).str[-1]
    ca_apts = seg.groupby("ca").ca_city.first().reset_index()
    ca_apts["toks"] = ca_apts.ca_city.str.rsplit(", ", n=1).str[0].map(lambda n: {_plain(t) for t in re.split(r"[-/]", n)})
    # metro names: "Dallas-Fort Worth", "San Francisco/Oakland", "New York" also covers Newark
    alias = {"new york": ["new york", "newark"], "fort walton beach": ["valparaiso"],
             "greenville-spartanburg": ["greer", "greenville"]}

    def us_match(city: str) -> list[str]:
        name, state = city.rsplit(", ", 1)
        st = STATES.get(state)
        if _plain(name) == "hawaii":
            return us_apts[us_apts.st == "HI"].us.tolist()
        toks = alias.get(_plain(name)) or [_plain(t) for t in re.split(r"[-/]", name)]
        hit = us_apts[us_apts.toks.map(lambda t: bool(t & set(toks))) & ((us_apts.st == st) | (_plain(name) == "new york"))]
        return hit.us.tolist()

    def ca_match(city: str) -> list[str]:
        toks = [_plain(t) for t in re.split(r"[-/]", city.rsplit(", ", 1)[0])]
        return ca_apts[ca_apts.toks.map(lambda t: bool(t & set(toks)))].ca.tolist()

    out, missed = [], set()
    for r in sc.itertuples():
        u, c = us_match(r.us_city), ca_match(r.ca_city)
        if not u:
            missed.add(r.us_city)
        if not c:
            missed.add(r.ca_city)
        for a in u:
            for b in c:
                out.append({"us": a, "ca": b, "statcan_2018": r.journeys, "city_pair": f"{r.us_city} – {r.ca_city}"})
    return pd.DataFrame(out), sorted(missed)


def us_domestic_pax() -> pd.DataFrame:
    """US airport x window: domestic passengers (both directions), a size signal."""
    con = duckdb.connect(config=DETERMINISTIC)
    rows = []
    for y in range(FIRST, LAST + 1):
        w = Window(y)
        d = con.execute(f"""
            SELECT apt AS us, sum(pax) AS dom_pax FROM (
              SELECT ORIGIN AS apt, CAST(PASSENGERS AS DOUBLE) AS pax, CAST(YEAR AS INT) * 100 + CAST(MONTH AS INT) AS ym
              FROM {canon_src(f"'{PROCESSED}/t100_*.parquet'")} WHERE CLASS = 'F'
              UNION ALL
              SELECT DEST, CAST(PASSENGERS AS DOUBLE), CAST(YEAR AS INT) * 100 + CAST(MONTH AS INT)
              FROM {canon_src(f"'{PROCESSED}/t100_*.parquet'")} WHERE CLASS = 'F')
            WHERE ym BETWEEN {w.ym_lo} AND {w.ym_hi} GROUP BY apt ORDER BY apt""").df()
        d["window"] = y
        rows.append(d)
    return pd.concat(rows, ignore_index=True)


def candidates(win: pd.DataFrame, dom: pd.DataFrame, sc: pd.DataFrame, seg: pd.DataFrame) -> pd.DataFrame:
    """Every US x Canadian airport pair that had any Canada–US service in the history, per window,
    with features and (where known) label = flown regularly two windows later."""
    us_all = sorted(win.us.unique())
    ca_all = sorted(win.ca.unique())
    dist = win.groupby(["us", "ca"]).dist.mean()
    lat = None  # distances for never-flown pairs come from coordinates
    apts = pd.read_parquet(PROCESSED / "airports.parquet") if (PROCESSED / "airports.parquet").exists() else None
    if apts is not None:
        lat = apts.dropna(subset=["iata"]).drop_duplicates("iata").set_index("iata")[["lat", "lon"]]
    us_st = seg.groupby("us").us_city.first().str.rsplit(", ", n=1).str[-1]
    scm = sc.groupby(["us", "ca"]).statcan_2018.sum() if len(sc) else pd.Series(dtype=float)
    out = []
    for y in range(FIRST + 1, LAST + 1):
        cur = win[win.window == y].set_index(["us", "ca"])
        tb_us = cur.groupby("us").pax.sum()
        tb_ca = cur.groupby("ca").pax.sum()
        hist = win[(win.window < y) & (win.window >= y - 3) & win.regular].groupby(["us", "ca"]).pax.max()
        dy = dom[dom.window == y].set_index("us").dom_pax
        idx = pd.MultiIndex.from_product([us_all, ca_all], names=["us", "ca"])
        c = pd.DataFrame(index=idx).reset_index()
        c["window"] = y
        c["pax_now"] = cur.pax.reindex(idx).fillna(0).to_numpy()
        c["deps_now"] = cur.deps.reindex(idx).fillna(0).to_numpy()
        c["regular_now"] = cur.regular.reindex(idx).astype("boolean").fillna(False).astype(bool).to_numpy()
        c["us_tb"] = c.us.map(tb_us).fillna(0)
        c["ca_tb"] = c.ca.map(tb_ca).fillna(0)
        c["us_dom"] = c.us.map(dy).fillna(0)
        c["hist_pax"] = hist.reindex(idx).fillna(0).to_numpy()
        c["statcan_2018"] = scm.reindex(idx).fillna(0).to_numpy() if len(scm) else 0.0
        d = dist.reindex(idx).to_numpy()
        if lat is not None:
            la1, lo1 = np.radians(lat.lat.reindex(c.us).to_numpy()), np.radians(lat.lon.reindex(c.us).to_numpy())
            la2, lo2 = np.radians(lat.lat.reindex(c.ca).to_numpy()), np.radians(lat.lon.reindex(c.ca).to_numpy())
            gc = 3958.8 * 2 * np.arcsin(np.sqrt(np.sin((la2 - la1) / 2) ** 2 + np.cos(la1) * np.cos(la2) * np.sin((lo2 - lo1) / 2) ** 2))
            d = np.where(np.isnan(d), gc, d)
        c["dist"] = d
        c["sun"] = c.us.map(us_st).isin(SUN_STATES).astype(float)
        out.append(c)
    c = pd.concat(out, ignore_index=True)
    c = c[c.dist.notna() & (c.us_tb > 0) & (c.ca_tb > 0)]  # both ends have some Canada–US service
    # LGA/DCA perimeter rules: such a nonstop is not allowed, so it is not a candidate
    banned = np.zeros(len(c), dtype=bool)
    for apt, (miles, ok) in PERIMETER.items():
        banned |= (c.us == apt).to_numpy() & (c.dist > miles).to_numpy() & ~c.ca.isin(ok).to_numpy()
    # turboprop-only airports (YTZ): beyond any turboprop's range (10% reserve) a nonstop cannot be flown
    tp_range = max(t["range"] for t in TURBOPROPS) * 0.9
    for apt, rule in AIRPORT_RULES.items():
        if rule.get("turboprop_only"):
            banned |= ((c.us == apt) | (c.ca == apt)).to_numpy() & (c.dist > tp_range).to_numpy()
    c = c[~banned]
    later = win[win.regular].assign(window=lambda d: d.window - HORIZON)[["us", "ca", "window"]].assign(label=1)
    c = c.merge(later, on=["us", "ca", "window"], how="left")
    c["label"] = np.where(c.window + HORIZON <= LAST, c.label.fillna(0), np.nan)
    c["log_us_tb"] = np.log1p(c.us_tb)
    c["log_ca_tb"] = np.log1p(c.ca_tb)
    c["log_us_dom"] = np.log1p(c.us_dom)
    c["log_dist"] = np.log(c.dist.clip(lower=50))
    c["log_hist"] = np.log1p(c.hist_pax)
    c["log_statcan"] = np.log1p(c.statcan_2018)
    c["partial"] = (c.deps_now > 0).astype(float)
    # a launch candidate: essentially no service now (same threshold as the domestic model)
    return c[c.deps_now <= 2 * ABSENT_MAX_DEPS].sort_values(["window", "us", "ca"]).reset_index(drop=True)


def _fit(train: pd.DataFrame):
    sc = StandardScaler().fit(train[FEATURES])
    lr = LogisticRegression(max_iter=2000).fit(sc.transform(train[FEATURES]), train.label.astype(int))
    return sc, lr


def _p(sc, lr, d: pd.DataFrame) -> np.ndarray:
    return lr.predict_proba(sc.transform(d[FEATURES]))[:, 1]


def _top(d: pd.DataFrame, col: str, k: int) -> pd.DataFrame:
    """Top k by score; airport codes break ties so the result is the same every build."""
    return d.sort_values([col, "us", "ca"], ascending=[False, True, True]).head(k)


def backtest(cand: pd.DataFrame) -> list[dict]:
    folds = []
    rng = np.random.default_rng(0)
    for tr, te in FOLDS:
        train = cand[cand.window.isin(tr) & cand.label.notna()]
        test = cand[(cand.window == te) & cand.label.notna()].copy()
        sc, lr = _fit(train)
        test["p"] = _p(sc, lr, test)
        # rule of thumb: the biggest unserved pairs, by both airports' Canada–US traffic
        test["base"] = test.log_us_tb + test.log_ca_tb
        k = 20
        top = lambda col: float(_top(test, col, k).label.mean())  # noqa: B023 - used in this iteration
        rand = float(np.mean([test.sample(k, random_state=int(rng.integers(1e9))).label.mean() for _ in range(200)]))
        picks = _top(test, "p", k)
        folds.append({
            "train_windows": [Window(y).label for y in tr], "test_window": Window(te).label,
            "outcome_window": Window(te + HORIZON).label, "n_test": int(len(test)), "n_launched": int(test.label.sum()),
            "p_at_20_model": top("p"), "p_at_20_baseline": top("base"), "p_at_20_random": rand,
            "ap_model": float(average_precision_score(test.label, test.p)),
            "ap_baseline": float(average_precision_score(test.label, test.base)),
            "auc_model": float(roc_auc_score(test.label, test.p)),
            "picks": [[r.us, r.ca, round(float(r.p), 4), int(r.label)] for r in picks.itertuples()],
        })
        _log(f"  backtest {Window(te).label}: top-20 {folds[-1]['p_at_20_model']:.0%} vs rule of thumb "
             f"{folds[-1]['p_at_20_baseline']:.0%} vs random {rand:.1%}; AUC {folds[-1]['auc_model']:.2f}; "
             f"{folds[-1]['n_launched']} launches among {len(test):,} candidates")
    return folds


def build(regional_apt: pd.DataFrame) -> tuple[dict, dict[str, pd.DataFrame]]:
    _log("Canada–US segments (T-100 International)")
    seg = segments(regional_apt)
    win = windows(seg)
    sc, missed = statcan_pairs(seg)
    _log(f"  Statistics Canada 2018 city pairs matched to {len(sc):,} airport pairs; unmatched cities: {len(missed)}")
    dom = us_domestic_pax()
    cand = candidates(win, dom, sc, seg)
    folds = backtest(cand)

    train = cand[cand.window.isin(LIVE_TRAIN) & cand.label.notna()]
    scl, lr = _fit(train)
    live = cand[cand.window == LAST].copy()
    live["p"] = _p(scl, lr, live)
    z = scl.transform(live[FEATURES]) * lr.coef_[0]
    live["reasons"] = [";".join(FEATURES[i] for i in np.argsort(-row)[:3] if row[i] > 0.15) for row in z]
    live = live.sort_values(["p", "us", "ca"], ascending=[False, True, True]).reset_index(drop=True)

    # who is best placed: the airline with the most Canada–US seats at the two airports today
    w = Window(LAST)
    now = seg[(seg.ym >= w.ym_lo) & (seg.ym <= w.ym_hi)]
    presence = pd.concat([now.groupby(["brand", "us"]).seats.sum().rename("s").reset_index().rename(columns={"us": "apt"}),
                          now.groupby(["brand", "ca"]).seats.sum().rename("s").reset_index().rename(columns={"ca": "apt"})])
    pres = presence.set_index(["brand", "apt"]).s

    def best(us: str, ca: str) -> str:
        sc_ = {b: pres.get((b, us), 0) + pres.get((b, ca), 0) for b in presence.brand.unique()
               if pres.get((b, us), 0) > 0 and pres.get((b, ca), 0) > 0}
        return max(sorted(sc_), key=lambda b: sc_[b]) if sc_ else ""
    live["best"] = [best(a, b) for a, b in zip(live.us, live.ca)]

    # routes flown today and what changed since 2019
    by_brand = now.groupby(["us", "ca", "brand", "brand_name"]).agg(pax=("pax", "sum"), seats=("seats", "sum"),
                                                                     deps=("deps", "sum")).reset_index()
    cur = win[win.window == LAST].set_index(["us", "ca"])
    old = win[win.window == FIRST].set_index(["us", "ca"])
    routes = cur[cur.regular].reset_index()
    routes["pax_2019"] = old.pax.reindex(pd.MultiIndex.from_frame(routes[["us", "ca"]])).fillna(0).to_numpy()
    lost = old[old.regular].reset_index()
    lost = lost[~lost.set_index(["us", "ca"]).index.isin(cur[cur.regular].index)]
    lost["pax_now"] = cur.pax.reindex(pd.MultiIndex.from_frame(lost[["us", "ca"]])).fillna(0).to_numpy()
    brand_tot = pd.concat([
        seg[(seg.ym >= Window(y).ym_lo) & (seg.ym <= Window(y).ym_hi)].groupby(["brand", "brand_name"]).pax.sum()
        .rename(str(y)) for y in (FIRST, LAST)], axis=1).fillna(0).reset_index().sort_values(str(LAST), ascending=False)

    meta = {
        "windows": {"live": Window(LAST).label, "before": Window(FIRST).label},
        "features": FEATURES, "feature_text": FEATURE_TEXT,
        "coef": dict(zip(FEATURES, map(float, lr.coef_[0]))),
        "folds": folds, "statcan_unmatched": missed,
        "n_candidates_live": int(len(live)),
        "totals": {"pax_live": float(cur.pax.sum()), "pax_before": float(old.pax.sum()),
                   "routes_live": int(cur.regular.sum()), "routes_before": int(old.regular.sum()),
                   "statcan_2018_journeys": float(pd.read_parquet(PROCESSED / "statcan_transborder.parquet")
                                                  .query("year == 2018").journeys.sum())},
    }
    tables = {"transborder_monthly": seg, "transborder_windows": win, "transborder_candidates": cand,
              "transborder_launch": live, "transborder_routes": routes, "transborder_route_brand": by_brand,
              "transborder_lost": lost, "transborder_brands": brand_tot, "transborder_statcan_pairs": sc}
    return meta, tables
