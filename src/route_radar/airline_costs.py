"""Published unit costs of long-haul airlines, to scale the measured US cost to the airline
that would fly a route. Each figure is total operating cost / available seat-km from the
airline's own latest annual results, converted to US dollars at the financial-year average
rate (US Federal Reserve G.5A annual / H.10 monthly averages). Gathered 2026-12-26.

Scaling factor = airline cents per ASK / US network airlines' measured international cost per
ASK (Form 41 P-1.2 / T-100 International, see intl_economics). Cautions, shown on the site:
most figures include cargo (raising them, most for Cathay, ANA, Emirates, Qatar, Turkish);
some include short-haul flying (Lufthansa, BA, Air France-KLM); stage lengths differ.
"""
from __future__ import annotations

AIRLINES = [
    # name, year, US cents per ASK, scope note, source
    ("Singapore Airlines Group", "FY2025/26", 7.70, "group incl. Scoot, cargo, engineering",
     "SIA FY2025/26 results release NR-0226 p.8, p.10"),
    ("Emirates", "2025-26", 8.27, "airline incl. SkyCargo",
     "Emirates Group Annual Report 2025-26 p.4, p.79"),
    ("Qatar Airways Group", "2025/26", 7.48, "whole group; cost derived (revenue - operating profit); low confidence",
     "Qatar Airways Group Annual Report 2025-26 p.14-15, p.91"),
    ("Cathay Pacific", "2025", 8.50, "Cathay Pacific + Cathay Cargo, excl. HK Express",
     "Cathay Pacific 2025 annual results p.6, p.15"),
    ("Turkish Airlines", "2025", 8.25, "group incl. cargo (stated CASK)",
     "Turkish Airlines 4Q25 earnings presentation p.12-13"),
    ("British Airways", "2025", 9.22, "airline, long- and short-haul",
     "British Airways 2025 annual report p.9, p.133"),
    ("Qantas International & Freight", "FY26", 9.69, "segment, cost derived from rounded revenue and EBIT",
     "Qantas FY26 investor presentation p.19"),
    ("Air France-KLM network", "2025", 10.15, "passenger network + cargo, excl. Transavia and MRO",
     "Air France-KLM FY2025 results release p.11-12"),
    ("Lufthansa Group airlines", "2025", 10.25, "passenger airlines segment, long- and short-haul",
     "Lufthansa Group Annual Report 2025, Passenger Airlines segment key figures"),
    ("ANA (air transportation)", "FY2025", 11.18, "incl. freighters, Peach, AirJapan",
     "ANA Holdings FY2025 financial results presentation p.27-43"),
    ("LATAM Airlines Group", "2025", 7.12, "group incl. cargo; average trip 1,649 km",
     "LATAM 4Q25 earnings release p.9, p.11"),
    ("Air Canada", "2025", 9.07, "consolidated incl. regional, Vacations, Aeroplan",
     "Air Canada Q4 2025 news release p.16"),
]
US_REPORTED = {  # same basis, for reference: whole-system cost per ASK incl. domestic flying
    "American Airlines": 11.03, "Delta Air Lines": 12.00, "United Airlines": 10.23,
}

# Cabin fares relative to economy, from published sources (see docs/DATA_SOURCES.md)
CABIN_MULTIPLES = {
    "J": {"value": 3.8, "source": "Qantas International FY26: premium revenue per seat-km 3.8x non-premium "
          "(investor presentation p.19); IATA: premium passengers pay 'three to six times' economy (2017)"},
    "F": {"value": 5.0, "source": "assumption inside IATA's published 3-6x range for premium cabins; "
          "no airline publishes first separately"},
    "W": {"value": 1.6, "source": "no published figure found; an assumption, set your own"},
}
# Share of seats that are premium on US airlines' flights, to turn an all-cabin average fare
# into an economy fare: United, FY2025 release: 27.4 million premium seats, 12% of seats flown.
US_PREMIUM_SEAT_SHARE = {"value": 0.12, "source": "United Airlines Q4/FY2025 release, 20 Jan 2026"}


