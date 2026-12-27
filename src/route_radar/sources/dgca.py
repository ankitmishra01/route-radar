"""India's Directorate General of Civil Aviation (DGCA): scheduled passengers by city pair.
International: quarterly Table 4 (foreign city x Indian city, to and from India).
Domestic: monthly city-pair files. Files sit in DGCA's public S3 bucket (the web pages load them
with JavaScript). Cities are names, not airports: multi-airport cities go to the main airport
(London -> LHR, Tokyo -> HND as DGCA lists Narita apart, Goa -> GOI). Basis: by flight, so a
passenger who stays aboard a flight that stops counts once for the pair where they board and
leave (as BITRE); international pairs are almost all nonstop markets."""
from __future__ import annotations

import pandas as pd
import requests

from ..config import RAW
from .names import match

DIR = RAW / "dgca"
S3 = "https://public-prd-dgca.s3.ap-south-1.amazonaws.com/InventoryList/dataReports/aviationDataStatistics/airTransport"
MONTHS = ["JANUARY", "FEBRUARY", "MARCH", "APRIL", "MAY", "JUNE", "JULY", "AUGUST", "SEPTEMBER", "OCTOBER",
          "NOVEMBER", "DECEMBER"]
IN = {"AHMEDABAD": "AMD", "AMRITSAR": "ATQ", "BAGDOGRA": "IXB", "BENGALURU": "BLR", "BHUBANESWAR": "BBI",
      "CHANDIGARH": "IXC", "CHENNAI": "MAA", "COIMBATORE": "CJB", "DELHI": "DEL", "GAYA": "GAY", "GOA": "GOI",
      "GUWAHATI": "GAU", "HYDERABAD": "HYD", "INDORE": "IDR", "JAIPUR": "JAI", "KANNUR": "CNN", "KOCHI": "COK",
      "KOLKATA": "CCU", "KOZHIKODE": "CCJ", "LUCKNOW": "LKO", "MADURAI": "IXM", "MANGALORE": "IXE", "MUMBAI": "BOM",
      "NAGPUR": "NAG", "PUNE": "PNQ", "SURAT": "STV", "TIRUCHIRAPALLY": "TRZ", "TRIVANDRUM": "TRV",
      "VARANASI": "VNS", "VIJAYAWADA": "VGA", "VISAKHAPATNAM": "VTZ", "BENGALURU (BANGALORE)": "BLR",
      "PORT BLAIR": "IXZ", "SRINAGAR": "SXR", "LEH": "IXL", "JAMMU": "IXJ", "PATNA": "PAT", "RANCHI": "IXR",
      "RAIPUR": "RPR", "BHOPAL": "BHO", "DEHRADUN": "DED", "UDAIPUR": "UDR", "JODHPUR": "JDH", "RAJKOT": "HSR",
      "VADODARA": "BDQ", "AURANGABAD": "IXU", "TIRUPATI": "TIR", "HUBLI": "HBX", "BELGAUM": "IXG", "IMPHAL": "IMF",
      "AGARTALA": "IXA", "DIBRUGARH": "DIB", "SILCHAR": "IXS", "AIZAWL": "AJL", "DIMAPUR": "DMU", "AGATTI": "AGX",
      "SHILLONG": "SHL", "PRAYAGRAJ": "IXD", "GORAKHPUR": "GOP", "DARBHANGA": "DBR", "DEOGHAR": "DGH",
      "MOPA": "GOX", "NORTH GOA": "GOX", "NAVI MUMBAI": "NMI", "AYODHYA": "AYJ", "KANPUR": "KNU", "JABALPUR": "JLR",
      "GWALIOR": "GWL", "PORBANDAR": "PBD", "BHUJ": "BHJ", "JAMNAGAR": "JGA", "KOLHAPUR": "KLH", "NASHIK": "ISK",
      "SHIRDI": "SAG", "MYSORE": "MYQ", "KALABURAGI": "GBI", "BIDAR": "IXX", "SHIVAMOGGA": "RQY", "TUTICORIN": "TCR",
      "SALEM": "SXV", "RAJAHMUNDRY": "RJA", "KADAPA": "CDP", "KURNOOL": "KJB", "PUDUCHERRY": "PNY", "JHARSUGUDA": "JRG",
      "KESHOD": "IXK", "DIU": "DIU", "BHAVNAGAR": "BHU", "LILABARI": "IXI", "TEZPUR": "TEZ", "JORHAT": "JRH",
      "PASIGHAT": "IXT", "TEZU": "TEI", "ITANAGAR": "HGI", "PAKYONG": "PYG", "RUPSI": "RUP", "DHARAMSHALA": "DHM",
      "KULLU": "KUU", "SHIMLA": "SLV", "PANTNAGAR": "PGH", "PITHORAGARH": "NNS", "BAREILLY": "BEK", "AGRA": "AGR",
      "HINDON": "HDO", "KISHANGARH": "KQH", "BIKANER": "BKB", "ADAMPUR": "AIP", "BATHINDA": "BUP", "LUDHIANA": "LUH",
      "PATHANKOT": "IXP", "KUSHINAGAR": "KBK", "KHAJURAHO": "HJR", "BILASPUR": "PAB", "JAGDALPUR": "JGB",
      "ROURKELA": "RRK", "DURGAPUR": "RDP", "PURNEA": "PXN", "ALLAHABAD": "IXD", "BELGAVI": "IXG", "BELAGAVI": "IXG",
      "HUBBALLI": "HBX", "VIDYANAGAR": "VDY", "SINDHUDURG": "SDW", "JALGAON": "JLG", "NANDED": "NDC", "LATUR": "LTU",
      "AMRAVATI": "AKD", "SOLAPUR": "SSE", "MUNDRA": "MDA", "KANDLA": "IXY", "AKOLA": "AKD", "GONDIA": "GDB",
      "BHUNTAR": "KUU", "GAGGAL": "DHM", "THOISE": "XXX", "JEYPORE": "PYB", "UTKELA": "UKE", "AMBIKAPUR": "VDY",
      "ZIRO": "ZER", "AYODHYA INTERNATIONAL AIRPORT": "AYJ", "DHARAMSALA": "DHM", "NASIK": "ISK", "AGATTI ISLAND": "AGX", "SIMLA": "SLV", "MALVAN": "SDW", "TUTICORIN (THOOTHUKUDI)": "TCR", "TIRUCHIRAPPALLI": "TRZ", "THIRUVANANTHAPURAM": "TRV"}
