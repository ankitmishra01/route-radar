"""Closed airspace and terrain: build the outlines the site routes around, and ask for flown distances.

data/airspace.toml holds the rules (who is barred where, since when, the source). This module turns
them into simplified, slightly widened outlines (site/data/global/airspace.json). The routing itself
lives in one place, site/js/airspace.js, which the browser runs for any pair; the Python exports
call the same code through Node (scripts/airspace_batch.mjs), so the two can never disagree.
"""
from __future__ import annotations

import datetime as dt
import json
import math
import subprocess
import tomllib

from shapely.geometry import MultiPolygon, Point, Polygon, box, shape
from shapely.ops import transform, unary_union

from .config import ROOT, SITE_DATA

RULES = ROOT / "data" / "airspace.toml"
WORLD = ROOT / "data" / "raw" / "geo" / "countries-50m.json"  # Natural Earth 1:50m via world-atlas 2.0.2
OUT = SITE_DATA / "global" / "airspace.json"
STALE_DAYS = 45

# world-atlas keys countries by ISO 3166 numeric code
ISO_NUM = {
    "AF": "004", "AL": "008", "AT": "040", "BE": "056", "BG": "100", "BY": "112", "CA": "124", "HR": "191",
    "CY": "196", "CZ": "203", "DK": "208", "EE": "233", "FI": "246", "FR": "250", "DE": "276", "GR": "300",
    "HU": "348", "IS": "352", "IN": "356", "IR": "364", "IQ": "368", "IE": "372", "IT": "380", "KP": "408",
    "LV": "428", "LT": "440", "LU": "442", "MT": "470", "NL": "528", "NO": "578", "PK": "586", "PL": "616",
    "PT": "620", "RO": "642", "RU": "643", "SK": "703", "SI": "705", "ES": "724", "SE": "752", "CH": "756",
    "UA": "804", "GB": "826", "US": "840",
}
BUFFER_KM = 15     # widen each outline so a path that clears it clears the border
SIMPLIFY_KM = 8    # outline detail, kept below the buffer so the simplified edge stays outside the border
NODE_KM = 45       # route corners sit this far outside, on a coarser outline
NODE_SIMPLIFY_KM = 60
NOTCH_KM = 35      # a foreign airport the widening swallows gets this radius back, down to the true border


def load_rules() -> dict:
    cfg = tomllib.loads(RULES.read_text())
    groups = cfg.get("groups", {})

    def expand(xs):
        if xs == "all":
            return "all"
        out = []
        for x in xs:
            out += expand(groups[x[1:]]) if x.startswith("@") else [x]
        return sorted(set(out))

    for r in cfg["rule"]:
        r["barred"] = expand(r["barred"])
        r["area"] = expand(r.get("area", []))
    return cfg


def stale(cfg: dict, today: dt.date | None = None) -> list[tuple[str, int]]:
    """Rules not re-checked against their source within STALE_DAYS."""
    today = today or dt.date.today()
    return [(r["id"], (today - dt.date.fromisoformat(r["checked"])).days) for r in cfg["rule"]
            if (today - dt.date.fromisoformat(r["checked"])).days > STALE_DAYS]


def _topo_countries() -> dict:
    """ISO numeric code -> shapely geometry (lon/lat), decoded from the TopoJSON."""
    w = json.loads(WORLD.read_text())
    sx, sy = w["transform"]["scale"]
    tx, ty = w["transform"]["translate"]
    arcs = []
    for a in w["arcs"]:
        x = y = 0
        pts = []
        for dx, dy in a:
            x += dx
            y += dy
            pts.append((x * sx + tx, y * sy + ty))
        arcs.append(pts)

    def ring(ix):
        pts = []
        for i in ix:
            seg = arcs[i] if i >= 0 else arcs[~i][::-1]
            pts += seg if not pts else seg[1:]
        return pts

    out = {}
    for g in w["objects"]["countries"]["geometries"]:
        if g.get("id") is None or g["type"] not in ("Polygon", "MultiPolygon"):
            continue
        polys = g["arcs"] if g["type"] == "MultiPolygon" else [g["arcs"]]
        out[g["id"]] = MultiPolygon([Polygon(ring(p[0]), [ring(h) for h in p[1:]]) for p in polys]).buffer(0)
    return out


def _to_km(geom, lat0: float, lon0: float):
    k = 111.32
    c = math.cos(math.radians(lat0))
    fwd = transform(lambda x, y, z=None: ((x - lon0) * k * c, (y - lat0) * k), geom)
    back = lambda g: transform(lambda x, y, z=None: (x / (k * c) + lon0, y / k + lat0), g)
    return fwd, back


def _notch(lon: float, lat: float, km: float):
    """A disc of `km` around a point, in lon/lat (flattened locally, fine at this size)."""
    g, back = _to_km(Point(lon, lat), lat, lon)
    return back(g.buffer(km, 32))


