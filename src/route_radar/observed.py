"""One table of observed yearly passengers per airport pair, from every source, overlaps resolved.

Priority when a pair is reported by several sources:
  1. US DOT T-100 (every airline) for any pair with a US airport;
  2. UK CAA for any pair with a UK airport;
  3. Brazil ANAC for any pair with a Brazilian airport (every airline, every scheduled stage);
  4. Australia BITRE for any pair with an Australian airport (international only), when fetched;
  5. India DGCA for any pair with an Indian airport (international and domestic);
  6. Taiwan CAA for any pair with a Taiwanese airport (international and cross-strait);
  7. Eurostat otherwise (the larger figure when both reporting countries list the pair).
Year: calendar 2024 for every source, so all pairs are comparable.
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from .config import PROCESSED, RAW
from .sources.airport_codes import IATA_FIX
from .sources import anac, bitre, dgca, eurostat, taiwan_caa, uk_caa
from .sources.names import airports

YEAR = 2024


def _t100(con, table_glob: str, intl: bool) -> pd.DataFrame:
    extra = "AND (ORIGIN_COUNTRY = 'US') <> (DEST_COUNTRY = 'US')" if intl else ""
    return con.execute(f"""
        SELECT least(ORIGIN, DEST) a, greatest(ORIGIN, DEST) b, sum(CAST(PASSENGERS AS DOUBLE)) pax
        FROM read_parquet('{table_glob}', union_by_name=true)
        WHERE CAST(YEAR AS INT) = {YEAR} AND CLASS IN ('F', 'L') {extra}
        GROUP BY ALL HAVING sum(CAST(PASSENGERS AS DOUBLE)) > 0""").df()


_CACHE: dict = {}


# Airports closed to passengers that a source's name matching or old codes still point at; 2024
# traffic there flew from the replacement (Doha 2014, Istanbul Ataturk 2019, Lyon: Bron has no
# scheduled flights, the UK CAA's "LYON" is Saint-Exupery).
STALE_IATA = {"DIA": "DOH", "ISL": "IST", "LYN": "LYS"}


def build() -> pd.DataFrame:
    """Cached per process: several steps need it and the Brazil file is large."""
    if "obs" not in _CACHE:
        _CACHE["obs"] = _build()
    return _CACHE["obs"].copy()


def _optional(load, label: str, keep: list | None = None) -> pd.DataFrame:
    try:
        d = load(YEAR)
    except FileNotFoundError:
        return pd.DataFrame()
    except Exception as e:  # a changed file format must not pass silently: verify reports it
        print(f"observed: {label} skipped: {e}")
        return pd.DataFrame()
    return d.assign(source=label)[["a", "b", "pax", "source"] + (keep or [])] if len(d) else pd.DataFrame()


def _build() -> pd.DataFrame:
    con = duckdb.connect()
    us_i = _t100(con, str(PROCESSED / f"intl_{YEAR}.parquet"), True).assign(source="US DOT T-100 International")
    dom = sorted(PROCESSED.glob(f"*t100*{YEAR}*.parquet")) + sorted(PROCESSED.glob(f"segment*{YEAR}*.parquet"))
    us_d = (_t100(con, str(dom[0]), False).assign(source="US DOT T-100 Domestic") if dom else pd.DataFrame())
    uk = uk_caa.load()
    uk = uk[uk.year == YEAR].assign(source="UK CAA")[["a", "b", "pax", "source"]]
    eu = eurostat.load()
    eu = eu[eu.year == YEAR].groupby(["a", "b"], as_index=False).pax.max().assign(source="Eurostat")
    br = _optional(anac.load, "Brazil ANAC")
    au = _optional(bitre.load, "Australia BITRE", keep=["through"])
    through = au[au.through] if len(au) else pd.DataFrame(columns=["a", "b", "pax"])
    au = au[~au.through].drop(columns="through") if len(au) else au
    ind = _optional(dgca.load, "India DGCA")
    tw = _optional(taiwan_caa.load, "Taiwan CAA")
    ctry = airports().drop_duplicates("iata_code").set_index("iata_code").iso_country
    parts, moved = [], {}
    for df in (us_i, us_d, uk, br, au, ind, tw, eu):
        if len(df):
            df = df.copy()
            for c in ("a", "b"):
                hit = df[c].isin(STALE_IATA)
                for code, n in df.loc[hit, c].value_counts().items():
                    moved[code] = moved.get(code, 0) + int(df.loc[hit & df[c].eq(code), "pax"].sum())
                df[c] = df[c].replace(STALE_IATA)
            lo, hi = df[["a", "b"]].min(axis=1), df[["a", "b"]].max(axis=1)
            df["a"], df["b"] = lo, hi
            df = df.groupby(["a", "b", "source"], as_index=False).pax.sum()
            parts.append(df.assign(ca=df.a.map(ctry), cb=df.b.map(ctry)))
    allp = pd.concat(parts, ignore_index=True)
    has_us = allp.ca.eq("US") | allp.cb.eq("US")
    has_uk = allp.ca.isin(["GB", "JE", "GG", "IM"]) | allp.cb.isin(["GB", "JE", "GG", "IM"])
    has_br = allp.ca.eq("BR") | allp.cb.eq("BR")
    has_au = allp.ca.eq("AU") | allp.cb.eq("AU")
    rest = ~has_us & ~has_uk
    has_in = allp.ca.eq("IN") | allp.cb.eq("IN")
    has_tw = allp.ca.eq("TW") | allp.cb.eq("TW")
    # first source in priority order that covers the pair: BR, AU, IN, TW, then Eurostat
    r1 = rest & has_br
    r2 = rest & ~has_br & has_au
    r3 = rest & ~has_br & ~has_au & has_in
    r4 = rest & ~has_br & ~has_au & ~has_in & has_tw
    r5 = rest & ~has_br & ~has_au & ~has_in & ~has_tw
    keep = (has_us & allp.source.str.startswith("US DOT")) | \
           (r1 & allp.source.eq("Brazil ANAC")) | (r2 & allp.source.eq("Australia BITRE")) | \
           (r3 & allp.source.eq("India DGCA")) | (r4 & allp.source.eq("Taiwan CAA")) | \
           (r5 & allp.source.eq("Eurostat")) | \
           (~has_us & has_uk & allp.source.eq("UK CAA"))
    # same-airport "pairs" are sightseeing round trips (e.g. Grand Canyon tours), not routes
    out = allp[keep & (allp.a != allp.b)].drop_duplicates(["a", "b"])
    dropped = allp[~keep]
    # A pair longer than any nonstop flown in the year was counted on flights that stop on the way
    # (the UK CAA puts London-Singapore-Sydney passengers on London-Sydney): move it to "through",
    # as BITRE's own rows are, so it is never shown as a nonstop route.
    ll = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False,
                     usecols=["iata_code", "latitude_deg", "longitude_deg"])
    ll["iata_code"] = ll.iata_code.replace(IATA_FIX)
    ll = ll.drop_duplicates("iata_code").set_index("iata_code")
    la, lb = ll.reindex(out.a), ll.reindex(out.b)
    r = np.pi / 180
    h = (np.sin((lb.latitude_deg.to_numpy() - la.latitude_deg.to_numpy()) * r / 2) ** 2 + np.cos(la.latitude_deg.to_numpy() * r)
         * np.cos(lb.latitude_deg.to_numpy() * r) * np.sin((lb.longitude_deg.to_numpy() - la.longitude_deg.to_numpy()) * r / 2) ** 2)
    far = 3958.8 * 2 * np.arcsin(np.sqrt(h)) > bitre.LONGEST_NONSTOP_MI
    th = pd.concat([through.assign(source="Australia BITRE")[["a", "b", "pax", "source"]] if len(through) else
                    pd.DataFrame(columns=["a", "b", "pax", "source"]), out[far][["a", "b", "pax", "source"]]])
    th = th.sort_values("pax", ascending=False).drop_duplicates(["a", "b"])
    out = out[~far]
    out.attrs["overlap"] = {s: int(n) for s, n in dropped.source.value_counts().items()}
    out.attrs["unknown_country"] = int(out.ca.isna().sum() + out.cb.isna().sum())
    out.attrs["stale_moved"] = moved
    out.attrs["through"] = th.reset_index(drop=True)
    return out.reset_index(drop=True)
