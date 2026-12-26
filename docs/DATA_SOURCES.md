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
- **Cabin fare multiples:**
  - **Business 3.8×:** Qantas FY26 investor presentation p.19 (premium cabins earn 3.8× the revenue per seat-km of other cabins). This sits within IATA's published 3–6× (IATA Chart of the Week, 10 Nov 2017).
  - **First 5× and premium economy 1.6×:** assumptions.
  - **Premium seat share 12%:** United Airlines FY2025 results (27.4 million premium seats, 12% of seats flown).

## Canada
- **Statistics Canada 24-10-0055 and 24-10-0081:** Statistics Canada Open Licence.