def _outline(geom, buffer_km: float, simplify_km: float, min_km2: float = 1000,
             foreign: list | None = None) -> list[list[list[float]]]:
    """Widen and simplify one area piece by piece (in a local km grid per piece), return exterior rings.

    foreign: (lon, lat) of airports outside the area. The widening exists so a path that clears the
    outline clears the border; it must not swallow an airport across the border (Lahore sits about
    16 km from India), or every flight from it would count as starting inside the closed area. Around
    each such airport the outline is cut back to the area's true border."""
    rings = []
    true = geom.buffer(0)
    parts = list(geom.geoms) if hasattr(geom, "geoms") else [geom]
    for p in parts:
        if p.is_empty:
            continue
        # a piece that touches both sides of the 180th meridian (Wrangel Island, Chukotka) is moved onto
        # one continuous longitude range first; otherwise its centroid lands near 0 deg and the outline
        # becomes a band round the whole globe (it once put northern Norway and Alaska inside Russia)
        wrap = p.bounds[2] - p.bounds[0] > 180
        if wrap:
            p = transform(lambda x, y, z=None: (x + 360 if x < 0 else x, y), p)
        own = p if wrap else true
        c = p.centroid
        g, back = _to_km(p, c.y, c.x)
        if g.area < min_km2:  # islands smaller than this do not steer a route
            continue
        w = back(g.simplify(simplify_km).buffer(buffer_km, join_style=2, mitre_limit=2.0).simplify(simplify_km / 2))
        for lon, lat in foreign or []:
            for x in (lon, lon + 360) if wrap else (lon,):
                if w.contains(Point(x, lat)):
                    w = w.difference(_notch(x, lat, NOTCH_KM).difference(own))
        # back onto -180..180, split at the meridian
        pieces = [w]
        if w.bounds[2] > 180 or w.bounds[0] < -180:
            pieces = []
            for lo, hi, dx in ((-540, -180, 360), (-180, 180, 0), (180, 540, -360)):
                cut = w.intersection(box(lo, -90, hi, 90))
                if not cut.is_empty:
                    pieces.append(transform(lambda x, y, z=None, d=dx: (x + d, y), cut))
        for piece in pieces:
            for q in (piece.geoms if hasattr(piece, "geoms") else [piece]):
                if q.geom_type != "Polygon" or q.area == 0:
                    continue
                ring = [[round(x, 3), round(min(89.9, max(-89.9, y)), 3)] for x, y in q.exterior.coords]
                ring = [[max(-180.0, min(180.0, x)), y] for x, y in ring]
                rings.append(ring)
    return rings


def build(apt=None) -> dict:
    """apt: DataFrame indexed by IATA with lat, lon and cc (or iso_country), for the border notches."""
    cfg = load_rules()
    pts = []
    if apt is not None:
        cc = apt["cc"] if "cc" in apt.columns else apt["iso_country"]
        pts = list(zip(apt.lon.astype(float), apt.lat.astype(float), cc))
    world = _topo_countries()
    rules = []
    for r in cfg["rule"]:
        if "polygon" in r:
            geom = Polygon(r["polygon"])
        else:
            missing = [c for c in r["area"] if c not in ISO_NUM or ISO_NUM[c] not in world]
            if missing:
                raise SystemExit(f"airspace rule {r['id']}: no outline for {missing}")
            geom = unary_union([world[ISO_NUM[c]] for c in r["area"]])
        rules.append({
            "id": r["id"], "name": r["name"], "kind": r["kind"], "area": r["area"], "barred": r["barred"],
            "except_inside": bool(r.get("except_endpoints_inside")), "since": r.get("since"), "until": r.get("until"),
            "checked": r["checked"], "source": r["source"], "note": r["note"],
            "polys": _outline(geom, BUFFER_KM, SIMPLIFY_KM,
                              foreign=[(x, y) for x, y, c in pts if c not in r["area"]] if "polygon" not in r else None),
            "nodes": _outline(geom, NODE_KM, NODE_SIMPLIFY_KM, min_km2=15000),
        })
    out = {"built": dt.date.today().isoformat(), "buffer_km": BUFFER_KM, "rules": rules}
    OUT.write_text(json.dumps(out, separators=(",", ":")))
    return out


def flown(pairs: list[tuple], apt) -> list[dict]:
    """Best-placed home airline's legal path for each (a, b) pair, via site/js/airspace.js.

    apt: DataFrame indexed by IATA with lat, lon, cc. Returns dicts with gc, mi, cc, avoid, blocked."""
    cc = apt["cc"] if "cc" in apt.columns else apt["iso_country"]
    rows = [{"a": a, "b": b, "A": {"lat": float(apt.lat[a]), "lon": float(apt.lon[a]), "cc": cc[a]},
             "B": {"lat": float(apt.lat[b]), "lon": float(apt.lon[b]), "cc": cc[b]}} for a, b in pairs]
    if not rows:
        return []
    r = subprocess.run(["node", str(ROOT / "scripts" / "airspace_batch.mjs"), str(OUT)], input=json.dumps(rows),
                       capture_output=True, text=True, check=True)
    return json.loads(r.stdout)


def note(res: dict) -> dict | None:
    """What an export row carries: None when every home airline can fly the great circle, else the
    best side's flown miles and airline country and each side's miles (None = no legal path) and the
    rules it avoids."""
    if not res["blocked"] and all(not s["avoid"] and not s["blocked"] for s in res["sides"]):
        return None
    return {"mi": res["mi"], "cc": res["cc"], "sides": [[s["cc"], s["mi"], s["avoid"]] for s in res["sides"]]}


class Router:
    """Flown-distance lookups for an export run, batched through Node and kept by pair."""
    def __init__(self, apt):
        self.apt, self.memo = apt, {}

    def get(self, pairs) -> dict:
        todo = list(dict.fromkeys(p for p in pairs if p not in self.memo))
        for r in flown(todo, self.apt):
            self.memo[(r["a"], r["b"])] = r
        return {p: self.memo[p] for p in pairs}
