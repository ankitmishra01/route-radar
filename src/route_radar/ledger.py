"""Prediction tracker: dated, frozen picks, scored as new data arrives.

Every time the data reaches a new month, the top picks are written to
site/data/ledger/<data-through YYYY-MM>.json and never rewritten (an existing file is left
alone; verify checks it matches git). A pick found to be impossible after publishing is
marked "withdrawn" (with the date and reason) in <name>.withdrawn.json beside it, and is not counted; it is never deleted, and the
frozen file itself is never edited, so it keeps the SHA-256 in its GitHub release (site/data/ledger/hashes.json). Each export then scores every frozen pick against
the months that came after it, with the same "regular" rule as the backtest: at least
REG_MONTHLY_DEPS departures a month for at least REG_MIN_MONTHS months.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import duckdb

from .config import REG_MIN_MONTHS, REG_MONTHLY_DEPS

N_PICKS = 20  # Canada–US picks
PER_AIRLINE = 2  # US picks per airline

Json = dict[str, Any]


def _scalar(con: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = con.execute(sql).fetchone()
    assert row is not None
    return int(row[0])


def _withdrawn(f: Path, s: Json) -> list[Json]:
    """Withdrawals for a frozen list: any inside the file (the 2026-09 list, released with them) plus
    the side file <name>.withdrawn.json, which only ever gains entries."""
    side = f.with_name(f.stem + ".withdrawn.json")
    out: list[Json] = s.get("withdrawn", []) + (json.loads(side.read_text())["withdrawn"] if side.exists() else [])
    return out


def _ym_label(ym: int) -> str:
    return dt.date(ym // 100, ym % 100, 1).strftime("%b %Y")


def _snapshot(con: duckdb.DuckDBPyConnection, national: Json, tb: Json, through: int) -> Json:
    cols = national["launch_cols"]
    rows = [dict(zip(cols, r)) for r in national["launch"]]
    rows.sort(key=lambda r: (-r["prob"], r["brand"], r["a"], r["b"]))
    # each airline's two most likely launches, so no single airline fills the list
    us: list[Json] = []
    per: dict[str, int] = {}
    for r in rows:
        if per.get(r["brand"], 0) < PER_AIRLINE:
            per[r["brand"]] = per.get(r["brand"], 0) + 1
            us.append({"brand": r["brand"], "a": r["a"], "b": r["b"], "prob": r["prob"], "p_profit": r["p_profit"]})
    ca = [{"us": r[0], "ca": r[1], "p": r[2]} for r in tb["picks"]["rows"][:N_PICKS]]  # rows: us, ca, p, ...
    return {"data_through": through, "data_through_label": _ym_label(through),
            "published": dt.date.today().isoformat(), "rule": f"at least {REG_MONTHLY_DEPS} departures a month "
            f"for at least {REG_MIN_MONTHS} months after {_ym_label(through)}", "us": us, "canada": ca}


def _launched(con: duckdb.DuckDBPyConnection, table: str, key_a: str, key_b: str, a: str, b: str, after: int,
              brand: str | None = None) -> int | None:
    """First month of a regular service started after `after`, or None."""
    where = f"{key_a} = ? AND {key_b} = ? AND ym > ?" + (" AND brand = ?" if brand else "")
    args = [a, b, after] + ([brand] if brand else [])
    months = con.execute(f"SELECT ym FROM (SELECT ym, sum(deps) d FROM {table} WHERE {where} GROUP BY ym) "
                         f"WHERE d >= ? ORDER BY ym", args + [REG_MONTHLY_DEPS]).fetchall()
    return int(months[REG_MIN_MONTHS - 1][0]) if len(months) >= REG_MIN_MONTHS else None


def run(con: duckdb.DuckDBPyConnection, site_data: Path, national: Json, tb: Json) -> Json:
    led = site_data / "ledger"
    led.mkdir(parents=True, exist_ok=True)
    through = _scalar(con, "SELECT max(ym) FROM monthly")
    path = led / f"{through // 100}-{through % 100:02d}.json"
    if not path.exists():  # frozen once written
        path.write_text(json.dumps(_snapshot(con, national, tb, through), indent=1))
    latest = _scalar(con, "SELECT max(ym) FROM monthly")
    books = []
    for f in sorted(led.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9].json")):
        s = json.loads(f.read_text())
        t = s["data_through"]
        us = []
        for p in s["us"]:
            a, b = sorted([p["a"], p["b"]])
            by_brand = _launched(con, "monthly", "a", "b", a, b, t, p["brand"])
            by_any = by_brand or _launched(con, "monthly", "a", "b", a, b, t)
            us.append({**p, "launched": by_brand, "launched_any": by_any})
        # picks withdrawn after publishing stay in the file, marked, and are not counted
        wd = {(w["us"], w["ca"]): w for w in _withdrawn(f, s)}
        ca = [{**p, "launched": _launched(con, "transborder_monthly", "us", "ca", p["us"], p["ca"], t),
               **({"withdrawn": wd[(p["us"], p["ca"])]} if (p["us"], p["ca"]) in wd else {})}
              for p in s["canada"]]
        months_after = (latest // 100 - t // 100) * 12 + latest % 100 - t % 100
        books.append({"file": f.name, "data_through": t, "data_through_label": s["data_through_label"],
                      "published": s["published"], "rule": s["rule"], "months_of_new_data": months_after,
                      "us": us, "canada": ca,
                      "hits_us": sum(1 for p in us if p["launched"]),
                      "hits_canada": sum(1 for p in ca if p["launched"] and "withdrawn" not in p),
                      "n_withdrawn": sum(1 for p in ca if "withdrawn" in p)})
    index = {"latest_data": latest, "latest_data_label": _ym_label(latest), "books": books[::-1]}
    (site_data / "ledger" / "index.json").write_text(json.dumps(index, separators=(",", ":")))
    return index


GLOBAL_PER_REGION = 5  # top picks frozen per world region
GLOBAL_MIN_PAX = 10_000  # same "regular route" bar the region lists use


def run_global(site_data: Path) -> Json:
    """Freeze each region's top picks from global/ideas.json once per data year, and score them.

    A pick comes true when a later year of published passenger counts (observed.json) shows the
    pair at GLOBAL_MIN_PAX or more. Until a source publishes a year after the frozen one, the
    book is pending. Like the US lists, a written file is never rewritten.
    """
    led = site_data / "ledger"
    led.mkdir(parents=True, exist_ok=True)
    ideas = json.loads((site_data / "global" / "ideas.json").read_text())
    obs = json.loads((site_data / "global" / "observed.json").read_text())
    year = ideas["year"]
    path = led / f"global-{year}.json"
    # A new world list is frozen only on purpose (FREEZE_WORLD_LIST=1), not whenever the data year moves.
    import os
    if not path.exists() and os.environ.get("FREEZE_WORLD_LIST") == "1":
        path.write_text(json.dumps({
            "data_year": year, "published": dt.date.today().isoformat(),
            "rule": f"a covering source counts at least {GLOBAL_MIN_PAX:,} passengers a year on the pair, "
                    f"in a year after {year}",
            "regions": [{"key": r["key"], "name": r["name"],
                         "picks": [{"a": a, "b": b, "pax_est": pax, "p": p}
                                   for a, b, pax, p, _, *_r in r["rows"][:GLOBAL_PER_REGION]]}
                        for r in ideas["regions"]]}, indent=1))
    ci = {c: i for i, c in enumerate(obs["cols"])}
    win = obs.get("windows", {})

    def _start_year(src: str) -> int:  # the first calendar year in a source's window
        w = win.get(src)
        if not w:
            return int(obs["year"])
        return int(min(v["start"] for v in w.values() if v) // 100 if "start" not in w else w["start"] // 100)

    rows = [(tuple(sorted((r[ci["a"]], r[ci["b"]]))), r[ci["pax"]], _start_year(r[ci["src"]])) for r in obs["rows"]]
    books = []
    for f in sorted(led.glob("global-[0-9][0-9][0-9][0-9].json")):
        s = json.loads(f.read_text())
        # a count is "in a year after" the base year only when its whole window is: Eurostat's 2024 or
        # a window starting in 2024 cannot score a 2024 list
        seen = {k: v for k, v, y0 in rows if y0 > s["data_year"]}
        # final scoring waits until every source has a window after the base year (Eurostat lags);
        # until then a pick counted at the threshold in a newer window is already a hit
        behind = sorted(k for k in win if _start_year(k) <= s["data_year"])
        pending = bool(behind) or not seen
        # picks found after publishing to fly already are marked, kept and not counted
        wd = {tuple(sorted((w["a"], w["b"]))): w for w in _withdrawn(f, s)}
        regions = [{**r, "picks": [{**p, "pax_seen": seen.get(tuple(sorted((p["a"], p["b"])))),
                                    **({"withdrawn": wd[tuple(sorted((p["a"], p["b"])))]} if tuple(sorted((p["a"], p["b"]))) in wd else {})}
                                   for p in r["picks"]]} for r in s["regions"]]
        live = [p for r in regions for p in r["picks"] if "withdrawn" not in p]
        n_wd = len({tuple(sorted((p["a"], p["b"]))) for r in regions for p in r["picks"] if "withdrawn" in p})
        n = len({tuple(sorted((p["a"], p["b"]))) for p in live})
        hits = len({tuple(sorted((p["a"], p["b"]))) for p in live if (p["pax_seen"] or 0) >= GLOBAL_MIN_PAX})
        books.append({"file": f.name, "data_year": s["data_year"], "published": s["published"], "rule": s["rule"],
                      "observed_year": obs["year"], "pending": pending, "sources_behind": behind, "n": n, "n_withdrawn": n_wd, "hits": hits,
                      "withdrawn": _withdrawn(f, s), "regions": regions})
    index = {"books": books[::-1]}
    (led / "global-index.json").write_text(json.dumps(index, separators=(",", ":")))
    return index
