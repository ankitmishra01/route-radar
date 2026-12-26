"""Statistics Canada airport traffic (table 23-10-0253) matched to airport codes.

Used by the Route Checker for pairs with a Canadian end and no US end (flights within Canada
or to other countries), where no route-level data is published. StatCan withholds some
values for confidentiality; each sector shows its latest published year.
"""
from __future__ import annotations

import re

import pandas as pd

from .config import PROCESSED

PROV = {"Newfoundland and Labrador": "NL", "Prince Edward Island": "PE", "Nova Scotia": "NS",
        "New Brunswick": "NB", "Quebec": "QC", "Ontario": "ON", "Manitoba": "MB", "Saskatchewan": "SK",
        "Alberta": "AB", "British Columbia": "BC", "Yukon": "YT", "Northwest Territories": "NT", "Nunavut": "NU"}
# words that name many places: never enough on their own to match two airports
WEAK = {"international", "airport", "regional", "municipal", "the", "de", "of", "and", "city", "county",
        "fort", "st", "saint", "sainte", "lake", "river", "island", "bay", "port", "north", "south", "east",
        "west", "upper", "lower", "harbour", "water", "aerodrome", "les", "la", "le", "du", "des"}
SECTORS = ["domestic", "transborder", "international", "flights", "total"]


MAX_AGE = 2  # years: older published values are treated as not published


def _tok_all(s: str) -> set[str]:
    return _tok(s) | WEAK & set(re.findall(r"[a-z]+", (s or "").lower()))


def _tok(s: str) -> set[str]:
    s = (s or "").lower()
    for a, b in (("é", "e"), ("è", "e"), ("ê", "e"), ("ô", "o"), ("î", "i"), ("â", "a"), ("ç", "c")):
        s = s.replace(a, b)
    return set(re.findall(r"[a-z]+", s)) - WEAK


def match(airports: list[dict]) -> tuple[dict[str, dict], list[tuple[str, float]]]:
    """Returns {IATA: {sector: [value, year]}} and the unmatched StatCan airports with their latest total."""
    w = pd.read_parquet(PROCESSED / "statcan_airports.parquet")
    ca = [a for a in airports if a["co"] == "CA"]
    cand = []
    for geo in w.geo.unique():
        name, prov = geo.rsplit(", ", 1)
        region = "CA-" + PROV.get(prov, "?")
        t = _tok(name)
        for a in ca:
            if a["r"] != region:
                continue
            score = len(t & (_tok(a["n"]) | _tok(a["c"])))
            if not t:  # a name made only of common words ("North Bay"): all of them must match
                full = _tok_all(name)
                score = len(full) if full <= (_tok_all(a["n"]) | _tok_all(a["c"])) else 0
            if score:  # tie-break on all words, so "Vancouver International" beats "Vancouver Harbour"
                raw = len(_tok_all(name) & (_tok_all(a["n"]) | _tok_all(a["c"])))
                cand.append((geo, a["i"], score, raw))
    c = pd.DataFrame(cand, columns=["geo", "iata", "score", "raw"])
    size = w.groupby("geo").total.max()
    c["size"] = c.geo.map(size).fillna(0)
    # each StatCan airport takes its best code, each code its best StatCan airport
    c = c.sort_values(["score", "raw", "size"], ascending=False)
    taken_g, taken_i, keep = set(), set(), []
    for r in c.itertuples():  # greedy: best pairs first, each side used once
        if r.geo not in taken_g and r.iata not in taken_i:
            taken_g.add(r.geo); taken_i.add(r.iata); keep.append(r.Index)
    c = c.loc[keep]
    newest = int(w.year.max())
    out = {}
    for r in c.itertuples():
        g = w[w.geo == r.geo].sort_values("year")
        rec = {}
        for s in SECTORS:
            v = g[g[s].notna() & (g.year >= newest - MAX_AGE)]
            if len(v):
                rec[s] = [int(v[s].iloc[-1]), int(v.year.iloc[-1])]
        rec["name"] = r.geo
        out[r.iata] = rec
    matched = set(c.geo)
    unmatched = [(g, float(size.get(g) if pd.notna(size.get(g)) else 0)) for g in w.geo.unique() if g not in matched]
    unmatched.sort(key=lambda x: -x[1])
    return out, unmatched
