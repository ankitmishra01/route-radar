"""Write README.md from docs/templates/README.md and the built database: no typed numbers."""
from __future__ import annotations

import json
import math
import re
import subprocess
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]



MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def g_when(w: dict) -> str:
    """'Latest-12-month (to Nov 2026; Eurostat 2024)': how the README names the world data period."""
    ends = [v["end"] for x in w.values() for v in ((x,) if "start" in x else [v for v in x.values() if v])]
    if not ends:
        return "Recent"
    e = max(ends)
    es = w.get("ESTAT", {}).get("end")
    return f"Latest-12-month (to {MON[e % 100 - 1]} {e // 100}{f'; Eurostat route tables {es // 100}' if es else ''})"

def pct(x: float | None, d: int = 1) -> str:
    return "n/a" if x is None else f"{100 * x:.{d}f}%"


def yr(y: int) -> str:
    return f"{MON[9]} {y - 1} – {MON[8]} {y}"


def ci(c: dict, d: int = 1) -> str:
    return f"{pct(c['value'], d)} ({100 * c['lo']:.{d}f}–{100 * c['hi']:.{d}f})"


def sgn(v: float, d: int = 1) -> str:
    return f"{'+' if v >= 0 else '−'}{abs(v):.{d}f}"


def pts(c: dict) -> str:
    return f"{sgn(100 * c['value'])} pts ({sgn(100 * c['lo'])} to {sgn(100 * c['hi'])})"


def lpct(x: float, d: int = 1) -> str:
    """A log effect as a signed percent change."""
    return sgn(100 * math.expm1(x), d) + "%"


