import numpy as np
import pandas as pd

from route_radar.config import Window
from route_radar.economics import _month_ranges, season_advice_existing, season_advice_new
from route_radar.features import haversine_miles
from route_radar.model import RouteModel, precision_at_k


def test_window_months():
    w = Window(2024)
    assert w.months[0] == (2023, 10) and w.months[-1] == (2024, 9)
    assert len(w.months) == 12 and w.ym_lo == 202310 and w.ym_hi == 202409


def test_month_ranges_wraps_year():
    assert _month_ranges([12, 1, 2, 3]) == "Dec–Mar"
    assert _month_ranges([6]) == "Jun"
    assert _month_ranges(list(range(1, 13))) == "year-round"
    assert _month_ranges([1, 2, 6, 7]) == "Jan–Feb, Jun–Jul"


def test_haversine_jfk_lax():
    d = haversine_miles(40.6413, -73.7781, 33.9416, -118.4085)
    assert 2440 < d < 2490  # published great-circle ~2,475 mi


def test_season_advice_existing_flags_losing_months():
    row = {f"seats_m{m:02d}": 100 for m in range(1, 13)}
    row.update({f"margin_m{m:02d}": (-5 if m in (1, 2) else 10) for m in range(1, 13)})
    adv = season_advice_existing(pd.Series(row))
    assert adv["trim_months"] == "Jan–Feb"


def test_season_advice_new_detects_seasonal():
    flat = [1.0] * 12
    winter = [2.0, 2.0, 1.8, 1.2, 0.6, 0.4, 0.4, 0.4, 0.5, 0.8, 1.0, 1.9]
    sidx = pd.DataFrame([flat, winter], index=["AAA", "BBB"], columns=range(1, 13))
    assert season_advice_new("AAA", "AAA", sidx)["season"] == "year-round"
    assert season_advice_new("AAA", "BBB", sidx)["season"].startswith("seasonal")


def test_route_model_learns_signal_and_explains():
    rng = np.random.default_rng(0)
    n = 2000
    df = pd.DataFrame({"x": rng.normal(size=n), "noise": rng.normal(size=n), "brand": "WN"})
    y = (df.x + rng.normal(scale=0.5, size=n) > 1).astype(int)
    m = RouteModel(["x", "noise"]).fit(df, y)
    coef = m.to_json()["coef"]
    assert coef["x"] > 1 and abs(coef["noise"]) < 0.3
    contrib = m.contributions(df.head(5))
    assert list(contrib.columns) == ["x", "noise"]


def test_precision_at_k():
    df = pd.DataFrame({"brand": ["AA"] * 4, "s": [4, 3, 2, 1], "y": [1, 0, 1, 0]})
    p = precision_at_k(df, "s", "y", 2)
    assert p.precision.iloc[0] == 0.5 and p.hits.iloc[0] == 1
