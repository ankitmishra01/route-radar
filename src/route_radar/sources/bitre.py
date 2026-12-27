"""Australia's Bureau of Infrastructure and Transport Research Economics (BITRE), international
airline activity: passengers between each Australian airport and each foreign port, by month.
bitre.gov.au refuses connections from this network and from GitHub's servers (tried 2026-12-26),
so fetch() tries BITRE first and then the Internet Archive's latest capture of the same workbook.
A copy saved by hand into data/raw/bitre/ also works. Until a file is there this source is
skipped and verify says so."""
from __future__ import annotations

import re

import numpy as np
import pandas as pd

from ..config import RAW
from .names import country, match

DIR = RAW / "bitre"
LONGEST_NONSTOP_MI = 9_600  # Singapore-New York (9,537 mi) was the longest nonstop flown in 2024
AU_PORT = {"Adelaide": "ADL", "Brisbane": "BNE", "Cairns": "CNS", "Canberra": "CBR", "Darwin": "DRW",
           "Gold Coast": "OOL", "Hobart": "HBA", "Melbourne": "MEL", "Perth": "PER", "Sydney": "SYD",
           "Avalon": "AVV", "Newcastle": "NTL", "Sunshine Coast": "MCY", "Townsville": "TSV", "Broome": "BME",
           "Port Hedland": "PHE", "Norfolk Island": "NLK"}
FOREIGN = {"Auckland": "AKL", "Christchurch": "CHC", "Wellington": "WLG", "Queenstown": "ZQN", "Singapore": "SIN",
           "Hong Kong": "HKG", "Dubai": "DXB", "Doha": "DOH", "Abu Dhabi": "AUH", "Los Angeles": "LAX",
           "San Francisco": "SFO", "Dallas/Fort Worth": "DFW", "Honolulu": "HNL", "Vancouver": "YVR",
           "Tokyo": "NRT", "Osaka": "KIX", "Seoul": "ICN", "Kuala Lumpur": "KUL", "Bangkok": "BKK",
           "Denpasar": "DPS", "Jakarta": "CGK", "Manila": "MNL", "Ho Chi Minh City": "SGN", "Hanoi": "HAN",
           "Taipei": "TPE", "Shanghai": "PVG", "Beijing": "PEK", "Guangzhou": "CAN", "Shenzhen": "SZX",
           "Delhi": "DEL", "Mumbai": "BOM", "Bangalore": "BLR", "Colombo": "CMB", "Johannesburg": "JNB",
           "Santiago": "SCL", "London": "LHR", "Paris": "CDG", "Rome": "FCO", "Port Moresby": "POM",
           "Nadi": "NAN", "Noumea": "NOU", "Apia": "APW", "Port Vila": "VLI", "Nuku'alofa": "TBU",
           "Rarotonga": "RAR", "Papeete": "PPT", "Dili": "DIL", "Houston": "IAH", "New York": "JFK",
           "Chennai": "MAA", "Hyderabad": "HYD", "Ahmedabad": "AMD", "Kolkata": "CCU", "Phnom Penh": "PNH",
           "Ningbo": "NGB", "Hangzhou": "HGH", "Chengdu": "TFU", "Xiamen": "XMN", "Wuhan": "WUH",
           "Haikou": "HAK", "Chongqing": "CKG", "Fukuoka": "FUK", "Sapporo": "CTS", "Tokyo Haneda": "HND",
           "Kathmandu": "KTM", "Male": "MLE", "Mauritius": "MRU", "Istanbul": "IST", "Seattle": "SEA",
           "Honiara": "HIR", "Tarawa": "TRW", "Funafuti": "FUN", "Nauru": "INU", "Lae": "LAE"}


PAGE = "https://www.bitre.gov.au/sites/default/files/documents/"
CDX = ("https://web.archive.org/cdx/search/cdx?url=bitre.gov.au/sites/default/files/documents/"
       "{}&matchType=prefix&fl=timestamp,original,statuscode&filter=statuscode:200&from=2025")


def fetch(force: bool = False) -> None:
    import requests
    DIR.mkdir(parents=True, exist_ok=True)
    if list(DIR.glob("*[Cc]ity[Pp]airs*.xlsx")) and not force:
        return
    caps = []
    for stem in ("International_airline_activity_CityPairs", "international_airline_activity_citypairs"):
        try:
            r = requests.get(CDX.format(stem), timeout=90)
            caps += [ln.split() for ln in r.text.splitlines() if ln.count(" ") == 2 and ln.endswith(" 200")]
        except requests.RequestException:
            pass
    if not caps:
        print("bitre: no capture found; save the city-pairs workbook into data/raw/bitre by hand")
        return
    ts, url, _ = max(caps, key=lambda c: (c[1].lower().split("_")[-1][2:4] + c[1].lower().split("_")[-1][:2], c[0]))  # newest edition (MMYY)
    name = url.rsplit("/", 1)[-1]
    for src in (url, f"https://web.archive.org/web/{ts}id_/{url}"):
        try:
            r = requests.get(src, timeout=300, headers={"User-Agent": "Mozilla/5.0"})
            if r.ok and r.content[:2] == b"PK":
                (DIR / name).write_bytes(r.content)
                return
        except requests.RequestException:
            continue
    print("bitre: download failed; save the city-pairs workbook into data/raw/bitre by hand")


