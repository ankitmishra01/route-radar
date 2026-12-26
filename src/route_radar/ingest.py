"""Download and compact the public datasets.

* BTS T-100 Domestic Segment (US carriers): monthly seats, passengers and
  departures by carrier and airport pair. Pulled through the TranStats form.
* BTS DB1B Market (10% ticket sample): origin-destination demand and fares.
  Each quarter is ~2 GB unzipped, so it is streamed straight into DuckDB and
  only a compact aggregate is kept.
* BTS Form 41 Schedule P-1.2: quarterly airline P&L (revenue and costs).
* OurAirports: airport names and coordinates.
"""
from __future__ import annotations

import json
import re
import subprocess
import time
from pathlib import Path

import duckdb
import requests

from .config import DB1B_QUARTERS, PROCESSED, RAW, T100_YEARS

UA = {"User-Agent": "route-radar/0.1 (open research project)"}
TRANSTATS = "https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ={code}&QO_fu146_anzr=Nv4%20Pn44vr45"
PREZIP = "https://transtats.bts.gov/PREZIP/Origin_and_Destination_Survey_DB1BMarket_{y}_{q}.zip"
OURAIRPORTS = "https://davidmegginson.github.io/ourairports-data/airports.csv"

T100_FIELDS = [
    "YEAR", "MONTH", "UNIQUE_CARRIER", "CARRIER_NAME", "CLASS", "ORIGIN", "DEST",
    "ORIGIN_CITY_MARKET_ID", "DEST_CITY_MARKET_ID", "DISTANCE", "AIRCRAFT_TYPE",
    "DEPARTURES_SCHEDULED", "DEPARTURES_PERFORMED", "SEATS", "PASSENGERS",
]
INTL_FIELDS = [
    "YEAR", "MONTH", "UNIQUE_CARRIER", "CARRIER_NAME", "CLASS", "ORIGIN", "DEST", "ORIGIN_COUNTRY",
    "ORIGIN_COUNTRY_NAME", "DEST_COUNTRY", "DEST_COUNTRY_NAME", "ORIGIN_CITY_NAME", "DEST_CITY_NAME",
    "DISTANCE", "DEPARTURES_PERFORMED", "SEATS", "PASSENGERS",
]
P12_FIELDS = [
    "YEAR", "QUARTER", "UNIQUE_CARRIER", "CARRIER_NAME", "REGION", "OP_REVENUES",
    "TRANS_REV_PAX", "PROP_BAG", "RES_CANCEL_FEES", "MISC_OP_REV", "OP_EXPENSES",
    "TRANS_EXPENSES", "OP_PROFIT_LOSS",
]


def _log(msg: str) -> None:
    print(f"[ingest] {msg}", flush=True)


def _transtats(code: str, year: int, fields: list[str], dest: Path, tries: int = 3) -> Path:
    """Submit a TranStats download form (ASP.NET postback) and save the zip."""
    url = TRANSTATS.format(code=code)
    for attempt in range(1, tries + 1):
        try:
            s = requests.Session()
            s.headers.update(UA)
            html = s.get(url, timeout=120).text

            def hidden(name: str) -> str:
                m = re.search(rf'name="{name}"[^>]*value="([^"]*)"', html)
                return m.group(1) if m else ""

            data = {
                "__EVENTTARGET": "", "__EVENTARGUMENT": "", "__LASTFOCUS": "",
                "__VIEWSTATE": hidden("__VIEWSTATE"),
                "__VIEWSTATEGENERATOR": hidden("__VIEWSTATEGENERATOR"),
                "__EVENTVALIDATION": hidden("__EVENTVALIDATION"),
                "cboGeography": "All", "cboYear": str(year), "cboPeriod": "All",
                "btnDownload": "Download",
            }
            data.update({f: "on" for f in fields})
            r = s.post(url, data=data, timeout=900)
            if r.status_code == 200 and r.content[:2] == b"PK":
                dest.write_bytes(r.content)
                return dest
            raise RuntimeError(f"HTTP {r.status_code}, {r.headers.get('content-type')}")
        except Exception as e:  # noqa: BLE001 - retry any network failure
            _log(f"{code} {year} attempt {attempt} failed: {e}")
            time.sleep(5 * attempt)
    raise RuntimeError(f"TranStats download failed: {code} {year}")