def evaluation_text(m: dict, con: duckdb.DuckDBPyConnection) -> dict[str, str]:
    """README text on intervals, the challenger, calibration, conformal ranges and the DiD checks, from meta."""
    ev = m["evaluation"]
    La, Ca = ev["launch"], ev["cut"]
    rows = []
    for label, E in (("Launches", La), ("Cuts", Ca)):
        for i, f in enumerate(reversed(E["spec_folds"])):
            p, d = f["p_at_20"], f["p_at_20"]["model_minus_baseline"]
            rows.append(f"| {label if i == 0 else ''} | {yr(f['test'])} | {ci(p['model'])} | {ci(p['baseline'])} | "
                        f"{pts(d)} | {d['p_one_sided']:.3f} |")
    lf = La["folds"][-1]
    tests = [f["test"] for f in La["spec_folds"]]
    n_brands = con.execute("SELECT count(DISTINCT brand) FROM launch_candidates WHERE window_year = ?",
                           [tests[-1]]).fetchone()[0]
    rates = [con.execute("SELECT avg(label) FROM launch_candidates WHERE window_year = ?", [y]).fetchone()[0] for y in tests]
    one_in = sorted(round(1 / r / 10) * 10 for r in rates)
    rec, al = La["recalibration"], La["alpha_search"]
    g = {r["alpha"]: r for r in al["grid"]}
    full = {k: ev[k]["ablation"][0]["ap"] for k in ("launch", "cut")}
    la = min(La["ablation"][1:], key=lambda a: a["ap"])
    ca = sorted(Ca["ablation"][1:], key=lambda a: a["ap"])[:2]
    champ = {k: ("the challenger" if ev[k]["champion"] == "challenger" else "logistic regression") for k in ("launch", "cut")}
    cvm = lf["challenger_vs_model_p_at_20"]
    unc = [
        f"**How sure are these numbers?** Every headline carries a 95% interval from a two-stage cluster bootstrap "
        f"({ev['bootstrap_draws']:,} draws: resample airlines, then picks within each airline, so the interval respects "
        "that one airline's 20 picks are not 20 independent trials), and every comparison with the baseline is paired "
        "(both rankings scored on the same resampled picks), with a one-sided p-value. Code in "
        "[`evaluation.py`](src/route_radar/evaluation.py); the site's "
        "[validation report](https://ankitmishra01.github.io/route-radar/validation.html#v-unc) shows every interval, "
        "regenerated on each build.",
        "",
        "| Top 20 per airline | Tested on | Route Radar (95% CI) | Baseline (95% CI) | Difference (95% CI) | One-sided p |",
        "|---|---|---|---|---|---|",
        *rows,
        "",
        f"The intervals are wide: launches are rare (about 1 candidate in {one_in[0]} to {one_in[-1]}) and the latest "
        f"test has {n_brands} airlines, so one test year cannot pin a hit rate down to within a few points. "
        "The evaluation also:",
        "",
        f"- **re-tests on an expanding window** (trained on {' and '.join(yr(y) for y in lf['train'])}; tested on "
        f"{yr(lf['test'])}): launch top 20 {ci(lf['p_at_20']['model'])}, average precision "
        f"{lf['ap']['model']['value']:.3f} against {lf['ap']['baseline']['value']:.3f} for the baseline;",
        f"- **runs a champion–challenger test** against gradient-boosted trees with monotone constraints (each input may "
        f"only push the way the economics says). On launches the challenger scores {ci(lf['p_at_20']['challenger'])} at "
        f"top 20 and AP {lf['ap']['challenger']['value']:.3f}; the difference, {pts(cvm)}, "
        f"{'clears' if cvm['lo'] > 0 else 'is inside'} the noise. The rule, fixed before the test: {La['champion_rule']}. "
        + (f"Champion: {champ['launch']} for both;" if champ["launch"] == champ["cut"]
         else f"Champion: {champ['launch']} for launches, {champ['cut']} for cuts;"),
        f"- **measures calibration** (Brier score, log loss, equal-mass expected calibration error with intervals, "
        f"reliability curves) and tests isotonic recalibration out of time: fitted on {yr(rec['fit_on'])} and tested on "
        f"{yr(rec['tested_on'])}, it moved calibration error from {100 * rec['ece_before']:.2f} to "
        f"{100 * rec['ece_after']:.2f} points, so it is {'used' if rec['adopted'] else 'not used'};",
        f"- **ablates each group of inputs** and refits: for launches, dropping {la['dropped']} costs the most (AP "
        f"{full['launch']:.3f} → {la['ap']:.3f}); for cuts, {ca[0]['dropped']} ({full['cut']:.3f} → {ca[0]['ap']:.3f}) "
        f"and {ca[1]['dropped']} (→ {ca[1]['ap']:.3f});",
        f"- **checks how much the regularization strength matters** (best on {yr(al['selected_on'])}, reported on "
        f"{yr(al['reported_on'])}; a sensitivity check, since the earlier test's outcomes arrive after the later forecast): "
        f"strength {al['chosen_alpha']:g} gives AP {g[al['chosen_alpha']]['ap_report']:.3f} against "
        f"{g[al['in_use']]['ap_report']:.3f} for the fixed strength in use ({al['in_use']:g}).",
        "",
        "[`docs/MODEL_CARDS.md`](docs/MODEL_CARDS.md) is generated from the same results on every build, and a test "
        "fails if it is stale.",
    ]
    pi = m["pax_interval"]
    pi_text = (f"Every passenger estimate also carries an **80% range** from split conformal prediction "
               f"([`conformal.py`](src/route_radar/conformal.py)): calibrated on the {pi['calibration']['n']:,} routes "
               f"launched after {yr(pi['calibration']['window'])}, it held the real figure for "
               f"{pct(pi['test']['coverage'], 0)} of the {pi['test']['n']:,} launched after {yr(pi['test']['window'])}, "
               f"which the calibration never saw. The range is wide ({math.exp(pi['live']['lo']):.2f}× to "
               f"{math.exp(pi['live']['hi']):.1f}× the estimate), which is what single-route demand forecasting from "
               "public data supports.")
    X = m["effects_diagnostics"]
    sp = sorted(X["by_span"].items())
    pt = X["pre_trend"]
    if pt is None:
        raise SystemExit("readme_numbers: no pre-trend in meta.effects_diagnostics; rebuild before generating the README")
    rng = lambda v: f"{lpct(v['effect'])}, 90% range {lpct(v['lo'])} to {lpct(v['hi'])}"  # noqa: E731
    flat = all(pt[k]["lo"] <= 0 <= pt[k]["hi"] for k in ("stimulation_lead", "entry_fares_lead"))
    last_span, last = sp[-1][0].replace("->", "→"), sp[-1][1]
    stim_series = "; ".join(f"{lpct(v['stimulation']['effect'], 0)} over {k.replace('->', '→')}" for k, v in sp)
    lfare = last["entry_fares_any"]
    diag = (f"Checks on that reading ([`effects.py`](src/route_radar/effects.py) `diagnostics`): over the two years "
            f"*before* service changed ({pt['lead_span'].replace('->', '→')}), the pairs treated in "
            f"{pt['span'].replace('->', '→')} moved {'with' if flat else 'differently from'} their controls (travel "
            f"{rng(pt['stimulation_lead'])}; fares {rng(pt['entry_fares_lead'])}); and shuffling which pairs count as "
            "treated inside each distance and size cell, 500 times, gives effects this large with probability "
            f"{X['permutation_p']['stimulation']:.3f} for travel and {X['permutation_p']['entry_fares_any']:.3f} for "
            f"fares. One check cuts the other way: the effects change by period. A first nonstop grew travel "
            f"{stim_series}; one more airline changed fares {lpct(lfare['effect'])} over {last_span} (90% range "
            f"{lpct(lfare['lo'])} to {lpct(lfare['hi'])}). The pooled figures lean on the rebound from the 2020–21 "
            "collapse in travel and probably overstate what a launch adds in a normal year; they stay in the sizing "
            "because they made estimates more accurate on real launches, and the validation report prints this caveat "
            "from the data on every build. These remain observational estimates: airlines choose where to fly.")
    fp = m.get("data_fingerprint") or {}
    return {
        "unc_block": "\n".join(unc), "pi_text": pi_text, "diag_text": diag, "n_spans": str(len(sp)),
        "stim_trend": f"{lpct(last['stimulation']['effect'], 0)} and {lpct(lfare['effect'])} over {last_span} alone",
        "fp": fp.get("sha256", "n/a")[:16], "fp_n": str(fp.get("n_files", "n/a")),
    }


