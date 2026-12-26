"""Match airport names as national statistics print them ("PARIS (CHARLES DE GAULLE)", "CAPE TOWN")
to IATA codes, within a country, using OurAirports."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import pandas as pd

from ..config import RAW

STOP = {"airport", "international", "intl", "the", "de", "of", "and", "regional", "municipal", "aeroporto",
        "aeropuerto", "aeroport", "flughafen", "lufthavn", "airfield", "apt", "military"}
SIZE = {"large_airport": 3, "medium_airport": 2, "small_airport": 1}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def tokens(s: str) -> set[str]:
    return set(norm(s).split()) - STOP


@lru_cache(maxsize=1)
def airports() -> pd.DataFrame:
    df = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False,
                     usecols=["iata_code", "name", "municipality", "iso_country", "type", "scheduled_service", "keywords"])
    df = df[(df.iata_code.str.len() == 3) & df.type.isin(SIZE)]
    df["size"] = df.type.map(SIZE) + (df.scheduled_service == "yes")
    df["tok"] = [tokens(f"{n} {m} {k}") for n, m, k in zip(df.name, df.municipality, df.keywords)]
    df["city"] = [tokens(m) for m in df.municipality]
    return df


@lru_cache(maxsize=1)
def country_codes() -> dict[str, str]:
    c = pd.read_csv(RAW / "ourairports" / "countries.csv", keep_default_na=False)
    out = {norm(n): code for n, code in zip(c.name, c.code)}
    for n, code in zip(c.name, c.code):  # also without "the", "republic of" etc.
        out[norm(re.sub(r"\(.*?\)|,.*", "", n))] = code
    return out


def country(name: str, aliases: dict[str, str] | None = None) -> str | None:
    n = norm(re.sub(r"\(.*?\)", "", name))
    if aliases and n in aliases:
        return aliases[n]
    return country_codes().get(n)


def match(name: str, iso: str | None) -> str | None:
    """Best IATA code for an airport name in a country, or None. The city part (before any
    bracket) must match the airport's town or name; the bracketed part breaks ties."""
    df = airports()
    if iso:
        df = df[df.iso_country == iso]
    city = tokens(re.split(r"[(/]", name)[0])
    extra = tokens(" ".join(re.findall(r"\((.*?)\)", name))) | tokens(" ".join(name.split("/")[1:]))
    if not city:
        return None
    best, key = None, None
    for code, tok, ctok, size in zip(df.iata_code, df.tok, df.city, df["size"]):
        hit = len(city & (tok | ctok))
        if hit < len(city):  # every word of the city must appear
            continue
        k = (len(extra & tok), bool(city & ctok), size)
        if key is None or k > key:
            best, key = code, k
    return best
