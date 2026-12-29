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

import datetime as dt
import json
import re
import subprocess
import time
from pathlib import Path

import duckdb
import pandas as pd
import requests

from .config import DATA_LAST_YEAR, DB1B_QUARTERS, PROCESSED, RAW, ROOT, T100_YEARS

UA = {"User-Agent": "route-radar/0.1 (open research project)"}
TRANSTATS = "https://www.transtats.bts.gov/DL_SelectFields.aspx?gnoyr_VQ={code}&QO_fu146_anzr=Nv4%20Pn44vr45"
PREZIP = "https://transtats.bts.gov/PREZIP/Origin_and_Destination_Survey_DB1BMarket_{y}_{q}.zip"
OURAIRPORTS = "https://davidmegginson.github.io/ourairports-data/airports.csv"

T100_FIELDS = [
    "YEAR", "MONTH", "UNIQUE_CARRIER", "CARRIER_NAME", "CLASS", "ORIGIN", "DEST",
    "ORIGIN_CITY_MARKET_ID", "DEST_CITY_MARKET_ID", "DISTANCE", "AIRCRAFT_TYPE",
    "DEPARTURES_SCHEDULED", "DEPARTURES_PERFORMED", "SEATS", "PASSENGERS", "RAMP_TO_RAMP", "AIR_TIME",
]
INTL_FIELDS = [
    "YEAR", "MONTH", "UNIQUE_CARRIER", "CARRIER_NAME", "CLASS", "ORIGIN", "DEST", "ORIGIN_COUNTRY",
    "ORIGIN_COUNTRY_NAME", "DEST_COUNTRY", "DEST_COUNTRY_NAME", "ORIGIN_CITY_NAME", "DEST_CITY_NAME",
    "DISTANCE", "DEPARTURES_PERFORMED", "SEATS", "PASSENGERS",
]
# Form 41 Schedule P-5.2: aircraft operating expenses and airborne hours by carrier x aircraft
# type, quarterly. TranStats code FMK. Units are checked against P-1.2 in economics (verify check).
P52_FIELDS = [
    "YEAR", "QUARTER", "UNIQUE_CARRIER", "CARRIER_NAME", "REGION", "AIRCRAFT_TYPE", "AIRCRAFT_CONFIG",
    "TOT_AIR_OP_EXPENSES", "TOTAL_AIR_HOURS", "AIR_DAYS_ASSIGN", "TOT_FLY_OPS", "FUEL_FLY_OPS",
    "PILOT_FLY_OPS", "TOT_DIR_MAINT", "FLT_EQUIP_A_EXP",
]
P12_FIELDS = [
    "YEAR", "QUARTER", "UNIQUE_CARRIER", "CARRIER_NAME", "REGION", "OP_REVENUES",
    "TRANS_REV_PAX", "PROP_BAG", "RES_CANCEL_FEES", "MISC_OP_REV", "OP_EXPENSES",
    "TRANS_EXPENSES", "OP_PROFIT_LOSS", "PUB_SVC_REVENUE",
    "FLYING_OPS", "MAINTENANCE", "PAX_SERVICE", "AIRCFT_SERVICES", "PROMOTION_SALES",
    "GENERAL_SERVICES", "GENERAL_ADMIN", "DEPREC_AMORT",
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
                m = re.search(rf'name="{name}"[^>]*value="([^"]*)"', html)  # noqa: B023 - used in this iteration
                return m.group(1) if m else ""

            data = {
                "__EVENTTARGET": "", "__EVENTARGUMENT": "", "__LASTFOCUS": "",
                "__VIEWSTATE": hidden("__VIEWSTATE"),
                "__VIEWSTATEGENERATOR": hidden("__VIEWSTATEGENERATOR"),
                "__EVENTVALIDATION": hidden("__EVENTVALIDATION"),
                "cboGeography": "All", "cboYear": str(year), "cboPeriod": "All",
                "btnDownload": "Download",
            }
            data.update(dict.fromkeys(fields, "on"))
            r = s.post(url, data=data, timeout=900)
            if r.status_code == 200 and r.content[:2] == b"PK":
                dest.write_bytes(r.content)
                return dest
            raise RuntimeError(f"HTTP {r.status_code}, {r.headers.get('content-type')}")
        except Exception as e:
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
                raise OSError(f"got {part.stat().st_size} of {expected} bytes")
            part.replace(dest)
            return
        except Exception as e:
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


def _has_cols(parquet: Path, cols: list[str]) -> bool:
    have = set(duckdb.execute(f"DESCRIBE SELECT * FROM '{parquet}'").df().column_name)
    return set(cols) <= have


def _form41(code: str, name: str, fields: list[str], years: range, force: bool) -> None:
    """One parquet per Form 41 schedule, all years; rebuilt when a year is missing."""
    out = PROCESSED / f"{name}.parquet"
    if out.exists() and not force:
        have = {r[0] for r in duckdb.execute(f"SELECT DISTINCT CAST(YEAR AS INT) FROM '{out}'").fetchall()}
        if set(years) <= have and _has_cols(out, fields):
            return
    (RAW / name).mkdir(parents=True, exist_ok=True)
    parts = []
    for y in years:
        z = RAW / name / f"{name}_{y}.zip"
        part = PROCESSED / f"_{name}_{y}.parquet"
        if z.exists() and not force:
            try:
                _zip_csv_to_parquet(z, part, ", ".join(fields))
                parts.append(part)
                continue
            except duckdb.BinderException:  # cached download lacks a newly added field
                _log(f"{name} {y}: cached file lacks new fields, downloading again")
        _log(f"{name} {y}: downloading")
        _transtats(code, y, fields, z)
        _zip_csv_to_parquet(z, part, ", ".join(fields))
        parts.append(part)
    tmp = out.with_suffix(".tmp")
    duckdb.execute(f"COPY (SELECT * FROM read_parquet({[str(p) for p in parts]})) TO '{tmp}' (FORMAT parquet)")
    tmp.replace(out)
    for p in parts:
        p.unlink()
    _log(f"{name}: {duckdb.execute(f'SELECT count(*) FROM {chr(39)}{out}{chr(39)}').fetchone()[0]:,} rows")


def p52(force: bool = False) -> None:
    _form41("FMK", "p52", P52_FIELDS, range(2020, DATA_LAST_YEAR + 1), force)


def eas(force: bool = False) -> None:
    """DOT subsidized Essential Air Service reports (PDF); parsed in economics.eas_table()."""
    from .config import EAS_REPORTS
    (RAW / "eas").mkdir(parents=True, exist_ok=True)
    for k, url in EAS_REPORTS.items():
        dest = RAW / "eas" / f"eas_{k}.pdf"
        if dest.exists() and not force:
            continue
        _download(url, dest, f"EAS report {k}")
    _eas_parse()


def _eas_parse() -> None:
    """Rows of the DOT tables -> eas.parquet (airport code, hubs, carrier, annual subsidy).
    A row is a contract line: it has a '$' subsidy and a 3-character airport code."""
    import pandas as pd
    import pdfplumber
    rows = []
    for pdf_path in sorted((RAW / "eas").glob("eas_*.pdf")):
        with pdfplumber.open(pdf_path) as pdf:
            for page in pdf.pages:
                for table in page.extract_tables():
                    for r in table:
                        cells = [(c or "").replace("\n", " ").strip() for c in r]
                        money = [i for i, c in enumerate(cells) if c.startswith("$")]
                        if not money:
                            continue
                        i = money[0]
                        code = next((c for c in reversed(cells) if c), "")
                        if len(code) != 3:
                            continue
                        rest = cells[i + 1:]
                        # carrier, docket, start, end, rate order, hubs, aircraft, seats, [RTs/wk], code
                        rows.append({
                            "source": pdf_path.stem, "state": cells[i - 2], "community": cells[i - 1],
                            "subsidy": float(re.sub(r"[^0-9.]", "", cells[i])), "carrier": rest[0],
                            "docket": rest[1], "start": rest[2], "end": rest[3], "hubs": rest[5],
                            "aircraft": rest[6], "seats": rest[7], "iata": code.upper(),
                        })
    df = pd.DataFrame(rows)
    if df.empty:
        raise RuntimeError("EAS reports parsed to zero rows: layout changed")
    df.to_parquet(PROCESSED / "eas.parquet", index=False)
    _log(f"EAS: {len(df)} contract lines, ${df.subsidy.sum() / 1e6:,.0f}M a year, {df.iata.nunique()} airports")


def t100(force: bool = False) -> None:
    (RAW / "t100").mkdir(parents=True, exist_ok=True)
    for y in T100_YEARS:
        out = PROCESSED / f"t100_{y}.parquet"
        stale = out.exists() and not _has_cols(out, T100_FIELDS)
        if out.exists() and not force and not stale:
            continue
        z = RAW / "t100" / f"t100_{y}.zip"
        if not z.exists() or force or stale:
            _log(f"T-100 {y}: downloading")
            _transtats("FIM", y, T100_FIELDS, z)
        n = _zip_csv_to_parquet(z, out, ", ".join(T100_FIELDS))
        _log(f"T-100 {y}: {n:,} rows")


def t100_intl(force: bool = False) -> None:
    """T-100 International Segment, all carriers (US and foreign) touching the US."""
    (RAW / "t100_intl").mkdir(parents=True, exist_ok=True)
    # 2018 on: Canada–US history for the transborder launch backtest (2018 = the last year
    # Statistics Canada published city-pair journeys)
    for y in range(2018, DATA_LAST_YEAR + 1):
        out = PROCESSED / f"intl_{y}.parquet"
        if out.exists() and not force:
            continue
        z = RAW / "t100_intl" / f"intl_{y}.zip"
        if not z.exists() or force:
            _log(f"T-100 International {y}: downloading")
            _transtats("FJE", y, INTL_FIELDS, z)
        n = _zip_csv_to_parquet(z, out, ", ".join(INTL_FIELDS))
        _log(f"T-100 International {y}: {n:,} rows")


STATCAN_CITY_PAIRS = "https://www150.statcan.gc.ca/n1/tbl/csv/23100256-eng.zip"


def statcan_transborder(force: bool = False) -> None:
    """Statistics Canada table 23-10-0256-01: Canada–US air journeys by city pair (outbound plus
    inbound passengers, pairs over 4,000 a year). Published 1997–2018 only, so it is used as a
    labelled pre-COVID reference, never as current demand."""
    out = PROCESSED / "statcan_transborder.parquet"
    if out.exists() and not force:
        return
    (RAW / "statcan").mkdir(parents=True, exist_ok=True)
    z = RAW / "statcan" / "23100256.zip"
    if not z.exists() or force:
        _log("Statistics Canada 23-10-0256: downloading")
        r = requests.get(STATCAN_CITY_PAIRS, timeout=120)
        r.raise_for_status()
        z.write_bytes(r.content)
    import zipfile
    with zipfile.ZipFile(z) as zf, zf.open("23100256.csv") as f:
        df = pd.read_csv(f, encoding="utf-8-sig")
    df = df[df.Estimates.str.startswith("Number") & df.VALUE.notna() & (df.GEO != "Other cities")]
    pair = df.GEO.str.split(" - ", n=1, expand=True)
    out_df = pd.DataFrame({"year": df.REF_DATE.astype(int), "us_city": pair[0], "ca_city": pair[1],
                           "journeys": df.VALUE.astype(float)})
    out_df.to_parquet(out, index=False)
    _log(f"Statistics Canada 23-10-0256: {len(out_df):,} city-pair years, {out_df.year.min()}–{out_df.year.max()}")


STATCAN_AIRPORTS = "https://www150.statcan.gc.ca/n1/tbl/csv/23100253-eng.zip"


def statcan_airports(force: bool = False) -> None:
    """Statistics Canada table 23-10-0253-01: passengers enplaned and deplaned at each Canadian
    airport by sector (domestic, transborder = US, other international), annual. The only
    current public traffic figure for flights within Canada or to countries other than the US."""
    out = PROCESSED / "statcan_airports.parquet"
    if out.exists() and not force:
        return
    (RAW / "statcan").mkdir(parents=True, exist_ok=True)
    z = RAW / "statcan" / "23100253.zip"
    if not z.exists() or force:
        _log("Statistics Canada 23-10-0253: downloading")
        r = requests.get(STATCAN_AIRPORTS, timeout=120)
        r.raise_for_status()
        z.write_bytes(r.content)
    import zipfile
    with zipfile.ZipFile(z) as zf, zf.open("23100253.csv") as f:
        df = pd.read_csv(f, encoding="utf-8-sig")
    keep = {"Domestic sector": "domestic", "Transborder sector": "transborder",
            "Other International sector": "international", "Passenger flights": "flights",
            "Total, passengers enplaned and deplaned": "total"}
    df = df[df["Air passenger traffic"].isin(keep) & df.GEO.str.contains(",")]  # airport rows are "Name, Province"
    w = df.pivot_table(index=["REF_DATE", "GEO"], columns="Air passenger traffic", values="VALUE", aggfunc="first")
    w = w.rename(columns=keep).reset_index().rename(columns={"REF_DATE": "year", "GEO": "geo"})
    w.columns.name = None
    w.to_parquet(out, index=False)
    _log(f"Statistics Canada 23-10-0253: {w.geo.nunique():,} airports, {w.year.min()}–{w.year.max()}")


def p12(force: bool = False) -> None:
    _form41("FMI", "p12", P12_FIELDS, range(2020, DATA_LAST_YEAR + 1), force)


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


def _sha256(path: Path, chunk: int = 1 << 20) -> str:
    import hashlib

    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(chunk):
            h.update(block)
    return h.hexdigest()


def write_manifest() -> dict:
    """Lineage record for every processed input: rows, bytes, SHA-256 and modification time, plus one
    fingerprint over all of them. The build stamps the fingerprint into meta, so any published number
    can be tied to the exact input files it came from."""
    import hashlib

    con = duckdb.connect()
    files = {}
    for p in sorted(PROCESSED.glob("*.parquet")):
        st = p.stat()
        files[p.name] = {"rows": con.execute("SELECT count(*) FROM read_parquet(?)", [str(p)]).fetchone()[0], "bytes": st.st_size,
                         "sha256": _sha256(p),
                         "modified": dt.datetime.fromtimestamp(st.st_mtime, dt.UTC).isoformat(timespec="seconds")}
    fp = hashlib.sha256("".join(f"{k}:{v['sha256']}\n" for k, v in files.items()).encode()).hexdigest()
    manifest = {"fingerprint": fp, "n_files": len(files), "files": files}
    (PROCESSED / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return manifest


def cpi_airfare(force: bool = False) -> None:
    """BLS CPI-U Airline fares (CUUR0000SETG01, not seasonally adjusted), monthly. Used to move
    DB1B fares, which lag about a year, to the price level of the traffic window."""
    import pandas as pd
    out = PROCESSED / "cpi_airfare.parquet"
    if out.exists() and not force:
        return
    rows = []
    # The keyless v1 API returns the latest 3 years whatever range is asked for; that covers the
    # live window's ticket quarters and traffic months, the only place the index is used.
    for _ in range(1):
        url = "https://api.bls.gov/publicAPI/v1/timeseries/data/CUUR0000SETG01"
        d = requests.get(url, timeout=60, headers={"User-Agent": "route-radar (open research)"}).json()
        if d.get("status") != "REQUEST_SUCCEEDED":
            raise RuntimeError(f"BLS CPI: {d.get('message')}")
        for r in d["Results"]["series"][0]["data"]:
            if r["period"].startswith("M") and r["period"] != "M13" and r["value"] not in ("-", ""):
                rows.append({"ym": int(r["year"]) * 100 + int(r["period"][1:]), "cpi": float(r["value"])})
    df = pd.DataFrame(rows).drop_duplicates("ym").sort_values("ym")
    # BLS publishes "-" for months it did not collect (October 2025, federal shutdown):
    # fill them by linear interpolation in time and flag them
    full = pd.DataFrame({"ym": [y * 100 + m for y in range(df.ym.min() // 100, df.ym.max() // 100 + 1)
                                for m in range(1, 13) if df.ym.min() <= y * 100 + m <= df.ym.max()]})
    df = full.merge(df, on="ym", how="left")
    df["interpolated"] = df.cpi.isna()
    df["cpi"] = df.cpi.interpolate()
    df.to_parquet(out, index=False)
    _log(f"CPI airline fares: {len(df)} months, {df.ym.min()}–{df.ym.max()}; "
         f"interpolated: {df[df.interpolated].ym.tolist()}")


def refresh_latest() -> None:
    """Drop the newest year of each BTS source so run_all downloads it again (BTS adds a month
    of T-100 each month and revises recent months); the EAS reports are fetched again too.
    Older years stay cached."""
    from .config import T100_YEARS
    y = max(T100_YEARS)
    for pat in (f"t100/*{y}*", f"t100_intl/*{y}*", f"p12/*{y}*", f"p52/*{y}*", "eas/*.pdf"):
        for f in RAW.glob(pat):
            _log(f"refresh: dropping {f.relative_to(RAW)}")
            f.unlink()
    # monthly StatCan visitor counts move every month; Eurostat adds and revises months; airport
    # timetables (Wikipedia destination tables) change every season
    for f in (RAW / "statcan" / "frontier_air_12m.parquet", RAW / "statcan" / "24100081.csv",
              *RAW.glob("eurostat/avia_par_*.tsv.gz"), RAW / "wiki" / "routes.json", RAW / "wiki" / "pages.json.gz"):
        if f.exists():
            f.unlink()
    for f in [PROCESSED / "cpi_airfare.parquet", *PROCESSED.glob(f"t100_{y}.parquet"), *PROCESSED.glob(f"intl_{y}.parquet"),
              PROCESSED / "p12.parquet", PROCESSED / "p52.parquet"]:
        if f.exists():
            f.unlink()


def refresh_world() -> dict:
    """Every six months (January and July): download each non-US source again so the world layer
    moves to its latest 12 months. A source that fails keeps its previous files and the run goes
    on; verify's freshness check then fails if any window is too old, so nothing stale publishes
    unnoticed. Returns {source: "ok" | error text}."""
    from .sources import anac, bitre, dgca, taiwan_caa, uk_caa
    out = {}
    for name, fn in (("UK CAA monthly tables", lambda: uk_caa.fetch_months(force=True)),
                     ("UK CAA annual tables", lambda: uk_caa.fetch(force=True)),
                     ("Brazil ANAC", lambda: anac.fetch(force=True)),
                     ("Australia BITRE", lambda: bitre.fetch(force=True)),
                     ("India DGCA", lambda: dgca.fetch()),  # always refetches the last two years
                     ("Taiwan CAA", lambda: taiwan_caa.fetch(force=True))):
        _log(f"world refresh: {name}")
        try:
            fn()
            out[name] = "ok"
        except Exception as e:  # keep the old files; verify judges freshness
            out[name] = f"failed: {e}"[:300]
            _log(f"world refresh: {name} failed: {e}")
    (RAW / "world_refresh.json").write_text(__import__("json").dumps(
        {"date": __import__("datetime").date.today().isoformat(), "sources": out}, indent=1))
    return out


def run_all(force: bool = False) -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    airports(force)
    t100(force)
    p12(force)
    p52(force)
    eas(force)
    cpi_airfare(force)
    t100_intl(force)
    statcan_transborder(force)
    statcan_airports(force)
    db1b(force)
    global_sources(force)
    write_manifest()


def global_sources(force: bool = False) -> None:
    """Inputs of the global layer: Eurostat and UK CAA route traffic, StatCan travel tables,
    GeoNames, World Bank, Maddison, Wikidata, OurAirports countries."""
    from . import features_global
    from .sources import anac, bitre, dgca, eurostat, statcan_travel, taiwan_caa, uk_caa
    c = RAW / "ourairports" / "countries.csv"
    if force or not c.exists():
        c.write_bytes(requests.get("https://davidmegginson.github.io/ourairports-data/countries.csv", timeout=120).content)
    for name, fn in (("eurostat", eurostat.fetch), ("uk_caa", uk_caa.fetch), ("statcan_travel", statcan_travel.fetch),
                     ("features", features_global.fetch), ("anac", anac.fetch), ("bitre", bitre.fetch),
                     ("dgca", dgca.fetch), ("taiwan_caa", taiwan_caa.fetch), ("uk_caa monthly", uk_caa.fetch_months)):
        _log(f"global: {name}")
        fn(force)
    import json as _json

    from .sources import wiki_routes
    ga = ROOT / "site" / "data" / "global" / "airports.json"
    if ga.exists():
        _log("global: wiki_routes")
        wiki_routes.fetch([r[0] for r in _json.loads(ga.read_text())["rows"]], force)
