"""The tracker's launch rule finds real launches and ignores routes that never ran."""
from pathlib import Path

import pytest

DB = Path(__file__).resolve().parents[1] / "data" / "route_radar.duckdb"
needs_db = pytest.mark.skipif(not DB.exists(), reason="needs the built database")


@needs_db
def test_launch_rule():
    import duckdb
    from route_radar.ledger import _launched
    con = duckdb.connect(str(DB), read_only=True)
    # a route an airline started inside the data: its first regular month is found, and later than `after`
    a, b, brand, first = con.execute("""
        WITH m AS (SELECT brand, a, b, min(ym) f FROM monthly WHERE deps >= 8 GROUP BY ALL)
        SELECT a, b, brand, f FROM m WHERE f > 202301 ORDER BY f, a, b LIMIT 1""").fetchone()
    got = _launched(con, "monthly", "a", "b", a, b, first - 1, brand)
    assert got is not None and got >= first
    # nothing counts before the cut-off month: asking after the last data month finds nothing
    assert _launched(con, "monthly", "a", "b", a, b, 209912, brand) is None
    # a pair nobody flies
    assert _launched(con, "monthly", "a", "b", "AAA", "ZZZ", 201801) is None


def test_global_ledger_frozen_and_scored(tmp_path):
    """World picks are written once, stay pending until a later year exists, then count real routes."""
    import json
    from route_radar.ledger import run_global
    g = tmp_path / "global"
    g.mkdir()
    ideas = {"year": 2024, "regions": [{"key": "af", "name": "Africa",
                                        "rows": [["CPT", "MAD", 400000, 0.6, 5000], ["CDG", "CPT", 300000, 0.7, 5800]]}]}
    (g / "ideas.json").write_text(json.dumps(ideas))
    (g / "observed.json").write_text(json.dumps({"year": 2024, "cols": ["a", "b", "pax", "src"], "rows": []}))
    first = run_global(tmp_path)["books"][0]
    assert first["pending"] and first["n"] == 2 and first["hits"] == 0
    frozen = (tmp_path / "ledger" / "global-2024.json").read_text()
    # new ideas the next run must not overwrite the frozen file
    ideas["regions"][0]["rows"] = [["JNB", "LIS", 1, 0.1, 1]]
    (g / "ideas.json").write_text(json.dumps(ideas))
    (g / "observed.json").write_text(json.dumps({"year": 2025, "cols": ["a", "b", "pax", "src"],
                                                 "rows": [["MAD", "CPT", 52000, "ESTAT"], ["CDG", "CPT", 900, "ESTAT"]]}))
    idx = run_global(tmp_path)
    assert (tmp_path / "ledger" / "global-2024.json").read_text() == frozen
    book = [b for b in idx["books"] if b["file"] == "global-2024.json"][0]
    assert not book["pending"] and book["hits"] == 1  # CPT-MAD at 52,000 counts; CDG-CPT at 900 does not


def test_global_withdrawn_pick_not_counted(tmp_path):
    """A pick found to fly already is kept, marked withdrawn, and counts in neither n nor hits."""
    import json
    from route_radar.ledger import run_global
    led = tmp_path / "ledger"; led.mkdir()
    g = tmp_path / "global"; g.mkdir()
    (led / "global-2024.json").write_text(json.dumps({
        "data_year": 2024, "published": "2026-12-27", "rule": "r",
        "regions": [{"key": "af", "name": "Africa", "picks": [{"a": "CPT", "b": "MAD", "pax_est": 1, "p": 0.5},
                                                              {"a": "CDG", "b": "CPT", "pax_est": 1, "p": 0.5}]},
                    {"key": "eu", "name": "Europe", "picks": [{"a": "CDG", "b": "CPT", "pax_est": 1, "p": 0.5}]}],
        "withdrawn": [{"a": "CDG", "b": "CPT", "date": "2026-12-27", "why": "already scheduled"}]}))
    (g / "ideas.json").write_text(json.dumps({"year": 2024, "regions": []}))
    (g / "observed.json").write_text(json.dumps({"year": 2025, "cols": ["a", "b", "pax", "src"],
                                                 "rows": [["CDG", "CPT", 90000, "ESTAT"]]}))
    b = run_global(tmp_path)["books"][0]
    assert b["n"] == 1 and b["n_withdrawn"] == 1 and b["hits"] == 0
    assert all("withdrawn" in p for r in b["regions"] for p in r["picks"] if p["b"] == "CPT" and p["a"] == "CDG")
