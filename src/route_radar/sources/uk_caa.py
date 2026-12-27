"""UK Civil Aviation Authority, annual airport data. Table 12.1: international passengers
between each UK reporting airport and each foreign airport (terminal passengers, both
directions). Table 12.2: domestic passengers on each UK route, each route listed once.
The UK left Eurostat's tables after 2020, so these are its route-level source."""
from __future__ import annotations

import datetime as dt
import re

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


# ---- latest twelve months (monthly route tables) -----------------------------------------------
# Each month has its own page; document ids change every month, so the links are read from the
# page by their titles. Monthly columns differ from the annual files.
MONTH_PAGE = ("https://www.caa.co.uk/data-and-analysis/uk-aviation-market/airports/uk-airport-data/"
              "uk-airport-data-{y}/{mon}-{y}/")
MDIR = DIR / "monthly"


def _get(url: str, timeout: int = 180) -> requests.Response:
    """caa.co.uk is slow at times: three tries."""
    for i in range(3):
        try:
            return requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=timeout)
        except requests.RequestException:
            if i == 2:
                raise
    raise RuntimeError("unreachable")


def _month_links(y: int, m: int) -> dict:
    mon = dt.date(y, m, 1).strftime("%B").lower()
    r = _get(MONTH_PAGE.format(y=y, mon=mon))
    if r.status_code != 200:
        return {}
    out = {}
    for href, txt in re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', r.text, re.S):
        t = re.sub("<[^>]+>", "", txt)
        if "(CSV" in t and "Table 12 1 " in t:
            out["t121"] = "https://www.caa.co.uk" + href
        elif "(CSV" in t and "Table 12 2 " in t:
            out["t122"] = "https://www.caa.co.uk" + href
    return out


def fetch_months(force: bool = False, today: dt.date | None = None) -> None:
    """Download Tables 12.1 and 12.2 for each month of the last 16, skipping months not yet out."""
    MDIR.mkdir(parents=True, exist_ok=True)
    t = today or dt.date.today()
    y, m = t.year, t.month
    for _ in range(16):
        m -= 1
        if m == 0:
            y, m = y - 1, 12
        tag = f"{y}{m:02d}"
        if not force and (MDIR / f"t121_{tag}.csv").exists() and (MDIR / f"t122_{tag}.csv").exists():
            continue
        links = _month_links(y, m)
        for k, url in links.items():
            r = _get(url)
            r.raise_for_status()
            (MDIR / f"{k}_{tag}.csv").write_bytes(r.content)


def load_window() -> tuple[pd.DataFrame, dict]:
    """Passengers per airport pair over the latest 12 consecutive months with both tables."""
    have = sorted({f.stem.split("_")[1] for f in MDIR.glob("t121_*.csv")} &
                  {f.stem.split("_")[1] for f in MDIR.glob("t122_*.csv")})
    if not have:
        raise FileNotFoundError("no CAA monthly tables")
    end = have[-1]
    months = []
    y, m = int(end[:4]), int(end[4:])
    for _ in range(12):
        months.append(f"{y}{m:02d}")
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    missing = [x for x in months if x not in have]
    if missing:
        raise FileNotFoundError(f"CAA monthly tables missing for {missing}")
    rows, unmatched = [], {}
    for tag in months:
        d = pd.read_csv(MDIR / f"t121_{tag}.csv", encoding="utf-8-sig")
        d = d[d.total_pax_this_period > 0]
        uk = {n: _code(n, "GB") or _code(n, "JE") or _code(n, "GG") or _code(n, "IM") for n in d.UK_airport.unique()}
        fx = {}
        for (n, c) in d[["foreign_airport", "foreign_country"]].drop_duplicates().itertuples(index=False):
            fx[(n, c)] = _code(n, COUNTRY.get(norm(c)) or country(c))
        d["a0"] = d.UK_airport.map(uk)
        d["b0"] = [fx[(n, c)] for n, c in zip(d.foreign_airport, d.foreign_country)]
        for r in d[d.a0.isna() | d.b0.isna()].itertuples():
            k = r.UK_airport if pd.isna(r.a0) else f"{r.foreign_airport} ({r.foreign_country})"
            unmatched[k] = unmatched.get(k, 0) + r.total_pax_this_period
        d = d.dropna(subset=["a0", "b0"])
        rows.append(pd.DataFrame({"a": d[["a0", "b0"]].min(axis=1), "b": d[["a0", "b0"]].max(axis=1),
                                  "pax": d.total_pax_this_period.astype(float)}))
        d = pd.read_csv(MDIR / f"t122_{tag}.csv", encoding="utf-8-sig")
        d = d[d.total_pax_this_period > 0]
        names = pd.unique(pd.concat([d.airport_1_name, d.airport_2_name]))
        code = {n: _code(n, "GB") or _code(n, "JE") or _code(n, "GG") or _code(n, "IM") for n in names}
        d["a0"], d["b0"] = d.airport_1_name.map(code), d.airport_2_name.map(code)
        for r in d[d.a0.isna() | d.b0.isna()].itertuples():
            k = r.airport_1_name if pd.isna(r.a0) else r.airport_2_name
            unmatched[f"{k} (domestic)"] = unmatched.get(f"{k} (domestic)", 0) + r.total_pax_this_period
        d = d.dropna(subset=["a0", "b0"])
        rows.append(pd.DataFrame({"a": d[["a0", "b0"]].min(axis=1), "b": d[["a0", "b0"]].max(axis=1),
                                  "pax": d.total_pax_this_period.astype(float)}))
    out = pd.concat(rows).groupby(["a", "b"], as_index=False).pax.sum()
    out.attrs["unmatched"] = dict(sorted(unmatched.items(), key=lambda kv: -kv[1]))
    return out, {"start": int(months[-1]), "end": int(months[0]), "months": 12}