FOREIGN = {"ABUDHABI": "AUH", "ADDIS ABABA": "ADD", "ADEN": "ADE", "AL AIN": "AAN", "ALMATY": "ALA", "AMSTERDAM": "AMS",
           "BAGHDAD": "BGW", "BAHRAIN": "BAH", "BAKU": "GYD", "BANGKOK": "BKK", "BIRMINGHAM": "BHX", "BISHKEK": "FRU",
           "CAIRO": "CAI", "CHICAGO": "ORD", "CHITTAGONG": "CGP", "COLOGNE": "CGN", "COLOMBO": "CMB", "COPENHAGEN": "CPH",
           "DAMMAM": "DMM", "DAR ES SALAM": "DAR", "DENPASAR": "DPS", "DHAKA": "DAC", "DOHA": "DOH",
           "DON MUEANG, BANGKOK": "DMK", "DUBAI": "DXB", "FRANKFURT": "FRA", "FUJAIRAH": "FJR", "GUANGZHOU": "CAN",
           "HAA DHAALU ATOLL": "HDK", "HANOI": "HAN", "HELNSKI": "HEL", "HELSINKI": "HEL", "HO CHI MINH CITY": "SGN",
           "HONG KONG": "HKG", "ISTANBUL": "IST", "JAFFNA": "JAF", "JEDDAH": "JED", "KABUL": "KBL", "KATHMANDU": "KTM",
           "KIGALI": "KGL", "KUALALUMPUR": "KUL", "KUALA LUMPUR": "KUL", "KUWAIT": "KWI", "LEIPZIG": "LEJ", "LIEGE": "LGG",
           "LONDON": "LHR", "LUXEMBOURG": "LUX", "LANGKAWI": "LGK", "MALE": "MLE", "MEDINA": "MED", "MELBOURNE": "MEL",
           "MILAN": "MXP", "MILAN BERGAMO": "BGY", "MONTREAL": "YUL", "MOSCOW": "SVO", "MUNICH": "MUC", "MUSCAT": "MCT",
           "NAIROBI": "NBO", "NAJF": "NJF", "NARITA": "NRT", "NEW YORK": "JFK", "NEWARK, NEW YORK": "EWR",
           "NOTTIMGHAM": "EMA", "OSH": "OSS", "PARIS": "CDG", "PARO": "PBH", "PENANG": "PEN", "PHUKET": "HKT",
           "PORT LOUIS,MAURITIUS": "MRU", "RANGOON": "RGN", "RAS AL-KHAIMAH": "RKT", "RIYADH": "RUH", "ROME": "FCO",
           "SALALAH": "SLL", "SAN FRANCISCO": "SFO", "SEOUL": "ICN", "SEYCHELLES": "SEZ", "SHARJAH": "SHJ",
           "SHENZHEN": "SZX", "SINGAPORE": "SIN", "SYDNEY": "SYD", "TAIPAE": "TPE", "TANGERANG": "CGK",
           "TASHKENT": "TAS", "TBILISI": "TBS", "TEHRAN": "IKA", "TELAVIV": "TLV", "TOKYO": "HND", "TORONTO": "YYZ",
           "VANCOUVER": "YVR", "VERONA": "VRN", "VIENNA": "VIE", "WARSAW": "WAW", "WASHINGTON, DC": "IAD",
           "YEKATERINBURG": "SVX", "ZURICH": "ZRH"}


