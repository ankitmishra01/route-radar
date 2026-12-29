"""The Route Radar database: one DuckDB file plus Parquet copies of every table.

Open it from anything:
    python:  duckdb.connect("data/route_radar.duckdb", read_only=True)
    R:       DBI::dbConnect(duckdb::duckdb(), "data/route_radar.duckdb", read_only = TRUE)
    CLI:     duckdb data/route_radar.duckdb
Run `SELECT * FROM data_dictionary` for what each table holds.
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb
import pandas as pd

from .config import ROOT

DB_PATH = ROOT / "data" / "route_radar.duckdb"
PARQUET_DIR = ROOT / "data" / "tables"

DICTIONARY = {
    "airports": "Airports with an IATA code (OurAirports): name, city, region, country, lat/lon.",
    "monthly": "Brand x route x month (T-100): round-trip departures, seats, passengers, seat-miles (asm), "
               "passenger-miles (rpm), distance, share flown by regional partners. Routes are undirected (a < b); "
               "ym = YYYYMM.",
    "route_economics": "Brand x route x 12-month window: traffic, load factor, estimated all-in fare, revenue, "
                       "cost, margin and margin_pct, plus monthly pax/seats/lf/margin (suffix _m01.._m12). "
                       "window_year = year the window ends (Oct year-1 .. Sep year). Estimates calibrated to Form 41.",
    "calibration": "Per brand and window: revenue calibration factor (k_rev), resulting cost per seat-mile "
                   "(casm), reported domestic revenue, public-service revenue and expenses, the P&L quarters, and "
                   "the cost model's parameters: direct flying cost (Form 41 P-5.2 rates x airborne hours), "
                   "overhead per seat flown (ind_seat: landing fees and ground handling scale with aircraft size), per passenger (ind_pax) and per seat-mile (ind_asm), "
                   "brand_factor (direct cost vs the industry size curve), share of hours costed at the "
                   "carrier's own, the type's industry or the curve rate.",
    "route_actions": "Live window, one row per brand x flown route: action (EAS, Cut, Reprice, Trim, Watch, "
                     "Keep; rules in economics.route_action), months flown and losing, break-even load factor, "
                     "cut score, subsidy, beyond_rev (connecting fare revenue the leg feeds to other legs).",
    "eas_contracts": "DOT Essential Air Service subsidized contracts (Nov 2026 reports, AK and Lower 48/HI/PR): "
                     "community, airport code, carrier, hubs, annual subsidy, contract dates.",
    "launch_candidates": "Every unserved pair a brand could plausibly launch, with model features and (for "
                         "historical windows) label = 1 if the brand flew it regularly two years later.",
    "flown_routes": "Every regular route per brand and window with model features; label = 1 if it was gone "
                    "two years later.",
    "launch_recs": "Live recommendations: top 25 routes to launch per brand with probability, reasons, "
                   "estimated passengers/revenue/cost/margin, and best season.",
    "cut_recs": "Live recommendations: top 25 routes most at risk / worth cutting per brand, with probability, "
                "reasons, economics and the months that lose money.",
    "seasonal_trims": "Every live regular route with the months in which it is estimated to lose money.",
    "seasonal_index": "Airport x calendar month passenger index (1.0 = average month, all airlines).",
    "precision_at_k": "Backtest: per brand, how many of the top-k scored launches/cuts actually happened, for "
                      "the model, the baseline and random picks.",
    "live_pairs": "Live demand snapshot per airport pair: annual O&D passengers, city-market O&D, share already "
                  "nonstop, average fare, great-circle miles, gravity-model demand if nonstop (grav_ns).",
    "live_pair_brand": "Live O&D passengers per pair ticketed by each airline (mostly connections today).",
    "live_brand_airports": "Live round-trip departures per airline per airport and share of the airline's total.",
    "live_prev_served": "Airline x pair flown regularly in either of the two previous windows (resumption signal).",
    "backtest_top": "Backtest: each airline's top 50 scored launches/cuts in the test window and whether they "
                    "actually happened two years later (label).",
    "transborder_monthly": "Canada–US (T-100 International, all airlines): operator x US airport x Canadian airport x "
                           "month, credited to the brand that sells the seats (Jazz and Rouge to Air Canada, Encore and "
                           "Swoop to WestJet, US regionals by the DB1B airport map).",
    "transborder_windows": "Canada–US airport pair x 12-month window: passengers, seats, departures, months flown, "
                           "regular = any airline flew it regularly.",
    "transborder_candidates": "Canada–US pairs not flown in a window, with launch-model features and label = 1 if "
                              "any airline flew them regularly two years later.",
    "transborder_launch": "Live Canada–US launch picks: probability, top reasons, best-placed airline.",
    "transborder_routes": "Canada–US pairs flown regularly in the live window, with passengers then and in the "
                          "Oct 2018 – Sep 2019 window.",
    "transborder_route_brand": "Live Canada–US passengers, seats and departures per pair and airline.",
    "transborder_lost": "Canada–US pairs flown regularly in Oct 2018 – Sep 2019 but not today.",
    "transborder_brands": "Canada–US passengers per airline, Oct 2018 – Sep 2019 vs the live window.",
    "transborder_statcan_pairs": "Statistics Canada table 23-10-0256-01 (2018, the last year published): Canada–US "
                                 "journeys per city pair, mapped to every airport pair in the two cities.",
    "meta": "JSON: windows, gravity-model coefficients, passenger-sizing model, logistic model coefficients "
            "(these power the in-browser Route Checker) and backtest metrics.",
}


# One thread: parallel aggregation adds floating-point numbers in a different order on each
# run, so sums differ in the last bit and rounded outputs can change between identical builds.
DETERMINISTIC = {"threads": 1}


def write(meta: dict, **tables: pd.DataFrame) -> Path:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    PARQUET_DIR.mkdir(parents=True, exist_ok=True)
    tmp = DB_PATH.with_suffix(".tmp.duckdb")
    if tmp.exists():
        tmp.unlink()
    con = duckdb.connect(str(tmp))
    for name, df in tables.items():
        df = df.copy().rename(columns={"window": "window_year"})  # WINDOW is reserved in SQL
        for c in df.columns:  # DuckDB cannot store python objects
            if df[c].dtype == object:
                df[c] = df[c].astype("string")
        con.register("_df", df)
        con.execute(f"CREATE TABLE {name} AS SELECT * FROM _df")
        con.unregister("_df")
        con.execute(f"COPY {name} TO '{PARQUET_DIR / (name + '.parquet')}' (FORMAT parquet)")
    con.execute("CREATE TABLE meta AS SELECT ? AS json", [json.dumps(meta, default=float)])
    dd = pd.DataFrame([{"table_name": k, "description": v} for k, v in DICTIONARY.items()])
    con.register("_dd", dd)
    con.execute("CREATE TABLE data_dictionary AS SELECT * FROM _dd")
    con.close()
    tmp.replace(DB_PATH)  # atomic swap: readers never see a half-written database
    return DB_PATH


def connect(read_only: bool = True) -> duckdb.DuckDBPyConnection:
    return duckdb.connect(str(DB_PATH), read_only=read_only, config=DETERMINISTIC)


def update_meta(**fields: object) -> None:
    """Replace keys in the stored meta JSON (used by `route-radar evaluate`)."""
    m = meta()
    m.update(fields)
    with connect(read_only=False) as con:
        con.execute("DELETE FROM meta")
        con.execute("INSERT INTO meta VALUES (?)", [json.dumps(m, default=float)])


def meta() -> dict:
    with connect() as con:
        return json.loads(con.execute("SELECT json FROM meta").fetchone()[0])
