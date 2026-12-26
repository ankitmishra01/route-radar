"""Brazil's National Civil Aviation Agency (ANAC), "Dados Estatísticos do Transporte Aéreo":
every scheduled flight stage to, from and within Brazil, by every airline (Brazilian and foreign),
monthly, with paid and free passengers. Airports are ICAO codes, mapped to IATA via OurAirports.
Open data: sistemas.anac.gov.br/dadosabertos (Voos e operações aéreas)."""
from __future__ import annotations

import subprocess

import duckdb
import pandas as pd

from ..config import RAW

DIR = RAW / "anac"
URL = ("https://sistemas.anac.gov.br/dadosabertos/Voos%20e%20opera%C3%A7%C3%B5es%20a%C3%A9reas/"
       "Dados%20Estat%C3%ADsticos%20do%20Transporte%20A%C3%A9reo/Dados_Estatisticos.csv")
FILE = DIR / "Dados_Estatisticos.csv"


def fetch(force: bool = False) -> None:
    """~360 MB; resumable, because the server is slow."""
    DIR.mkdir(parents=True, exist_ok=True)
    if FILE.exists() and not force and FILE.stat().st_size > 300e6:
        return
    for _ in range(4):
        r = subprocess.run(["curl", "-sS", "-C", "-", "--max-time", "1200", "-o", str(FILE), URL])
        if r.returncode == 0:
            return
    raise RuntimeError("ANAC download did not complete")


def _icao_to_iata() -> dict:
    a = pd.read_csv(RAW / "ourairports" / "airports.csv", keep_default_na=False,
                    usecols=["ident", "gps_code", "icao_code", "iata_code", "type"])
    a = a[a.iata_code.str.len() == 3]
    m = {}
    for col in ("ident", "gps_code", "icao_code"):  # icao_code wins, written last
        m.update(dict(zip(a[col], a.iata_code)))
    m.pop("", None)
    return m


def load(year: int | None = None) -> pd.DataFrame:
    """Yearly passengers per airport pair (a < b, IATA), scheduled flights. attrs: unmatched share."""
    con = duckdb.connect()
    where = f"AND ANO = '{year}'" if year else ""
    d = con.execute(f"""
        SELECT CAST(ANO AS INT) AS year, AEROPORTO_DE_ORIGEM_SIGLA o, AEROPORTO_DE_DESTINO_SIGLA d, NATUREZA nat,
          sum(coalesce(TRY_CAST(PASSAGEIROS_PAGOS AS DOUBLE), 0) + coalesce(TRY_CAST(PASSAGEIROS_GRATIS AS DOUBLE), 0)) pax
        FROM read_csv('{FILE}', delim=';', skip=1, header=true, all_varchar=true, quote='"')
        WHERE GRUPO_DE_VOO = 'REGULAR' {where}
        GROUP BY ALL HAVING pax > 0""").df()
    m = _icao_to_iata()
    d["ia"], d["ib"] = d.o.map(m), d.d.map(m)
    bad = d.ia.isna() | d.ib.isna()
    lost = d[bad].groupby("year").pax.sum() / d.groupby("year").pax.sum()
    miss = pd.concat([d[d.ia.isna()][["o", "pax"]].rename(columns={"o": "c"}), d[d.ib.isna()][["d", "pax"]].rename(columns={"d": "c"})])
    top_missing = miss.groupby("c").pax.sum().nlargest(10).round().to_dict()
    d = d[~bad]
    d["a"], d["b"] = d[["ia", "ib"]].min(axis=1), d[["ia", "ib"]].max(axis=1)
    out = d[d.a != d.b].groupby(["year", "a", "b"], as_index=False).agg(pax=("pax", "sum"), nat=("nat", "first"))
    out.attrs["unmatched_by_year"] = lost.fillna(0).round(5).to_dict()
    out.attrs["unmatched_codes"] = top_missing
    return out
