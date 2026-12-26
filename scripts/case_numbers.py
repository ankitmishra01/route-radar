"""Generate docs/teaching_case.md and docs/instructor_notes.md from the database.

Every number in the case is computed here; the markdown templates hold only words and
{placeholders}. Re-run after each build: `uv run python scripts/case_numbers.py`.
Fails if the case route is missing or its facts no longer fit the case's framing.
"""
from __future__ import annotations

import json
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
BRAND, A, B = "B6", "FLL", "MHT"  # JetBlue, Fort Lauderdale - Manchester NH
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def money(x: float) -> str:
    a = abs(x)
    s = f"${a / 1e6:.1f}M" if a >= 1e6 else f"${a / 1e3:,.0f}K" if a >= 1e4 else f"${a:,.0f}"
    return ("−" if x < 0 else "") + s


def pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def main() -> None:
    con = duckdb.connect(str(ROOT / "data/route_radar.duckdb"), read_only=True)
    meta = json.loads(con.execute("SELECT json FROM meta").fetchone()[0])
    r = con.execute(f"""SELECT e.*, a.action, a.breakeven_lf, a.cut_prob, a.months_losing, a.months_flown
        FROM route_economics e JOIN route_actions a USING (brand, a, b)
        WHERE e.window_year = 2026 AND e.brand = '{BRAND}' AND e.a = '{A}' AND e.b = '{B}'""").df()
    if r.empty:
        raise SystemExit(f"case route {BRAND} {A}-{B} not in the live window: pick another case route")
    r = r.iloc[0]
    prev = con.execute(f"""SELECT pax, lf, margin FROM route_economics
        WHERE window_year = 2024 AND regular AND brand = '{BRAND}' AND a = '{A}' AND b = '{B}'""").df()
    brand = con.execute(f"""SELECT count(*) n, sum(margin) / sum(revenue) m, median(lf) lf
        FROM route_economics WHERE window_year = 2026 AND brand = '{BRAND}' AND regular""").df().iloc[0]
    rivals = con.execute(f"""SELECT brand, round(pax) pax, lf FROM route_economics
        WHERE window_year = 2026 AND a = '{A}' AND b = '{B}' AND brand <> '{BRAND}' AND deps > 20""").df()
    od = con.execute(f"SELECT od_pax, nonstop_share, od_fare AS fare FROM live_pairs WHERE a = '{A}' AND b = '{B}'").df()
    alt = con.execute(f"""SELECT a, b, round(margin) margin, lf FROM route_economics
        WHERE window_year = 2026 AND brand = '{BRAND}' AND regular AND (a IN ('{A}','{B}') OR b IN ('{A}','{B}'))
        ORDER BY margin DESC LIMIT 3""").df()
    seats = r.pax / r.lf
    per_pax = r.pax_cost / r.pax
    need_fare = r.cost / r.pax
    losing = [MONTHS[i] for i in range(12) if r[f"margin_m{i + 1:02d}"] < 0 and r[f"seats_m{i + 1:02d}"] > 0]
    flown_m = [i for i in range(12) if (r[f"seats_m{i + 1:02d}"] or 0) > 0]
    best_m = max(flown_m, key=lambda i: r[f"margin_m{i + 1:02d}"])  # best month among those flown
    n = {
        "route": f"{A}–{B}", "airline": "JetBlue",
        "window": "October 2025 – September 2026",
        "pax": f"{r.pax:,.0f}", "seats": f"{seats:,.0f}", "lf": pct(r.lf), "brand_lf": pct(brand.lf),
        "round_trips": f"{r.deps:,.0f}", "weekly": f"{r.deps / 52:.1f}", "miles": f"{r.dist:,.0f}",
        "fare": f"${r.fare:,.0f}", "revenue": money(r.revenue), "cost": money(r.cost),
        "direct": money(r.direct), "overhead": money(r.overhead), "margin": money(r.margin),
        "margin_pct": pct(r.margin_pct), "cps": f"${r.cost / seats:,.0f}", "be_lf": pct(r.breakeven_lf),
        "need_fare": f"${need_fare:,.0f}", "fare_gap": f"${need_fare - r.fare:,.0f}",
        "per_pax": f"${per_pax:,.0f}", "beyond": money(r.beyond_rev), "conn": pct(r.conn_share),
        "months_losing": int(r.months_losing), "months_flown": int(r.months_flown),
        "losing_list": ", ".join(losing) or "none", "best_month": MONTHS[best_m],
        "best_month_margin": money(r[f"margin_m{best_m + 1:02d}"]),
        "action": r.action, "cut_prob": pct(r.cut_prob),
        "pax_prev": f"{prev.pax.iloc[0]:,.0f}" if len(prev) else "not flown regularly",
        "margin_prev": money(prev.margin.iloc[0]) if len(prev) else "not flown regularly",
        "brand_routes": f"{brand.n:,.0f}", "brand_margin": pct(brand.m),
        "od_daily": f"{od.od_pax.iloc[0] / 365:,.0f}" if len(od) else "n/a",
        "ns_share": pct(od.nonstop_share.iloc[0]) if len(od) else "n/a",
        "rivals": ", ".join(f"{x.brand} ({x.pax:,.0f} passengers, {pct(x.lf)} full)" for x in rivals.itertuples()) or "no other airline",
        "alt_routes": "; ".join(f"{x.a}–{x.b} ({money(x.margin)})" for x in alt.itertuples()),
        "p20_launch": pct(meta.get("backtest", {}).get("launch", {}).get("p_at_20_model", float("nan"))) if meta else "n/a",
        "p20_cut": pct(meta.get("backtest", {}).get("cut", {}).get("p_at_20_model", float("nan"))) if meta else "n/a",
    }
    if r.margin >= 0:
        raise SystemExit("case framing assumes the route loses money; it no longer does")
    for name in ("teaching_case", "instructor_notes"):
        tpl = (ROOT / f"docs/templates/{name}.md").read_text()
        (ROOT / f"docs/{name}.md").write_text(tpl.format(**n))
    (ROOT / "docs/case_numbers.json").write_text(json.dumps(n, indent=1))
    print(json.dumps(n, indent=1))


if __name__ == "__main__":
    main()
