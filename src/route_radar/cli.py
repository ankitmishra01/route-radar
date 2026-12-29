"""Command line entry point: `route-radar <step>`."""
from __future__ import annotations

import argparse


def main() -> None:
    p = argparse.ArgumentParser(prog="route-radar")
    p.add_argument("step", choices=["ingest", "build", "evaluate", "export", "verify", "all"])
    p.add_argument("--force", action="store_true", help="re-download / rebuild")
    p.add_argument("--refresh", action="store_true",
                   help="re-download the latest year of each source (monthly refresh) and keep the rest")
    p.add_argument("--world", action="store_true",
                   help="also re-download every non-US source (the six-monthly world refresh)")
    a = p.parse_args()

    if a.step in ("ingest", "all"):
        from . import ingest

        if a.refresh:
            ingest.refresh_latest()
        if a.world:
            ingest.refresh_world()
        ingest.run_all(a.force)
    if a.step in ("build", "all"):
        from . import pipeline

        pipeline.build()
    if a.step == "evaluate":  # re-run only the evaluation on the stored candidate tables (build runs it too)
        from . import db, evaluation

        with db.connect() as con:
            res = evaluation.from_duckdb(con)
        from .pipeline import _fingerprint

        db.update_meta(evaluation=res, data_fingerprint=_fingerprint())
    if a.step in ("export", "all"):
        from . import export

        export.run()
    if a.step in ("verify", "all"):
        from . import verify

        if verify.run() > 0:
            raise SystemExit("verify: at least one CHECK; not publishing")


if __name__ == "__main__":
    main()
