"""The world layer's per-source windows: consecutive runs, and labels."""
from route_radar.sources.dgca import _latest_run, _prev_m, _prev_q
from route_radar.observed import _ym_back


def test_latest_run_stops_at_a_gap():
    # 2025 Q1-Q4 present, 2026 Q1 missing, Q2-Q3 present: the newest run is only two quarters long
    have = [20251, 20252, 20253, 20254, 20262, 20263]
    assert _latest_run(have, 4, _prev_q) == [20262, 20263]
    assert _latest_run([20251, 20252, 20253, 20254], 4, _prev_q) == [20251, 20252, 20253, 20254]


def test_month_steps_cross_the_year():
    assert _prev_m(202601) == 202512 and _prev_q(20261) == 20254
    assert _latest_run([202511, 202512, 202601], 12, _prev_m) == [202511, 202512, 202601]
    assert _ym_back(202609, 11) == 202510 and _ym_back(202612, 11) == 202601
