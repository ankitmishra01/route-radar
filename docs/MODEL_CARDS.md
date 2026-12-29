# Route Radar model cards

Generated from `site/data/meta.json` (build 2026-12-29; input data fingerprint `06a2f96a36bcd527` over 44 files). Do not edit by hand: `route-radar export` rewrites this file.

Evaluation method: rolling-origin (expanding window) folds; 95% percentile bootstrap intervals; precision@20 resamples airlines then picks; AP/AUC/calibration resample routes stratified by outcome; differences are paired; 1000 bootstrap draws, seed 20261228.

## Launch model

**Predicts:** the chance an airline starts regular nonstop service on a route it does not fly, within two years.

**Type:** logistic regression (L2, strength 2) on 16 standardized inputs, clipped at ±5 standard deviations, plus one indicator per airline. Inputs: `log_od`, `log_mkt_od`, `log_grav`, `brand_od_share`, `log_brand_od`, `log_dist`, `dist_ratio`, `fare_per_mile`, `n_comp_all`, `log_comp_seats`, `hub_big`, `hub_small`, `both_stations`, `prev_served`, `brand_growth`, `nonstop_share`.

**Intended use:** ranking routes for a closer look by airport route-development teams, analysts and students. **Not for** launching, pricing or cutting a route: airlines decide with private data this model does not have.

### Out-of-time performance

Headline (the site's pre-specified fold: trained on Oct 2021–Sep 2022, tested on Oct 2023–Sep 2024, outcomes two years later):

- Top-20 hit rate per airline, pooled: 23.6% (95% CI 13.6% to 34.5%)
- Baseline (largest unserved passenger market): 9.1% (95% CI 1.8% to 18.2%)
- Model minus baseline: +14.5 pts (95% CI +1.8 to +27.7; one-sided p = 0.013)

Expanding-window check (trained on Oct 2020–Sep 2021, Oct 2021–Sep 2022, tested on Oct 2023–Sep 2024):

- Top-20 hit rate: 19.5% (95% CI 11.4% to 28.6%); average precision 0.099 (95% CI 0.085 to 0.119); AUC 0.867
- Gradient-boosted challenger (monotone constraints): top-20 23.6% (95% CI 12.7% to 36.4%); challenger minus model +4.1 pts (95% CI -6.4 to +16.8; one-sided p = 0.241)
- Champion: **logistic regression**. Rule: the gradient-boosted challenger replaces the logistic model only if its whole 95% precision@20 interval on the latest fold sits above the logistic model's interval.

### Calibration

- Real rate 0.97%, mean predicted 1.20%
- Brier 0.0093; log loss 0.0442; expected calibration error 0.34 pts (95% CI 0.30 to 0.41)
- Isotonic recalibration fitted on Oct 2022–Sep 2023, tested on Oct 2023–Sep 2024: calibration error 0.34 → 0.44 pts; not adopted

### What drives it

Largest losses in average precision when one group of inputs is removed and the model refitted:

- network: -0.034
- geography and fleet: -0.012
- fares: -0.008

Regularization (a sensitivity check, not a forecast-time choice: Oct 2022–Sep 2023 outcomes arrive after a Oct 2023–Sep 2024 forecast is made): strength 30 scores best on Oct 2022–Sep 2023; on Oct 2023–Sep 2024 it gives average precision 0.098 against 0.099 for the strength in use (2), which stays fixed.

### Limits

- Rare events: launch picks are right a minority of the time even in the best test; intervals are wide.
- Only two out-of-time tests exist (outcomes need two years), and one trains on the 2021 recovery year.
- Associations, not causes: airlines choose where to fly with information the inputs do not see.

## Cut model

**Predicts:** the chance an airline stops flying a route it flies today, within two years.

**Type:** logistic regression (L2, strength 2) on 19 standardized inputs, clipped at ±5 standard deviations, plus one indicator per airline. Inputs: `lf`, `lf_gap`, `log_pax`, `pax_yoy`, `deps_yoy`, `new_route`, `months_frac`, `late_share`, `n_comp`, `comp_seat_share`, `brand_od_share`, `log_od`, `log_dist`, `dist_ratio`, `hub_big`, `hub_small`, `brand_growth`, `margin_pct`, `prev_served`.

**Intended use:** ranking routes for a closer look by airport route-development teams, analysts and students. **Not for** launching, pricing or cutting a route: airlines decide with private data this model does not have.

### Out-of-time performance

Headline (the site's pre-specified fold: trained on Oct 2021–Sep 2022, tested on Oct 2023–Sep 2024, outcomes two years later):

- Top-20 hit rate per airline, pooled: 50.9% (95% CI 38.2% to 64.6%)
- Baseline (lowest load factor): 36.4% (95% CI 22.7% to 51.8%)
- Model minus baseline: +14.5 pts (95% CI +3.6 to +25.0; one-sided p = 0.004)

Expanding-window check (trained on Oct 2020–Sep 2021, Oct 2021–Sep 2022, tested on Oct 2023–Sep 2024):

- Top-20 hit rate: 48.6% (95% CI 36.4% to 60.5%); average precision 0.413 (95% CI 0.371 to 0.464); AUC 0.872
- Gradient-boosted challenger (monotone constraints): top-20 53.6% (95% CI 40.5% to 65.5%); challenger minus model +5.0 pts (95% CI -4.5 to +15.5; one-sided p = 0.162)
- Champion: **logistic regression**. Rule: the gradient-boosted challenger replaces the logistic model only if its whole 95% precision@20 interval on the latest fold sits above the logistic model's interval.

### Calibration

- Real rate 7.66%, mean predicted 5.28%
- Brier 0.0566; log loss 0.2025; expected calibration error 2.40 pts (95% CI 2.14 to 2.74)
- Isotonic recalibration fitted on Oct 2022–Sep 2023, tested on Oct 2023–Sep 2024: calibration error 2.40 → 3.84 pts; not adopted

### What drives it

Largest losses in average precision when one group of inputs is removed and the model refitted:

- traffic trend: -0.046
- airline fixed effects: -0.044
- network: -0.020

Regularization (a sensitivity check, not a forecast-time choice: Oct 2022–Sep 2023 outcomes arrive after a Oct 2023–Sep 2024 forecast is made): strength 1 scores best on Oct 2022–Sep 2023; on Oct 2023–Sep 2024 it gives average precision 0.410 against 0.413 for the strength in use (2), which stays fixed.

### Limits

- Rare events: launch picks are right a minority of the time even in the best test; intervals are wide.
- Only two out-of-time tests exist (outcomes need two years), and one trains on the 2021 recovery year.
- Associations, not causes: airlines choose where to fly with information the inputs do not see.
