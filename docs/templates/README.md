# Route Radar

**An open, backtested route planner for US airlines.** For every airline it answers the questions network planners ask, using only public US government data:

1. **Where should we fly next?** Routes the airline doesn't fly yet, ranked by how likely an airline in its position is to launch them, among routes estimated to make money after the connecting tickets they would take from the airline's other flights.
2. **What should we do with each route we fly?** One action per route (Keep, Trim some months, Reprice, Watch, Cut, or Subsidized), with the reason, the route's revenue, cost, margin, break-even load factor and the connecting revenue it feeds to other flights.
3. **When should we fly it?** Month-by-month margins show which months lose money, so a route can be trimmed seasonally instead of cut.

It also has a **Route Checker**: pick any two airports for a verdict with reasons, the best-placed airline, its schedule, revenue, cost, margin, margin per airborne hour, break-even fare and load factor, the chance it makes money, and the best season. You can change the fare, frequency, aircraft and price elasticity and **download the workings as an Excel file with live formulas**. It works for international pairs too (e.g. New York–Mauritius), with lower confidence. An **All airlines** view ranks every new route, every route action and every large airport.

Live site: https://ankitmishra01.github.io/route-radar/ · Database download: [latest release](https://github.com/ankitmishra01/route-radar/releases/latest) · Teaching notebook: [`notebooks/route_radar_exercises.ipynb`](notebooks/route_radar_exercises.ipynb)

Built end to end with [Claude Code](https://claude.com/claude-code).

## Does it work?

The models were tested twice, each time trained only on what was known at the test date and scored against what airlines actually did two years later.

| Fold | Trained on | Tested on | Checked against |
|---|---|---|---|
{fold_rows}

**Share of each airline's top 20 picks that came true two years later:**

| | Fold | Route Radar | Simple baseline | Random |
|---|---|---|---|---|
{p20_rows}

**Average precision across all candidates** (rewards ranking every real launch or cut high, not just the top 20):

| | Fold | Route Radar | Baseline | Random | AUC | Gradient-boosted trees |
|---|---|---|---|---|---|---|
{ap_rows}

{ap_note}Route Radar keeps logistic regression even where trees score higher, because every pick can be explained in plain English and the same coefficients run in the browser. The site's **Does it work?** section shows a calibration chart for each fold. Builds are deterministic on a given machine: the same data gives the same numbers to the last digit. On a different platform (the monthly refresh runs on Linux), solver rounding moves estimates by about 0.01% and can swap the order of near-tied routes; the routes listed and every route's action stay the same.

**Are the dollar figures right?** The {sz_n} routes airlines launched after the {test_window} window were sized with that window's data and compared with what they carried in {outcome_window}. The median estimate was {sz_med} actual passengers. Single routes vary a lot: {sz_within} of estimates were within 1.5× of the truth. Routes estimated to make money did so {sz_pp} of the time, against {sz_pn} for routes estimated to lose, so the site shows a **chance of making money** that carries this spread, not just a point margin.

## How it works

**Data, all free and public:**

- **BTS T-100 Domestic Segment**: monthly seats, passengers, departures and airborne minutes per airline, aircraft type and airport pair, Jan 2018 – Sep 2026. Regional partners (SkyWest, Envoy, Republic...) are credited to the airline that sells their seats.
- **BTS DB1B Market**: a 10% sample of domestic tickets, giving true origin-to-destination demand (including travellers who connect today) and fares; every quarter from 2019, streamed so the multi-gigabyte files are never unzipped to disk.
- **BTS Form 41**: Schedule P-1.2 (each airline's quarterly domestic profit and loss, including subsidies) and P-5.2 (aircraft operating cost and airborne hours by aircraft type).
- **DOT Essential Air Service reports** (Nov 2026): every subsidized small-community contract.
- **BLS CPI airline fares** (CUUR0000SETG01), to move the year-old ticket fares to today's price level.
- **BTS T-100 International Segment** for international checks; **OurAirports** for coordinates.

**Route economics.** Revenue = passengers × the average fare on that flight leg, scaled so each airline's routes add up to its reported domestic revenue less subsidies (shown separately, so subsidized routes such as Adak, AK show both). Flying cost = the route's airborne hours × what the operator reports it costs to fly that aircraft type for an hour; the rest of reported expense is split by seats flown, passengers and seat-miles using the airline's own expense lines. Route revenue and cost therefore tie to each airline's reported totals to the dollar. Each route also carries the fares its connecting passengers pay for their other flights.

**What a new route would earn.** A passenger model fitted on routes flown today, plus two effects measured from history by difference-in-differences ({spans}): a first nonstop grows travel between two airports by {stim} ({stim_ci}, {stim_n} pairs) and one more airline cuts average fares by {fare} ({fare_lcc} for a low-cost newcomer). These are associations corrected for distance and market size, kept because they made estimates more accurate on real launches. Connecting tickets the airline already sells on the pair count as lost from its other flights, half assumed resold. LaGuardia and Reagan National perimeter rules are applied; slot costs are not.

**Which routes to cut.** A route is Cut only if it loses money every month it flies, needs at least 10 points more seats sold than it fills, its connecting revenue doesn't cover the loss, its cut score is in the airline's top quarter, **and** all of this holds under four ways of splitting overhead costs. {cuts} routes pass; {fragile} more are Cut under some splits but not all, so they are not marked Cut.

**Launch and cut models.** Two standardized logistic regressions with airline fixed effects. Launch features include origin-destination demand, gravity demand, the airline's own connecting traffic, hub strength at each end, competition, fare per mile, distance vs fleet range, past service and airline growth. Cut features include load factor vs the airline's norm, traffic and frequency trends, competition, market share and estimated margin.

## The database

Everything lands in one DuckDB file ({db_mb} MB; also as Parquet). Download it from the [latest release](https://github.com/ankitmishra01/route-radar/releases/latest) or rebuild it with `uv run route-radar all`. Open it from Python, R, the DuckDB CLI or any SQL tool:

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
uv run route-radar verify   # {n_checks} data-quality checks; any CHECK stops a publish
uv run pytest
cd site && python3 -m http.server 8791
```

A GitHub Action refreshes the data monthly and only publishes if every check passes.

## Data-quality checks

`route-radar verify` runs {n_checks} checks on every build. Examples: no missing months; passengers recomputed from raw T-100 match the pipeline exactly; route revenue and cost tie to each airline's reported P&L to the dollar; parsed subsidy contracts sum to the DOT reports' own totals; subsidies only attach to contracted airport-hub routes; no published launch breaks a perimeter rule; cuts survive every overhead allocation; the site JSON equals the database; and the Route Checker in your browser reproduces the pipeline's numbers (tested in `pytest`).

## Limits

- Overheads use airline-wide rates; airport-specific fees and crew bases are not modelled. Slot, gate and aircraft-availability costs are not priced.
- Estimates for a single new route are uncertain (see above): use the chance of making money, not the margin alone.
- Fares lag traffic: BTS publishes the ticket sample about a year late (latest: {db1b_latest}).
- Hawaiian (merged into Alaska) stops reporting after Dec 2025 and Spirit after May 2026; both are left out of live picks.
- Subsidy contracts flown by commuter airlines outside the 13 airlines here (Cape Air, Contour, Southern, Alaska bush carriers) are not modelled.
- International checks use observed traffic, aircraft range and a rough cost per seat; there is no public international fare data.
- Estimates for research and teaching, not airline guidance.

## License

Code: MIT. Data: US government public domain (BTS, DOT, BLS); OurAirports public domain.
