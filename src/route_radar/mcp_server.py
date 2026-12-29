"""Route Radar as an MCP server (Model Context Protocol), for Claude Code, Claude Desktop or any MCP client.

The same six read-only tools as the n8n layer (n8n/code/route_radar_tool.js), answered from the published
site data: the local site/data folder when it exists, otherwise the live site. tests/test_mcp_server.py
runs the n8n JavaScript and this module on the same files and requires identical answers.

    uv run --extra mcp route-radar-mcp            # stdio
    claude mcp add route-radar -- uv run --directory /path/to/route-radar --extra mcp route-radar-mcp
"""
from __future__ import annotations

import json
import os
import urllib.request
from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import SITE_DATA

Json = dict[str, Any]
BASE = "https://ankitmishra01.github.io/route-radar/data/"
SOURCE = "Route Radar, ankitmishra01.github.io/route-radar"
BRANDS = {"AA": "American Airlines", "DL": "Delta Air Lines", "UA": "United Airlines", "WN": "Southwest Airlines",
          "AS": "Alaska Airlines", "B6": "JetBlue", "NK": "Spirit Airlines", "F9": "Frontier Airlines",
          "G4": "Allegiant Air", "HA": "Hawaiian Airlines", "SY": "Sun Country Airlines", "MX": "Breeze Airways",
          "XP": "Avelo Airlines"}
TOOLS = ("best_new_routes", "us_launch_ideas", "us_route_actions", "canada_us_ideas", "forecast_record", "data_freshness")


def loader(root: Path | str | None = None) -> Callable[[str], Any]:
    """Reads published JSON from a folder, or over HTTP when root is a URL (default: local data, else live)."""
    root = root or os.environ.get("ROUTE_RADAR_DATA") or (SITE_DATA if (SITE_DATA / "meta.json").exists() else BASE)

    @lru_cache(maxsize=32)
    def get(path: str) -> Any:
        if str(root).startswith("http"):
            with urllib.request.urlopen(str(root).rstrip("/") + "/" + path, timeout=30) as r:
                return json.load(r)
        return json.loads((Path(root) / path).read_text())

    return get


def _pct(x: float | None) -> float | None:
    # matches JS Math.round(x * 1000) / 10 (round half up, not Python's half-to-even)
    import math

    return None if x is None else math.floor(x * 1000 + 0.5) / 10


