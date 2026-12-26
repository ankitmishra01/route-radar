import numpy as np
import pandas as pd

from route_radar import global_model as g


def _apt(**k):
    base = dict(iata="AAA", lat=10.0, lon=20.0, iso_country="XX", catch_pop=1e6, gdp_pc=2e4, wd_pax=np.nan, large=1)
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


def test_connectivity_leaves_the_pairs_own_route_out():
    # AAA reaches YY only through BBB: for the AAA-BBB pair that route is left out of AAA's count
    A = _apt(iata="AAA", conn_n=3, conn_single="GB,YY")
    B = _apt(iata="BBB", lat=-30.0, iso_country="YY", conn_n=1, conn_single="XX")
    with_route = g.pair_features(A, B, {("AAA", "BBB")}).iloc[0]
    without = g.pair_features(A, B, set()).iloc[0]
    assert with_route.lconn_hi == np.log1p(2) and with_route.lconn_lo == np.log1p(0)
    assert without.lconn_hi == np.log1p(3) and without.lconn_lo == np.log1p(1)
