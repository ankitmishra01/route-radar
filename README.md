# Route Radar

**An open, backtested route planner for US airlines.** For every airline it answers three questions network planners ask, using only public US government data:

1. **Where should we fly next?** Routes the airline doesn't fly yet, ranked by how likely an airline in its position is to launch them, among routes estimated to make money.
2. **What should we cut?** Routes it flies today, ranked by risk of being dropped, with each route's estimated revenue, cost and margin.
3. **When should we fly it?** Month-by-month margins and load factors show which months lose money, so a route can be trimmed seasonally instead of cut.

It also has a **Route Checker**: pick any two airports and get a verdict (viable, marginal or not viable) with reasons, the best-placed airline, the schedule it would fly, revenue, cost and margin, per-seat cost, the share of seats it must sell to break even, the fare that would cover costs, and the best season. It works for international pairs too (e.g. New York–Mauritius), with lower confidence.

Built end to end with [Claude Code](https://claude.com/claude-code).

## Does it work?

The model was trained on one period and tested on what airlines actually did later. It never saw anything after the test snapshot.

| | Snapshot | Checked against |
|---|---|---|
| Train | Oct 2021 – Sep 2022 | what airlines flew two years later |
| Test | Oct 2023 – Sep 2024 | Oct 2025 – Sep 2026 |
| Live picks | Oct 2025 – Sep 2026 | (the future) |

**Share of each airline's top 20 picks that came true two years later:**

| | Route Radar | Simple baseline | Random |
|---|---|---|---|
| Launch picks that launched | **23.6%** | 10.0% (biggest unserved markets) | 0.9% |
| Cut picks that were cut | **50.5%** | 35.5% (emptiest routes) | 10.5% |

Across all 62,580 launch candidates (592 real launches), average precision is 0.089 vs 0.041 for the baseline and 0.010 at random (AUC 0.86). For cuts: 0.477 vs 0.274 vs 0.075 (AUC 0.90). Gradient-boosted trees score a little higher on launches (0.098) and no better on cuts (0.476). Route Radar keeps logistic regression: every pick can be explained in plain English, and the same coefficients run in the browser. Builds are deterministic: the same data gives the same numbers to the last decimal.

## How it works

**Data, all free and public:**

- **BTS T-100 Domestic Segment**: monthly seats, passengers and departures per airline and airport pair, Jan 2019 – Sep 2026. Regional partners (SkyWest, Envoy, Republic...) are credited to the airline that sells their seats, inferred from who tickets the nonstop passengers.
- **BTS DB1B Market**: a 10% sample of domestic tickets; true origin-to-destination demand (including travellers who connect today) and fares. 145 million sampled passengers across 11 quarters, streamed and compacted so the multi-gigabyte quarterly files are never unzipped to disk.
- **BTS Form 41 Schedule P-1.2**: each airline's quarterly domestic profit and loss.
- **BTS T-100 International Segment** (all airlines) for international checks; **OurAirports** for coordinates.

**Route economics.** Revenue = passengers × the average fare on that flight leg (connecting fares split by distance). Cost = seat-miles × the airline's cost per seat-mile, adjusted for stage length (short flights cost more per mile, ∝ distance^-0.4). Both are scaled so each airline's routes add up to the domestic revenue and operating expenses it reported. Individual route margins are estimates; their total ties to each airline's real operating margin (e.g. Delta 6.6% reported vs 6.6% estimated).

**Demand.** A Poisson (PPML) gravity model with airport fixed effects estimates travel between every pair and how much more traffic nonstop pairs carry.

**Launch and cut models.** Two standardized logistic regressions with airline fixed effects. Launch features include existing O&D demand, gravity demand, the airline's share of connecting traffic, hub strength at each end, competition, fares per mile, distance vs fleet range, past service and airline growth. Cut features include load factor vs the airline's norm, traffic trend, frequency trend, competition, market share and estimated margin.

**Timing.** Monthly margins for flown routes; for new routes, the monthly demand pattern at both airports.

## The database

Everything lands in one DuckDB file, `data/route_radar.duckdb` (58 MB; also as Parquet in `data/tables/`). It is not committed to git; `uv run route-radar all` rebuilds it from the public sources. Open it from Python, R, the DuckDB CLI or any SQL tool:

```python
import duckdb
con = duckdb.connect("route_radar.duckdb", read_only=True)
con.sql("SELECT * FROM data_dictionary").show()
```

```sql
-- Most profitable routes in the live window
SELECT brand, a, b, pax, round(lf, 2) AS load_factor, round(margin / 1e6, 1) AS margin_musd
FROM route_economics WHERE window_year = 2026 AND regular
ORDER BY margin DESC LIMIT 20;

-- Routes that make money overall but lose it in winter
SELECT brand, a, b, round(margin / 1e6, 1) AS margin_musd, trim_months
FROM seasonal_trims
WHERE margin > 0 AND trim_months LIKE '%Jan%' ORDER BY margin DESC;
```

| Table | What it holds |
|---|---|
| `monthly` | Airline × route × month: departures, seats, passengers, seat-miles |
| `route_economics` | Airline × route × window: traffic, fare, revenue, cost, margin, monthly profile |
| `calibration` | Per airline: revenue factor, cost per seat-mile, reported P&L used |
| `launch_candidates`, `flown_routes` | Model features and outcomes for every candidate |
| `launch_recs`, `cut_recs`, `seasonal_trims` | Live recommendations with reasons |
| `precision_at_k`, `backtest_top` | Backtest results |
| `live_pairs`, `live_pair_brand`, ... | Inputs for the Route Checker |
| `data_dictionary`, `meta` | Descriptions; model coefficients and metrics |

## Run it

```bash
uv sync
uv run route-radar ingest   # downloads from BTS and OurAirports; slow (BTS serves large zips)
uv run route-radar build    # networks, economics, models, backtest -> DuckDB (~25 s)
uv run route-radar export   # site/data/*.json
uv run route-radar verify   # 21 data-quality checks
uv run pytest
cd site && python3 -m http.server 8791
```

## Data-quality checks

`route-radar verify` runs 21 checks on every build. Examples: no missing months; passengers recomputed straight from raw T-100 match the pipeline exactly; route margins tie to each airline's reported margin; site JSON equals the database; every flown airport has coordinates; freshness against BTS's publishing lag; airport codes that change mid-series. That last one is real: BTS switched Palm Beach from PBI to DJT in August 2026, which would otherwise split one airport into two and make its routes look cut and relaunched. The verifier now flags any code that stops in the same month a code within 5 miles starts.

## Limits

- Costs are airline averages adjusted for distance, not each route's real costs (airport fees, aircraft type and crew bases vary).
- No slot, gate or aircraft-availability constraints.
- Connecting passengers' revenue is credited to the leg they fly; the network value of feeding a hub is not counted, so short hub-feed routes look weaker than they are to the airline.
- Fares lag traffic: BTS publishes the ticket sample about a year late (latest: Jun 2025).
- Hawaiian (merged into Alaska) stops reporting after Dec 2025 and Spirit after May 2026; both are left out of live picks.
- Federal subsidies are not counted: Essential Air Service routes (e.g. Adak, AK, where Alaska Airlines holds a $3.3M-a-year DOT contract) look worse than they are.
- New routes are costed on at least 2 round trips a week on the airline's average aircraft size, so thin markets pay for their empty seats.
- International checks use observed traffic, aircraft range and a rough cost per seat (US network airlines' domestic costs scaled for distance); there is no public international fare data.
- Estimates for research and teaching, not airline guidance.

## License

Code: MIT. Data: US government public domain (BTS); OurAirports public domain.
