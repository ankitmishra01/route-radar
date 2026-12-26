"""v2 economics: cost model, route actions, EAS parsing, browser parity."""
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from route_radar import costs
from route_radar.economics import route_action

ROOT = Path(__file__).resolve().parents[1]


def test_allocate_ties_to_reported_expense():
    routes = pd.DataFrame({"brand": ["X", "X", "Y"], "a": ["A", "A", "B"], "b": ["B", "C", "C"],
                           "deps": [100.0, 50.0, 80.0], "seats": [3e4, 1e4, 2e4], "pax": [20000.0, 5000.0, 9000.0],
                           "asm": [3e7, 2e7, 1.5e7]})
    direct = pd.Series([1e6, 4e5, 7e5], index=pd.MultiIndex.from_frame(routes[["brand", "a", "b"]]))
    pools = pd.DataFrame({"brand": ["X", "Y"], "op_expenses": [3e6, 0.5e6], "aircft_services": [2e5, 1e5],
                          "pax_service": [1e5, 5e4], "promotion_sales": [5e4, 0], "general_services": [0, 0],
                          "general_admin": [3e5, 1e5]})
    r, prm = costs.allocate(routes, direct, pools)
    tot = r.groupby("brand").cost.sum()
    assert tot["X"] == pytest.approx(3e6, rel=1e-12)
    # Y: direct exceeds the P&L -> direct scaled down, no overhead left
    assert tot["Y"] == pytest.approx(0.5e6, rel=1e-12)
    assert (r[r.brand == "Y"].overhead.abs() < 1e-6).all()


def test_new_route_cost_seat_vs_pax_parts():
    prof = {"brand_factor": 1.0, "ind_seat": 20.0, "ind_pax": 20.0, "ind_asm": 0.02}
    c = costs.new_route_cost(prof, (3.0, 1.0), (0.3, 0.0021), 1000.0, 150.0, 150.0 * 600, 60000.0)
    hrs = 0.3 + 0.0021 * 1000
    deps = 600
    direct = deps * hrs * np.exp(3.0) * 150
    seat = direct + 150 * 600 * 20.0 + 150 * 600 * 1000 * 0.02
    assert c["cost"] == pytest.approx(seat + 60000 * 20)
    assert c["seat_cost_per_seat"] == pytest.approx(seat / (150 * 600))


def _row(**kw):
    base = {"brand": "X", "a": "A", "b": "B", "pax": 1000.0, "lf": 0.7, "revenue": 1e5, "cost": 1e5,
            "margin": 0.0, "fare": 100.0, "pax_cost": 1e4, "subsidy": 0.0, "beyond_rev": 0.0}
    base.update({f"margin_m{i:02d}": 1.0 for i in range(1, 13)})
    base.update({f"seats_m{i:02d}": 100.0 for i in range(1, 13)})
    base.update(kw)
    return base


def test_route_action_rules():
    neg = {f"margin_m{i:02d}": -1.0 for i in range(1, 13)}
    rows = [
        _row(a="K", margin=10.0, cost=9e4),                                              # Keep
        _row(a="T", margin=10.0, cost=9e4, margin_m01=-5.0),                            # Trim
        _row(a="E", margin=-10.0, subsidy=5e5, **neg),                                  # EAS first
        _row(a="C", margin=-5e4, cost=1.5e5, lf=0.5, **neg),                            # Cut
        _row(a="R", margin=-5e3, cost=1.05e5, lf=0.9, **neg, beyond_rev=1e6),           # Reprice (fills well)
        _row(a="W", margin=-5e4, cost=1.5e5, lf=0.5, **neg, beyond_rev=1e6),            # Watch (feeds a lot)
    ]
    d = pd.DataFrame(rows)
    prob = pd.Series(1.0, index=pd.MultiIndex.from_frame(d[["brand", "a", "b"]]))
    out = route_action(d, prob, pd.Series({"X": 0.8})).set_index("a").action
    assert out.to_dict() == {"K": "Keep", "T": "Trim", "E": "EAS", "C": "Cut", "R": "Reprice", "W": "Watch"}


