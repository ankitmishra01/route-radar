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

def pct(x: float, d: int = 1) -> str:
    return f"{100 * x:.{d}f}%"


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
    n_checks = re.search(r"(\d+) checks:", nchk).group(1)
    db1b_latest = re.search(r"latest quarter (\d{4})_(\d)", nchk)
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
