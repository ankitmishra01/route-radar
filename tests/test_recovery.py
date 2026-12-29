"""Recovery tests: simulate data with known parameters and check each estimator gets them back."""
import itertools

import numpy as np
import pandas as pd

from route_radar import demand, evaluation


def test_gravity_recovers_known_coefficients():
    rng = np.random.default_rng(7)
    n_apt = 40
    size = rng.normal(0, 1, n_apt)  # airport fixed effects
    pos = rng.uniform(0, 2500, (n_apt, 2))
    rows = []
    for i, j in itertools.combinations(range(n_apt), 2):
        miles = float(np.hypot(*(pos[i] - pos[j]))) + 50
        rows.append((f"A{i:02d}", f"A{j:02d}", i, j, miles, rng.random()))
    d = pd.DataFrame(rows, columns=["a", "b", "i", "j", "gc_miles", "nonstop_share"])
    ld = np.log(d.gc_miles)
    z = (ld - ld.mean()) / ld.std()
    b_dist, b_sq, b_ns = -0.8, -0.15, 0.6
    mu = np.exp(8 + size[d.i] + size[d.j] + b_dist * z + b_sq * z**2 + b_ns * d.nonstop_share)
    d["od_pax"] = rng.poisson(mu)
    coefs = demand.gravity(d[["a", "b", "gc_miles", "nonstop_share", "od_pax"]]).attrs["gravity_coefs"]
    assert abs(coefs["log_distance_std"] - b_dist) < 0.03
    assert abs(coefs["log_distance_std_sq"] - b_sq) < 0.03
    assert abs(coefs["nonstop_share"] - b_ns) < 0.03


def _synthetic_windows(seed: int = 3) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Launch and cut candidate tables for four labelled windows with a real signal."""
    from route_radar.config import BRANDS
    from route_radar.features import EXIT_FEATURES, LAUNCH_FEATURES

    rng = np.random.default_rng(seed)

    def table(feats: list[str], driver: str, sign: float, base: float) -> pd.DataFrame:
        parts = []
        for w in (2021, 2022, 2023, 2024):
            for b in list(BRANDS)[:4]:
                n = 300
                X = pd.DataFrame(rng.normal(size=(n, len(feats))), columns=feats)
                p = 1 / (1 + np.exp(-(base + sign * 2.0 * X[driver])))
                X["label"] = (rng.random(n) < p).astype(int)
                X["brand"], X["window"] = b, w
                parts.append(X)
        return pd.concat(parts, ignore_index=True)

    return table(LAUNCH_FEATURES, "log_od", 1, -5), table(EXIT_FEATURES, "lf", -1, -3)


def test_full_evaluation_runs_and_finds_the_signal():
    L, E = _synthetic_windows()
    r = evaluation.evaluate(L, E, [2021, 2022, 2023, 2024], B=60)
    assert [f["test"] for f in r["folds"]] == [2023, 2024]
    for kind in ("launch", "cut"):
        last = r[kind]["folds"][-1]
        # the baseline here IS the true driver, so the model should not beat it by much, but must beat random
        assert last["auc"]["model"]["value"] > 0.75
        assert r[kind]["champion"] in ("model", "challenger")
        abl = {a["dropped"]: a for a in r[kind]["ablation"]}
        assert abl["nothing (full model)"]["ap"] > 0
        assert r[kind]["alpha_search"]["chosen_alpha"] in evaluation.ALPHAS
        assert r[kind]["recalibration"]["fit_on"] == 2023
    # dropping the group holding the true driver hurts most
    worst = min(r["launch"]["ablation"][1:], key=lambda a: a["delta_ap"])
    assert worst["dropped"] == "demand"


def test_conformal_band_reaches_its_coverage():
    from route_radar import conformal

    rng = np.random.default_rng(11)
    hits = []
    for _ in range(300):
        cal = rng.standard_t(4, 200) * 0.6 + 0.1  # skewed-free heavy tails, a bias of +0.1
        lo, hi = conformal.band(cal, 0.8)
        hits.append(conformal.covered(rng.standard_t(4, 500) * 0.6 + 0.1, lo, hi))
    assert 0.79 <= float(np.mean(hits)) <= 0.83  # marginal coverage >= target, not far above


def _did_world(effect: float, lead: float, seed: int = 5):
    """Three windows (2022, 2024, 2026). Pairs unserved throughout except a treated set that gains
    a nonstop between 2024 and 2026 (log passengers +effect), and which may already have grown by
    +lead between 2022 and 2024 (selection)."""
    rng = np.random.default_rng(seed)
    n = 6000
    a = [f"A{i:04d}" for i in range(n)]
    b = [f"B{i:04d}" for i in range(n)]
    miles = rng.uniform(100, 3000, n)
    base = rng.normal(9, 1, n)
    treated = rng.random(n) < 0.15
    lp = {2022: base, 2024: base + 0.05 + lead * treated + rng.normal(0, 0.1, n)}
    lp[2026] = lp[2024] + 0.05 + effect * treated + rng.normal(0, 0.1, n)
    od = {y: pd.DataFrame({"a": a, "b": b, "od_pax": np.exp(v), "od_fare": 200.0, "gc_miles": miles})
          for y, v in lp.items()}
    empty = pd.DataFrame({"a": pd.Series(dtype=str), "b": pd.Series(dtype=str), "brand": pd.Series(dtype=str),
                          "regular": pd.Series(dtype=bool)})
    served = pd.DataFrame({"a": np.array(a)[treated], "b": np.array(b)[treated], "brand": "XX", "regular": True})
    win = {2022: empty, 2024: empty, 2026: served}
    return od, win


def test_did_recovers_effect_and_pre_trend_flags_selection():
    from route_radar import effects

    od, win = _did_world(effect=0.30, lead=0.0)
    m = effects.measure(od, win, [(2024, 2026)])
    assert abs(m["stimulation"]["effect"] - 0.30) < 0.02
    assert m["stimulation"]["lo"] < 0.30 < m["stimulation"]["hi"]
    d = effects.diagnostics(od, win, [(2022, 2024), (2024, 2026)])
    assert abs(d["pre_trend"]["stimulation_lead"]["effect"]) < 0.02  # no selection: flat lead
    assert d["permutation_p"]["stimulation"] < 0.01
    od, win = _did_world(effect=0.30, lead=0.20)
    d = effects.diagnostics(od, win, [(2022, 2024), (2024, 2026)])
    assert abs(d["pre_trend"]["stimulation_lead"]["effect"] - 0.20) < 0.03  # selection shows up as a lead
