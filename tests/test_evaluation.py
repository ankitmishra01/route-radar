"""Evaluation maths on synthetic data with a known answer."""
import numpy as np
import pandas as pd

from route_radar import evaluation as ev


def _picks(n_brands=12, n=400, k_signal=3.0, seed=1):
    rng = np.random.default_rng(seed)
    rows = []
    for i in range(n_brands):
        x = rng.normal(size=n)
        p = 1 / (1 + np.exp(-(k_signal * x - 4)))
        rows.append(pd.DataFrame({"brand": f"B{i}", "label": rng.random(n) < p, "good": x, "noise": rng.normal(size=n)}))
    d = pd.concat(rows, ignore_index=True)
    d["label"] = d.label.astype(int)
    return d


def test_expanding_folds_respect_horizon():
    assert ev.expanding_folds([2021, 2022, 2023, 2024], horizon=2) == [([2021], 2023), ([2021, 2022], 2024)]
    assert ev.expanding_folds([2021], horizon=2) == []


def test_p_at_k_ci_brackets_point_and_detects_signal():
    d = _picks()
    r = ev.p_at_k_ci(d, ["good", "noise"], k=20, B=400, versus="noise")
    for s in ("good", "noise"):
        assert r[s]["lo"] <= r[s]["value"] <= r[s]["hi"]
    diff = r["good_minus_noise"]
    assert diff["lo"] > 0 and diff["p_one_sided"] < 0.01  # a real signal beats a random score


def test_paired_difference_of_identical_scores_is_zero():
    d = _picks()
    d["copy"] = d.good
    r = ev.p_at_k_ci(d, ["good", "copy"], k=20, B=200, versus="copy")
    assert r["good_minus_copy"]["lo"] == r["good_minus_copy"]["hi"] == 0


def test_calibration_metrics_on_known_cases():
    rng = np.random.default_rng(0)
    p = rng.uniform(0, 0.3, 200_000)
    y = (rng.random(len(p)) < p).astype(float)
    assert ev.ece(y, p) < 0.005  # calibrated by construction
    assert ev.ece(y, np.clip(p * 2, 0, 1)) > 0.05  # doubled probabilities are not
    assert abs(ev.brier(y, p) - np.mean(p * (1 - p))) < 0.002  # Brier of a calibrated forecast = mean variance
    assert ev.log_loss(np.array([1.0, 0.0]), np.array([1.0, 0.0])) < 1e-5


def test_row_metric_ci_is_stratified():
    rng = np.random.default_rng(2)
    y = (rng.random(5000) < 0.02).astype(float)
    s = y + rng.normal(0, 0.5, len(y))
    r = ev.row_metric_ci(y, {"s": s}, ev.brier, B=50)
    assert np.isfinite(r["s"]["lo"]) and r["s"]["lo"] <= r["s"]["hi"]
