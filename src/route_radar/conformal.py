"""Split-conformal ranges for model estimates.

Given out-of-sample log errors e_i = log(actual_i / estimate_i) on a calibration set, the interval
[estimate * exp(q_lo), estimate * exp(q_hi)] with the finite-sample quantiles below covers a new
route's actual value with probability >= the target, provided new routes are exchangeable with the
calibration routes (Vovk et al. 2005; Lei et al. 2018). Exchangeability across years is an
assumption, so coverage is also *measured* on a later, separate set of launches and published
beside the target.
"""
from __future__ import annotations

import math

import numpy as np


def band(errors: np.ndarray, coverage: float = 0.8) -> tuple[float, float]:
    """Equal-tailed split-conformal quantiles of signed log errors, with the (n + 1) correction."""
    e = np.sort(np.asarray(errors, dtype=float)[np.isfinite(errors)])
    n = len(e)
    if n < 10:
        raise ValueError(f"need at least 10 calibration errors, got {n}")
    a = (1 - coverage) / 2
    k_lo = max(math.floor(a * (n + 1)), 1)  # 1-based order statistics
    k_hi = min(math.ceil((1 - a) * (n + 1)), n)
    return float(e[k_lo - 1]), float(e[k_hi - 1])


def covered(errors: np.ndarray, lo: float, hi: float) -> float:
    e = np.asarray(errors, dtype=float)
    e = e[np.isfinite(e)]
    return float(np.mean((e >= lo) & (e <= hi)))
