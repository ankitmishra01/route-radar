import numpy as np
import pandas as pd
import pytest

from route_radar import global_model as g


@pytest.fixture(autouse=True)
def _nat(monkeypatch):
    # the domestic-network size comes from OurAirports, which CI does not download
    monkeypatch.setattr(g, "_NAT", {"US": 500, "GB": 40, "FR": 60, "BR": 120, "IN": 100})


def _apt(**k):
    base = {"iata": "AAA", "lat": 10.0, "lon": 20.0, "iso_country": "XX", "catch_pop": 1e6, "gdp_pc": 2e4, "wd_pax": np.nan, "large": 1}
    base.update(k)
    return pd.DataFrame([base])


def test_pair_features_are_symmetric():
    A = _apt(iata="AAA", catch_pop=5e6, wd_pax=1e7)
    B = _apt(iata="BBB", lat=-30.0, lon=100.0, iso_country="YY", catch_pop=2e5, gdp_pc=None, large=0)
    ab, ba = g.pair_features(A, B), g.pair_features(B, A)
    pd.testing.assert_frame_equal(ab, ba)


def test_missing_size_stays_missing_and_gdp_defaults():
    A = _apt(wd_pax=np.nan, gdp_pc=None)
    B = _apt(iata="BBB", lat=11.0, wd_pax=np.nan)
    f = g.pair_features(A, B).iloc[0]
    assert np.isnan(f.lwd_lo) and np.isnan(f.lwd_hi)
    assert f.lgdp_lo == np.log(15000)
    assert f.same_country == 1


def test_connectivity_leaves_the_pairs_own_countries_out():
    # AAA (XX) links to reporting GB, XX and YY; BBB (YY) to XX only. For the AAA-BBB pair, AAA counts
    # GB alone (XX is its own country, YY is the partner's) and BBB counts nothing (XX is AAA's).
    A = _apt(iata="AAA", conn_n=3, conn_partners="GB,XX,YY")
    B = _apt(iata="BBB", lat=-30.0, iso_country="YY", conn_n=1, conn_partners="XX")
    f = g.pair_features(A, B).iloc[0]
    assert f.lconn_hi == np.log1p(1) and f.lconn_lo == np.log1p(0)


def _ring():
    # Ottawa-like O sits 150 km from M and 350 km from T; M and T fly to D (abroad); O flies to M only
    apt = pd.DataFrame({"lat": [45.32, 45.47, 43.68, 28.56, 46.0], "lon": [-75.67, -73.74, -79.63, 77.10, -60.0],
                        "iso_country": ["CA", "CA", "CA", "IN", "CA"]}, index=["O", "M", "T", "D", "F"])
    links = {("D", "M"): False, ("D", "T"): False, ("M", "O"): False, ("D", "F"): True}
    return apt, links


def test_nearby_hubs_count_ring_airports_only():
    apt, links = _ring()
    g.init_near(apt, 400, links)
    try:
        f = g.near_cols(pd.DataFrame({"iata": ["O"]}), pd.DataFrame({"iata": ["D"]}))
        assert f["lnear_n_hi"][0] == np.log1p(2)          # M and T, not F (1,200 km away)
        assert f["lnear_n_lo"][0] == 0                     # nothing near D flies to Ottawa
        assert np.isclose(np.exp(f["lnear_mi_lo"][0]) * 1.609344, 150, atol=15)  # nearest is M
        g_ba = g.near_cols(pd.DataFrame({"iata": ["D"]}), pd.DataFrame({"iata": ["O"]}))
        assert all(np.allclose(f[k], g_ba[k], equal_nan=True) for k in f)  # order-free
    finally:
        g._NEAR = None


def test_onward_network_leaves_out_the_pairs_own_route_and_seasonal_and_domestic():
    apt, links = _ring()
    g.init_near(apt, 400, links)
    try:
        # D's year-round destinations abroad: M and T (F is seasonal). Seen from the D-M pair, M is the pair itself.
        assert list(g.degree(["D"], ["O"])) == [2]
        assert list(g.degree(["D"], ["M"])) == [1]
        # M flies to D (abroad) and O (domestic): only D counts
        assert list(g.degree(["M"], ["T"])) == [1]
    finally:
        g._NEAR = None
