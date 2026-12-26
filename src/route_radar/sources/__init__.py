"""Observed route traffic from public national sources, one module per source.

Each module's `fetch(force)` downloads to data/raw/<source>/ and `load()` returns a DataFrame in
the common schema:

    a, b        airport codes (IATA), sorted so a < b
    year        calendar year of the figures
    pax         passengers carried on the airport pair in that year, both directions
    source      short source name
    reporter    who reported it (country), for de-duplicating pairs reported from both ends
"""
SCHEMA = ["a", "b", "year", "pax", "source", "reporter"]
