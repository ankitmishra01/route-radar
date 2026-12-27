"""Scheduled nonstop routes worldwide, from the "Airlines and destinations" tables on English
Wikipedia airport pages (CC BY-SA 4.0). No free source counts passengers on every route in the
world, so this is the evidence that a route flies now where no statistics office counts it:
Jakarta-Bali has no published count, and Eurostat lists each reporting airport's main partner
airports only (Paris-Cape Town, Air France in season, has no figure after 2019).

It is crowd-edited and says nothing about passenger numbers. Routes marked "Seasonal" are kept and
flagged; charter-only routes and routes that have not started yet are left out.

fetch() maps airports to their articles through Wikidata (IATA code, property P238), downloads each
page's wikitext, and writes data/raw/wiki/routes.json with the date it was read.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import time

import requests

from ..config import RAW

DIR = RAW / "wiki"
OUT = DIR / "routes.json"
UA = {"User-Agent": "route-radar/1.0 (https://github.com/ankitmishra01/route-radar)"}
API = "https://en.wikipedia.org/w/api.php"
SPARQL = "https://query.wikidata.org/sparql"
MONTHS = "January|February|March|April|May|June|July|August|September|October|November|December"


def _titles() -> dict[str, str]:
    """enwiki article title -> IATA code, for every airport with one on Wikidata."""
    q = """SELECT ?iata ?title WHERE { ?item wdt:P238 ?iata .
      ?a schema:about ?item ; schema:isPartOf <https://en.wikipedia.org/> ; schema:name ?title . }"""
    r = requests.get(SPARQL, params={"query": q, "format": "json"}, headers=UA, timeout=300)
    r.raise_for_status()
    out: dict[str, str] = {}
    for b in r.json()["results"]["bindings"]:
        code = b["iata"]["value"].strip().upper()
        if re.fullmatch(r"[A-Z]{3}", code):
            out.setdefault(b["title"]["value"], code)
    return out


def _pages(titles: list[str]) -> dict[str, str]:
    """title -> wikitext, 50 titles a request, following redirects."""
    out = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        r = requests.get(API, params={"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main",
                                      "format": "json", "formatversion": 2, "redirects": 1, "titles": "|".join(chunk)},
                         headers=UA, timeout=120)
        r.raise_for_status()
        d = r.json()["query"]
        back = {x["to"]: x["from"] for x in d.get("redirects", [])} | {x["to"]: x["from"] for x in d.get("normalized", [])}
        for p in d.get("pages", []):
            if "revisions" in p:
                out[back.get(p["title"], p["title"])] = p["revisions"][0]["slots"]["main"]["content"]
        time.sleep(0.5)
    return out


def _redirects(titles: list[str]) -> dict[str, str]:
    """link title -> the article it redirects to."""
    out = {}
    for i in range(0, len(titles), 50):
        chunk = titles[i:i + 50]
        r = requests.get(API, params={"action": "query", "format": "json", "formatversion": 2, "redirects": 1,
                                      "titles": "|".join(chunk)}, headers=UA, timeout=120)
        r.raise_for_status()
        d = r.json()["query"]
        norm = {x["from"]: x["to"] for x in d.get("normalized", [])}
        red = {x["from"]: x["to"] for x in d.get("redirects", [])}
        for t in chunk:
            n = norm.get(t, t)
            out[t] = red.get(n, n)
        time.sleep(0.3)
    return out


def _passenger_lists(text: str) -> list[str]:
    """The {{Airport destination list}} blocks of the passenger section (before any Cargo heading)."""
    hm = re.search(r"==+\s*Airlines and destinations\s*==+", text)
    if not hm:
        return []
    i = hm.start()
    body = text[i:]
    m = re.search(r"\n=+\s*Cargo", body)
    if m:
        body = body[:m.start()]
    nxt = re.search(r"\n==[^=]", body[30:])  # the next level-2 section ends it
    if nxt:
        body = body[:30 + nxt.start()]
    body = re.sub(r"<!--.*?-->", "", body, flags=re.S)
    body = re.sub(r"<ref[^>/]*/>", "", body)
    body = re.sub(r"<ref[^>]*>.*?</ref>", "", body, flags=re.S)
    blocks, j = [], 0
    while (mm := re.compile(r"\{\{\s*Airport[ -]dest(?:ination)?[ -]list", re.I).search(body, j)):
        k = mm.start()
        depth, p = 0, k
        while p < len(body):
            if body.startswith("{{", p):
                depth += 1; p += 2; continue
            if body.startswith("}}", p):
                depth -= 1; p += 2
                if depth == 0:
                    break
                continue
            p += 1
        blocks.append(body[k:p]); j = p
    return blocks


def parse(text: str, today: dt.date) -> list[tuple[str, bool]]:
    """[(linked article title, seasonal)] for scheduled passenger destinations on one page."""
    out = []
    for blk in _passenger_lists(text):
        cells = re.split(r"\n\s*\|", blk)
        for cell in cells[1:]:
            # rows alternate "airline | destinations"; the airline link maps to no airport, so read every cell
            parts = re.split(r"'''\s*([^']+?)\s*:\s*'''", cell)
            label = ""
            for n, seg in enumerate(parts):
                if n % 2 == 1:
                    label = seg.lower(); continue
                if "charter" in label:
                    continue
                for lm in re.finditer(r"\[\[([^\]|#]+)(?:#[^\]|]*)?(?:\|[^\]]*)?\]\]([^\[]{0,80})", seg):
                    title, tail = lm.group(1).strip(), lm.group(2)
                    b = re.search(rf"\(?\s*(begins|resumes)\s+(\d{{1,2}}\s+(?:{MONTHS})\s+\d{{4}}|(?:{MONTHS})\s+\d{{1,2}},\s+\d{{4}})", tail, re.I)
                    if b:
                        try:
                            d = dt.datetime.strptime(b.group(2).replace(",", ""), "%d %B %Y").date()
                        except ValueError:
                            d = dt.datetime.strptime(b.group(2).replace(",", ""), "%B %d %Y").date()
                        if d > today:
                            continue
                    out.append((title, "seasonal" in label))
    return out


def fetch(airports: list[str], force: bool = False, reparse: bool = False) -> dict:
    """Read the destination tables of every airport in `airports` (IATA codes)."""
    if OUT.exists() and not force and not reparse:
        return json.loads(OUT.read_text())
    DIR.mkdir(parents=True, exist_ok=True)
    today = dt.date.today()
    t2i = _titles()
    i2t: dict[str, str] = {}
    for t, c in sorted(t2i.items()):
        i2t.setdefault(c, t)
    want = sorted({i2t[c] for c in airports if c in i2t})
    cache = DIR / "pages.json.gz"  # page text, so a parser change needs no new download
    import gzip
    if cache.exists() and not force:
        texts = json.loads(gzip.decompress(cache.read_bytes()))
    else:
        texts = _pages(want)
        cache.write_bytes(gzip.compress(json.dumps(texts).encode()))
    raw = {t2i.get(t) or next(c for c, tt in i2t.items() if tt == t): parse(x, today) for t, x in texts.items()}
    links = sorted({t for v in raw.values() for t, _ in v} - set(t2i))
    red = _redirects(links)
    routes: dict[tuple[str, str], bool] = {}
    for a, dests in raw.items():
        for t, seasonal in dests:
            b = t2i.get(t) or t2i.get(red.get(t, ""))
            if not b or b == a:
                continue
            k = (min(a, b), max(a, b))
            routes[k] = routes.get(k, True) and seasonal  # year-round on either page wins
    res = {"read": today.isoformat(), "source": "English Wikipedia airport pages, Airlines and destinations (CC BY-SA 4.0)",
           "pages": len(texts), "airports_without_page": sorted(set(airports) - set(raw)),
           "routes": [[a, b, int(s)] for (a, b), s in sorted(routes.items())]}
    OUT.write_text(json.dumps(res, separators=(",", ":")))
    return res


def load() -> dict:
    """(a, b) sorted -> seasonal flag, or {} when not fetched."""
    if not OUT.exists():
        return {}
    d = json.loads(OUT.read_text())
    return {(a, b): bool(s) for a, b, s in d["routes"]}


def read_date() -> str | None:
    return json.loads(OUT.read_text())["read"] if OUT.exists() else None