def _download(url: str, dest: Path, label: str, tries: int = 5) -> None:
    """Stream a large file to dest.part, then rename: a dropped connection never
    leaves a truncated file that a later run would mistake for a complete one."""
    part = dest.with_suffix(dest.suffix + ".part")
    for attempt in range(1, tries + 1):
        try:
            _log(f"{label}: downloading (attempt {attempt})")
            with requests.get(url, headers=UA, stream=True, timeout=(30, 120)) as r:
                r.raise_for_status()
                expected = int(r.headers.get("content-length", 0))
                with open(part, "wb") as f:
                    for chunk in r.iter_content(1 << 20):
                        f.write(chunk)
            if expected and part.stat().st_size != expected:
                raise IOError(f"got {part.stat().st_size} of {expected} bytes")
            part.replace(dest)
            return
        except Exception as e:  # noqa: BLE001 - retry any network failure
            _log(f"{label}: attempt {attempt} failed: {e}")
            part.unlink(missing_ok=True)
            time.sleep(10 * attempt)
    raise RuntimeError(f"download failed: {label}")


def _zip_csv_to_parquet(zip_path: Path, out: Path, select_sql: str = "*") -> int:
    con = duckdb.connect()
    proc = subprocess.Popen(["unzip", "-p", str(zip_path), "*.csv"], stdout=subprocess.PIPE)
    try:
        con.execute(
            f"COPY (SELECT {select_sql} FROM read_csv('/dev/fd/{proc.stdout.fileno()}', "
            f"header=true, all_varchar=true, null_padding=true)) TO '{out}' (FORMAT parquet)"
        )
    finally:
        proc.stdout.close()
        proc.wait()
    return con.execute(f"SELECT count(*) FROM '{out}'").fetchone()[0]


def t100(force: bool = False) -> None:
    (RAW / "t100").mkdir(parents=True, exist_ok=True)
    for y in T100_YEARS:
        out = PROCESSED / f"t100_{y}.parquet"
        if out.exists() and not force:
            continue
        z = RAW / "t100" / f"t100_{y}.zip"
        if not z.exists() or force:
            _log(f"T-100 {y}: downloading")
            _transtats("FIM", y, T100_FIELDS, z)
        n = _zip_csv_to_parquet(z, out, ", ".join(T100_FIELDS))
        _log(f"T-100 {y}: {n:,} rows")


def t100_intl(force: bool = False) -> None:
    """T-100 International Segment, all carriers (US and foreign) touching the US."""
    (RAW / "t100_intl").mkdir(parents=True, exist_ok=True)
    for y in (2025, 2026):
        out = PROCESSED / f"intl_{y}.parquet"
        if out.exists() and not force:
            continue
        z = RAW / "t100_intl" / f"intl_{y}.zip"
        if not z.exists() or force:
            _log(f"T-100 International {y}: downloading")
            _transtats("FJE", y, INTL_FIELDS, z)
        n = _zip_csv_to_parquet(z, out, ", ".join(INTL_FIELDS))
        _log(f"T-100 International {y}: {n:,} rows")


def p12(force: bool = False) -> None:
    out = PROCESSED / "p12.parquet"
    if out.exists() and not force:
        return
    (RAW / "p12").mkdir(parents=True, exist_ok=True)
    parts = []
    for y in range(2021, 2027):
        z = RAW / "p12" / f"p12_{y}.zip"
        if not z.exists() or force:
            _log(f"P-1.2 {y}: downloading")
            _transtats("FMI", y, P12_FIELDS, z)
        part = PROCESSED / f"_p12_{y}.parquet"
        _zip_csv_to_parquet(z, part, ", ".join(P12_FIELDS))
        parts.append(part)
    duckdb.execute(
        f"COPY (SELECT * FROM read_parquet({[str(p) for p in parts]})) TO '{out}' (FORMAT parquet)"
    )
    for p in parts:
        p.unlink()
    _log(f"P-1.2: {duckdb.execute(f'SELECT count(*) FROM {chr(39)}{out}{chr(39)}').fetchone()[0]:,} rows")


# DB1B is aggregated to (itinerary airport chain, carriers, market) so that
# fares can later be split across flight legs. Filters follow common practice:
# no bulk fares, no fares under $25 (awards/staff), no fares above $5 per mile.
DB1B_SQL = """
SELECT
  AirportGroup, OpCarrierGroup, TkCarrier,
  CAST(MktCoupons AS INT) AS coupons,
  Origin, Dest,
  CAST(OriginCityMarketID AS INT) AS o_mkt, CAST(DestCityMarketID AS INT) AS d_mkt,
  any_value(CAST(NonStopMiles AS DOUBLE)) AS nonstop_miles,
  sum(CAST(Passengers AS DOUBLE)) AS pax,
  sum(CAST(Passengers AS DOUBLE) * CAST(MktFare AS DOUBLE)) AS fare_rev
FROM src
WHERE CAST(BulkFare AS DOUBLE) = 0
  AND CAST(MktFare AS DOUBLE) >= 25
  AND CAST(MktFare AS DOUBLE) <= 5 * greatest(CAST(MktMilesFlown AS DOUBLE), 100)
  AND OriginCountry = 'US' AND DestCountry = 'US'
GROUP BY ALL
"""


