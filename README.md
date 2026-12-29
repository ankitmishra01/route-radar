# Route Radar

**Which airline routes should exist, anywhere in the world, and would they pay?** Route Radar checks any pair of airports against official passenger counts (US DOT, UK CAA, Eurostat, India's DGCA, Brazil's ANAC, Australia's BITRE, Taiwan's CAA) and current airport timetables, estimates the routes no source counts with a model tested on regions it never saw, and works out what every US airline route earns and costs from the airlines' own reports to the US government. Its predictions are frozen in public before the outcome data exists, and 90 automated checks run on every build.

[![Live site](https://img.shields.io/badge/live%20site-open-b0136f)](https://ankitmishra01.github.io/route-radar/)
[![Tests](https://github.com/ankitmishra01/route-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/ankitmishra01/route-radar/actions/workflows/ci.yml)
[![Monthly refresh](https://github.com/ankitmishra01/route-radar/actions/workflows/refresh.yml/badge.svg)](https://github.com/ankitmishra01/route-radar/actions/workflows/refresh.yml)
[![Release](https://img.shields.io/github/v/release/ankitmishra01/route-radar)](https://github.com/ankitmishra01/route-radar/releases/latest)
[![License: MIT](https://img.shields.io/badge/license-MIT-13294b)](LICENSE)
![Python 3.12](https://img.shields.io/badge/python-3.12-13294b)

[![Route Radar: the busiest routes in the world, and a search for any pair of airports](docs/img/hero.png)](https://ankitmishra01.github.io/route-radar/)

**Try it:** [Sydney–London](https://ankitmishra01.github.io/route-radar/check.html#check=SYD-LHR) (Qantas' 22-hour Project Sunrise: what makes it pay) · [Tokyo–Santiago](https://ankitmishra01.github.io/route-radar/check.html#check=NRT-SCL) (beyond every airliner's reach: the one-stop options) · [Cape Town–Taipei](https://ankitmishra01.github.io/route-radar/check.html#check=CPT-TPE) (an estimate with its tested range) · [Boston–Austin](https://ankitmishra01.github.io/route-radar/check.html#check=BOS-AUS) (a route three airlines already fight over) · [New Orleans–Louisville](https://ankitmishra01.github.io/route-radar/check.html#check=MSY-SDF) (a route nobody flies that the model likes) · [Hartford–Toronto](https://ankitmishra01.github.io/route-radar/check.html#check=BDL-YYZ) (the top pick in the frozen Canada–US list) · [New York–Mauritius](https://ankitmishra01.github.io/route-radar/check.html#check=JFK-MRU) (an international pair, lower confidence)

## Highlights

- **Any pair of airports, worldwide.** Search any city or airport code (Hyderabad to Addis Ababa, Mumbai to Nairobi). Latest-12-month (to Nov 2026; Eurostat route tables 2024) passenger counts where the US DOT, the UK Civil Aviation Authority, Eurostat, India's DGCA, Brazil's ANAC, Australia's BITRE or Taiwan's CAA publish them, each refreshed every January and July; whether a nonstop is scheduled now, from the destination tables on English Wikipedia's airport pages (crowd-edited, read monthly, CC BY-SA 4.0), so a route no agency counts (Jakarta–Bali) or one Eurostat stopped listing (Paris–Cape Town) is never called unflown; elsewhere an estimate learned from 13,479 flown routes, with a likely range that held 80% of real routes in regions the model never saw (0.29x–3.35x the estimate). Plus the chance comparable pairs have a nonstop, one-stop alternatives, and a break-even panel (aircraft, flights, seats filled, fares by cabin) that prints every step of its sums. An ultra-long-haul list ranks every pair 7,500–10,580 miles apart.
- **India and Europe, costed with their own airlines' numbers.** Every route India's DGCA, Eurostat and the UK CAA count, its likeliest new nonstops, and an estimated profit at IndiGo's, easyJet's, Ryanair's or Wizz Air's published costs and fares. Each airline's cost lines are split into what drives them (per passenger, per km, per flying hour, per seat) from its own annual report, so a 300-mile hop and a 1,500-mile trip are each costed the way that airline's accounts say. Any route check up to 2,500 miles shows "Who could make it pay": the same route at each airline's costs and fares side by side.
- **"New" means new for the two cities.** A route is listed as new only if no airport in either city already links them (IATA's city groups: New York is JFK, Newark and LaGuardia), and a check runs on every build to keep it that way.
- **It is tested against what airlines really did.** Scored on Oct 2023 – Sep 2024 with a model that saw only earlier years, each airline's top 20 launch picks came true 24% of the time by Oct 2025 – Sep 2026, against 9% for a simple baseline. Top 20 cut picks: 51% vs 36%.
- **The money adds up.** Revenue and cost for every scheduled route in the database sum to what each airline reported to the US Department of Transportation (Form 41), to the dollar. The airline pages show regular routes only, so their totals fall a little short.
- **Its uncertainty is measured, not guessed.** Each new route carries a chance of making money read off past launches: from 29% in the lowest band to 65% in the highest.
- **Market effects come from the data.** Measured on real entries, not assumed: a first nonstop grows travel between two airports by 75%, and one more airline cuts average fares by 4.8% (difference-in-differences, pooled over 3 periods; +24% and −0.9% over 2024→2026 alone).
- **Canada–US too.** Every airline on both sides of the border (Air Canada, WestJet, Porter, Flair and the US airlines): 28.3 million passengers a year, −11% on before COVID, plus a launch model whose top 20 picks came true 30% of the time in the latest test, against 15% for a rule of thumb. Statistics Canada's city-pair trip counts feed the model.
- **Everything is checked on every build.** 90 automated data checks run before publishing; 3,532 airport pairs across 11 airlines, refreshed monthly by a GitHub Action.
- **Connections, not just two cities.** A long flight fills partly with people changing planes, so Delhi–Paris works where Delhi–Nice doesn't. The passenger model now counts each end's year-round nonstops abroad from airport timetables (the pair's own route left out). Tested on whole regions it never saw, its median error fell or held everywhere: UK 1.97× to 1.89×, Canada 1.86× to 1.71×, southern Europe 1.70× to 1.66×, Australia 2.14× to 1.99×, India 2.16× to 2.10×, Asia/Africa/Latin America 1.93× to 1.87×, Brazil 2.10× unchanged. Counting all destinations instead made Brazil worse (2.54×): Europe's airport pages list many seasonal holiday routes, and Brazil's domestic network has few, busy routes. Nearby hubs are a stated rule rather than a model input, because as an input they made Brazil and Australia worse. A route check names any airport within 400 km of either end that already flies to the other city ("Nearby airports already fly it": Ottawa–Delhi shows Montreal and Toronto), lists the connections through those hubs first, and the World page names them beside each idea.
- **A landing page for airports and airlines.** The home page says who it is for (airport route-development teams, network planners, investors and students), shows a worked example computed live by the route checker's own code (Antalya–Rome: travellers, the plane that pays best, profit at each airline's costs), how it works, the forecast score and an FAQ. The route checker itself is at `check.html`; old `#check=` links forward there.
- **Forecast page: can you beat the model?** Round 1 replays the model's 22 real calls from the
  backtest (one new route and one route to drop per US airline, Oct 2023 – Sep 2024 data) and scores
  you against the model with the Brier score at once (model 0.296, naive base rate 0.406; lower is
  better). Round 2 asks about the open picks, checked as new DOT and world data arrives. No sign-up;
  answers stay in the browser, with a share link.
- **Every data table downloads as CSV**, with raw values and the current filters applied; pages load
  only the data they need, so phones download far less (the world page fell from 4.5 MB to 1.0 MB).

## How it fits together

```mermaid
flowchart LR
  subgraph S[Public data]
    T[BTS T-100 flights]
    D[DB1B 10% ticket sample]
    F[Form 41 airline P&L and costs]
    E[DOT Essential Air Service]
  end
  S --> I[ingest] --> DB[(DuckDB)]
  DB --> B[build: route economics, market effects, launch and cut models, backtests]
  B --> V{{verify: data checks}}
  V -->|all pass| X[export JSON] --> W[static site on GitHub Pages]
  B --> R[Release: DuckDB + Parquet]
  A[Monthly GitHub Action] -.-> I
```

To cite or teach with it, see [`CITATION.cff`](CITATION.cff) and the [teaching notebook](notebooks/route_radar_exercises.ipynb).

## What it does

For every airline it answers the questions network planners ask:

1. **Where should we fly next?** Routes the airline doesn't fly yet, ranked by how likely an airline in its position is to launch them, among routes estimated to make money after the connecting tickets they would take from the airline's other flights.
2. **What should we do with each route we fly?** One action per route (Keep, Trim some months, Reprice, Watch, Cut, or Subsidized), with the reason, the route's revenue, cost, margin, break-even load factor and the connecting revenue it feeds to other flights.
3. **When should we fly it?** Month-by-month margins show which months lose money, so a route can be trimmed seasonally instead of cut.

It also has a **Route Checker**: pick any two airports for a verdict with reasons, the best-placed airline, its schedule, revenue, cost, margin, margin per airborne hour, break-even fare and load factor, the chance it makes money, and the best season. You can change the fare, frequency, aircraft and price elasticity and **download the workings as an Excel file with live formulas**. It works for international pairs too (e.g. New York–Mauritius), with lower confidence. An **All airlines** view ranks every new route, every route action and every large airport, and a **Canada–US** view covers transborder traffic by airline, the most likely next routes and the routes lost since 2019.

The site has one page per question, so each can be shared on its own: [Check a route](https://ankitmishra01.github.io/route-radar/check.html) · [New routes worldwide](https://ankitmishra01.github.io/route-radar/world.html) · [Airline plans](https://ankitmishra01.github.io/route-radar/airlines.html) · [All US routes](https://ankitmishra01.github.io/route-radar/us-routes.html) · [Canada–US](https://ankitmishra01.github.io/route-radar/canada.html) · [India](https://ankitmishra01.github.io/route-radar/india.html) · [Europe](https://ankitmishra01.github.io/route-radar/europe.html) · [Track record](https://ankitmishra01.github.io/route-radar/track-record.html) · [Method and data](https://ankitmishra01.github.io/route-radar/method.html) · [Model validation report](https://ankitmishra01.github.io/route-radar/validation.html) (each model's purpose, data, out-of-sample tests, monitoring and limits, in the structure model-risk guidelines such as OSFI E-23 and SR 11-7 use) · [About this build](https://ankitmishra01.github.io/route-radar/about.html). The pages are written from `pages/*.html` by `scripts/build_pages.py`.

Database download: [latest release](https://github.com/ankitmishra01/route-radar/releases/latest) · Teaching notebook: [`notebooks/route_radar_exercises.ipynb`](notebooks/route_radar_exercises.ipynb)

Built end to end with [Claude Code](https://claude.com/claude-code).

## Does it work?

The models were tested twice, each time trained only on what was known at the test date and scored against what airlines actually did two years later.

| Fold | Trained on | Tested on | Checked against |
|---|---|---|---|
| 1 | Oct 2020 – Sep 2021 | Oct 2022 – Sep 2023 | Oct 2024 – Sep 2025 |
| 2 | Oct 2021 – Sep 2022 | Oct 2023 – Sep 2024 | Oct 2025 – Sep 2026 |

**Share of each airline's top 20 picks that came true two years later:**

| | Fold | Route Radar | Simple baseline | Random |
|---|---|---|---|---|
| Launch picks that launched | Oct 2022 – Sep 2023 | **16.2%** | 7.3% (biggest unserved markets) | 0.8% |
|  | Oct 2023 – Sep 2024 | **23.6%** | 9.1% (biggest unserved markets) | 0.9% |
| Cut picks that were cut | Oct 2022 – Sep 2023 | **38.5%** | 29.2% (emptiest routes) | 10.8% |
|  | Oct 2023 – Sep 2024 | **50.9%** | 36.4% (emptiest routes) | 9.5% |

**Average precision across all candidates** (rewards ranking every real launch or cut high, not just the top 20):

| | Fold | Route Radar | Baseline | Random | AUC | Gradient-boosted trees |
|---|---|---|---|---|---|---|
| Launches | Oct 2022 – Sep 2023 | **0.046** | 0.043 | 0.010 | 0.84 | 0.069 |
|  | Oct 2023 – Sep 2024 | **0.090** | 0.038 | 0.009 | 0.84 | 0.100 |
| Cuts | Oct 2022 – Sep 2023 | **0.356** | 0.216 | 0.070 | 0.87 | 0.309 |
|  | Oct 2023 – Sep 2024 | **0.478** | 0.266 | 0.071 | 0.90 | 0.464 |

**How sure are these numbers?** Every headline carries a 95% interval from a two-stage cluster bootstrap (1,000 draws: resample airlines, then picks within each airline, so the interval respects that one airline's 20 picks are not 20 independent trials), and every comparison with the baseline is paired (both rankings scored on the same resampled picks), with a one-sided p-value. Code in [`evaluation.py`](src/route_radar/evaluation.py); the site's [validation report](https://ankitmishra01.github.io/route-radar/validation.html#v-unc) shows every interval, regenerated on each build.

| Top 20 per airline | Tested on | Route Radar (95% CI) | Baseline (95% CI) | Difference (95% CI) | One-sided p |
|---|---|---|---|---|---|
| Launches | Oct 2023 – Sep 2024 | 23.6% (13.6–34.5) | 9.1% (1.8–18.2) | +14.5 pts (+1.8 to +27.7) | 0.013 |
|  | Oct 2022 – Sep 2023 | 16.2% (7.3–26.2) | 7.3% (0.4–17.7) | +8.8 pts (+2.3 to +16.2) | 0.006 |
| Cuts | Oct 2023 – Sep 2024 | 50.9% (38.2–64.6) | 36.4% (22.7–51.8) | +14.5 pts (+3.6 to +25.0) | 0.004 |
|  | Oct 2022 – Sep 2023 | 38.5% (26.5–50.0) | 29.2% (18.5–39.2) | +9.2 pts (+0.8 to +18.5) | 0.016 |

The intervals are wide: launches are rare (about 1 candidate in 100 to 110) and the latest test has 11 airlines, so one test year cannot pin a hit rate down to within a few points. The evaluation also:

- **re-tests on an expanding window** (trained on Oct 2020 – Sep 2021 and Oct 2021 – Sep 2022; tested on Oct 2023 – Sep 2024): launch top 20 19.5% (11.4–28.6), average precision 0.099 against 0.038 for the baseline;
- **runs a champion–challenger test** against gradient-boosted trees with monotone constraints (each input may only push the way the economics says). On launches the challenger scores 23.6% (12.7–36.4) at top 20 and AP 0.124; the difference, +4.1 pts (−6.4 to +16.8), is inside the noise. The rule, fixed before the test: the gradient-boosted challenger replaces the logistic model only if its whole 95% precision@20 interval on the latest fold sits above the logistic model's interval. Champion: logistic regression for both;
- **measures calibration** (Brier score, log loss, equal-mass expected calibration error with intervals, reliability curves) and tests isotonic recalibration out of time: fitted on Oct 2022 – Sep 2023 and tested on Oct 2023 – Sep 2024, it moved calibration error from 0.34 to 0.44 points, so it is not used;
- **ablates each group of inputs** and refits: for launches, dropping network costs the most (AP 0.099 → 0.064); for cuts, traffic trend (0.413 → 0.367) and airline fixed effects (→ 0.369);
- **checks how much the regularization strength matters** (best on Oct 2022 – Sep 2023, reported on Oct 2023 – Sep 2024; a sensitivity check, since the earlier test's outcomes arrive after the later forecast): strength 30 gives AP 0.098 against 0.099 for the fixed strength in use (2).

[`docs/MODEL_CARDS.md`](docs/MODEL_CARDS.md) is generated from the same results on every build, and a test fails if it is stale.

Route Radar keeps logistic regression even where trees score higher, because every pick can be explained in plain English and the same coefficients run in the browser. The site's **Does it work?** section shows a calibration chart for each fold. Builds are deterministic on a given machine: the same data gives the same numbers to the last digit. On a different platform (the monthly refresh runs on Linux), solver rounding moves estimates by about 0.01% and can swap the order of near-tied routes; the routes listed and every route's action stay the same.

**Are the dollar figures right?** The 570 routes airlines launched after the Oct 2023 – Sep 2024 window were sized with that window's data and compared with what they carried in Oct 2025 – Sep 2026. The median estimate was 2% above actual passengers. Single routes vary a lot: 21% of estimates were within 1.5× of the truth. Routes estimated to make money did so 64% of the time, against 33% for routes estimated to lose, so the site shows a **chance of making money**, measured on those launches: the share of routes with a similar estimated margin that made money. Every passenger estimate also carries an **80% range** from split conformal prediction ([`conformal.py`](src/route_radar/conformal.py)): calibrated on the 498 routes launched after Oct 2021 – Sep 2022, it held the real figure for 79% of the 570 launched after Oct 2023 – Sep 2024, which the calibration never saw. The range is wide (0.23× to 10.8× the estimate), which is what single-route demand forecasting from public data supports.

### Forecast record

Backtests can be tuned after the fact, so Route Radar also publishes picks *before* the outcome is known and scores them later. Each list is frozen in `site/data/ledger/` and attached to a GitHub release with its SHA-256 (the release can come a day after the list's commit; the commit date is the timestamp). `site/data/ledger/hashes.json` records each released hash, and `route-radar verify` fails unless every list is byte-identical to it. Withdrawals made after publishing go in a separate `<list>.withdrawn.json` file, so the frozen list itself never changes.

| List | Published | Picks | Counts as a hit when | Status |
|---|---|---|---|---|
| Airline launch picks (US and Canada–US), data through Sep 2026 | 2026-12-26 | 36 (2 more withdrawn on publication day, kept with the reason) | at least 8 departures a month for at least 3 months after Sep 2026 | no months of data after Sep 2026 yet, so none is scored |
| World region picks, from 2024 counts | 2026-12-27 | 23 (10 more withdrawn because they fly now or flew recently, kept with the reason) | a covering source counts at least 10,000 passengers a year on the pair, in a year after 2024 | 1 counted at 10,000+ so far in sources' newest 12 months; final score waits for ESTAT, whose route figures still end in 2024 |

The site's **Track record** panel shows every pick and its result as data arrives.

## How it works

**Data, all free and public:**

- **BTS T-100 Domestic Segment**: monthly seats, passengers, departures and airborne minutes per airline, aircraft type and airport pair, Jan 2018 – Sep 2026. Regional partners (SkyWest, Envoy, Republic...) are credited to the airline that sells their seats.
- **BTS DB1B Market**: a 10% sample of domestic tickets, giving true origin-to-destination demand (including travellers who connect today) and fares; every quarter from 2019, streamed so the multi-gigabyte files are never unzipped to disk.
- **BTS Form 41**: Schedule P-1.2 (each airline's quarterly domestic profit and loss, including subsidies) and P-5.2 (aircraft operating cost and airborne hours by aircraft type).
- **DOT Essential Air Service reports** (Nov 2026): every subsidized small-community contract.
- **BLS CPI airline fares** (CUUR0000SETG01), to move the year-old ticket fares to today's price level.
- **BTS T-100 International Segment** (2018 on, every airline) for international checks and the Canada–US view; **Statistics Canada table 23-10-0256-01** (Canada–US journeys by city pair, 2018, the last year published); **OurAirports** for coordinates.

**Route economics.** Revenue = passengers × the average fare on that flight leg, scaled so each airline's routes add up to its reported domestic revenue less subsidies (shown separately, so subsidized routes such as Adak, AK show both). Flying cost = the route's airborne hours × what the operator reports it costs to fly that aircraft type for an hour; the rest of reported expense is split by seats flown, passengers and seat-miles using the airline's own expense lines. Route revenue and cost therefore tie to each airline's reported totals to the dollar. Each route also carries the fares its connecting passengers pay for their other flights.

**What a new route would earn.** A passenger model fitted on routes flown today, plus two effects measured from history by difference-in-differences (2021→2023, 2022→2024, 2024→2026): a first nonstop grows travel between two airports by 75% (90% range 69%–83%, 834 pairs) and one more airline cuts average fares by 4.8% (5.0% for a low-cost newcomer). Checks on that reading ([`effects.py`](src/route_radar/effects.py) `diagnostics`): over the two years *before* service changed (2022→2024), the pairs treated in 2024→2026 moved with their controls (travel −1.5%, 90% range −4.2% to +1.0%; fares −0.8%, 90% range −2.4% to +1.0%); and shuffling which pairs count as treated inside each distance and size cell, 500 times, gives effects this large with probability 0.002 for travel and 0.002 for fares. One check cuts the other way: the effects change by period. A first nonstop grew travel +110% over 2021→2023; +71% over 2022→2024; +24% over 2024→2026; one more airline changed fares −0.9% over 2024→2026 (90% range −2.0% to +0.1%). The pooled figures lean on the rebound from the 2020–21 collapse in travel and probably overstate what a launch adds in a normal year; they stay in the sizing because they made estimates more accurate on real launches, and the validation report prints this caveat from the data on every build. These remain observational estimates: airlines choose where to fly. Connecting tickets the airline already sells on the pair count as lost from its other flights, half assumed resold. LaGuardia and Reagan National perimeter rules are applied; slot costs are not.

**Which routes to cut.** A route is Cut only if it loses money every month it flies, needs at least 10 points more seats sold than it fills, its connecting revenue doesn't cover the loss, its cut score is in the airline's top quarter, **and** all of this holds under four ways of splitting overhead costs. 217 routes pass; 474 more are Cut under some splits but not all, so they are not marked Cut.

**Launch and cut models.** Two standardized logistic regressions with airline fixed effects. Launch features include origin-destination demand, gravity demand, the airline's own connecting traffic, hub strength at each end, competition, fare per mile, distance vs fleet range, past service and airline growth. Cut features include load factor vs the airline's norm, traffic and frequency trends, competition, market share and estimated margin.

## The database

Everything lands in one DuckDB file (103 MB; also as Parquet). Download it from the [latest release](https://github.com/ankitmishra01/route-radar/releases/latest) or rebuild it with `uv run route-radar all`. Open it from Python, R, the DuckDB CLI or any SQL tool:

```python
import duckdb
con = duckdb.connect("route_radar.duckdb", read_only=True)
con.sql("SELECT * FROM data_dictionary").show()
```

```sql
-- Routes each airline should cut, with the reason in numbers
SELECT brand, a, b, round(margin / 1e6, 1) AS margin_musd, round(lf, 2) AS filled,
       round(breakeven_lf, 2) AS breakeven, months_losing
FROM route_actions WHERE action = 'Cut' ORDER BY margin LIMIT 20;
```

| Table | What it holds |
|---|---|
| `monthly` | Airline × route × month: departures, seats, passengers, seat-miles |
| `route_economics` | Airline × route × window: traffic, fare, revenue, cost (flying and overhead), margin, subsidy, connecting revenue, monthly profile |
| `route_actions` | One action per flown route with the tests behind it |
| `calibration` | Per airline: revenue factor, cost rates, reported P&L used |
| `eas_contracts` | Essential Air Service contracts parsed from DOT's reports |
| `launch_candidates`, `flown_routes` | Model features and outcomes for every candidate |
| `launch_recs`, `cut_recs`, `seasonal_trims` | Live recommendations with reasons |
| `precision_at_k`, `backtest_top` | Backtest results |
| `data_dictionary`, `meta` | Descriptions; model coefficients, measured effects and metrics |

## Run it

```bash
uv sync
uv run route-radar ingest   # downloads from BTS, DOT, BLS and OurAirports; slow the first time
uv run route-radar build    # networks, economics, effects, models, backtests -> DuckDB
uv run route-radar export   # site/data/*.json
uv run route-radar verify   # 90 data-quality checks; any CHECK stops a publish
uv run pytest
node scripts/stress_pairs.mjs --core     # every airport pair (10M+) through the model: finite, in range
node scripts/stress_pairs.mjs --strata   # full Route Checker pages: every airport, busy pairs, every country pair
cd site && python3 -m http.server 8791
```

A GitHub Action refreshes the data monthly and only publishes if every check passes.

## How it is built

Built with Claude Code by one person, with specialist agents defined in [`.claude/agents/`](.claude/agents): a **route fact-checker** that tests the site's "new route" claims against live route trackers and airline announcements, a **forecast builder** for the forecasting page, and a **site speed and tables** agent for page weight and CSV downloads. Each works in its own git worktree; nothing they produce is published until the verifier passes and a human-reviewed merge goes out.

## Engineering

- **Typed, linted, tested in CI** on Python 3.12 and 3.13: `ruff`, `mypy --strict` on the model, evaluation and ledger modules, `pytest` with branch coverage and a floor, `uv lock --check`, and a syntax check of every browser module ([`ci.yml`](.github/workflows/ci.yml)).
- **Recovery tests**: each method runs on simulated data where the truth is known. The gravity model must recover its coefficients; the difference-in-differences must recover a planted effect, and its pre-trend test must detect planted selection; split-conformal ranges must reach their coverage; the full evaluation must find a planted signal ([`tests/test_recovery.py`](tests/test_recovery.py)).
- **Parity tests**: the browser's route sizing reproduces the pipeline, and the Python MCP server answers exactly as the n8n tool does on the same files.
- **Lineage**: [`ingest`](src/route_radar/ingest.py) writes a manifest with each input file's rows, bytes and SHA-256, and every build stamps a fingerprint of all of them into `meta.json` (this build: `06a2f96a36bcd527` over 44 files), so any published number traces to the exact inputs.
- **Containers**: `docker build -t route-radar . && docker run --rm -v "$PWD/data:/app/data" -v "$PWD/site/data:/app/site/data" route-radar all` runs the pipeline in a locked environment; a [devcontainer](.devcontainer/devcontainer.json) and [pre-commit](.pre-commit-config.yaml) hooks are included.

## Programmatic access

- **SQL in the browser**: the [Query the data](https://ankitmishra01.github.io/route-radar/sql.html) page runs DuckDB as WebAssembly over the published tables, with nothing to install.
- **MCP server (Python)**: `uv run --extra mcp route-radar-mcp` serves six read-only tools (best new routes worldwide, US launch ideas, US route actions, Canada–US ideas, the forecast record, data freshness) to Claude Code, Claude Desktop or any MCP client. Add it with `claude mcp add route-radar -- uv run --directory <path> --extra mcp route-radar-mcp`.
- **DuckDB file**: each release attaches the full database.

## Automation (n8n)

An optional [n8n](https://n8n.io) layer in [`n8n/`](n8n) runs on the free self-hosted edition, with a free model through OpenRouter. It watches the BTS release page and starts the monthly refresh when a new month appears, flags the year rollover, triages a failed refresh into a GitHub issue, drafts a short monthly note from the published numbers, and serves the site's data to an AI chat agent and as an **MCP server**, so Claude Code or Claude Desktop can ask Route Radar questions directly. The workflows are generated from code, carry no credentials, and ship with every outward action switched off; a test enforces both.

## Data-quality checks

`route-radar verify` runs 90 checks on every build. Examples: no missing months; passengers recomputed from raw T-100 match the pipeline exactly; route revenue and cost tie to each airline's reported P&L to the dollar; parsed subsidy contracts sum to the DOT reports' own totals; subsidies only attach to contracted airport-hub routes; no published launch breaks a perimeter rule; cuts survive every overhead allocation; the site JSON equals the database; and the Route Checker in your browser reproduces the pipeline's numbers (tested in `pytest`).

## Limits

- Overheads use airline-wide rates; airport-specific fees and crew bases are not modelled. Slot, gate and aircraft-availability costs are not priced.
- Estimates for a single new route are uncertain (see above): use the chance of making money, not the margin alone.
- Fares lag traffic: BTS publishes the ticket sample about a year late (latest: Jun 2025).
- Hawaiian (merged into Alaska) stops reporting after Dec 2025 and Spirit after May 2026; both are left out of live picks.
- Subsidy contracts flown by commuter airlines outside the 11 airlines here (Cape Air, Contour, Southern, Alaska bush carriers) are not modelled.
- International checks use observed traffic, aircraft range and a rough cost per seat; there is no public international fare data. Canada–US has traffic and a launch model but no margins (Canadian airlines publish no route costs); flights within Canada and from Canada to other countries get only a partial check (each airport's traffic from Statistics Canada table 23-10-0253, plus the range check).
- Eurostat lists each reporting airport's main partner airports only, so a missing Eurostat pair counts as "no route" only when both airports report to it and no airport timetable lists the pair. Timetables come from Wikipedia, so a route can be missing there or listed after it stopped; they carry no passenger numbers.
- Estimates for research and teaching, not airline guidance.

## License

Code: MIT. Data: US government public domain (BTS, DOT, BLS); OurAirports public domain; UK CAA, Eurostat, BITRE, GeoNames and World Bank data under their attribution licences (see DATA_SOURCES.md); airport timetables from Wikipedia under CC BY-SA 4.0.
