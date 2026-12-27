"""National statistics print city names; the matcher must give the airport they mean."""
import pytest

from route_radar.sources.names import airports, match


@pytest.mark.parametrize("name,iso,code", [
    ("ISTANBUL", "TR", "IST"), ("ISTANBUL (SABIHA GOKCEN)", "TR", "SAW"), ("VENICE", "IT", "VCE"),
    ("MILAN (LINATE)", "IT", "LIN"), ("MILAN (MALPENSA)", "IT", "MXP"), ("MUMBAI", "IN", "BOM"),
    ("LYON", "FR", "LYS"), ("JOHANNESBURG", "ZA", "JNB"), ("HOUSTON", "US", "IAH"), ("SYDNEY", "AU", "SYD"),
    ("TAIPEI", "TW", "TPE"), ("PARIS (ORLY)", "FR", "ORY"), ("NEW YORK (NEWARK)", "US", "EWR"),
])
def test_city_names_give_the_airport_meant(name, iso, code):
    if airports().empty:
        pytest.skip("OurAirports not downloaded")
    assert match(name, iso) == code


def test_palm_beach_keeps_its_ticket_code():
    a = airports()
    if a.empty:
        pytest.skip("OurAirports not downloaded")
    assert "PBI" in set(a.iata_code) and "DJT" not in set(a.iata_code)
