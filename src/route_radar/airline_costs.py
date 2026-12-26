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
