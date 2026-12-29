"""Second cities: when a bigger airport in the same country already flies to a destination, how often
does a smaller one have its own regular nonstop there too, and what separates those that do?

Mumbai, Bengaluru and Hyderabad fly to London alongside Delhi, so a gateway route does not rule out a
second city. This measures it on every pair where (1) the second city has year-round nonstops abroad,
(2) an airport in its country, more than 400 km away and at least as well connected abroad, has a
timetable nonstop to the destination's city, and (3) one end is in a country whose source counts every
route (US, UK, Brazil, India), so "no regular nonstop" is known, not unseen. "Regular nonstop" means
the same thing as in the route model: 10,000+ passengers counted in the year.

The route checker quotes these rates next to its own estimate for the pair, which already weighs both
airports' networks; this explains the estimate, it is not a second one.
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd

from . import global_model as g
from .config import SITE_DATA

OUT = SITE_DATA / "global" / "second_city.json"
MIN_DEG = 5           # year-round destinations abroad, both ends: an international airport
RING_KM = 400         # the nearby-hub ring: closer gateways are "nearby airports", handled apart
CITY_KM = 80
SHARE_BANDS = [0, 0.1, 0.25, 0.5, 0.75, 1.0001]
HUB_BANDS = [0, 20, 50, 100, 10_000]
DIST_BANDS = [0, 1500, 4000, 20_000]  # miles
SAMPLE_PER_COUNTRY = 2  # second cities per complete country (most pairs first), re-derived by verify


def _tables(apt: pd.DataFrame, obs: dict, complete: set) -> pd.DataFrame:
    links = {(a, b): s for a, b, s in obs["scheduled"]}
    near = g.init_near(apt.rename(columns={"cc": "iso_country"}), links=links)
    idx, W, Y, deg = near["idx"], near["W"], near["Y"], near["deg"]
    codes = np.array(list(idx))
    cc = apt.cc.reindex(codes).to_numpy()
    lat, lon = apt.lat.reindex(codes).to_numpy(float), apt.lon.reindex(codes).to_numpy(float)
    reg = {tuple(sorted((a, b))) for a, b, p, _ in obs["rows"] if p >= g.MIN_PAX}
    ring_mi, city_mi = RING_KM / 1.609344, CITY_KM / 1.609344
    intl = np.nonzero(deg >= MIN_DEG)[0]
    rows = []
    for bi in intl:
        db = g.haversine_mi(lat[bi], lon[bi], lat, lon)
        into = W[:, db <= city_mi].any(axis=1) & (db > city_mi)  # flies into b's city, from outside it
        for ai in intl:
            if cc[ai] == cc[bi] or db[ai] <= city_mi or not (cc[ai] in complete or cc[bi] in complete):
                continue
            da = g.haversine_mi(lat[ai], lon[ai], lat, lon)
            gw = np.nonzero(into & (cc == cc[ai]) & (da > ring_mi) & (deg >= deg[ai]))[0]
            if not len(gw):
                continue
            k = gw[np.argmax(deg[gw])]  # the best-connected gateway, as the checker names first
            rows.append((codes[ai], codes[bi], codes[k], int(deg[ai] - Y[ai, bi]), int(deg[bi] - Y[bi, ai]),
                         int(deg[k]), float(db[ai]), float(da[k]) * 1.609344,
                         tuple(sorted((codes[ai], codes[bi]))) in reg))
    return pd.DataFrame(rows, columns=["a", "b", "gw", "deg_a", "deg_b", "deg_gw", "dist_mi", "gw_km", "y"])


def _band(df: pd.DataFrame, col: str, edges: list) -> list[dict]:
    """Pairs and linked pairs per [lo, hi) band, edges published exactly as given (pd.cut rounds its labels:
    the top share edge 1.0001 came out as 1.0, so a share of exactly 1 matched no published band)."""
    c = pd.cut(df[col], edges, right=False, labels=False)
    t = df.groupby(c).y.agg(["size", "sum"]).reindex(range(len(edges) - 1), fill_value=0)
    return [{"lo": float(edges[i]), "hi": float(edges[i + 1]), "pairs": int(t.loc[i, "size"]), "linked": int(t.loc[i, "sum"])}
            for i in range(len(edges) - 1)]


def build() -> dict:
    gl = SITE_DATA / "global"
    A = json.loads((gl / "airports.json").read_text())
    apt = pd.DataFrame(A["rows"], columns=A["cols"]).set_index("iata")
    obs = json.loads((gl / "observed.json").read_text())
    complete = set(json.loads((gl / "model.json").read_text())["complete"])
    U = _tables(apt, obs, complete)
    U["share"] = U.deg_a / U.deg_gw
    # sample origins: the second cities with the most pairs in each complete country, so the check spans countries
    cnt = U.assign(cc=U.a.map(apt.cc)).groupby(["cc", "a"]).size().reset_index(name="n")
    sample_from = [a for cc in sorted(complete) for a in cnt[cnt.cc == cc].sort_values(["n", "a"], ascending=[False, True]).a.head(SAMPLE_PER_COUNTRY)]
    res = {
        "definition": "pairs where an airport in the second city's country, beyond 400 km and at least as well connected "
                      "abroad, has a timetable nonstop to the destination city; one end in a country whose source counts "
                      "every route; linked = 10,000+ passengers counted in the year",
        "complete": sorted(complete), "pairs": int(len(U)), "linked": int(U.y.sum()),
        "by_share": _band(U, "share", SHARE_BANDS), "by_hub": _band(U, "deg_b", HUB_BANDS),
        "by_dist": _band(U, "dist_mi", DIST_BANDS),
        # share bands within each distance band: the comparison the checker shows for one pair
        "share_by_dist": [{"lo": lo, "hi": hi, "bands": _band(U[(U.dist_mi >= lo) & (U.dist_mi < hi)], "share", SHARE_BANDS)}
                          for lo, hi in zip(DIST_BANDS[:-1], DIST_BANDS[1:])],
        # reference pairs so the browser's version of the same sums can be checked
        # (8 per origin, linked and unlinked both, so the check covers several countries)
        "samples": [[r.a, r.b, r.gw, r.deg_a, r.deg_b, r.deg_gw, bool(r.y)] for a in sample_from for r in
                    pd.concat([U[(U.a == a) & U.y].sort_values("b").head(4), U[(U.a == a) & ~U.y].sort_values("b").head(4)]).itertuples()],
    }
    OUT.write_text(json.dumps(res, separators=(",", ":")))
    # the method page quotes these, so they come from here, not typed by hand
    meta_f = SITE_DATA / "meta.json"
    meta = json.loads(meta_f.read_text())
    sh = res["by_share"]
    meta.setdefault("global", {})["second_city"] = {"pairs": res["pairs"], "linked": res["linked"],
                                                    "low": [sh[0]["linked"], sh[0]["pairs"]], "high": [sh[-1]["linked"], sh[-1]["pairs"]]}
    meta_f.write_text(json.dumps(meta, separators=(",", ":"), allow_nan=False))
    return res


if __name__ == "__main__":
    r = build()
    print(r["pairs"], "pairs,", r["linked"], "with a regular nonstop", f"({r['linked'] / r['pairs']:.1%})")
    for k in ["by_share", "by_hub", "by_dist"]:
        print(k, [(b["lo"], b["hi"], b["pairs"], f"{b['linked'] / max(b['pairs'], 1):.1%}") for b in r[k]])
    for d in r["share_by_dist"]:
        print("dist", d["lo"], d["hi"], [(b["lo"], f"{b['linked'] / max(b['pairs'], 1):.1%}", b["pairs"]) for b in d["bands"]])
