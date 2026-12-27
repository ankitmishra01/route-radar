# Data sources

Every number on the site comes from one of these. Licences and attribution notes are listed where
the publisher asks for them.

## Route traffic (observed, 2024)

| Source | Covers | Basis | Licence / attribution |
|---|---|---|---|
| US DOT BTS T-100 Segment (domestic and international) | every pair with a US airport | passengers per flight stage | US government work, public domain |
| UK Civil Aviation Authority, airport data Table 12.1 | every pair with a UK airport | passengers between the UK airport and the foreign airport of the flight | Contains CAA data, reproduced under the CAA's terms; attribution required |
| Brazil ANAC, Dados Estatísticos do Transporte Aéreo | every scheduled stage to, from and within Brazil, all airlines | passengers (paid + free) per flight stage | Brazilian open data (dados abertos), attribution to ANAC |
| Australia BITRE, International airline activity, city pairs (Table 5) | international pairs with an Australian airport | passengers by port of boarding and leaving the aircraft | Commonwealth of Australia, CC BY 4.0, attribution to BITRE |
| India DGCA, international city pairs (Table 4, quarterly) and domestic city pairs (monthly) | every scheduled pair with an Indian airport | by flight: city names mapped to the main airport (London → LHR, Tokyo → HND, Goa → GOI) | Government of India open data, attribution to DGCA |
| Taiwan CAA, Table 53 traffic by route and airline | international and cross-strait pairs with a Taiwanese airport | flight stage (the table's note: last stop before / first stop after the Taiwan airport) | Taiwan government open data (Open Government Data License), attribution to the CAA |
| Eurostat avia_par_* | pairs reported by EU/EFTA airports | passengers carried between reporting airport and partner | Eurostat, reuse with acknowledgement |

**BITRE caveats.**
- BITRE counts passengers where they board and where they leave the aircraft, so a flight that stops on the way also creates a pair: Sydney–Singapore–London adds a Sydney–London pair.
- Pairs longer than any nonstop flown in 2024 (9,600 mi) are kept apart as *through-flight* demand. The site shows them as "on one-stop flights today".
- Through pairs shorter than 9,600 mi cannot be told apart from nonstops.

**Fetching BITRE.** bitre.gov.au refused connections from this network and from GitHub's servers on 2026-12-26. The workbook is fetched from the Internet Archive's capture of BITRE's own file; `bitre.fetch()` tries BITRE first.

## Airports and catchments
- **OurAirports** (public domain): codes, coordinates, types, countries.
- **GeoNames cities15000** (CC BY 4.0): population within 100 km of each airport.
- **World Bank GDP per person, PPP** (`NY.GDP.PCAP.PP.KD`, CC BY 4.0). Taiwan comes from the Maddison Project via Our World in Data (CC BY 4.0), scaled to World Bank dollars.
- **Wikidata P3872** (CC0): annual airport passengers, where published.

## Economics
- **US airlines' costs:** Form 41 P-5.2 (cost per block hour by aircraft) and P-1.2 (income statement by region: Atlantic, Pacific, Latin America).
- **US airlines' fares:** DB1B (domestic ticket fares). US government works.
- **Measured international fare and cost per seat-mile:** P-1.2 passenger revenue and operating cost ÷ T-100 International passenger-miles and seat-miles, for American, Delta and United (`intl_economics.py`).
  - The cost counted is operating cost less non-ticket revenue (cargo, mail, bag fees), so that ticket fares must cover it.
- **Other airlines' cost per seat-km:** each airline's own latest annual results, converted at the US Federal Reserve's financial-year average exchange rate. Source and page are in `airline_costs.py`. Most of these figures include cargo and short-haul flying.
- **Other airlines' fare levels:** each airline's passenger revenue ÷ revenue passenger-km from its latest annual results, at the year's average exchange rate. Each figure is moved to US airlines' average international trip length (4,908 km) before comparing, using yield ∝ trip^−0.29 from the fitted fare curve. The benchmark is United + American international, 2025 (10.96¢). Sources and pages are in `airline_costs.py`. Qatar Airways publishes no traffic figures, so it is not included.
- **Remote pairs:** the route-probability model was never trained on pairs with no reporting source at either end. For those pairs (one end on a far continent) its odds are shifted on the log-odds scale. The shift is the one that made the predicted route count match the real count when Asia, Africa, Latin America and Oceania were hidden together. Verify reports how well the same shift corrects every other hidden region.
- **Cabin fare multiples:**
  - **Business 3.8×:** Qantas FY26 investor presentation p.19 (premium cabins earn 3.8× the revenue per seat-km of other cabins). This sits within IATA's published 3–6× (IATA Chart of the Week, 10 Nov 2017).
  - **First 5× and premium economy 1.6×:** assumptions.
  - **Premium seat share 12%:** United Airlines FY2025 results (27.4 million premium seats, 12% of seats flown).

## Canada
- **Statistics Canada 24-10-0055 and 24-10-0081:** Statistics Canada Open Licence.

## Airport codes and names
Sources name airports in their own ways, so a few corrections are applied before any route is counted. Each one is tested in `verify.py` and `tests/test_names.py`.
- **Old codes:**
  - Germany's Eurostat file lists Doha under the old Doha airport (OTBD, closed 2014). Its 2024 passengers flew from Hamad (DOH).
  - Istanbul Atatürk (ISL) has been closed to passengers since 2019, so its traffic is counted at IST.
  - OurAirports now codes Palm Beach as DJT. Tickets and the US DOT still say PBI, and so does Route Radar.
- **City names with more than one airport:** a bare name such as "ISTANBUL", "VENICE", "MUMBAI", "HOUSTON" or "SYDNEY" means the main airport (IST, VCE, BOM, IAH, SYD), never a smaller or newer one.
  - Airports opened after the data year (Navi Mumbai NMI, Western Sydney WSI) are never matched.
  - Before this fix, about 5 million UK passengers sat at the wrong airport, including Heathrow–Istanbul at Sabiha Gökçen and London–Mumbai at Navi Mumbai.
- **Counted together:** India's DGCA counts Goa's two airports (Dabolim GOI and Mopa GOX) under GOI.

## The opening world map
- **Solid lines:** the busiest 1,800 routes any source counts (10,000+ passengers in 2024).
- **Dashed lines:** estimated routes, drawn only where no source can see them (neither airport in a reporting country; Australian and Taiwanese domestic pairs). These are the busiest likely routes in each region, by the global model's passengers × odds of a nonstop.
  - The number per region is set in `export_global.EST_QUOTA`, so no single country fills the map.
  - Both airports must show 2024 flights: a route to a reporting country, or a published airport passenger total.
