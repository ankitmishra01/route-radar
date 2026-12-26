"""Prediction tracker: dated, frozen picks, scored as new data arrives.

Every time the data reaches a new month, the top picks are written to
site/data/ledger/<data-through YYYY-MM>.json and never rewritten (an existing file is left
alone; verify checks it matches git). A pick found to be impossible after publishing is
marked "withdrawn" in the file, with the date and reason, and is not counted; it is never deleted. Each export then scores every frozen pick against
the months that came after it, with the same "regular" rule as the backtest: at least
REG_MONTHLY_DEPS departures a month for at least REG_MIN_MONTHS months.
"""
from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

import duckdb

from .config import REG_MIN_MONTHS, REG_MONTHLY_DEPS

N_PICKS = 20  # Canada–US picks
PER_AIRLINE = 2  # US picks per airline


def _ym_label(ym: int) -> str:
    return dt.date(ym // 100, ym % 100, 1).strftime("%b %Y")


def _snapshot(con: duckdb.DuckDBPyConnection, national: dict, tb: dict, through: int) -> dict:
    cols = national["launch_cols"]
    rows = [dict(zip(cols, r)) for r in national["launch"]]
    rows.sort(key=lambda r: (-r["prob"], r["brand"], r["a"], r["b"]))
    # each airline's two most likely launches, so no single airline fills the list
    us, per = [], {}
    for r in rows:
        if per.get(r["brand"], 0) < PER_AIRLINE:
            per[r["brand"]] = per.get(r["brand"], 0) + 1
            us.append({"brand": r["brand"], "a": r["a"], "b": r["b"], "prob": r["prob"], "p_profit": r["p_profit"]})
    ca = [{"us": r[0], "ca": r[1], "p": r[2]} for r in tb["picks"]["rows"][:N_PICKS]]  # rows: us, ca, p, ...
    return {"data_through": through, "data_through_label": _ym_label(through),
            "published": dt.date.today().isoformat(), "rule": f"at least {REG_MONTHLY_DEPS} departures a month "
            f"for at least {REG_MIN_MONTHS} months after {_ym_label(through)}", "us": us, "canada": ca}


def _launched(con, table: str, key_a: str, key_b: str, a: str, b: str, after: int, brand: str | None = None):
    """First month of a regular service started after `after`, or None."""
    where = f"{key_a} = ? AND {key_b} = ? AND ym > ?" + (" AND brand = ?" if brand else "")
    args = [a, b, after] + ([brand] if brand else [])
    months = con.execute(f"SELECT ym FROM (SELECT ym, sum(deps) d FROM {table} WHERE {where} GROUP BY ym) "
                         f"WHERE d >= ? ORDER BY ym", args + [REG_MONTHLY_DEPS]).fetchall()
    return months[REG_MIN_MONTHS - 1][0] if len(months) >= REG_MIN_MONTHS else None


def run(con: duckdb.DuckDBPyConnection, site_data: Path, national: dict, tb: dict) -> dict:
    led = site_data / "ledger"
    led.mkdir(parents=True, exist_ok=True)
    through = con.execute("SELECT max(ym) FROM monthly").fetchone()[0]
    path = led / f"{through // 100}-{through % 100:02d}.json"
    if not path.exists():  # frozen once written
        path.write_text(json.dumps(_snapshot(con, national, tb, through), indent=1))
    latest = con.execute("SELECT max(ym) FROM monthly").fetchone()[0]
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
        wd = {(w["us"], w["ca"]): w for w in s.get("withdrawn", [])}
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