def fetch(force: bool = False, today=None) -> None:
    """Every quarterly international and monthly domestic city-pair file from 2024 to now. DGCA's
    bucket cannot be listed and a missing file answers 403, so gaps are simply skipped (and the
    loader picks the newest complete run). Recent files are provisional: refetch the last year."""
    import datetime as dt
    t = today or dt.date.today()
    (DIR / "domestic").mkdir(parents=True, exist_ok=True)
    jobs = []
    for y in range(2024, t.year + 1):
        jobs += [(f"{S3}/international/quaterly/{y % 100}Q{q}_4.xlsx", DIR / f"{y % 100}Q{q}_4.xlsx", y) for q in range(1, 5)]
        jobs += [(f"{S3}/domestic/monthly/DOM%20CITYPAIR%20DATA,%20{m}%20{y}.xlsx",
                  DIR / "domestic" / f"DOM CITYPAIR DATA, {m} {y}.xlsx", y) for m in MONTHS]
    for url, f, y in jobs:
        if f.exists() and not (force or y >= t.year - 1):
            continue
        r = requests.get(url, timeout=120)
        if r.ok and r.content[:2] == b"PK":
            f.write_bytes(r.content)


def _latest_run(have: list[int], want: int, step) -> list[int]:
    """The newest run of consecutive periods (step(p) gives the previous period), at most `want` long."""
    if not have:
        return []
    run = [have[-1]]
    while len(run) < want and step(run[-1]) in have:
        run.append(step(run[-1]))
    return run[::-1]


