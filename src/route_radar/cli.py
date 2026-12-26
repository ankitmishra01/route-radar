"""Command line entry point: `route-radar <step>`."""
from __future__ import annotations

import argparse


def main() -> None:
    p = argparse.ArgumentParser(prog="route-radar")
    p.add_argument("step", choices=["ingest", "build", "export", "verify", "all"])
    p.add_argument("--force", action="store_true", help="re-download / rebuild")
    p.add_argument("--refresh", action="store_true",
                   help="re-download the latest year of each source (monthly refresh) and keep the rest")
    a = p.parse_args()

    if a.step in ("ingest", "all"):
        from . import ingest

        if a.refresh:
            ingest.refresh_latest()
        ingest.run_all(a.force)
    if a.step in ("build", "all"):
        from . import pipeline

        pipeline.build()
    if a.step in ("export", "all"):
        from . import export

        export.run()
    if a.step in ("verify", "all"):
        from . import verify

        if verify.run() > 0:
            raise SystemExit("verify: at least one CHECK; not publishing")


if __name__ == "__main__":
    main()
