"""Match airport names as national statistics print them ("PARIS (CHARLES DE GAULLE)", "CAPE TOWN")
to IATA codes, within a country, using OurAirports."""
from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

import pandas as pd

from ..config import RAW
from .airport_codes import IATA_FIX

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
    df["iata_code"] = df.iata_code.replace(IATA_FIX)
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


# What a source means by a bare city name that has more than one airport: the main airport
# (the UK CAA's "ISTANBUL", "VENICE", "MUMBAI" and "HOUSTON" matched the wrong one by name alone).
PRIMARY = {("TR", "istanbul"): "IST", ("IT", "venice"): "VCE", ("IT", "milan"): "MXP", ("IT", "rome"): "FCO",
           ("IN", "mumbai"): "BOM", ("IN", "delhi"): "DEL", ("FR", "lyon"): "LYS", ("FR", "paris"): "CDG",
           ("ZA", "johannesburg"): "JNB", ("US", "houston"): "IAH", ("US", "chicago"): "ORD",
           ("US", "new york"): "JFK", ("US", "washington"): "IAD", ("AU", "sydney"): "SYD",
           ("AU", "melbourne"): "MEL", ("TW", "taipei"): "TPE", ("JP", "tokyo"): "NRT", ("JP", "osaka"): "KIX",
           ("KR", "seoul"): "ICN", ("CN", "beijing"): "PEK", ("CN", "shanghai"): "PVG", ("RU", "moscow"): "SVO",
           ("BR", "sao paulo"): "GRU", ("BR", "rio de janeiro"): "GIG", ("AR", "buenos aires"): "EZE",
           ("TH", "bangkok"): "BKK", ("ID", "jakarta"): "CGK", ("MY", "kuala lumpur"): "KUL",
           ("AE", "dubai"): "DXB", ("QA", "doha"): "DOH", ("GB", "london"): "LHR", ("SE", "stockholm"): "ARN",
           ("NO", "oslo"): "OSL", ("CA", "toronto"): "YYZ", ("CA", "montreal"): "YUL", ("BE", "brussels"): "BRU",
           ("DE", "berlin"): "BER", ("PL", "warsaw"): "WAW", ("RO", "bucharest"): "OTP", ("IR", "tehran"): "IKA",
           ("EG", "cairo"): "CAI", ("NG", "lagos"): "LOS", ("MA", "casablanca"): "CMN"}
# Airports that opened after the data year: a 2024 figure can't be theirs
# not open to passengers in the data (Navi Mumbai, NMI, opened Dec 2025 and DGCA counts it from then)
NOT_OPEN = {"WSI"}


def match(name: str, iso: str | None) -> str | None:
    """Best IATA code for an airport name in a country, or None. The city part (before any
    bracket) must match the airport's town or name; the bracketed part breaks ties."""
    df = airports()
    df = df[~df.iata_code.isin(NOT_OPEN)]
    if iso:
        df = df[df.iso_country == iso]
    city = tokens(re.split(r"[(/]", name)[0])
    extra = tokens(" ".join(re.findall(r"\((.*?)\)", name))) | tokens(" ".join(name.split("/")[1:]))
    if not city:
        return None
    if not extra and iso and (iso, " ".join(norm(re.split(r"[(/]", name)[0]).split())) in PRIMARY:
        return PRIMARY[(iso, " ".join(norm(re.split(r"[(/]", name)[0]).split()))]
    best, key = None, None
    for code, tok, ctok, size in zip(df.iata_code, df.tok, df.city, df["size"]):
        hit = len(city & (tok | ctok))
        if hit < len(city):  # every word of the city must appear
            continue
        k = (len(extra & tok), bool(city & ctok), size)
        if key is None or k > key:
            best, key = code, k
    if extra and (key is None or key[0] == 0):
        # the bracket names the airport ("MILAN (LINATE)") even when the city is spelled differently
        cand = [(size, code) for code, tok, size in zip(df.iata_code, df.tok, df["size"]) if extra <= tok]
        if cand:
            return max(cand)[1]
    return best