def test_eas_parquet_matches_pdf_dollar_lines():
    p = ROOT / "data/processed/eas.parquet"
    if not p.exists():
        pytest.skip("EAS not ingested")
    eas = pd.read_parquet(p)
    # totals printed at the foot of each DOT report
    assert eas[eas.source == "eas_AK"].subsidy.sum() == 75_341_414
    assert eas[eas.source == "eas_L48"].subsidy.sum() == 639_070_543
    adak = eas[(eas.iata == "ADK") & ~eas.community.str.contains("freighter", case=False)]
    assert adak.subsidy.iloc[0] == 3290418  # DOT Nov 2026 report


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_browser_cost_matches_pipeline():
    """site/js/util.js routeCost and workbook calc() reproduce the pipeline's launch costs."""
    meta = json.loads((ROOT / "site/data/meta.json").read_text())
    if "cost_curve" not in meta:
        pytest.skip("site data predates the v2 cost model")
    if not (ROOT / "data/route_radar.duckdb").exists():
        pytest.skip("database not built (CI runs without data)")
    import duckdb
    con = duckdb.connect(str(ROOT / "data/route_radar.duckdb"), read_only=True)
    recs = con.execute("SELECT brand, dist, est_seats, est_pax, est_weekly_rt, est_cost FROM launch_recs "
                       "ORDER BY brand, a, b LIMIT 8").df()
    recs["gauge"] = recs.est_seats / (2 * 52 * recs.est_weekly_rt)
    js = f"""
    import {{ routeCost }} from '{ROOT}/site/js/util.js';
    const D = {{ meta: {json.dumps({k: meta[k] for k in ('cost_curve', 'airtime', 'brand_profile')})} }};
    const recs = {recs.to_json(orient='records')};
    console.log(JSON.stringify(recs.map(r => routeCost(D, D.meta.brand_profile[r.brand], r.dist, r.gauge, r.est_seats, r.est_pax).cost)));
    """
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
    got = np.array(json.loads(out.stdout))
    assert np.allclose(got, recs.est_cost.to_numpy(), rtol=1e-6)


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_browser_sizing_matches_pipeline():
    """util.js sizeRoute reproduces launch_recs: passengers (with the measured demand effect),
    fare (with the measured entry effect), margin, net of cannibalization, chance of profit."""
    meta = json.loads((ROOT / "site/data/meta.json").read_text())
    if "effects" not in meta:
        pytest.skip("site data predates the measured effects")
    if not (ROOT / "data/route_radar.duckdb").exists():
        pytest.skip("database not built (CI runs without data)")
    import duckdb
    con = duckdb.connect(str(ROOT / "data/route_radar.duckdb"), read_only=True)
    cols = meta["pax_model"]["features"]
    recs = con.execute("SELECT * FROM launch_recs ORDER BY brand, a, b").df()
    recs = recs.groupby("n_comp_all", group_keys=False).head(6)  # both served and unserved pairs
    keep = ["brand", "dist", "n_comp_all", "brand_od_rev", "est_pax", "est_fare", "est_margin", "net_margin",
            "p_profit", "margin_per_hour"] + [c for c in cols if c not in ("n_comp_all",)]
    js = f"""
    import {{ sizeRoute }} from '{ROOT}/site/js/util.js';
    const D = {{ meta: {json.dumps(meta)} }};
    const recs = {recs[keep].to_json(orient='records')};
    console.log(JSON.stringify(recs.map(r => {{ const z = sizeRoute(D, r.brand, r, r.dist, {{ brandOdRev: r.brand_od_rev || 0 }});
      return [z.pax, z.fare, z.margin, z.netMargin, z.pProfit, z.mph]; }})));
    """
    out = subprocess.run(["node", "--input-type=module", "-e", js], capture_output=True, text=True, check=True)
    got = np.array(json.loads(out.stdout), dtype=float)
    want = recs[["est_pax", "est_fare", "est_margin", "net_margin", "p_profit", "margin_per_hour"]].to_numpy(dtype=float)
    assert np.allclose(got[:, :4], want[:, :4], rtol=1e-6, atol=1.0)
    assert np.allclose(got[:, 4], want[:, 4], atol=1e-9)
    assert np.allclose(got[:, 5], want[:, 5], rtol=1e-6)
