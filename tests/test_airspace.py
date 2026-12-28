"""Closed airspace and terrain: each home airline's legal path (site/js/airspace.js via Node).

Runs on the committed site/data/global/airspace.json, so CI needs Node but not the border files."""
import datetime as dt
import shutil

import pandas as pd
import pytest

from route_radar import airspace

pytestmark = pytest.mark.skipif(not shutil.which("node") or not airspace.OUT.exists(), reason="needs node and airspace.json")

APT = pd.DataFrame([
    ("DEL", 28.5665, 77.1031, "IN"), ("NQZ", 51.0222, 71.4669, "KZ"), ("ALA", 43.3521, 77.0405, "KZ"),
    ("LHR", 51.4700, -0.4543, "GB"), ("NRT", 35.7720, 140.3929, "JP"), ("JFK", 40.6413, -73.7781, "US"),
    ("LXA", 29.2978, 90.9119, "CN"), ("KTM", 27.6966, 85.3591, "NP"), ("LHE", 31.5216, 74.4036, "PK"),
    ("CPT", -33.9715, 18.6021, "ZA"), ("SYD", -33.9399, 151.1753, "AU"), ("ORD", 41.9742, -87.9073, "US"),
    ("LAX", 33.9416, -118.4085, "US"), ("BER", 52.3667, 13.5033, "DE"),
], columns=["iata", "lat", "lon", "cc"]).set_index("iata")


@pytest.fixture(scope="module")
def R():
    pairs = [("DEL", "NQZ"), ("DEL", "ALA"), ("DEL", "LHR"), ("LHR", "NRT"), ("JFK", "DEL"), ("LXA", "KTM"),
             ("LHE", "DEL"), ("CPT", "SYD"), ("ORD", "LAX"), ("DEL", "BER")]
    return {(r["a"], r["b"]): r for r in airspace.flown(pairs, APT)}


def side(r, cc):
    return next(s for s in r["sides"] if s["cc"] == cc)


def test_indian_airlines_cannot_fly_delhi_astana_but_kazakh_airlines_can(R):
    r = R["DEL", "NQZ"]
    assert side(r, "IN")["blocked"] or side(r, "IN")["mi"] > 1.3 * r["gc"]
    kz = side(r, "KZ")
    assert not kz["blocked"] and kz["mi"] < 1.05 * r["gc"]
    assert r["cc"] == "KZ" and not r["blocked"]


def test_delhi_almaty_matches_indigo_suspension(R):
    # IndiGo suspended DEL-ALA in 2025: the way around Pakistan was out of its A320neo's range
    assert side(R["DEL", "ALA"], "IN")["blocked"]


def test_indian_airlines_fly_farther_to_london(R):
    r = R["DEL", "LHR"]
    ind = side(r, "IN")
    assert not ind["blocked"] and ind["mi"] > 1.03 * r["gc"] and "pk-india" in ind["avoid"]


def test_british_airlines_go_around_russia_japanese_do_not(R):
    r = R["LHR", "NRT"]
    gb, jp = side(r, "GB"), side(r, "JP")
    assert "ru-west" in gb["avoid"] and gb["mi"] > 1.1 * r["gc"]
    assert "ru-west" not in jp["avoid"] and jp["mi"] < 1.01 * r["gc"]
    assert r["cc"] == "JP"


def test_us_airlines_avoid_russia_and_afghanistan_to_delhi(R):
    us = side(R["JFK", "DEL"], "US")
    assert not us["blocked"] and {"ru-west", "afghanistan-us"} & set(us["avoid"])


def test_lhasa_kathmandu_still_flies_over_the_plateau(R):
    r = R["LXA", "KTM"]
    assert not r["blocked"] and r["mi"] < 1.05 * r["gc"]


def test_lahore_delhi_has_no_legal_nonstop(R):
    r = R["LHE", "DEL"]
    assert r["blocked"] and all(s["blocked"] for s in r["sides"])
    assert airspace.note(r)["mi"] is None


def test_unaffected_pairs_keep_the_great_circle(R):
    for k in [("CPT", "SYD"), ("ORD", "LAX")]:
        r = R[k]
        assert not r["blocked"] and abs(r["mi"] - r["gc"]) < 1 and airspace.note(r) is None
    assert len(R["ORD", "LAX"]["sides"]) == 1  # a domestic pair has one side


def test_best_side_is_the_shorter_legal_path(R):
    r = R["DEL", "BER"]
    legal = [s["mi"] for s in r["sides"] if not s["blocked"]]
    assert r["mi"] == min(legal) and r["cc"] == "DE"


def test_every_rule_is_sourced_dated_and_fresh():
    cfg = airspace.load_rules()
    for rule in cfg["rule"]:
        assert rule["source"].startswith("http") and rule["checked"], rule["id"]
        # bans carry a start date, unless marked a standing rule; terrain has none
        assert rule.get("since") or rule.get("standing") or rule["kind"] == "terrain", rule["id"]
    assert airspace.stale(cfg, dt.date.fromisoformat(max(r["checked"] for r in cfg["rule"]))) == []
    far = dt.date.fromisoformat(min(r["checked"] for r in cfg["rule"])) + dt.timedelta(days=airspace.STALE_DAYS + 1)
    assert airspace.stale(cfg, far)
