"""Features available for every airport in the world, so the global model can score any pair.

- Catchment population: GeoNames cities15000 (CC BY 4.0), people living in towns of 15,000+
  within 100 km of the airport.
- Income: World Bank GDP per person, PPP, constant dollars (NY.GDP.PCAP.PP.KD), latest year.
  Economies missing from it (Taiwan) use the Maddison Project (via Our World in Data), bridged to
  the World Bank scale through the US: Maddison ratio to the US x the US World Bank value. Labelled.
- Airport size where known: Wikidata annual passenger statements (P3872), only annual
  statements from 2023 on. Missing otherwise (the model has a missing flag).
- Airport class: OurAirports large or medium.
"""
from __future__ import annotations

import io
import json
import zipfile

import numpy as np
import pandas as pd
import requests
from sklearn.neighbors import BallTree

from .config import RAW

GEO = RAW / "geo"
R_KM = 100
UA = {"User-Agent": "route-radar/0.2 (https://github.com/ankitmishra01/route-radar)"}
WB = "https://api.worldbank.org/v2/country/all/indicator/NY.GDP.PCAP.PP.KD?format=json&per_page=20000&mrnev=1"
WD_SPARQL = "https://query.wikidata.org/sparql"
Q_PAX = "SELECT ?iata ?pax ?t WHERE { ?a wdt:P238 ?iata; p:P3872 ?st. ?st ps:P3872 ?pax. OPTIONAL { ?st pq:P585 ?t } }"
MADDISON = ("https://ourworldindata.org/grapher/gdp-per-capita-maddison-project-database.csv"
            "?v=1&csvType=full&useColumnShortNames=true")


def fetch(force: bool = False) -> None:
    GEO.mkdir(parents=True, exist_ok=True)
    jobs = {
        "cities15000.zip": lambda: requests.get("https://download.geonames.org/export/dump/cities15000.zip", timeout=300).content,
        "wb_gdppc.json": lambda: requests.get(WB, timeout=120).content,
        "wikidata_airport_pax.csv": lambda: requests.get(WD_SPARQL, params={"query": Q_PAX}, headers={**UA, "Accept": "text/csv"}, timeout=300).content,
        "maddison.csv": lambda: requests.get(MADDISON, headers={"User-Agent": "Mozilla/5.0"}, timeout=120).content,
    }
    for name, get in jobs.items():
        f = GEO / name
        if force or not f.exists():
            f.write_bytes(get())


def cities() -> pd.DataFrame:
    cols = ["id", "name", "ascii", "alt", "lat", "lon", "fc", "fcode", "cc", "cc2", "a1", "a2", "a3", "a4", "pop",
            "elev", "dem", "tz", "mod"]
    with zipfile.ZipFile(GEO / "cities15000.zip") as z:
        return pd.read_csv(z.open("cities15000.txt"), sep="\t", header=None, names=cols, usecols=["name", "lat", "lon", "cc", "pop"],
                           keep_default_na=False, low_memory=False)


def gdp_pc() -> tuple[dict[str, float], dict[str, str]]:
    """ISO2 -> GDP per person (PPP), and ISO2 -> provenance label."""
    rows = json.loads((GEO / "wb_gdppc.json").read_text())[1]
    out, src = {}, {}
    for r in rows:
        iso2 = r["country"]["id"]
        if r["value"] is not None and len(iso2) == 2 and r["countryiso3code"]:
            out[iso2], src[iso2] = float(r["value"]), f"World Bank {r['date']}"
    iso3to2 = {r["countryiso3code"]: r["country"]["id"] for r in rows if r["countryiso3code"]}
    iso3to2.setdefault("TWN", "TW")
    m = pd.read_csv(GEO / "maddison.csv")
    m = m[m.code.notna()].sort_values("year").groupby("code").tail(1)
    us = m[m.code == "USA"].iloc[0]
    for r in m.itertuples():
        iso2 = iso3to2.get(r.code)
        if iso2 and iso2 not in out and r.year >= us.year - 1:
            out[iso2] = r.gdp_per_capita / us.gdp_per_capita * out["US"]
            src[iso2] = f"Maddison Project {r.year}, scaled to World Bank dollars via the US (not in World Bank data)"
    return out, src


def wikidata_pax() -> dict[str, tuple[float, int]]:
    d = pd.read_csv(GEO / "wikidata_airport_pax.csv")
    d = d[d.t.astype(str).str.match(r"^\d{4}-01-01")]  # annual statements only (monthly ones carry other dates)
    d["year"] = d.t.str[:4].astype(int)
    d = d[(d.year >= 2023) & (d.year <= 2026) & (d.pax > 0)]
    d = d.sort_values(["iata", "year", "pax"]).groupby("iata").tail(1)
    return {r.iata: (float(r.pax), int(r.year)) for r in d.itertuples()}


def airport_features(apts: pd.DataFrame) -> pd.DataFrame:
    """apts: iata, lat, lon, iso_country, type. Returns one row per airport with model features."""
    c = cities()
    tree = BallTree(np.radians(c[["lat", "lon"]].to_numpy()), metric="haversine")
    idx = tree.query_radius(np.radians(apts[["lat", "lon"]].to_numpy()), r=R_KM / 6371.0)
    popv = c["pop"].to_numpy(dtype=float)
    out = apts.copy()
    out["catch_pop"] = [popv[i].sum() for i in idx]
    g, gsrc = gdp_pc()
    out["gdp_pc"] = out.iso_country.map(g)
    out["gdp_src"] = out.iso_country.map(gsrc)
    wp = wikidata_pax()
    out["wd_pax"] = out.iata.map(lambda i: wp.get(i, (np.nan, 0))[0])
    out["large"] = (out.type == "large_airport").astype(int)
    return out