def query(tool: str, get: Callable[[str], Any], airline: str = "", airport: str = "", region: str = "") -> Json:
    """One read-only query over the published data. Mirrors n8n/code/route_radar_tool.js line for line."""
    tool = (tool or "").strip()
    norm = lambda s: str(s or "").strip().lower()
    airline, region = norm(airline), norm(region)
    airport = str(airport or "").strip().upper()
    brand_match = lambda code: not airline or norm(code) == airline or airline in norm(BRANDS.get(code))
    touches = lambda a, b: not airport or a == airport or b == airport
    out: Json
    if tool == "best_new_routes":
        ideas = get("global/ideas.json")
        regs = [r for r in ideas["regions"] if not region or region in norm(r["name"]) or norm(r["key"]) == region]
        out = {"what": "Likeliest new nonstop routes nobody flies today, by region",
               "columns": {"travellers_a_year": "estimated travellers a year if a regular nonstop ran",
                           "chance_pct": "share of comparable airport pairs that have a nonstop",
                           "miles": "great-circle distance"},
               "regions_available": [r["name"] for r in ideas["regions"]],
               "results": [{"region": r["name"], "routes": [
                   {"route": f"{x[0]}-{x[1]}", "travellers_a_year": x[2], "chance_pct": _pct(x[3]), "miles": x[4]}
                   for x in [x for x in r["rows"] if touches(x[0], x[1])][:10]]} for r in regs]}
    elif tool == "us_launch_ideas":
        n = get("national.json")
        c = {k: i for i, k in enumerate(n["launch_cols"])}
        rows = [r for r in n["launch"] if brand_match(r[c["brand"]]) and touches(r[c["a"]], r[c["b"]])][:10]
        out = {"what": "US airline routes the model says an airline is most likely to launch (live window Oct 2025-Sep 2026)",
               "columns": {"launch_chance_pct": "model chance the airline starts the route within two years",
                           "profit_chance_pct": "chance the route makes money at its likely schedule",
                           "fare": "average one-way fare, USD", "weekly": "round trips a week assumed", "miles": "distance"},
               "results": [{"airline": BRANDS.get(r[c["brand"]], r[c["brand"]]), "route": f"{r[c['a']]}-{r[c['b']]}",
                            "launch_chance_pct": _pct(r[c["prob"]]), "profit_chance_pct": _pct(r[c["p_profit"]]),
                            "fare": r[c["fare"]], "weekly": r[c["weekly"]], "miles": r[c["dist"]]} for r in rows]}
    elif tool == "us_route_actions":
        n = get("national.json")
        c = {k: i for i, k in enumerate(n["action_cols"])}
        rows = [r for r in n["actions"] if brand_match(r[c["brand"]]) and touches(r[c["a"]], r[c["b"]])]
        counts: dict[str, int] = {}
        for r in rows:
            counts[r[c["action"]]] = counts.get(r[c["action"]], 0) + 1
        out = {"what": "What the model would do with routes US airlines fly today (keep, grow, reprice, cut ...)",
               "counts_by_action": counts,
               "results": [{"airline": BRANDS.get(r[c["brand"]], r[c["brand"]]), "route": f"{r[c['a']]}-{r[c['b']]}",
                            "action": r[c["action"]], "load_factor_pct": _pct(r[c["lf"]]),
                            "break_even_load_factor_pct": _pct(r[c["be_lf"]]), "passengers": r[c["pax"]]} for r in rows[:10]]}
    elif tool == "canada_us_ideas":
        t = get("transborder.json")
        c = {k: i for i, k in enumerate(t["picks"]["cols"])}
        rows = [r for r in t["picks"]["rows"]
                if (not airline or airline in norm(r[c["best"]])) and touches(r[c["us"]], r[c["ca"]])][:10]
        out = {"what": "Canada-US routes nobody flies nonstop today, likeliest first",
               "columns": {"chance_pct": "model chance the route gets a nonstop", "best_airline": "airline best placed to fly it",
                           "last_flown_passengers_a_year": "passengers when it last had a nonstop, if ever", "miles": "distance"},
               "results": [{"route": f"{r[c['us']]}-{r[c['ca']]}", "cities": r[c["city_pair"]], "chance_pct": _pct(r[c["p"]]),
                            "best_airline": r[c["best"]], "last_flown_passengers_a_year": r[c["hist_pax"]],
                            "miles": r[c["dist"]]} for r in rows]}
    elif tool == "forecast_record":
        led, gled = get("ledger/index.json"), get("ledger/global-index.json")
        out = {"what": "Frozen, public forecast lists and how they are scoring (lists are never edited after release)",
               "us_and_canada": [{"file": b["file"], "data_through": b.get("data_through_label"), "published": b.get("published"),
                                  "rule": b.get("rule"), "months_of_new_data": b.get("months_of_new_data"),
                                  "us_picks": len(b.get("us") or []), "us_hits": b.get("hits_us"),
                                  "canada_hits": b.get("hits_canada")} for b in led["books"]],
               "world": [{"file": b["file"], "published": b.get("published"), "rule": b.get("rule"), "picks": b.get("n"),
                          "withdrawn": b.get("n_withdrawn"), "hits": b.get("hits"), "still_pending": b.get("pending"),
                          "sources_behind": b.get("sources_behind")} for b in gled["books"]]}
    elif tool == "data_freshness":
        m, ch = get("meta.json"), get("checks.json")
        out = {"what": "How current the data is and whether the last refresh passed its checks",
               "generated": m["generated"], "live_window": m["windows"]["live"],
               **({"source_windows": m["global"]["windows"]} if (m.get("global") or {}).get("windows") else {}),
               "checks": {"total": ch.get("n"), "pass": ch.get("pass"), "info": ch.get("info"), "failing": ch.get("check")}}
    else:
        out = {"error": f'unknown tool "{tool}"', "tools": list(TOOLS)}
    return {"source": SOURCE, **out}


def main() -> None:
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as e:  # pragma: no cover - optional dependency
        raise SystemExit("install the MCP extra: uv sync --extra mcp") from e
    get = loader()
    app = MCPServer("route-radar")

    @app.tool()
    def best_new_routes(region: str = "", airport: str = "") -> Json:
        """Likeliest new nonstop routes nobody flies today, worldwide, by region (Africa, South Asia, Middle East,
        East Asia, Europe, Latin America, North America, Oceania). Optional region name and airport IATA code."""
        return query("best_new_routes", get, region=region, airport=airport)

    @app.tool()
    def us_launch_ideas(airline: str = "", airport: str = "") -> Json:
        """Routes a US airline is most likely to launch next, with launch and profit chances. Optional airline
        (name or code, e.g. 'Breeze' or 'MX') and airport IATA code."""
        return query("us_launch_ideas", get, airline=airline, airport=airport)

    @app.tool()
    def us_route_actions(airline: str = "", airport: str = "") -> Json:
        """What the model would do with routes US airlines fly today (keep, grow, reprice, cut). Optional airline
        and airport IATA code."""
        return query("us_route_actions", get, airline=airline, airport=airport)

    @app.tool()
    def canada_us_ideas(airline: str = "", airport: str = "") -> Json:
        """Canada-US routes with no nonstop today, likeliest first, with the airline best placed to fly them.
        Optional airline (e.g. 'Air Canada', 'Porter') and airport IATA code (e.g. YUL for Montreal)."""
        return query("canada_us_ideas", get, airline=airline, airport=airport)

    @app.tool()
    def forecast_record() -> Json:
        """The frozen, public forecast lists and how many picks have come true so far."""
        return query("forecast_record", get)

    @app.tool()
    def data_freshness() -> Json:
        """How current the data is (latest months per source) and whether the last refresh passed its checks."""
        return query("data_freshness", get)

    app.run()


if __name__ == "__main__":
    main()
