"""Project-wide settings: paths, analysis windows, carrier lists."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw"
PROCESSED = ROOT / "data" / "processed"
SITE_DATA = ROOT / "site" / "data"

# Last calendar year of BTS data fetched (T-100, T-100 International, Form 41). One constant, so the
# year rollover is a one-line change: raise it once BTS publishes the first month of the next year
# (the n8n release watcher in n8n/ flags when that happens).
DATA_LAST_YEAR = 2026
T100_YEARS = list(range(2018, DATA_LAST_YEAR + 1))  # 2018 gives the 2021 backtest window two full prior years

# Operators credited to a brand from DB1B tickets are capacity-purchase (contract) regionals only.
# Independent airlines that sell seats through a codeshare (Cape Air 9K with JetBlue, Silver 3M,
# Boutique 4B) keep their own flying: their routes and costs are not the brand's.
CONTRACT_REGIONALS = ("9E", "MQ", "OO", "OH", "YX", "QX", "YV", "C5", "G7", "PT", "ZW", "EM", "CP", "EV", "AX", "KS")
# A brand merged into another: its routes were already the acquirer's network, so the acquirer
# flying them later is not a launch (Hawaiian's routes under the Alaska code from Jan 2026).
MERGED_INTO = {"HA": "AS"}

# Carriers we publish recommendations for ("brands"). Regional operators are
# re-attributed to the brand that sells their seats (see network.attribute_regionals).
BRANDS = {
    "AA": "American Airlines",
    "DL": "Delta Air Lines",
    "UA": "United Airlines",
    "WN": "Southwest Airlines",
    "AS": "Alaska Airlines",
    "B6": "JetBlue",
    "NK": "Spirit Airlines",
    "F9": "Frontier Airlines",
    "G4": "Allegiant Air",
    "HA": "Hawaiian Airlines",
    "SY": "Sun Country Airlines",
    "MX": "Breeze Airways",
    "XP": "Avelo Airlines",
}


@dataclass(frozen=True)
class Window:
    """A 12-month analysis window ending in September of `year` (Oct year-1 .. Sep year)."""

    year: int

    @property
    def months(self) -> list[tuple[int, int]]:
        return [(self.year - 1, m) for m in (10, 11, 12)] + [(self.year, m) for m in range(1, 10)]

    @property
    def ym_lo(self) -> int:
        return (self.year - 1) * 100 + 10

    @property
    def ym_hi(self) -> int:
        return self.year * 100 + 9

    @property
    def label(self) -> str:
        return f"Oct {self.year - 1} – Sep {self.year}"


# Ticket-sample quarters used as the demand/fare snapshot for each window.
# DB1B lags ~6 months; for the live window (2026) we use the latest four
# quarters BTS has published (2024Q3–2025Q2). This lag is documented in the README.
DB1B_QUARTERS: dict[int, list[tuple[int, int]]] = {
    2021: [(2020, 4), (2021, 1), (2021, 2), (2021, 3)],
    2022: [(2021, 4), (2022, 1), (2022, 2), (2022, 3)],
    2023: [(2022, 4), (2023, 1), (2023, 2), (2023, 3)],
    2024: [(2023, 4), (2024, 1), (2024, 2), (2024, 3)],
    2026: [(2024, 3), (2024, 4), (2025, 1), (2025, 2)],
}

HORIZON = 2  # years between feature window and outcome window
# Backtest folds (train windows, test window). A fold only trains on labels known at its
# test snapshot: a window's label is its outcome HORIZON years later, so train year +
# HORIZON <= test year. 2021 is the COVID recovery year: reported per fold.
FOLDS = [([2021], 2023), ([2022], 2024)]
TRAIN_YEARS = [2022]  # headline fold: features Oct21–Sep22 -> outcomes Oct23–Sep24
TEST_YEAR = 2024  # features Oct23–Sep24 -> outcomes Oct25–Sep26
LIVE_YEAR = 2026  # features Oct25–Sep26 -> recommendations

# "Regular service": a route with at least this many round-trip-equivalent
# departures in at least MIN_MONTHS months of a window.
REG_MONTHLY_DEPS = 8
REG_MIN_MONTHS = 3
ABSENT_MAX_DEPS = 10  # total departures in a window at or below this = "not served"

# Lowest schedule a new route is costed on: 2 round trips a week, about the floor of the
# 'regular route' definition (8+ round trips in a month).
MIN_WEEKLY_RT = 2
# route actions (economics.route_action)
CUT_LF_GAP = 0.10  # break-even load factor at least 10 points above what the route fills
CUT_PROB_Q = 0.75  # cut score in the airline's top quarter
# A new nonstop moves the airline's own connecting travellers onto it. Their connecting fares
# are lost from other flights; the freed seats are assumed to be resold half the time.
RECAPTURE_RESALE = 0.5
DB1B_SAMPLE_FACTOR = 10  # DB1B is a 10% ticket sample


# Airport codes that changed inside the data. BTS moved Palm Beach from PBI to DJT in
# Aug 2026; without this one airport splits in two mid-window (PBI routes look cut,
# DJT routes look new). Every read of BTS files goes through canon_src().
CODE_ALIASES = {"DJT": "PBI"}


def canon_sql(col: str) -> str:
    if not CODE_ALIASES:
        return col
    whens = " ".join(f"WHEN '{k}' THEN '{v}'" for k, v in CODE_ALIASES.items())
    return f"(CASE {col} {whens} ELSE {col} END)"


def canon_src(arg: str, o: str = "ORIGIN", d: str = "DEST") -> str:
    """read_parquet(arg) with airport codes mapped to their canonical code."""
    return f"(SELECT * REPLACE ({canon_sql(o)} AS {o}, {canon_sql(d)} AS {d}) FROM read_parquet({arg}))"

# DOT's latest subsidized Essential Air Service reports (one for Alaska, one for the rest).
EAS_REPORTS = {
    "AK": "https://www.transportation.gov/sites/dot.gov/files/2026-12/November%202026%20Web%20Report%20AK.pdf",
    "L48": "https://www.transportation.gov/sites/dot.gov/files/2026-12/November%202026%20Web%20Report%20Lower%2048_HI_PR.pdf",
}


# Airport rules a launch must respect (49 U.S.C. 49109 and 14 CFR 93.121, FAA High Density Rule
# airports). LaGuardia: no nonstops beyond 1,500 statute miles except Denver (Port Authority
# perimeter rule). Reagan National: 1,250 miles, beyond only on a few exemptions Congress awards
# to named airlines, so a beyond-perimeter DCA route is not a launch an airline can choose.
PERIMETER = {"LGA": (1500, {"DEN"}), "DCA": (1250, set())}
# FAA Level 3 slot-controlled airports: a launch there needs slots (bought, leased or awarded).
SLOT_AIRPORTS = {"JFK", "LGA", "DCA"}


def breaks_perimeter(a: str, b: str, dist: float) -> bool:
    for apt, (limit, ok) in PERIMETER.items():
        other = b if a == apt else a if b == apt else None
        if other is not None and dist > limit and other not in ok:
            return True
    return False


# Turboprops: only listed where an airport allows nothing else (Toronto City, YTZ).
TURBOPROPS = [
    {"type": "De Havilland Dash 8-400", "range": 1270, "seats": 78, "kind": "turboprop"},  # 1,100 nmi
    {"type": "ATR 72-600", "range": 950, "seats": 70, "kind": "turboprop"},  # 825 nmi
]
# Airport rules the range check must respect (LGA/DCA perimeter rules live in config.PERIMETER).
AIRPORT_RULES = {
    "YTZ": {"turboprop_only": True, "why": "Toronto City Airport (YTZ) allows no jets under the 1983 Tripartite Agreement",
            "alt": "YYZ"},
}