def factors(us_intl_cents_per_ask: float) -> list[dict]:
    return [{"name": n, "year": y, "cents_ask": c, "factor": round(c / us_intl_cents_per_ask, 3), "scope": s, "source": src}
            for n, y, c, s, src in AIRLINES]


# Published passenger yield (passenger revenue / revenue passenger-km), latest full year, converted
# at the year's average rate; average trip from RPK / passengers. Gathered 2026-12-26.
YIELDS = [
    # name, year, US cents per RPK, average trip km, scope, source
    ("Singapore Airlines", "FY2025/26", 8.93, 4470, "SIA mainline, Scoot excluded",
     "SIA Annual Report FY2025/26 p.63-64; NR-0226 Annex A p.3"),
    ("Emirates", "2025-26", 10.38, 5247, "airline, incl. ancillaries", "Emirates Group Annual Report 2025-26 p.68, p.128"),
    ("Cathay Pacific", "2025", 7.75, 4152, "Cathay Pacific, HK Express excluded", "Cathay Pacific 2025 annual results p.2, p.6, p.11"),
    ("Turkish Airlines", "2025", 8.71, 2455, "all scheduled passengers (stated yield)", "Turkish Airlines 4Q25 earnings presentation slides 8, 12"),
    ("British Airways", "2025", 12.12, 3224, "airline", "British Airways 2025 annual report p.9, p.133"),
    ("Qantas Group", "FY26", 9.30, 2384, "group ticketed revenue, incl. domestic and Jetstar",
     "Qantas Annual Report FY26 p.4, p.27"),
    ("Air France-KLM network", "2025", 11.02, 3223, "passenger network traffic revenue", "Air France-KLM FY2025 results release p.12, p.28"),
    ("Lufthansa Group, Americas", "2025", 10.27, 7507, "Americas traffic region", "Lufthansa Group Annual Report 2025, table T029"),
    ("ANA international", "FY2025", 11.37, 5687, "international passenger", "ANA Holdings notice of 81st AGM p.43"),
    ("LATAM Airlines Group", "2025", 8.75, 1649, "system, incl. domestic", "LATAM 4Q25 earnings release p.9, p.11"),
    ("Air Canada", "2025", 9.79, 2992, "system", "Air Canada 2025 Annual Report p.26, p.34"),
]
# Same-year benchmark: United + American international passenger revenue / RPK, 2025 (8-K releases)
US_INTL_YIELD_2025 = {"cents_rpk": round((21952 + 14442) / (197737 + 134447) * 100 * 1, 3),
                      "source": "United and American 2025 quarterly 8-K passenger revenue tables (international)"}


def fare_factors(us_trip_km: float, taper: float) -> list[dict]:
    """Each airline's yield, moved to the US airlines' average international trip length (yield
    falls with trip length: yield ~ trip^-taper, taper from the fitted fare curve), relative to US."""
    us = US_INTL_YIELD_2025["cents_rpk"]
    out = []
    for n, y, c, trip, scope, src in YIELDS:
        adj = c * (trip / us_trip_km) ** taper
        out.append({"name": n, "year": y, "cents_rpk": c, "trip_km": trip, "adj_cents": round(adj, 3),
                    "factor": round(adj / us, 3), "scope": scope, "source": src})
    return out