def _code(name: str, table: dict, iso: str | None = None) -> str | None:
    n = str(name).strip()
    return table.get(n) or table.get(n.title()) or match(n, iso)


def load(year: int | None = None, trailing: int | None = None) -> pd.DataFrame:
    """The "Data" sheet of BITRE's International_airline_activity_CityPairs workbook (Table 5 of
    International Scheduled Air Transport): month, Australian port, foreign port, country,
    passengers in and out. Calendar years from the month column (its Year column is a
    pivot-dependent year, not always calendar). Yearly passengers per pair, a < b."""
    # newest edition by its MMYY suffix (_0626 = June 2026), not by name order (_1225 sorts after _0626)
    def _ed(f):
        m = re.search(r"_(\d{2})(\d{2})\.xlsx$", f.name)
        return (int(m.group(2)), int(m.group(1))) if m else (0, 0)
    files = sorted(DIR.glob("*[Cc]ity[Pp]airs*.xlsx"), key=_ed)
    if not files:
        raise FileNotFoundError("no BITRE city-pairs workbook in data/raw/bitre")
    d = pd.read_excel(files[-1], sheet_name="Data")
    need = {"Month", "AustralianPort", "ForeignPort", "Country", "TotalPax"}
    if not need <= set(d.columns):
        raise ValueError(f"BITRE Data sheet columns changed: {sorted(d.columns)[:12]}")
    d["year"] = pd.to_datetime(d.Month, errors="coerce").dt.year
    d["TotalPax"] = pd.to_numeric(d.TotalPax, errors="coerce").fillna(0)  # a few cells hold notes
    window = None
    if trailing:  # the latest `trailing` months in the workbook, labelled with the end month's year
        mo = pd.to_datetime(d.Month, errors="coerce")
        d["ym"] = mo.dt.year * 100 + mo.dt.month
        yms = sorted(d.ym.dropna().unique())[-trailing:]
        d = d[d.ym.isin(yms)].copy()
        window = {"start": int(yms[0]), "end": int(yms[-1]), "months": len(yms)}
        d["year"] = int(yms[-1]) // 100
    elif year:
        d = d[d.year == year]
    d = d.groupby(["year", "AustralianPort", "ForeignPort", "Country"], as_index=False).TotalPax.sum()
    iso = {c: country(c) for c in d.Country.unique()}
    d["ia"] = [_code(v, AU_PORT, "AU") for v in d.AustralianPort]
    d["ib"] = [_code(v, FOREIGN, iso.get(c)) for v, c in zip(d.ForeignPort, d.Country)]
    tot = d.TotalPax.sum()
    lost = d[d.ia.isna() | d.ib.isna()]
    x = d.dropna(subset=["ia", "ib"]).copy()
    x["a"], x["b"] = x[["ia", "ib"]].min(axis=1), x[["ia", "ib"]].max(axis=1)
    out = x.groupby(["year", "a", "b"], as_index=False).TotalPax.sum().rename(columns={"TotalPax": "pax"})
    # BITRE counts passengers where they board and leave the aircraft, so a flight that stops on the
    # way (Sydney-Singapore-London) adds a Sydney-London pair that is not a nonstop. Pairs longer
    # than any nonstop flown in the year are through flights; shorter ones cannot be told apart.
    ll = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False,
                     usecols=["iata_code", "latitude_deg", "longitude_deg"]).drop_duplicates("iata_code").set_index("iata_code")
    la, lb = ll.reindex(out.a), ll.reindex(out.b)
    r = np.pi / 180
    h = (np.sin((lb.latitude_deg.to_numpy() - la.latitude_deg.to_numpy()) * r / 2) ** 2 + np.cos(la.latitude_deg.to_numpy() * r)
         * np.cos(lb.latitude_deg.to_numpy() * r) * np.sin((lb.longitude_deg.to_numpy() - la.longitude_deg.to_numpy()) * r / 2) ** 2)
    out["dist"] = 3958.8 * 2 * np.arcsin(np.sqrt(h))
    out["through"] = out.dist > LONGEST_NONSTOP_MI
    out.attrs["unmatched_share"] = float(lost.TotalPax.sum() / tot) if tot else 0.0
    out.attrs["unmatched_top"] = lost.groupby(["AustralianPort", "ForeignPort"]).TotalPax.sum().nlargest(10).to_dict()
    out.attrs["file"] = files[-1].name
    out.attrs["window"] = window
    return out
