"""ICAO -> IATA lookup from OurAirports (already downloaded by ingest)."""
from functools import lru_cache

import pandas as pd

from ..config import RAW

# OurAirports codes that differ from the ones airlines, the US DOT and every national source use
IATA_FIX = {"DJT": "PBI"}  # Palm Beach: OurAirports renamed it, tickets and the DOT still say PBI
# ICAO codes a source still files under an airport that has since closed to passengers
ICAO_FIX = {"OTBD": "DOH",  # Germany files Doha under the old airport (closed 2014), not Hamad (OTHH)
            "LTBA": "IST"}  # Istanbul Ataturk closed to passengers in 2019; its traffic moved to IST


@lru_cache(maxsize=1)
def icao_to_iata() -> dict[str, str]:
    df = pd.read_csv(RAW / "ourairports" / "airports.csv", usecols=["ident", "icao_code", "gps_code", "iata_code", "type"],
                     keep_default_na=False)
    df = df[df.iata_code.str.len() == 3]
    df["iata_code"] = df.iata_code.replace(IATA_FIX)
    out = {}
    # prefer the explicit ICAO code, then the GPS code, then the OurAirports ident
    for col in ("ident", "gps_code", "icao_code"):
        for k, v in zip(df[col], df.iata_code):
            if len(k) == 4:
                out[k] = v
    return {**out, **ICAO_FIX}