# Short-haul levels for the India and Europe pages (gathered 2026-12-27). Each airline's cost per
# seat-km and revenue per passenger-km in its own currency, its average trip, and the Federal Reserve
# H.10/G.5 monthly average rate over its financial year. Revenue includes ancillary (bags, seats)
# where it can be read or derived, because cost per seat-km covers every cost; no cargo.
# Air India publishes no unit costs or traffic (private; only SIA's associate note), so it is not here.
FX = {  # US dollars per unit (= US cents per paisa, euro cent or penny), financial-year average of the Fed's monthly averages
    "INR FY26": 1 / 88.3731, "EUR FY26": 1.1594, "GBP FY25": 1.3064,
}
MARKET_LEVELS = [
    # name, year, markets, cost per ASK, revenue per RPK (paise, euro cents or pence), currency/FY, average trip km,
    # seats filled (RPK/ASK: IndiGo slide 9 and easyJet p.25 published; Ryanair RPM/ASM and Wizz RPK/ASK derived), scope, sources
    ("IndiGo, before currency losses", "FY2025-26", ["in"], 500 - 52, 849619 / 145.5e3 * 100, "INR FY26", 1180, 0.844,
     "consolidated; cost per seat-km 5.00 rupees less the 0.52 forex loss on its dollar leases (slide 12); revenue = "
     "revenue from operations / RPK (derived; includes ancillary and cargo, as costs do); average trip derived "
     "from 145.5bn RPK and 123m+ passengers",
     "InterGlobe Aviation, Earnings Presentation Q4 FY26 and FY26 (29 May 2026), slides 3, 9, 12 and glossary p.17; "
     "Outcome of Board Meeting, 29 May 2026, p.5"),
    ("IndiGo, all costs", "FY2025-26", ["in"], 500, 849619 / 145.5e3 * 100, "INR FY26", 1180, 0.844,
     "consolidated; published cost per seat-km incl. a forex loss of 0.52 per seat-km; revenue = revenue from "
     "operations / RPK (derived; includes ancillary and cargo)",
     "InterGlobe Aviation, Earnings Presentation Q4 FY26 and FY26 (29 May 2026), slides 9, 12; Outcome of Board Meeting, 29 May 2026, p.5"),
    ("easyJet", "FY2025", ["eu"], 6.14, 7.10, "GBP FY25", 1293, 0.898,
     "airline (holidays excluded); headline total cost per seat-km; revenue is total airline revenue per RPK incl. ancillary",
     "easyJet plc results for the 12 months to 30 Sep 2025 (RNS), pp.5, 7, 25"),
    ("Ryanair", "FY2026", ["eu"], 7.57 / 1.609344, 9.48 / 1.609344, "EUR FY26", 1271, round(164 / 174, 3),
     "group (Ryanair DAC, Buzz, Lauda, Malta Air, Ryanair UK); published per mile, converted to per km; revenue "
     "is total revenue per RPM incl. ancillary",
     "Ryanair Holdings Annual Report 2026, pp.170, 335-338"),
    ("Wizz Air", "F2026", ["eu"], 4.35, (3161.4 + 2530.0) / 119877.458 * 100, "EUR FY26", 1717, round(119877.458 / 132030.723, 3),
     "group; cost per seat-km includes net financial items; revenue = ticket + ancillary revenue / RPK (derived)",
     "Wizz Air Holdings results for the 12 months to 31 Mar 2026, pp.1, 8, 14"),
]


