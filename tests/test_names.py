"""National statistics print city names; the matcher must give the airport they mean."""
import pytest

from route_radar.config import RAW
from route_radar.sources.names import airports, match

pytestmark = pytest.mark.skipif(not (RAW / "ourairports" / "airports.csv").exists(),
                                reason="OurAirports not downloaded (CI)")


@pytest.mark.parametrize("name,iso,code", [
    ("ISTANBUL", "TR", "IST"), ("ISTANBUL (SABIHA GOKCEN)", "TR", "SAW"), ("VENICE", "IT", "VCE"),
    ("MILAN (LINATE)", "IT", "LIN"), ("MILAN (MALPENSA)", "IT", "MXP"), ("MUMBAI", "IN", "BOM"),
    ("LYON", "FR", "LYS"), ("JOHANNESBURG", "ZA", "JNB"), ("HOUSTON", "US", "IAH"), ("SYDNEY", "AU", "SYD"),
    ("TAIPEI", "TW", "TPE"), ("PARIS (ORLY)", "FR", "ORY"), ("NEW YORK (NEWARK)", "US", "EWR"),
])
def test_city_names_give_the_airport_meant(name, iso, code):
    assert match(name, iso) == code


def test_palm_beach_keeps_its_ticket_code():
    a = airports()
    assert "PBI" in set(a.iata_code) and "DJT" not in set(a.iata_code)


def test_caa_westray_is_not_papa_westray():
    from route_radar.sources import uk_caa
    assert uk_caa._code("WESTRAY", "GB") == "WRY"
    assert uk_caa._code("PAPA WESTRAY", "GB") == "PPW"
