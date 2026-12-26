"""One table of observed yearly passengers per airport pair, from every source, overlaps resolved.

Priority when a pair is reported by several sources:
  1. US DOT T-100 (every airline) for any pair with a US airport;
  2. UK CAA for any pair with a UK airport;
  3. Eurostat otherwise (the larger figure when both reporting countries list the pair).
Year: calendar 2024 for every source, so all pairs are comparable.
"""
from __future__ import annotations

import duckdb
import pandas as pd

from .config import PROCESSED
from .sources import eurostat, uk_caa
from .sources.names import airports

YEAR = 2024


def _t100(con, table_glob: str, intl: bool) -> pd.DataFrame:
    extra = "AND (ORIGIN_COUNTRY = 'US') <> (DEST_COUNTRY = 'US')" if intl else ""
    return con.execute(f"""
        SELECT least(ORIGIN, DEST) a, greatest(ORIGIN, DEST) b, sum(CAST(PASSENGERS AS DOUBLE)) pax
        FROM read_parquet('{table_glob}', union_by_name=true)
        WHERE CAST(YEAR AS INT) = {YEAR} AND CLASS IN ('F', 'L') {extra}
        GROUP BY ALL HAVING sum(CAST(PASSENGERS AS DOUBLE)) > 0""").df()


def build() -> pd.DataFrame:
    con = duckdb.connect()
    us_i = _t100(con, str(PROCESSED / f"intl_{YEAR}.parquet"), True).assign(source="US DOT T-100 International")
    dom = sorted(PROCESSED.glob(f"*t100*{YEAR}*.parquet")) + sorted(PROCESSED.glob(f"segment*{YEAR}*.parquet"))
    us_d = (_t100(con, str(dom[0]), False).assign(source="US DOT T-100 Domestic") if dom else pd.DataFrame())
    uk = uk_caa.load()
    uk = uk[uk.year == YEAR].assign(source="UK CAA")[["a", "b", "pax", "source"]]
    eu = eurostat.load()
    eu = eu[eu.year == YEAR].groupby(["a", "b"], as_index=False).pax.max().assign(source="Eurostat")
    ctry = airports().drop_duplicates("iata_code").set_index("iata_code").iso_country
    parts = []
    for df in (us_i, us_d, uk, eu):
        if len(df):
            parts.append(df.assign(ca=df.a.map(ctry), cb=df.b.map(ctry)))
    allp = pd.concat(parts, ignore_index=True)
    has_us = allp.ca.eq("US") | allp.cb.eq("US")
    has_uk = allp.ca.isin(["GB", "JE", "GG", "IM"]) | allp.cb.isin(["GB", "JE", "GG", "IM"])
    keep = (has_us & allp.source.str.startswith("US DOT")) | \
           (~has_us & has_uk & allp.source.eq("UK CAA")) | \
           (~has_us & ~has_uk & allp.source.eq("Eurostat"))
    # same-airport "pairs" are sightseeing round trips (e.g. Grand Canyon tours), not routes
    out = allp[keep & (allp.a != allp.b)].drop_duplicates(["a", "b"])
    dropped = allp[~keep]
    out.attrs["overlap"] = {s: int(n) for s, n in dropped.source.value_counts().items()}
    out.attrs["unknown_country"] = int(out.ca.isna().sum() + out.cb.isna().sum())
    return out.reset_index(drop=True)
