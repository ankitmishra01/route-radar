"""Measured market effects of nonstop service, from history (difference-in-differences).

stimulation  How much does travel between two airports grow when the first nonstop starts?
             Treated: pairs with no regular nonstop in window y-2 and at least one in y.
             Control: pairs with no nonstop in either window, in the same distance band and
             starting-size band. Effect = mean change in log O&D passengers, treated minus control.
entry_fares  How much do average fares fall when one more airline starts flying an already
             served pair? Treated: pairs served in both windows that gained an airline; split by
             whether the newcomer is a low-cost airline. Control: served pairs with the same set
             of airlines in both windows, same bands. Effect on log average O&D fare.

Both are estimated on every pair of ticket windows two years apart that the data has
(2021->2023, 2022->2024, 2024->2026) and pooled. They are associations corrected for
market size and distance, not experiments: airlines choose where to enter.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

LOW_COST = {"WN", "B6", "NK", "F9", "G4", "SY", "MX", "XP"}
MIN_OD = 2000  # O&D passengers a year at the start: smaller pairs are mostly sampling noise


def _service(win: dict, y: int) -> pd.DataFrame:
    r = win[y]
    r = r[r.regular]
    return r.groupby(["a", "b"]).brand.agg(lambda s: frozenset(s)).rename("carriers").reset_index()


def _bands(d: pd.DataFrame, size_col: str) -> pd.DataFrame:
    d = d.copy()
    d["dband"] = pd.cut(d.gc_miles, [0, 500, 1000, 1500, 2500, 1e5], labels=False)
    d["sband"] = pd.qcut(np.log(d[size_col]), 5, labels=False, duplicates="drop")
    return d


def _did(d: pd.DataFrame, outcome: str) -> dict:
    """Treated minus control mean of `outcome` within (dband, sband) cells, weighted by treated."""
    cells = d.groupby(["dband", "sband", "treated"])[outcome].agg(["mean", "size"]).unstack("treated")
    cells = cells.dropna()
    cells = cells[(cells[("size", True)] >= 3) & (cells[("size", False)] >= 10)]
    if cells.empty:
        return {"effect": float("nan"), "n_treated": 0, "n_control": 0}
    w = cells[("size", True)]
    eff = ((cells[("mean", True)] - cells[("mean", False)]) * w).sum() / w.sum()
    # bootstrap the cell-weighted estimate over pairs for a 90% interval (fixed seed)
    rng = np.random.default_rng(0)
    boots = []
    keep = d.set_index(["dband", "sband"]).index.isin(cells.index)
    dd = d[keep]
    for _ in range(200):
        s = dd.sample(len(dd), replace=True, random_state=int(rng.integers(1e9)))
        c = s.groupby(["dband", "sband", "treated"])[outcome].mean().unstack("treated").dropna()
        n = s[s.treated].groupby(["dband", "sband"]).size().reindex(c.index).fillna(0)
        if n.sum() > 0:
            boots.append(((c[True] - c[False]) * n).sum() / n.sum())
    lo, hi = np.percentile(boots, [5, 95]) if boots else (np.nan, np.nan)
    return {"effect": float(eff), "lo": float(lo), "hi": float(hi),
            "n_treated": int(w.sum()), "n_control": int(cells[("size", False)].sum())}


def measure(od: dict, win: dict, pairs: list[tuple[int, int]]) -> dict:
    stim_rows, fare_rows = [], []
    for y0, y1 in pairs:
        if y0 not in od or y1 not in od or y0 not in win or y1 not in win:
            continue
        o = od[y0][["a", "b", "od_pax", "od_fare", "gc_miles"]].merge(
            od[y1][["a", "b", "od_pax", "od_fare"]], on=["a", "b"], suffixes=("0", "1"))
        o = o[(o.od_pax0 >= MIN_OD) & (o.od_pax1 > 0) & (o.od_fare0 > 0) & (o.od_fare1 > 0)]
        s0 = _service(win, y0).rename(columns={"carriers": "c0"})
        s1 = _service(win, y1).rename(columns={"carriers": "c1"})
        o = o.merge(s0, on=["a", "b"], how="left").merge(s1, on=["a", "b"], how="left")
        e = frozenset()
        o["c0"] = o.c0.apply(lambda x: x if isinstance(x, frozenset) else e)
        o["c1"] = o.c1.apply(lambda x: x if isinstance(x, frozenset) else e)
        o["dlog_pax"] = np.log(o.od_pax1 / o.od_pax0)
        o["dlog_fare"] = np.log(o.od_fare1 / o.od_fare0)
        o["span"] = f"{y0}->{y1}"
        # stimulation: first nonstop vs never served
        st = o[(o.c0.apply(len) == 0)].copy()
        st["treated"] = st.c1.apply(len) > 0
        stim_rows.append(st)
        # entry: served in both; gained exactly one airline and lost none vs unchanged
        en = o[(o.c0.apply(len) > 0) & (o.c1.apply(len) > 0)].copy()
        new = en.apply(lambda r: r.c1 - r.c0, axis=1)
        lost = en.apply(lambda r: r.c0 - r.c1, axis=1)
        en["entrant"] = [next(iter(n)) if len(n) == 1 and not len(l) else None for n, l in zip(new, lost)]
        en = en[en.entrant.notna() | ((new.apply(len) == 0) & (lost.apply(len) == 0))]
        en["treated"] = en.entrant.notna()
        fare_rows.append(en)
    st = _bands(pd.concat(stim_rows, ignore_index=True), "od_pax0")
    en = _bands(pd.concat(fare_rows, ignore_index=True), "od_pax0")
    out = {
        "stimulation": _did(st, "dlog_pax"),
        "entry_fares_any": _did(en, "dlog_fare"),
        "entry_fares_low_cost": _did(en[~en.treated | en.entrant.isin(LOW_COST)], "dlog_fare"),
        "entry_fares_network": _did(en[~en.treated | ~en.entrant.isin(LOW_COST)], "dlog_fare"),
        "entry_pax_any": _did(en, "dlog_pax"),
        "spans": [f"{a}->{b}" for a, b in pairs],
    }
    return out
