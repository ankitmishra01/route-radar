"""Model cards (docs/MODEL_CARDS.md), generated from the published meta.json on every export.

Nothing here is typed by hand: every number comes from the same file the site reads, so the card
cannot drift from the model it describes. tests/test_model_cards.py fails if the committed card is
stale.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .config import ROOT, SITE_DATA
from .model import RouteModel

OUT = ROOT / "docs" / "MODEL_CARDS.md"
Json = dict[str, Any]


def _yr(y: int) -> str:
    return f"Oct {y - 1}–Sep {y}"


def _pct(c: Json) -> str:
    return f"{c['value']:.1%} (95% CI {c['lo']:.1%} to {c['hi']:.1%})"


def _pts(c: Json) -> str:
    return f"{c['value'] * 100:+.1f} pts (95% CI {c['lo'] * 100:+.1f} to {c['hi'] * 100:+.1f}; one-sided p = {c['p_one_sided']:.3f})"


def _card(kind: str, title: str, what: str, baseline: str, m: Json) -> str:
    ev, mod = m["evaluation"][kind], m["models"][kind]
    spec, last = ev["spec_folds"][-1], ev["folds"][-1]
    cal = last["calibration"]
    abl = sorted(ev["ablation"][1:], key=lambda a: a["delta_ap"])[:3]
    recal = ev["recalibration"]
    alpha = ev["alpha_search"]
    if alpha and "in_use" not in alpha:  # results written before in_use was recorded
        alpha = {**alpha, "in_use": float(RouteModel.alpha)}
    lines = [
        f"## {title}",
        "",
        f"**Predicts:** {what}",
        "",
        f"**Type:** logistic regression (L2, strength {alpha['in_use'] if alpha else 2.0:g}) on {len(mod['features'])} standardized inputs, clipped at ±5 "
        "standard deviations, plus one indicator per airline. Inputs: " + ", ".join(f"`{f}`" for f in mod["features"]) + ".",
        "",
        "**Intended use:** ranking routes for a closer look by airport route-development teams, analysts and "
        "students. **Not for** launching, pricing or cutting a route: airlines decide with private data this model "
        "does not have.",
        "",
        "### Out-of-time performance",
        "",
        f"Headline (the site's pre-specified fold: trained on {', '.join(_yr(y) for y in spec['train'])}, "
        f"tested on {_yr(spec['test'])}, outcomes two years later):",
        "",
        f"- Top-20 hit rate per airline, pooled: {_pct(spec['p_at_20']['model'])}",
        f"- Baseline ({baseline}): {_pct(spec['p_at_20']['baseline'])}",
        f"- Model minus baseline: {_pts(spec['p_at_20']['model_minus_baseline'])}",
        "",
        f"Expanding-window check (trained on {', '.join(_yr(y) for y in last['train'])}, tested on {_yr(last['test'])}):",
        "",
        f"- Top-20 hit rate: {_pct(last['p_at_20']['model'])}; average precision {last['ap']['model']['value']:.3f} "
        f"(95% CI {last['ap']['model']['lo']:.3f} to {last['ap']['model']['hi']:.3f}); AUC {last['auc']['model']['value']:.3f}",
        f"- Gradient-boosted challenger (monotone constraints): top-20 {_pct(last['p_at_20']['challenger'])}; "
        f"challenger minus model {_pts(last['challenger_vs_model_p_at_20'])}",
        f"- Champion: **{'challenger' if ev['champion'] == 'challenger' else 'logistic regression'}**. Rule: {ev['champion_rule']}.",
        "",
        "### Calibration",
        "",
        f"- Real rate {cal['base_rate']:.2%}, mean predicted {cal['mean_predicted']:.2%}",
        f"- Brier {cal['brier']['value']:.4f}; log loss {cal['log_loss']['value']:.4f}; expected calibration error "
        f"{cal['ece']['value'] * 100:.2f} pts (95% CI {cal['ece']['lo'] * 100:.2f} to {cal['ece']['hi'] * 100:.2f})",
    ]
    if recal:
        lines.append(f"- Isotonic recalibration fitted on {_yr(recal['fit_on'])}, tested on {_yr(recal['tested_on'])}: "
                     f"calibration error {recal['ece_before'] * 100:.2f} → {recal['ece_after'] * 100:.2f} pts; "
                     f"{'adopted' if recal['adopted'] else 'not adopted'}")
    lines += ["", "### What drives it", "",
              "Largest losses in average precision when one group of inputs is removed and the model refitted:", ""]
    lines += [f"- {a['dropped']}: {a['delta_ap']:+.3f}" for a in abl]
    if alpha:
        g = {r["alpha"]: r for r in alpha["grid"]}
        lines += ["", f"Regularization (a sensitivity check, not a forecast-time choice: {_yr(alpha['selected_on'])} outcomes "
                      f"arrive after a {_yr(alpha['reported_on'])} forecast is made): strength {alpha['chosen_alpha']:g} scores best on "
                      f"{_yr(alpha['selected_on'])}; on {_yr(alpha['reported_on'])} it gives average precision "
                      f"{g[alpha['chosen_alpha']]['ap_report']:.3f} against {g[alpha['in_use']]['ap_report']:.3f} for the strength in use "
                      f"({alpha['in_use']:g}), which stays fixed."]
    lines += ["", "### Limits", "",
              "- Rare events: launch picks are right a minority of the time even in the best test; intervals are wide.",
              "- Only two out-of-time tests exist (outcomes need two years), and one trains on the 2021 recovery year.",
              "- Associations, not causes: airlines choose where to fly with information the inputs do not see.",
              ""]
    return "\n".join(lines)


def render(meta: Json) -> str:
    fp = meta.get("data_fingerprint") or {}
    head = [
        "# Route Radar model cards",
        "",
        f"Generated from `site/data/meta.json` (build {meta['generated']}; input data fingerprint "
        f"`{fp.get('sha256', 'n/a')[:16]}` over {fp.get('n_files', 'n/a')} files). Do not edit by hand: "
        "`route-radar export` rewrites this file.",
        "",
        f"Evaluation method: {meta['evaluation']['method']}; {meta['evaluation']['bootstrap_draws']} bootstrap draws, "
        f"seed {meta['evaluation']['seed']}.",
        "",
    ]
    return "\n".join(head) + "\n" + _card(
        "launch", "Launch model", "the chance an airline starts regular nonstop service on a route it does not fly, "
        "within two years.", "largest unserved passenger market", meta) + "\n" + _card(
        "cut", "Cut model", "the chance an airline stops flying a route it flies today, within two years.",
        "lowest load factor", meta)


def write(site_data: Path = SITE_DATA) -> Path:
    meta = json.loads((site_data / "meta.json").read_text())
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(render(meta))
    return OUT
