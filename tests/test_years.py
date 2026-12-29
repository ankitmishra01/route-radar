"""The BTS fetch years come from one constant, so the year rollover cannot be half-done."""
import re
from pathlib import Path

from route_radar.config import DATA_LAST_YEAR, T100_YEARS

SRC = Path(__file__).resolve().parents[1] / "src" / "route_radar" / "ingest.py"


def test_t100_years_end_at_data_last_year():
    assert max(T100_YEARS) == DATA_LAST_YEAR


def test_no_hard_coded_end_year_in_ingest():
    # a literal range(..., 20xx) would be left behind when DATA_LAST_YEAR is raised
    assert not re.findall(r"range\(\s*20\d\d\s*,\s*20\d\d\s*\)", SRC.read_text())
