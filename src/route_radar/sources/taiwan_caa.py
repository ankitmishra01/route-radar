"""Taiwan Civil Aeronautics Administration (CAA), Table 53: scheduled international and
cross-strait traffic by Taiwan airport, route and airline, 2024 (flights, seats, passengers).
Basis, from the table's own note: arrivals and departures include transit passengers and use the
last stop before and first stop after the Taiwan airport, so pairs are flight stages (as T-100).
Download: caa.gov.tw/article.aspx?a=1746 (FileAtt id 38095 = 2024 .xls)."""
from __future__ import annotations

import re

import pandas as pd
import requests

from ..config import RAW

DIR = RAW / "taiwan"
URL = "https://www.caa.gov.tw/FileAtt.ashx?lang=1&id=38095"
FILE = DIR / "caa_route_airline_2024.xls"
# Same table for later years (caa.gov.tw/article.aspx?a=1746), posted each May. Add a year here when it
# appears; load(trailing=12) uses the newest year present.
YEARS = {2024: (URL, FILE), 2025: ("https://www.caa.gov.tw/FileAtt.ashx?lang=1&id=40812", DIR / "caa_route_airline_2025.xls")}
TW = {"臺灣桃園國際機場": "TPE", "臺北松山國際機場": "TSA", "高雄國際機場": "KHH", "臺中國際機場": "RMQ", "花蓮機場": "HUN"}
ROUTE = {"上海浦東": "PVG", "上海虹橋": "SHA", "亞庇": "BKI", "仙台": "SDJ", "伊斯坦堡": "IST", "休士頓": "IAH", "佐賀": "HSG",
         "倫敦希斯洛": "LHR", "克拉克": "CRK", "公主港": "PPS", "函館": "HKD", "務安": "MWX", "北九州": "KKJ", "北京": "PEK",
         "南京": "NKG", "吉隆坡": "KUL", "名古屋": "NGO", "墨爾本": "MEL", "多倫多": "YYZ", "大邱": "TAE", "大阪": "KIX",
         "奧克蘭": "AKL", "安大略": "ONT", "宮崎": "KMI", "宿霧": "CEB", "富國島": "PQC", "富山": "TOY", "寧波": "NGB",
         "小松": "KMQ", "岡山": "OKJ", "峇里島": "DPS", "峴港": "DAD", "巴黎": "CDG", "布拉格": "PRG", "布里斯本": "BNE",
         "帛琉": "ROR", "廈門": "XMN", "廣島": "HIJ", "廣州": "CAN", "慕尼黑": "MUC", "成都天府": "TFU", "新加坡": "SIN",
         "新潟": "KIJ", "旭川": "AKJ", "普吉": "HKT", "曼谷廊曼": "DMK", "曼谷蘇凡納布": "BKK", "札幌": "CTS", "杜拜": "DXB",
         "杭州": "HGH", "東京成田": "NRT", "東京羽田": "HND", "松山": "MYJ", "榮市": "VII", "檳城": "PEN", "武漢": "WUH",
         "汶萊": "BWN", "沖繩": "OKA", "河內": "HAN", "法蘭克福": "FRA", "洛杉磯": "LAX", "深圳": "SZX", "清州": "CJJ",
         "清邁": "CNX", "溫哥華": "YVR", "澳門": "MFM", "濟州": "CJU", "熊本": "KMJ", "石垣島": "ISG", "福岡": "FUK",
         "福島": "FKS", "福州": "FOC", "秋田": "AXT", "米蘭": "MXP", "紐約": "JFK", "維也納": "VIE", "羅馬": "FCO",
         "胡志明市": "SGN", "舊金山": "SFO", "芝加哥": "ORD", "花卷": "HNA", "芹苴": "VCA", "芽莊金蘭": "CXR", "茨城": "IBR",
         "西雅圖": "SEA", "鄭州": "CGO", "重慶": "CKG", "金邊": "PNH", "釜山": "PUS", "長灘島(卡提克蘭)": "MPH", "關島": "GUM",
         "阿姆斯特丹": "AMS", "雅加達": "CGK", "雪梨": "SYD", "青島": "TAO", "青森": "AOJ", "靜岡": "FSZ", "首爾仁川": "ICN",
         "首爾金浦": "GMP", "神戶": "UKB", "阿布達比": "AUH", "大分": "OIT", "達拉斯": "DFW", "米子": "YGJ", "香港": "HKG", "馬尼拉": "MNL", "高松": "TAK", "高知": "KCZ", "鹿兒島": "KOJ"}