def db1b(force: bool = False, keep_zip: bool = False) -> None:
    (RAW / "db1b").mkdir(parents=True, exist_ok=True)
    quarters = sorted({q for qs in DB1B_QUARTERS.values() for q in qs})
    for y, q in quarters:
        out = PROCESSED / f"db1b_{y}_{q}.parquet"
        if out.exists() and not force:
            continue
        z = RAW / "db1b" / f"DB1BMarket_{y}_{q}.zip"
        if not z.exists():
            _download(PREZIP.format(y=y, q=q), z, f"DB1B {y}Q{q}")
        con = duckdb.connect()
        proc = subprocess.Popen(["unzip", "-p", str(z), "*.csv"], stdout=subprocess.PIPE)
        try:
            # read the stream exactly once: a separate CREATE VIEW would consume the
            # header while sniffing, and the pipe cannot rewind
            src = (f"read_csv('/dev/fd/{proc.stdout.fileno()}', header=true, all_varchar=true, "
                   "null_padding=true)")
            tmp = out.with_suffix(".tmp")
            con.execute(f"COPY ({DB1B_SQL.replace('FROM src', 'FROM ' + src)}) TO '{tmp}' (FORMAT parquet)")
            tmp.replace(out)  # readers never see a half-written quarter
        finally:
            proc.stdout.close()
            proc.wait()
        n, pax = con.execute(f"SELECT count(*), sum(pax) FROM '{out}'").fetchone()
        _log(f"DB1B {y}Q{q}: {n:,} groups, {pax:,.0f} sampled passengers")
        if not keep_zip:
            z.unlink()  # raw quarters are large; the aggregate is all we need


def airports(force: bool = False) -> None:
    out = PROCESSED / "airports.parquet"
    if out.exists() and not force:
        return
    (RAW / "ourairports").mkdir(parents=True, exist_ok=True)
    csv = RAW / "ourairports" / "airports.csv"
    r = requests.get(OURAIRPORTS, headers=UA, timeout=120)
    r.raise_for_status()
    csv.write_bytes(r.content)
    # Index by IATA code, and for US airports also by FAA code (ICAO ident minus the
    # leading K) when no airport already holds that IATA code. BTS keeps codes
    # OurAirports has since changed (e.g. Palm Beach: BTS "PBI", OurAirports "DJT").
    duckdb.execute(
        f"""COPY (
           WITH src AS (SELECT * FROM read_csv('{csv}', header=true, all_varchar=true)),
           codes AS (
             SELECT iata_code AS iata, * FROM src WHERE iata_code IS NOT NULL AND length(iata_code) = 3
             UNION ALL
             SELECT substr(ident, 2) AS iata, * FROM src
             WHERE iso_country = 'US' AND length(ident) = 4 AND ident LIKE 'K%'
               AND substr(ident, 2) NOT IN (SELECT iata_code FROM src WHERE iata_code IS NOT NULL))
           SELECT iata, name, municipality AS city, iso_region AS region, iso_country AS country,
                  CAST(latitude_deg AS DOUBLE) AS lat, CAST(longitude_deg AS DOUBLE) AS lon, type
           FROM codes
           QUALIFY row_number() OVER (PARTITION BY iata ORDER BY
             CASE type WHEN 'large_airport' THEN 0 WHEN 'medium_airport' THEN 1 ELSE 2 END) = 1)
           TO '{out}' (FORMAT parquet)"""
    )
    _log("airports: done")


def write_manifest() -> None:
    con = duckdb.connect()
    manifest = {}
    for p in sorted(PROCESSED.glob("*.parquet")):
        manifest[p.name] = con.execute(f"SELECT count(*) FROM '{p}'").fetchone()[0]
    (PROCESSED / "manifest.json").write_text(json.dumps(manifest, indent=2))


def run_all(force: bool = False) -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    airports(force)
    t100(force)
    p12(force)
    t100_intl(force)
    db1b(force)
    write_manifest()