def main() -> None:
    m = json.loads((ROOT / "site/data/meta.json").read_text())
    net = json.loads((ROOT / "site/data/network.json").read_text())
    tb = json.loads((ROOT / "site/data/transborder.json").read_text())
    con = duckdb.connect(str(ROOT / "data/route_radar.duckdb"), read_only=True)
    L, C = m["backtest"]["launch"]["folds"], m["backtest"]["cut"]["folds"]
    fold_rows = "\n".join(f"| {i + 1} | {', '.join(f['train_windows'])} | {f['test_window']} | {f['outcome_window']} |"
                          for i, f in enumerate(L))
    p20 = []
    for kind, folds, what, base in (("Launch picks that launched", L, "launch", "biggest unserved markets"),
                                    ("Cut picks that were cut", C, "cut", "emptiest routes")):
        for i, f in enumerate(folds):
            p20.append(f"| {kind if i == 0 else ''} | {f['test_window']} | **{pct(f['p_at_20_model'])}** | "
                       f"{pct(f['p_at_20_baseline'])} ({base}) | {pct(f['p_at_20_random'])} |")
    ap_rows = "\n".join(
        f"| {label if i == 0 else ''} | {f['test_window']} | **{f['model']['ap']:.3f}** | {f['baseline']['ap']:.3f} | "
        f"{f['random']['ap']:.3f} | {f['model']['auc']:.2f} | {f['gbm']['ap']:.3f} |"
        for label, folds in (("Launches", L), ("Cuts", C)) for i, f in enumerate(folds))
    lose = [f"launches in {f['test_window']}" if folds is L else f"cuts in {f['test_window']}"
            for folds in (L, C) for f in folds if f["model"]["ap"] < f["baseline"]["ap"]]
    ap_note = (f"The baseline edges the model on average precision for {'; '.join(lose)}, while the top-20 picks still "
               "beat it clearly. " if lose else "")
    sb = m["sizing_backtest"]
    s = sb[sb["chosen"]]
    med = -s["median_log_err"]
    e = m["effects"]
    acts = con.execute("SELECT sum((action = 'Cut')::int), sum((cut_votes BETWEEN 1 AND 3)::int) FROM route_actions").fetchone()
    nchk = subprocess.run(["uv", "run", "route-radar", "verify"], cwd=ROOT, capture_output=True, text=True).stdout
    found = re.search(r"(\d+) checks:", nchk)
    if not found:
        raise SystemExit("readme_numbers: route-radar verify printed no check count:\n" + nchk[-500:])
    n_checks = found.group(1)
    db1b_latest = re.search(r"latest quarter (\d{4})_(\d)", nchk)
    if not db1b_latest:
        raise SystemExit("readme_numbers: verify output has no DB1B latest quarter")
    db1b_latest = f"{['Mar', 'Jun', 'Sep', 'Dec'][int(db1b_latest.group(2)) - 1]} {db1b_latest.group(1)}"
    vals = dict(
        fold_rows=fold_rows, p20_rows="\n".join(p20), ap_rows=ap_rows, ap_note=ap_note,
        sz_n=f"{s['n']:,}", test_window=m["windows"]["test"], outcome_window=L[-1]["outcome_window"],
        sz_med=(f"{pct(abs(math.expm1(med)), 0)} {'below' if med < 0 else 'above'}"),
        sz_within=pct(s["within_1_5x"], 0), sz_pp=pct(s["profitable_when_predicted"], 0),
        sz_pn=pct(s["profitable_when_not_predicted"], 0),
        spans=", ".join(x.replace("->", "→") for x in e["spans"]),
        stim=pct(math.expm1(e["stimulation"]["effect"]), 0),
        stim_ci=f"90% range {pct(math.expm1(e['stimulation']['lo']), 0)}–{pct(math.expm1(e['stimulation']['hi']), 0)}",
        stim_n=f"{e['stimulation']['n_treated']:,}", fare=pct(-math.expm1(e["entry_fares_any"]["effect"])),
        fare_lcc=pct(-math.expm1(e["entry_fares_low_cost"]["effect"])),
        cuts=f"{int(acts[0]):,}", fragile=f"{int(acts[1]):,}",
        db_mb=f"{(ROOT / 'data/route_radar.duckdb').stat().st_size / 1e6:.0f}", n_checks=n_checks, db1b_latest=db1b_latest,
        hl_launch=pct(L[-1]["p_at_20_model"], 0), hl_launch_base=pct(L[-1]["p_at_20_baseline"], 0),
        hl_cut=pct(C[-1]["p_at_20_model"], 0), hl_cut_base=pct(C[-1]["p_at_20_baseline"], 0),
        hl_window=L[-1]["test_window"], hl_outcome=L[-1]["outcome_window"],
        n_pairs=f"{net['n_routes']:,}", n_airlines=str(len(m["airlines"])),
        tb_pax=f"{tb['totals']['pax_live'] / 1e6:.1f} million",
        tb_chg=f"{'+' if tb['totals']['pax_live'] >= tb['totals']['pax_before'] else '−'}{pct(abs(tb['totals']['pax_live'] / tb['totals']['pax_before'] - 1), 0)}",
        tb_p20=pct(tb["folds"][-1]["p_at_20_model"], 0), tb_base=pct(tb["folds"][-1]["p_at_20_baseline"], 0),
        pc_lo=pct(min(b["made_money"] for b in m["profit_calibration"]["bands"]), 0),
        pc_hi=pct(max(b["made_money"] for b in m["profit_calibration"]["bands"]), 0),
        g_routes=f"{m['global']['training_routes']:,}", g_year=g_when(m["global"].get("windows", {})),
        g_within=pct(m["global"]["bands"]["far"]["within_band"], 0),
        g_lo=f"{m['global']['bands']['far']['p10']:.2f}", g_hi=f"{m['global']['bands']['far']['p90']:.2f}",
    )
    vals.update(evaluation_text(m, con))
    led = json.loads((ROOT / "site/data/ledger/index.json").read_text())
    gled = json.loads((ROOT / "site/data/ledger/global-index.json").read_text())
    b0, g0 = led["books"][0], gled["books"][0]
    n_wd = b0.get("n_withdrawn", 0)
    n_us = len(b0["us"]) + len(b0.get("canada", [])) - n_wd
    scored = [x for x in b0["us"] + b0.get("canada", []) if x.get("launched") is not None]
    vals.update(
        fr_us_n=str(n_us) + (f" ({n_wd} more withdrawn on publication day, kept with the reason)" if n_wd else ""), fr_us_pub=b0["published"], fr_us_thru=b0["data_through_label"],
        fr_us_rule=b0["rule"],
        fr_us_status=(f"{sum(1 for x in scored if x['launched'])} of {len(scored)} scored picks have launched"
                      if scored else f"no months of data after {b0['data_through_label']} yet, so none is scored"),
        fr_g_n=str(g0["n"]) + (f" ({g0['n_withdrawn']} more withdrawn because they fly now or flew recently, kept with the reason)" if g0.get("n_withdrawn") else ""), fr_g_pub=g0["published"], fr_g_year=str(g0["data_year"]), fr_g_rule=g0["rule"],
        fr_g_status=((f"{g0['hits']} counted at 10,000+ so far in sources' newest 12 months; " if g0["hits"] else "")
                     + ("final score waits for " + " and ".join(g0.get("sources_behind") or ["sources"]) + f", whose route figures still end in {g0['data_year']}"
                        if g0.get("sources_behind") else "waiting for sources to publish totals after " + str(g0["data_year"])) if g0["pending"]
                     else f"{g0['hits']} of {g0['n']} have reached that level"),
    )
    tpl = (ROOT / "docs/templates/README.md").read_text()
    out = re.sub(r"\{(\w+)\}", lambda mm: vals[mm.group(1)] if mm.group(1) in vals else mm.group(0), tpl)
    left = re.findall(r"\{(\w+)\}", out)
    if left:
        raise SystemExit(f"unfilled: {left}")
    (ROOT / "README.md").write_text(out)
    print("README.md written")


if __name__ == "__main__":
    main()