def _prev_q(p: int) -> int:  # p = year*10 + quarter
    return p - 1 if p % 10 > 1 else (p // 10 - 1) * 10 + 4


def _prev_m(p: int) -> int:  # p = year*100 + month
    return p - 1 if p % 100 > 1 else (p // 100 - 1) * 100 + 12


def _num(x) -> float:
    return float(x) if isinstance(x, (int, float)) else 0.0


def _rows(f) -> list:
    import openpyxl
    return list(openpyxl.load_workbook(f, data_only=True, read_only=True).worksheets[0].iter_rows(values_only=True))


# From 2025 DGCA names airports inside a city: "Mumbai (Navi Mumbai)", "Goa (Mopa, North Goa)".
SPLIT = {"MUMBAI (MUMBAI)": "BOM", "MUMBAI (NAVI MUMBAI)": "NMI", "GOA (MOPA, NORTH GOA)": "GOX",
         "GOA (DABOLIM, SOUTH GOA)": "GOI", "VISHAKHAPATNAM (VISAKHAPATNAM)": "VTZ", "MANGALORE (MANGALURU)": "IXE",
         "HIRASAR (RAJKOT)": "HSR", "VIJAYWADA": "VGA", "KRABI": "KBV", "ALLAHABAD (PRAYAGRAJ)": "IXD", "CUDDAPAH (KADAPA)": "CDP",
         "PONDICHERRY (PUDUCHERRY)": "PNY"}


def _code(name: str, table: dict, iso: str | None) -> str | None:
    n = " ".join(str(name).split()).upper()
    if n in SPLIT:
        return SPLIT[n]
    base = n.split(" (")[0]
    return table.get(n) or table.get(base) or match(base.title(), iso)


def load(year: int | None = 2024, trailing: int | None = None) -> pd.DataFrame:
    """Passengers per airport pair. year=2024: calendar 2024 (the frozen forecast's base).
    trailing=12: the newest four consecutive quarters (international) and twelve consecutive months
    (domestic). When DGCA has not published a full domestic run, the newest run of at least nine
    months is scaled to a year and attrs["window"] says so."""
    import re
    qf = {int("20" + f.name[:2]) * 10 + int(f.name[3]): f for f in DIR.glob("[0-9][0-9]Q[1-4]_4.xlsx")}
    mf = {}
    for f in (DIR / "domestic").glob("*.xlsx"):
        m = re.search(r"DATA, ([A-Z]+) (\d{4})", f.name)
        if m and m.group(1) in MONTHS:
            mf[int(m.group(2)) * 100 + MONTHS.index(m.group(1)) + 1] = f
    window = None
    if trailing:
        # the newest run of four consecutive quarters (a missing quarter falls back to an older year)
        qs = next((r for p in sorted(qf, reverse=True) if len(r := _latest_run([x for x in sorted(qf) if x <= p], 4, _prev_q)) == 4), [])
        ms = _latest_run(sorted(mf), 12, _prev_m)
        scale = 1.0
        if len(ms) < 12:
            scale = 12 / len(ms) if len(ms) >= 9 else 0.0
        files, dom = [qf[q] for q in qs], [mf[m] for m in ms] if scale else []
        window = {"intl": {"start": qs[0] // 10 * 100 + qs[0] % 10 * 3 - 2, "end": qs[-1] // 10 * 100 + qs[-1] % 10 * 3,
                           "months": 12} if qs else None,
                  "dom": {"start": ms[0], "end": ms[-1], "months": len(ms), "scaled": scale != 1.0} if scale else None}
        out_year = max([q // 10 for q in qs] + [m // 100 for m in ms]) if (qs or ms) else None
    else:
        if year not in (None, 2024):
            return pd.DataFrame(columns=["year", "a", "b", "pax"])
        files = [f for q, f in sorted(qf.items()) if q // 10 == 2024]
        dom = [f for m, f in sorted(mf.items()) if m // 100 == 2024]
        scale, out_year = 1.0, 2024
    if not files and not dom:
        raise FileNotFoundError("no DGCA files in data/raw/dgca")
    recs = []
    for f in files:  # international: city1 foreign, city2 Indian; section B = carried outside India
        sec = "A"
        for r in _rows(f):
            a = r[0]
            if isinstance(a, str) and not a.strip().isdigit():
                s_ = a.strip().upper()
                if s_.startswith("TABLE"):
                    sec = "B" if "OUTSIDE" in s_ else "A"
                continue
            if sec == "A" and (isinstance(a, (int, float)) or isinstance(a, str)) and r[1]:
                recs.append(("intl", r[1], r[2], _num(r[3]) + _num(r[4]), None, "IN"))
    for f in dom:
        for r in _rows(f):
            if (isinstance(r[0], (int, float)) or (isinstance(r[0], str) and r[0].strip().isdigit())) and r[1]:
                recs.append(("dom", r[1], r[2], (_num(r[3]) + _num(r[4])) * scale, "IN", "IN"))
    d = pd.DataFrame(recs, columns=["kind", "c1", "c2", "pax", "iso1", "iso2"])
    d = d.groupby(["kind", "c1", "c2", "iso1", "iso2"], as_index=False, dropna=False).pax.sum()
    d["ia"] = [_code(c, FOREIGN if k == "intl" else IN, i) for c, k, i in zip(d.c1, d.kind, d.iso1)]
    d["ib"] = [_code(c, IN, "IN") for c in d.c2]
    tot = d.groupby("kind").pax.sum()
    lost = d[d.ia.isna() | d.ib.isna()]
    x = d.dropna(subset=["ia", "ib"]).copy()
    x["a"], x["b"] = x[["ia", "ib"]].min(axis=1), x[["ia", "ib"]].max(axis=1)
    out = x[x.a != x.b].groupby(["a", "b"], as_index=False).pax.sum().assign(year=out_year)
    out["pax"] = out.pax.round()
    out.attrs["unmatched_share"] = {k: float(lost[lost.kind == k].pax.sum() / v) for k, v in tot.items()}
    out.attrs["unmatched_top"] = lost.assign(n=lost.c1 + "-" + lost.c2).groupby("n").pax.sum().nlargest(8).round().to_dict()
    out.attrs["totals"] = {k: float(v) for k, v in tot.items()}
    out.attrs["window"] = window
    return out
