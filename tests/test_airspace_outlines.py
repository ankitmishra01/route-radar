"""Widened closed-airspace outlines must not swallow airports across the border, nor wrap round the
globe at the 180th meridian (both once made routes look impossible: Lahore-London for Pakistani
airlines; any flight from northern Norway or Alaska for European and US airlines)."""
import json
from pathlib import Path

from shapely.geometry import Point, Polygon

J = json.loads((Path(__file__).resolve().parents[1] / "site/data/global/airspace.json").read_text())
RULES = {r["id"]: [Polygon(p) for p in r["polys"]] for r in J["rules"]}
CASES = [  # (rule, airport, lon, lat): a foreign airport near the closed area
    ("in-pakistan", "LHE Lahore", 74.4036, 31.5216),
    ("in-pakistan", "RJH Rajshahi", 88.6165, 24.4372),
    ("in-pakistan", "BWA Bhairahawa", 83.4163, 27.5057),
    ("ru-west", "HVG Honningsvag", 25.9836, 71.0097),
    ("ru-west", "KKN Kirkenes", 29.8913, 69.7258),
    ("ru-west", "BRW Utqiagvik", -156.766, 71.2854),
    ("iraq", "ABD Abadan", 48.2283, 30.3711),
]


def test_border_airports_outside_foreign_outlines():
    for rule, name, lon, lat in CASES:
        assert not any(p.contains(Point(lon, lat)) for p in RULES[rule]), f"{name} inside {rule}"


def test_no_outline_wraps_the_globe():
    for rid, polys in RULES.items():
        for p in polys:
            assert p.bounds[2] - p.bounds[0] < 180, rid
