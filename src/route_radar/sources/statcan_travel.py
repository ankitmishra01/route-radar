"""Statistics Canada travel tables, for Canada's travel to each country by airport.

- 24-10-0055-01 (Frontier Counts): non-resident visitors entering Canada by air, by country of
  residence and port of entry, monthly. Ports are cities; arriving by air at a city port means
  its airport. Arrival types "from another country direct" and "via the US" (not "from the US
  only"), visitors, latest 12 months. Fetched series by series from StatCan's WDS API.
- 24-10-0081-01 (National Travel Survey): Canadian residents' visits abroad by country and
  province of trip origin, quarterly, latest 4 quarters.
"""
from __future__ import annotations

import io
import json
import zipfile

import pandas as pd
import requests

from ..config import RAW
from .names import country

DIR = RAW / "statcan"
WDS = "https://www150.statcan.gc.ca/t1/wds/rest"
# port member id in 24-10-0055 -> airport (only ports that are one airport by air)
PORTS = {135: "YYZ", 133: "YTZ", 112: "YUL", 273: "YVR", 232: "YYC", 234: "YEG", 171: "YOW", 210: "YWG",
         30: "YHZ", 116: "YQB", 281: "YYJ", 263: "YLW", 5: "YYT", 218: "YQR", 229: "YXE", 138: "YHM", 178: "YXU"}
PORT_PROVINCE = {"YYZ": "Ontario", "YTZ": "Ontario", "YUL": "Quebec", "YVR": "British Columbia", "YYC": "Alberta",
                 "YEG": "Alberta", "YOW": "Ontario", "YWG": "Manitoba", "YHZ": "Nova Scotia", "YQB": "Quebec",
                 "YYJ": "British Columbia", "YLW": "British Columbia", "YYT": "Newfoundland and Labrador",
                 "YQR": "Saskatchewan", "YXE": "Saskatchewan", "YHM": "Ontario", "YXU": "Ontario"}
ALIAS = {"korea south": "KR", "turkiye": "TR", "united states of america": "US", "hong kong": "HK",
         "viet nam": "VN", "south africa republic of": "ZA", "taiwan": "TW", "russia": "RU", "iran": "IR",
         "china": "CN", "macao": "MO", "czechia": "CZ", "korea north": "KP", "laos": "LA",
         "russian federation": "RU", "cabo verde": "CV", "brunei darussalam": "BN", "congo democratic republic of the": "CD",
         "congo republic of the": "CG", "micronesia federated states of": "FM", "bonaire sint eustatius and saba": "BQ",
         "holy see vatican city state": "VA"}


def _post(path, body):
    r = requests.post(f"{WDS}/{path}", json=body, timeout=180)
    r.raise_for_status()
    return r.json()


def fetch(force: bool = False) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    out = DIR / "frontier_air_12m.parquet"
    if force or not out.exists():
        meta = _post("getCubeMetadata", [{"productId": 24100055}])[0]["object"]
        members = meta["dimension"][1]["member"]
        parents = {m.get("parentMemberId") for m in members}
        leaves = [(m["memberId"], m["memberNameEn"]) for m in members if m["memberId"] not in parents]
        reqs = [(p, cid, cname, arr) for p in PORTS for cid, cname in leaves for arr in (3, 4)]
        rows = []
        for i in range(0, len(reqs), 250):
            chunk = reqs[i:i + 250]
            res = _post("getDataFromCubePidCoordAndLatestNPeriods",
                        [{"productId": 24100055, "coordinate": f"{p}.{c}.2.{a}.1.0.0.0.0.0", "latestN": 12} for p, c, _, a in chunk])
            for (p, c, cname, a), r in zip(chunk, res):
                pts = r["object"].get("vectorDataPoint", []) if r["status"] == "SUCCESS" else []
                v = sum(x["value"] or 0 for x in pts)
                if pts:
                    rows.append({"apt": PORTS[p], "country_name": cname, "arrival": a, "visitors": v,
                                 "first": pts[0]["refPer"], "last": pts[-1]["refPer"], "months": len(pts)})
        pd.DataFrame(rows).to_parquet(out, index=False)
    nts = DIR / "24100081.csv"
    if force or not nts.exists():
        url = requests.get(f"{WDS}/getFullTableDownloadCSV/24100081/en", timeout=60).json()["object"]
        z = zipfile.ZipFile(io.BytesIO(requests.get(url, timeout=300).content))
        nts.write_bytes(z.read("24100081.csv"))


def iso(name: str) -> str | None:
    return country(name, ALIAS)


def load() -> tuple[pd.DataFrame, pd.DataFrame]:
    """(visitors by airport and country, last 12 months; Canadian visits by province and country, last 4 quarters)."""
    f = pd.read_parquet(DIR / "frontier_air_12m.parquet")
    f["cc"] = f.country_name.map(iso)
    vis = f.groupby(["apt", "cc"], as_index=False).agg(visitors=("visitors", "sum"), last=("last", "max"))
    n = pd.read_csv(DIR / "24100081.csv", low_memory=False)
    geo = "Province of trip origin" if "Province of trip origin" in n else "GEO"
    ctry = [c for c in n.columns if c.startswith("Country")]
    n = n[n["Visit statistics"] == "Visits"].copy()
    # values are published in thousands (SCALAR_FACTOR); convert to visits
    scale = {"units": 1, "thousands": 1e3, "millions": 1e6}
    n["VALUE"] = n.VALUE * n.SCALAR_FACTOR.str.lower().map(scale)
    assert n.VALUE.notna().any(), "unknown SCALAR_FACTOR"
    if not ctry:  # country sits in the GEO column in the CSV layout
        n = n.rename(columns={"GEO": "Country of visit"})
        ctry = ["Country of visit"]
    quarters = sorted(n.REF_DATE.unique())[-4:]
    n = n[n.REF_DATE.isin(quarters)]
    out = n.groupby([geo, ctry[0]], as_index=False).agg(total=("VALUE", "sum"), quarters=("VALUE", "count"))
    # withheld quarters: annualise from the published ones when at least two of four exist
    out["visits"] = (out.total * 4 / out.quarters).where(out.quarters >= 2)
    out = out.drop(columns="total").rename(columns={geo: "province", ctry[0]: "country_name"})
    out["cc"] = out.country_name.map(iso)
    out.attrs["quarters"] = quarters
    vis.attrs["unmapped"] = sorted(set(f[f.cc.isna()].country_name))
    return vis, out
