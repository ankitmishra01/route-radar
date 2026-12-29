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
    if ("size", True) not in cells.columns or ("size", False) not in cells.columns:
        return {"effect": float("nan"), "lo": float("nan"), "hi": float("nan"), "n_treated": 0, "n_control": 0}
    cells = cells.dropna()
    cells = cells[(cells[("size", True)] >= 3) & (cells[("size", False)] >= 10)]
    if cells.empty:
        return {"effect": float("nan"), "lo": float("nan"), "hi": float("nan"), "n_treated": 0, "n_control": 0}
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


def _frames(od: dict, win: dict, y0: int, y1: int) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Stimulation and entry samples for one span y0 -> y1 (see the module docstring)."""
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
    # entry: served in both; gained exactly one airline and lost none vs unchanged
    en = o[(o.c0.apply(len) > 0) & (o.c1.apply(len) > 0)].copy()
    new = en.apply(lambda r: r.c1 - r.c0, axis=1)
    lost = en.apply(lambda r: r.c0 - r.c1, axis=1)
    en["entrant"] = [next(iter(n)) if len(n) == 1 and not len(l) else None for n, l in zip(new, lost)]
    en = en[en.entrant.notna() | ((new.apply(len) == 0) & (lost.apply(len) == 0))]
    en["treated"] = en.entrant.notna()
    return st, en


def measure(od: dict, win: dict, pairs: list[tuple[int, int]]) -> dict:
    stim_rows, fare_rows, used = [], [], []
    for y0, y1 in pairs:
        if y0 not in od or y1 not in od or y0 not in win or y1 not in win:
            continue
        st, en = _frames(od, win, y0, y1)
        stim_rows.append(st)
        fare_rows.append(en)
        used.append((y0, y1))
    if not used:
        raise ValueError(f"effects.measure: none of the spans {pairs} has data in both windows")
    st = _bands(pd.concat(stim_rows, ignore_index=True), "od_pax0")
    en = _bands(pd.concat(fare_rows, ignore_index=True), "od_pax0")
    out = {
        "stimulation": _did(st, "dlog_pax"),
        "entry_fares_any": _did(en, "dlog_fare"),
        "entry_fares_low_cost": _did(en[~en.treated | en.entrant.isin(LOW_COST)], "dlog_fare"),
        "entry_fares_network": _did(en[~en.treated | ~en.entrant.isin(LOW_COST)], "dlog_fare"),
        "entry_pax_any": _did(en, "dlog_pax"),
        "spans": [f"{a}->{b}" for a, b in used],
    }
    return out


# ---------------------------------------------------------------- diagnostics

def _permutation_p(d: pd.DataFrame, outcome: str, observed: float, draws: int = 500, seed: int = 0) -> float:
    """Randomization inference: shuffle `treated` within each (distance, size) cell and re-estimate.
    Two-sided p = share of shuffles at least as far from zero as the real estimate."""
    if not np.isfinite(observed):  # no estimate to test: never report the floor p as if it were significant
        return float("nan")
    rng = np.random.default_rng(seed)
    d = d[["dband", "sband", "treated", outcome]].dropna().copy()
    grp = d.groupby(["dband", "sband"]).indices
    t = d.treated.to_numpy().copy()
    hits = 0
    for _ in range(draws):
        for ix in grp.values():
            t[ix] = rng.permutation(t[ix])
        d["treated"] = t
        e = _point(d, outcome)
        hits += abs(e) >= abs(observed)
    return (hits + 1) / (draws + 1)


def _point(d: pd.DataFrame, outcome: str) -> float:
    """The _did point estimate without its bootstrap (for permutation draws)."""
    cells = d.groupby(["dband", "sband", "treated"])[outcome].agg(["mean", "size"]).unstack("treated")
    if ("size", True) not in cells.columns or ("size", False) not in cells.columns:
        return float("nan")
    cells = cells.dropna()
    cells = cells[(cells[("size", True)] >= 3) & (cells[("size", False)] >= 10)]
    if cells.empty:
        return float("nan")
    w = cells[("size", True)]
    return float(((cells[("mean", True)] - cells[("mean", False)]) * w).sum() / w.sum())


def diagnostics(od: dict, win: dict, pairs: list[tuple[int, int]]) -> dict:
    """Checks on the pooled difference-in-differences.

    by_span        the effect estimated separately for each span (cohort-by-cohort, in the spirit of
                   Callaway and Sant'Anna's group-time effects), so a pooled number driven by one
                   unusual period shows up;
    pre_trend      for a span whose earlier two-year span is also in the data, the same treated and
                   control pairs compared over the *earlier* span, before any of them gained service.
                   A real effect should be near zero there; a large lead means airlines picked pairs
                   that were already growing (selection), and the pooled effect overstates;
    permutation_p  randomization inference: treatment shuffled within matching cells.
    """
    out: dict = {"by_span": {}, "pre_trend": None, "permutation_p": {}}
    for y0, y1 in pairs:
        if all(k in od and k in win for k in (y0, y1)):
            st, en = _frames(od, win, y0, y1)
            st, en = _bands(st, "od_pax0"), _bands(en, "od_pax0")
            out["by_span"][f"{y0}->{y1}"] = {"stimulation": _did(st, "dlog_pax"), "entry_fares_any": _did(en, "dlog_fare")}
    # pre-trend: the latest span whose predecessor span (y0 - (y1 - y0) -> y0) is available
    for y0, y1 in sorted(pairs, reverse=True):
        yp = y0 - (y1 - y0)
        if not all(k in od and k in win for k in (yp, y0, y1)):
            continue
        st, en = _frames(od, win, y0, y1)
        pre_st, pre_en = _frames(od, win, yp, y0)
        # stimulation leads: pairs unserved in both yp and y0; treated if served by y1
        lead_st = pre_st[~pre_st.treated].merge(st[["a", "b", "treated"]], on=["a", "b"], suffixes=("_pre", ""))
        # entry leads: pairs with the same airlines in yp and y0; treated if an airline joins by y1
        lead_en = pre_en[~pre_en.treated].merge(en[["a", "b", "treated"]], on=["a", "b"], suffixes=("_pre", ""))
        lead_st, lead_en = _bands(lead_st, "od_pax0"), _bands(lead_en, "od_pax0")
        out["pre_trend"] = {
            "span": f"{y0}->{y1}", "lead_span": f"{yp}->{y0}",
            "stimulation_lead": _did(lead_st, "dlog_pax"),
            "stimulation_effect": out["by_span"].get(f"{y0}->{y1}", {}).get("stimulation"),
            "entry_fares_lead": _did(lead_en, "dlog_fare"),
            "entry_fares_effect": out["by_span"].get(f"{y0}->{y1}", {}).get("entry_fares_any"),
        }
        break
    stim = [_bands(_frames(od, win, a, b)[0], "od_pax0") for a, b in pairs if all(k in od and k in win for k in (a, b))]
    fare = [_bands(_frames(od, win, a, b)[1], "od_pax0") for a, b in pairs if all(k in od and k in win for k in (a, b))]
    if stim:
        st, en = _bands(pd.concat(stim, ignore_index=True), "od_pax0"), _bands(pd.concat(fare, ignore_index=True), "od_pax0")
        out["permutation_p"] = {"stimulation": _permutation_p(st, "dlog_pax", _point(st, "dlog_pax")),
                                "entry_fares_any": _permutation_p(en, "dlog_fare", _point(en, "dlog_fare"))}
    return out
