"""National capitals' airports, and how often capital pairs have a nonstop.

Capitals come from GeoNames (feature code PPLC, CC BY 4.0). A capital's airports are its large
airports within 60 km. The route checker uses this to say when both ends are capitals: governments,
embassies and head offices create year-round travel, and the share below measures how much more
often capital pairs are linked than other pairs of large airports at the same distance.
"""
from __future__ import annotations

import json
import zipfile

import numpy as np
import pandas as pd

from .config import SITE_DATA
from .features_global import GEO
from .global_model import haversine_mi

OUT = SITE_DATA / "global" / "capitals.json"
RADIUS_KM = 60
BANDS = [(150, 1500), (1500, 4000), (4000, 9000)]


def capital_cities() -> pd.DataFrame:
    cols = ["id", "name", "ascii", "alt", "lat", "lon", "fc", "fcode", "cc", "cc2", "a1", "a2", "a3", "a4", "pop",
            "elev", "dem", "tz", "mod"]
    with zipfile.ZipFile(GEO / "cities15000.zip") as z:
        c = pd.read_csv(z.open("cities15000.txt"), sep="\t", header=None, names=cols, keep_default_na=False, low_memory=False)
    return c[c.fcode == "PPLC"][["name", "lat", "lon", "cc"]].reset_index(drop=True)


def build() -> dict:
    gl = SITE_DATA / "global"
    A = json.loads((gl / "airports.json").read_text())
    apt = pd.DataFrame(A["rows"], columns=A["cols"])
    big = apt[apt.large == 1].reset_index(drop=True)
    caps = capital_cities()
    out = {}
    for c in caps.itertuples():
        same = big[big.cc == c.cc]
        if same.empty:
            continue
        d = haversine_mi(c.lat, c.lon, same.lat.to_numpy(), same.lon.to_numpy()) * 1.609344
        for iata in same.iata[d <= RADIUS_KM]:
            out[iata] = c.name
    # how often a pair has a nonstop (counted 1,000+ or on airport timetables): capital pairs vs
    # all other international pairs of large airports, by distance band
    O = json.loads((gl / "observed.json").read_text())
    linked = {tuple(sorted(r[:2])) for r in O["rows"]} | {tuple(sorted(r[:2])) for r in O["scheduled"]}
    ids = big.iata.to_numpy()
    i, j = np.triu_indices(len(ids), 1)
    cc = big.cc.to_numpy()
    intl = cc[i] != cc[j]
    i, j = i[intl], j[intl]
    dist = haversine_mi(big.lat.to_numpy()[i], big.lon.to_numpy()[i], big.lat.to_numpy()[j], big.lon.to_numpy()[j])
    has = np.array([tuple(sorted((ids[x], ids[y]))) in linked for x, y in zip(i, j)])
    cap = np.array([ids[x] in out and ids[y] in out for x, y in zip(i, j)])
    stats = []
    for lo, hi in BANDS:
        m = (dist >= lo) & (dist < hi)
        stats.append({"lo": lo, "hi": hi,
                      "capital_pairs": int((m & cap).sum()), "capital_linked": int((m & cap & has).sum()),
                      "other_pairs": int((m & ~cap).sum()), "other_linked": int((m & ~cap & has).sum())})
    res = {"source": "GeoNames cities15000, feature code PPLC (national capital); large airports within 60 km",
           "radius_km": RADIUS_KM, "airports": dict(sorted(out.items())), "bands": stats}
    OUT.write_text(json.dumps(res, separators=(",", ":"), ensure_ascii=False))
    return res


if __name__ == "__main__":
    r = build()
    print(len(r["airports"]), "capital airports")
    for b in r["bands"]:
        print(b["lo"], b["hi"], f"capitals {b['capital_linked']}/{b['capital_pairs']} = {b['capital_linked']/max(b['capital_pairs'],1):.1%}",
              f"others {b['other_linked']}/{b['other_pairs']} = {b['other_linked']/max(b['other_pairs'],1):.1%}")
