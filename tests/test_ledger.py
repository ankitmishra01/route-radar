"""The tracker's launch rule finds real launches and ignores routes that never ran."""
from pathlib import Path

import pytest

DB = Path(__file__).resolve().parents[1] / "data" / "route_radar.duckdb"
pytestmark = pytest.mark.skipif(not DB.exists(), reason="needs the built database")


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
