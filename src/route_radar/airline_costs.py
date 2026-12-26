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
