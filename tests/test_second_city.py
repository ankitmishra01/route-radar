"""Second-city rates: band tables count every pair once, including edge values."""
import pandas as pd

from route_radar import second_city as sc


def test_bands_count_every_pair_once():
    df = pd.DataFrame({"share": [0.0, 0.1, 0.249, 0.5, 0.75, 1.0], "deg_b": [4, 5, 20, 99, 100, 300], "y": [0, 1, 0, 1, 1, 0]})
    for col, edges in [("share", sc.SHARE_BANDS), ("deg_b", sc.HUB_BANDS)]:
        b = sc._band(df, col, edges)
        assert sum(x["pairs"] for x in b) == len(df)
        assert sum(x["linked"] for x in b) == int(df.y.sum())


def test_share_one_falls_in_top_band():
    b = sc._band(pd.DataFrame({"share": [1.0], "y": [1]}), "share", sc.SHARE_BANDS)
    assert b[-1]["pairs"] == 1
