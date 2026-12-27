"""One table of observed yearly passengers per airport pair, from every source, overlaps resolved.

Priority when a pair is reported by several sources:
  1. US DOT T-100 (every airline) for any pair with a US airport;
  2. UK CAA for any pair with a UK airport;
  3. Brazil ANAC for any pair with a Brazilian airport (every airline, every scheduled stage);
  4. Australia BITRE for any pair with an Australian airport (international only), when fetched;
  5. India DGCA for any pair with an Indian airport (international and domestic);
  6. Taiwan CAA for any pair with a Taiwanese airport (international and cross-strait);
  7. Eurostat otherwise (the larger figure when both reporting countries list the pair).
Period: each source's latest twelve months (build()); a source that has published nothing newer
keeps its latest year, and attrs["windows"] records every source's months. build_year(y) gives one
calendar year for every source (used for history and the frozen forecast's base year 2024).
"""
from __future__ import annotations

import duckdb
import numpy as np
import pandas as pd

from .config import PROCESSED, RAW
from .sources.airport_codes import IATA_FIX
from .sources import anac, bitre, dgca, eurostat, taiwan_caa, uk_caa
from .sources.names import airports

YEAR = 2024  # base year of the frozen world forecast and of the calendar-year view


def _ym_back(ym: int, n: int) -> int:
    y, m = divmod(ym, 100)
    t = y * 12 + m - 1 - n
    return (t // 12) * 100 + t % 12 + 1


def _t100(con, table_glob, intl: bool, lo: int, hi: int) -> pd.DataFrame:
    """Passengers per pair over months lo..hi (YYYYMM)."""
    extra = "AND (ORIGIN_COUNTRY = 'US') <> (DEST_COUNTRY = 'US')" if intl else ""
    files = table_glob if isinstance(table_glob, list) else [table_glob]
    return con.execute(f"""
        SELECT least(ORIGIN, DEST) a, greatest(ORIGIN, DEST) b, sum(CAST(PASSENGERS AS DOUBLE)) pax
        FROM read_parquet({[str(f) for f in files]}, union_by_name=true)
        WHERE CAST(YEAR AS INT) * 100 + CAST(MONTH AS INT) BETWEEN {lo} AND {hi} AND CLASS IN ('F', 'L') {extra}
        GROUP BY ALL HAVING sum(CAST(PASSENGERS AS DOUBLE)) > 0""").df()


def _t100_last(con, files) -> int:
    return int(con.execute(f"SELECT max(CAST(YEAR AS INT) * 100 + CAST(MONTH AS INT)) FROM read_parquet({[str(f) for f in files]}, union_by_name=true)").fetchone()[0])


_CACHE: dict = {}


# Airports closed to passengers that a source's name matching or old codes still point at; 2024
# traffic there flew from the replacement (Doha 2014, Istanbul Ataturk 2019, Lyon: Bron has no
# scheduled flights, the UK CAA's "LYON" is Saint-Exupery).
STALE_IATA = {"DIA": "DOH", "ISL": "IST", "LYN": "LYS"}


def build() -> pd.DataFrame:
    """Each source's latest twelve months. Cached per process: several steps need it and the Brazil
    file is large."""
    if "obs" not in _CACHE:
        _CACHE["obs"] = _build(None)
    return _CACHE["obs"].copy()


def build_year(year: int) -> pd.DataFrame:
    """One calendar year for every source that has it."""
    k = f"obs{year}"
    if k not in _CACHE:
        _CACHE[k] = _build(year)
    return _CACHE[k].copy()


def _optional(load, label: str, year, windows: dict, keep: list | None = None) -> pd.DataFrame:
    try:
        d = load(year) if year else load(trailing=12)
    except FileNotFoundError:
        return pd.DataFrame()
    except Exception as e:  # a changed file format must not pass silently: verify reports it
        print(f"observed: {label} skipped: {e}")
        return pd.DataFrame()
    w = d.attrs.get("window") if not year else {"start": year * 100 + 1, "end": year * 100 + 12, "months": 12}
    if w:
        windows[label] = w
    return d.assign(source=label)[["a", "b", "pax", "source"] + (keep or [])] if len(d) else pd.DataFrame()


def _build(year: int | None) -> pd.DataFrame:
    con = duckdb.connect()
    windows: dict = {}
    ifiles = sorted(PROCESSED.glob("intl_20[0-9][0-9].parquet"))
    dfiles = sorted(PROCESSED.glob("t100_20[0-9][0-9].parquet"))
    if year:
        lo, hi = year * 100 + 1, year * 100 + 12
    else:
        hi = min(_t100_last(con, ifiles[-2:]), _t100_last(con, dfiles[-2:]))
        lo = _ym_back(hi, 11)
    us_i = _t100(con, ifiles[-3:], True, lo, hi).assign(source="US DOT T-100 International")
    us_d = _t100(con, dfiles[-3:], False, lo, hi).assign(source="US DOT T-100 Domestic")
    windows["US DOT T-100 International"] = windows["US DOT T-100 Domestic"] = {"start": lo, "end": hi, "months": 12}
    if year:
        uk = uk_caa.load()
        uk = uk[uk.year == year].assign(source="UK CAA")[["a", "b", "pax", "source"]]
        windows["UK CAA"] = {"start": year * 100 + 1, "end": year * 100 + 12, "months": 12}
    else:
        try:
            uk, w = uk_caa.load_window()
            windows["UK CAA"] = w
        except FileNotFoundError as e:  # monthly tables missing: the newest annual table instead
            print(f"observed: UK CAA monthly unavailable ({e}); using the newest annual table")
            a_ = uk_caa.load()
            y_ = int(a_.year.max())
            uk = a_[a_.year == y_]
            windows["UK CAA"] = {"start": y_ * 100 + 1, "end": y_ * 100 + 12, "months": 12}
        uk = uk.assign(source="UK CAA")[["a", "b", "pax", "source"]]
    eu = eurostat.load()
    ey = year or int(eu.year.max())  # Eurostat's route tables lag: the newest year it has published
    eu = eu[eu.year == ey].groupby(["a", "b"], as_index=False).pax.max().assign(source="Eurostat")
    windows["Eurostat"] = {"start": ey * 100 + 1, "end": ey * 100 + 12, "months": 12}
    br = _optional(anac.load, "Brazil ANAC", year, windows)
    au = _optional(bitre.load, "Australia BITRE", year, windows, keep=["through"])
    through = au[au.through] if len(au) else pd.DataFrame(columns=["a", "b", "pax"])
    au = au[~au.through].drop(columns="through") if len(au) else au
    ind = _optional(dgca.load, "India DGCA", year, windows)
    if "India DGCA" in windows and "intl" in windows["India DGCA"]:  # two windows: international, domestic
        windows["India DGCA"] = {k: v for k, v in windows["India DGCA"].items() if v}
    tw = _optional(taiwan_caa.load, "Taiwan CAA", year, windows)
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
    out.attrs["windows"] = windows
    out.attrs["year"] = year or max(w["end"] if "end" in w else max(v["end"] for v in w.values()) for w in windows.values()) // 100
    return out.reset_index(drop=True)