# Each airline's published cost lines, sorted by what drives them, so a route's cost follows that airline's
# own mix rather than US airlines' (whose per-seat and per-passenger overheads dominate short trips):
#   pax  = per passenger (airport and handling charges, selling and marketing)
#   km   = per seat-km flown (fuel, en-route navigation charges)
#   hour = per seat per block hour (crew, maintenance, aircraft ownership: depreciation, leases, finance)
#   seat = per seat per trip (everything else, net of other income)
# Amounts are in each report's own units (millions, or pence per ASK); only their shares are used.
COST_PARTS = {
    "Ryanair": ("EUR m, FY2026; Ryanair Holdings FY26 results (18 May 2026), income statement, before exceptional charge", [
        ("Fuel and oil", 5418.6, "km"), ("Route charges", 1318.2, "km"), ("Airport and handling charges", 1762.3, "pax"),
        ("Staff costs", 1856.5, "hour"), ("Depreciation", 1373.4, "hour"), ("Maintenance, materials and repairs", 552.6, "hour"),
        ("Marketing, distribution and other", 803.5, "seat")], 13085.1),  # before the 85.0 exceptional charge
    "easyJet": ("pence per ASK, airline only, FY2025; easyJet FY25 results (RNS), headline costs table", [
        ("Fuel", 1.68, "km"), ("Navigation", 0.40, "km"), ("Airports and ground handling", 1.60, "pax"),
        ("Selling and marketing", 0.16, "pax"), ("Crew", 0.89, "hour"), ("Maintenance", 0.34, "hour"),
        ("Ownership (depreciation, amortisation, net finance)", 0.59, "hour"), ("Other costs less other income", 0.51 - 0.03, "seat")], 6.14),
    # Wizz reports airport, handling and en-route charges as one line; it is split here in easyJet's
    # published ratio of airports and handling to navigation (1.60 : 0.40), the one assumption in this table
    "Wizz Air": ("EUR m, F2026; Wizz Air F26 results, operating expenses table; airport/en-route split in easyJet's ratio", [
        ("Fuel costs", 1764.0, "km"), ("En-route share of airport, handling and en-route (20%)", 1527.6 * 0.2, "km"),
        ("Airport and handling share (80%)", 1527.6 * 0.8, "pax"), ("Distribution and marketing", 133.4, "pax"),
        ("Staff costs", 655.9, "hour"), ("Maintenance, materials and repairs", 462.8, "hour"),
        ("Depreciation and amortisation", 1178.6, "hour"), ("Net financial expense", 194.2, "hour"),
        ("Other expenses less other income", 371.2 - 541.8, "seat")], 5745.9),
    "IndiGo, all costs": ("INR m, FY2026; InterGlobe Q4 FY26 earnings presentation, cost breakup (slide 10)", [
        ("Aircraft fuel", 253892, "km"), ("Airport fees and charges", 65482, "pax"), ("Consumption of stock in trade", 4949, "pax"),
        ("Employee costs", 82722, "hour"), ("Supplementary rentals and aircraft repair and maintenance", 129121, "hour"),
        ("Depreciation and amortisation", 108082, "hour"), ("Finance costs", 58908, "hour"),
        ("Aircraft and engine rentals", 20847, "hour"), ("Foreign exchange loss (dollar leases)", 89757, "hour"),
        ("Other expenses", 83015, "seat")], 896775),
}
COST_PARTS["IndiGo, before currency losses"] = (
    COST_PARTS["IndiGo, all costs"][0] + "; foreign exchange loss left out",
    [l for l in COST_PARTS["IndiGo, all costs"][1] if not l[0].startswith("Foreign")], 896775 - 89757)


# What each airline flies, as the closest type in the model's aircraft list (with per-seat costs, plane size no
# longer sets cost, so an airline is planned on its own fleet, not on whatever type happens to fit)
FLEET = {"Ryanair": ["Boeing 737 MAX 8"], "easyJet": ["Airbus A321neo"], "Wizz Air": ["Airbus A321neo"],
         "IndiGo, all costs": ["Airbus A321neo"], "IndiGo, before currency losses": ["Airbus A321neo"]}


def cost_parts(name: str) -> dict | None:
    if name not in COST_PARTS:
        return None
    src, lines, total = COST_PARTS[name]
    s = sum(a for _, a, _ in lines)
    sh = {k: round(sum(a for _, a, p in lines if p == k) / s, 4) for k in ("pax", "km", "hour", "seat")}
    return {"shares": sh, "lines_total": round(s, 2), "published_total": total, "source": src,
            "lines": [[n, round(a, 2), p] for n, a, p in lines]}


def market_levels() -> list[dict]:
    return [{"name": n, "year": y, "markets": m, "cask_local": round(c, 3), "yield_local": round(r, 3), "currency": cur,
             "cask_usc": round(c * FX[cur], 3), "yield_usc": round(r * FX[cur], 3), "stage_km": km, "lf": lf, "scope": sc, "source": src, "parts": cost_parts(n), "fleet": FLEET.get(n)}
            for n, y, m, c, r, cur, km, lf, sc, src in MARKET_LEVELS]
