"""UK Civil Aviation Authority, annual airport data. Table 12.1: international passengers
between each UK reporting airport and each foreign airport (terminal passengers, both
directions). Table 12.2: domestic passengers on each UK route, each route listed once.
The UK left Eurostat's tables after 2020, so these are its route-level source."""
from __future__ import annotations

import pandas as pd
import requests

from ..config import RAW
from .names import country, match, norm

DIR = RAW / "caa"
FILES = {  # Table 12.1 CSV per year, from caa.co.uk/data-and-analysis/uk-aviation-market/airports/uk-airport-data/
    2024: "https://www.caa.co.uk/Documents/Download/11911/0af1d44e-1648-4fd7-94e3-0b9697934148/17024",
    2025: "https://www.caa.co.uk/Documents/Download/24007/87fb7670-4e10-4aeb-942d-509238aa25a1/17509",
}
COUNTRY = {"irish republic": "IE", "republic of south africa": "ZA", "usa": "US", "united states of america": "US",
           "portugal excluding madeira": "PT", "portugal madeira": "PT", "spain canary islands": "ES",
           "spain excluding canary islands": "ES", "russia": "RU", "south korea": "KR", "korea south": "KR",
           "turkey": "TR", "czech republic": "CZ", "uae": "AE", "united arab emirates": "AE", "hong kong": "HK",
           "peoples republic of china": "CN", "china": "CN", "taiwan": "TW", "macedonia": "MK", "north macedonia": "MK",
           "ivory coast": "CI", "cape verde islands": "CV", "st lucia": "LC", "antigua": "AG", "st kitts": "KN",
           "trinidad and tobago": "TT", "bosnia herzegovina": "BA", "kosovo": "XK", "vietnam": "VN", "iran": "IR"}
DOM_FILES = {  # Table 12.2 (domestic route analysis) CSV per year, same page as Table 12.1
    2024: "https://www.caa.co.uk/Documents/Download/11911/0af1d44e-1648-4fd7-94e3-0b9697934148/17025",
}
# CAA spellings that differ from OurAirports (checked by hand; "OIL RIGS" is offshore and dropped)
AIRPORT = {"oporto portugal": "OPO", "bale mulhouse": "BSL", "salonika": "SKG", "thira santorini": "JTR",
           "ilha do sal c verde": "SID", "mauritius": "MRU", "casablanca mohamed v": "CMN", "kerry county": "KIR",
           "tallin": "TLL", "mikonos": "JMK", "hanover": "HAJ", "antigua": "ANU", "st lucia hewanorra": "UVF",
           "nashville metropolitan": "BNA", "minneapolis st paul": "MSP", "melbourne flats": "MLB",
           "lodz lublinek": "LCJ", "halifax int": "YHZ", "tangiers ibn batuta": "TNG", "tromsoe": "TOS",
           "santiago de chile": "SCL", "lametia terme": "SUF", "mytilini": "MJT", "grenada": "GND", "fez": "FEZ",
           "san jose cost rica": "SJO", "jerba": "DJE", "tirgu mures": "TGM", "dhakha": "DAC",
           "santa cruz de la palma": "SPC", "st johns": "YYT", "azores ponta delgada": "PDL", "st kitts": "SKB",
           "ashkhabad": "ASB", "lemnos": "LXS", "aruba": "AUA", "bodo": "BOO",
           "oporto": "OPO", "heathrow": "LHR", "gatwick": "LGW", "stansted": "STN", "luton": "LTN",
           "london city": "LCY", "southend": "SEN", "cardiff wales": "CWL", "teesside international airport": "MME",
           "east midlands international": "EMA", "city of derry eglinton": "LDY", "wick john o groats": "WIC",
           "belfast city george best": "BHD", "belfast international": "BFS", "liverpool john lennon": "LPL",
           "isle of man": "IOM", "westray": "WRY", "papa westray": "PPW", "biggin hill": "BQH", "leeds bradford": "LBA", "newcastle": "NCL"}


def fetch(force: bool = False) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    for y, url in FILES.items():
        f = DIR / f"t121_{y}.csv"
        if f.exists() and not force:
            continue
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=120)
        r.raise_for_status()
        f.write_bytes(r.content)
    for y, url in DOM_FILES.items():
        f = DIR / f"t122_{y}.csv"
        if f.exists() and not force:
            continue
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=120)
        r.raise_for_status()
        f.write_bytes(r.content)


def _code(name: str, iso: str | None) -> str | None:
    n = norm(name)
    return AIRPORT.get(n) or match(name, iso)


def load() -> pd.DataFrame:
    rows, unmatched = [], {}
    for f in sorted(DIR.glob("t121_*.csv")):
        d = pd.read_csv(f, encoding="utf-8-sig")
        d = d[d.ty_t_pax > 0]
        uk = {n: _code(n, "GB") or _code(n, "JE") or _code(n, "GG") or _code(n, "IM") for n in d.uk_apt.unique()}
        fx = {}
        for (n, c) in d[["foreign_apt", "foreign_country"]].drop_duplicates().itertuples(index=False):
            iso = COUNTRY.get(norm(c)) or country(c)
            fx[(n, c)] = _code(n, iso)
        d["a0"] = d.uk_apt.map(uk)
        d["b0"] = [fx[(n, c)] for n, c in zip(d.foreign_apt, d.foreign_country)]
        bad = d[d.a0.isna() | d.b0.isna()]
        for r in bad.itertuples():
            k = r.uk_apt if pd.isna(r.a0) else f"{r.foreign_apt} ({r.foreign_country})"
            unmatched[k] = unmatched.get(k, 0) + r.ty_t_pax
        d = d.dropna(subset=["a0", "b0"])
        out = pd.DataFrame({"a": d[["a0", "b0"]].min(axis=1), "b": d[["a0", "b0"]].max(axis=1),
                            "year": d.report_period.astype(int), "pax": d.ty_t_pax.astype(float)})
        rows.append(out)
    # domestic routes: both ends are UK airports, each route listed once
    for f in sorted(DIR.glob("t122_*.csv")):
        d = pd.read_csv(f, encoding="utf-8-sig")
        d = d[d.total_pax_tp > 0]
        names = pd.unique(pd.concat([d.apt1_apt_name, d.apt2_apt_name]))
        code = {n: _code(n, "GB") or _code(n, "JE") or _code(n, "GG") or _code(n, "IM") for n in names}
        d["a0"], d["b0"] = d.apt1_apt_name.map(code), d.apt2_apt_name.map(code)
        for r in d[d.a0.isna() | d.b0.isna()].itertuples():
            k = r.apt1_apt_name if pd.isna(r.a0) else r.apt2_apt_name
            unmatched[f"{k} (domestic)"] = unmatched.get(f"{k} (domestic)", 0) + r.total_pax_tp
        d = d.dropna(subset=["a0", "b0"])
        rows.append(pd.DataFrame({"a": d[["a0", "b0"]].min(axis=1), "b": d[["a0", "b0"]].max(axis=1),
                                  "year": d.this_period.astype(int), "pax": d.total_pax_tp.astype(float)}))
    out = pd.concat(rows).groupby(["a", "b", "year"], as_index=False).pax.sum()
    out["source"], out["reporter"] = "UK CAA", "UK"
    out.attrs["unmatched"] = dict(sorted(unmatched.items(), key=lambda kv: -kv[1]))
    return out
