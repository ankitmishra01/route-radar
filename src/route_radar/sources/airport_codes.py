"""ICAO -> IATA lookup from OurAirports (already downloaded by ingest)."""
from functools import lru_cache

import pandas as pd

from ..config import RAW


@lru_cache(maxsize=1)
def icao_to_iata() -> dict[str, str]:
    df = pd.read_csv(RAW / "ourairports" / "airports.csv", usecols=["ident", "icao_code", "gps_code", "iata_code", "type"],
                     keep_default_na=False)
    df = df[df.iata_code.str.len() == 3]
    out = {}
    # prefer the explicit ICAO code, then the GPS code, then the OurAirports ident
    for col in ("ident", "gps_code", "icao_code"):
        for k, v in zip(df[col], df.iata_code):
            if len(k) == 4:
                out[k] = v
    return out