PAGE = "https://www.caa.gov.tw/article.aspx?a=1746&lang=1"


def _discover() -> dict:
    """{year: url} for every year listed on the CAA page: each entry reads "N- 114年" (ROC year,
    +1911) and its first file link is the .xls table."""
    r = requests.get(PAGE, headers={"User-Agent": "Mozilla/5.0"}, timeout=120)
    r.raise_for_status()
    out = {}
    # "114年" then, in the next table cell, the first FileAtt link (the .xls)
    for roc, fid in re.findall(r"(\d{3})年.{0,600}?FileAtt\.ashx\?lang=1&(?:amp;)?id=(\d+)", r.text, flags=re.S):
        out.setdefault(int(roc) + 1911, f"https://www.caa.gov.tw/FileAtt.ashx?lang=1&id={fid}")
    return out


def fetch(force: bool = False) -> None:
    """The known years, plus any newer year the CAA page lists (each posted around May)."""
    DIR.mkdir(parents=True, exist_ok=True)
    jobs = {y: u for y, (u, _) in YEARS.items()}
    try:
        jobs.update({y: u for y, u in _discover().items() if y >= 2024})
    except requests.RequestException as e:
        print(f"taiwan_caa: page not read ({e}); using known years")
    for y, url in sorted(jobs.items()):
        f = DIR / f"caa_route_airline_{y}.xls"
        if f.exists() and not force:
            continue
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=120)
        r.raise_for_status()
        if r.content[:4] != b"\xd0\xcf\x11\xe0":  # an .xls (OLE) file, not an error page
            print(f"taiwan_caa: {y} is not an .xls; skipped")
            continue
        f.write_bytes(r.content)


def load(year: int | None = 2024, trailing: int | None = None) -> pd.DataFrame:
    """Calendar-year table. trailing=12: the newest year downloaded (Taiwan's route-by-airport table is
    annual; the monthly reports group by destination, not route)."""
    have = {int(f.stem.rsplit("_", 1)[1]): f for f in DIR.glob("caa_route_airline_20[0-9][0-9].xls")}
    if trailing:
        if not have:
            raise FileNotFoundError("no Taiwan CAA file")
        year = max(have)
    elif year in (None,):
        year = 2024
    if year not in have:
        return pd.DataFrame(columns=["year", "a", "b", "pax"])
    import xlrd
    wb = xlrd.open_workbook(str(have[year]))
    recs, totals = [], {}
    for sh in wb.sheets():
        if sh.name == "53":  # the all-airports sheet repeats the per-airport ones
            continue
        ap = None
        for i in range(sh.nrows):
            r = sh.row_values(i)
            c0 = str(r[0]).strip()
            if c0.startswith("表"):
                ap = re.sub(r"^表[\d\-\.]+\s*", "", c0).split("國際及兩岸")[0]
                continue
            if r[1] == "總計":
                totals[ap] = float(r[5])
                continue
            if r[1] and not r[2] and isinstance(r[5], float):  # route header row (airline rows have r[2])
                recs.append((ap, str(r[1]).strip(), float(r[5])))
    d = pd.DataFrame(recs, columns=["ap", "route", "pax"])
    d["ia"], d["ib"] = d.ap.map(TW), d.route.map(ROUTE)
    lost = d[d.ia.isna() | d.ib.isna()]
    x = d.dropna(subset=["ia", "ib"]).copy()
    x["a"], x["b"] = x[["ia", "ib"]].min(axis=1), x[["ia", "ib"]].max(axis=1)
    out = x.groupby(["a", "b"], as_index=False).pax.sum().assign(year=year)
    out.attrs["window"] = {"start": year * 100 + 1, "end": year * 100 + 12, "months": 12}
    out.attrs["unmatched_share"] = float(lost.pax.sum() / d.pax.sum()) if len(d) else 0.0
    out.attrs["unmatched_top"] = lost.groupby(["ap", "route"]).pax.sum().nlargest(8).to_dict()
    out.attrs["sheet_totals"] = totals
    out.attrs["rows_total"] = float(d.pax.sum())
    return out
