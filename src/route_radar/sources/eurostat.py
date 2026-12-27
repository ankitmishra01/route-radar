"""Eurostat avia_par_<country>: passengers carried between each main airport of a reporting
country (EU, EFTA and candidates) and each partner airport worldwide. Annual figures, the
PAS_CRD measure (passengers carried, arrivals plus departures on the pair)."""
from __future__ import annotations

import gzip
import io

import pandas as pd
import requests

from ..config import RAW
from .airport_codes import icao_to_iata

URL = "https://ec.europa.eu/eurostat/api/dissemination/sdmx/2.1/data/avia_par_{c}?format=TSV&compressed=true"
REPORTERS = ["be", "bg", "cz", "dk", "de", "ee", "ie", "el", "es", "fr", "hr", "it", "cy", "lv", "lt", "lu", "hu",
             "mt", "nl", "at", "pl", "pt", "ro", "si", "sk", "fi", "se", "is", "no", "ch", "me", "mk", "rs", "tr"]
DIR = RAW / "eurostat"


def fetch(force: bool = False) -> None:
    DIR.mkdir(parents=True, exist_ok=True)
    for c in REPORTERS:
        f = DIR / f"avia_par_{c}.tsv.gz"
        if f.exists() and not force:
            continue
        r = requests.get(URL.format(c=c), timeout=300)
        if r.status_code == 404:  # some reporters have no file
            continue
        r.raise_for_status()
        f.write_bytes(r.content)
        print(f"[eurostat] {c}: {len(r.content) / 1e6:.1f} MB")


def load() -> pd.DataFrame:
    codes = icao_to_iata()
    rows, missing, lost_by_year = [], {}, {}
    for f in sorted(DIR.glob("avia_par_*.tsv.gz")):
        rep = f.stem.split("_")[2].split(".")[0].upper()
        with gzip.open(f, "rt") as fh:
            df = pd.read_csv(fh, sep="\t", dtype=str)
        key = df.columns[0]
        parts = df[key].str.split(",", expand=True)
        df = df[(parts[0] == "A") & (parts[1] == "PAS") & (parts[2] == "PAS_CRD")]
        pr = df[key].str.split(",").str[3]
        years = [c for c in df.columns[1:] if c.strip().isdigit()]
        long = df[years].copy()
        long["pr"] = pr.values
        long = long.melt(id_vars="pr", var_name="year", value_name="v")
        long["pax"] = pd.to_numeric(long.v.str.extract(r"([\d.]+)")[0], errors="coerce")
        long = long[long.pax > 0]
        # airp_pr = <C1>_<ICAO1>_<C2>_<ICAO2>
        p = long.pr.str.split("_", expand=True)
        long["ia"], long["ib"] = p[1], p[3]
        for i in pd.concat([long.ia, long.ib]).unique():
            if i not in codes:
                missing[i] = missing.get(i, 0)
        long["a0"], long["b0"] = long.ia.map(codes), long.ib.map(codes)
        lost = long[long.a0.isna() | long.b0.isna()]
        for y, v in lost.groupby(lost.year.str.strip()).pax.sum().items():
            lost_by_year[int(y)] = lost_by_year.get(int(y), 0) + v
        for i, v in pd.concat([lost[lost.a0.isna()][["ia", "pax"]].rename(columns={"ia": "i"}),
                               lost[lost.b0.isna()][["ib", "pax"]].rename(columns={"ib": "i"})]).groupby("i").pax.sum().items():
            missing[i] = missing.get(i, 0) + v
        long = long.dropna(subset=["a0", "b0"])
        long["a"] = long[["a0", "b0"]].min(axis=1)
        long["b"] = long[["a0", "b0"]].max(axis=1)
        long["year"] = long.year.str.strip().astype(int)
        long["reporter"] = rep
        long["side"] = long.a0  # the reporting airport (first in airp_pr)
        rows.append(long[["a", "b", "year", "pax", "reporter", "side"]])
    out = pd.concat(rows)
    # A domestic pair is reported by BOTH its airports in the same country file (ES_LEMD_ES_LEBL and
    # ES_LEBL_ES_LEMD); each row already counts both directions (PAS_CRD = arrivals + departures).
    # Sum within one reporting airport, then take the larger side: adding the sides double-counts.
    out = out.groupby(["a", "b", "year", "reporter", "side"], as_index=False).pax.sum()
    out = out.groupby(["a", "b", "year", "reporter"], as_index=False).pax.max()
    out["source"] = "Eurostat"
    out.attrs["unmapped"] = dict(sorted(missing.items(), key=lambda kv: -kv[1]))
    out.attrs["unmapped_by_year"] = lost_by_year  # passengers on rows with an unmapped end
    return out


def reporting_airports(year: int) -> set[str]:
    """IATA codes of the airports that report to Eurostat themselves in `year` (the first airport of
    each airp_pr key, in the file's own country). Eurostat lists each reporting airport's main partner
    airports only, so a missing pair proves nothing unless BOTH airports report: Paris-Cape Town (Air
    France, seasonal) has no French figure after 2019."""
    codes = icao_to_iata()
    out = set()
    for f in sorted(DIR.glob("avia_par_*.tsv.gz")):
        rep = f.stem.split("_")[2].split(".")[0].upper()
        with gzip.open(f, "rt") as fh:
            df = pd.read_csv(fh, sep="\t", dtype=str)
        key, col = df.columns[0], next((c for c in df.columns[1:] if c.strip() == str(year)), None)
        if col is None:
            continue
        parts = df[key].str.split(",", expand=True)
        df = df[(parts[0] == "A") & (parts[1] == "PAS") & (parts[2] == "PAS_CRD")]
        pax = pd.to_numeric(df[col].str.extract(r"([\d.]+)")[0], errors="coerce")
        pr = df[key].str.split(",").str[3].str.split("_")
        for p, v in zip(pr, pax):
            if v and v > 0 and p[0] == rep and p[1] in codes:
                out.add(codes[p[1]])
    return out
