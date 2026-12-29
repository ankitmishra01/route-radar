"""Write the site's pages (site/*.html) from one shared shell and the body fragments in pages/.

Each page has its own address, title and description, and the same rail, head and footer, so the
pages never drift apart. Run after editing pages/*.html or this file:

    uv run python scripts/build_pages.py          # write the pages
    uv run python scripts/build_pages.py --check  # fail if a page is out of date (CI, verify)
"""
from __future__ import annotations

import html
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITE = "https://ankitmishra01.github.io/route-radar/"

# file, rail label, rail group, browser title, description
PAGES = [
    ("index", "Overview", None, "Route Radar: find the airline routes worth flying",
     "Open route-planning data for airports and airlines: travellers, aircraft, cost and break-even fare for any pair of the world's airports, from official traffic data checked on every build."),
    ("check", "Check a route", None, "Check a route · Route Radar",
     "Pick any two airports in the world: travellers, the aircraft that can fly it, what it would cost, and who could make it pay."),
    ("forecast", "Forecast", None, "Route Radar: forecast the next routes",
     "Can you beat the model? Forecast which routes US airlines started and dropped, scored at once, then forecast the next ones."),
    ("world", "New routes worldwide", None, "New routes worldwide · Route Radar",
     "The likeliest new nonstop flights in every region of the world, and which ultra-long-haul flights could work."),
    ("airlines", "Airline plans", "United States", "US airline plans · Route Radar",
     "For each US airline: the routes to launch, the routes losing money, and the months to fly less, from public DOT data."),
    ("us-routes", "All US routes", "United States", "All US routes · Route Radar",
     "The best new routes for every US airline, an action for every route flown today, and the economics of every US airport."),
    ("canada", "Canada–US", "United States", "Canada–US · Route Radar",
     "Every airline flying between Canada and the US: traffic by airline and route against 2019, and the routes most likely to start next."),
    ("india", "India", "India and Europe", "India routes · Route Radar",
     "Every route to, from and within India that DGCA counts, the likeliest new nonstops and every Indian airport, with an estimated profit for each route."),
    ("europe", "Europe", "India and Europe", "Europe routes · Route Radar",
     "Every route in Europe that Eurostat and the UK CAA count, the likeliest new nonstops and every European airport, with an estimated profit for each route."),
    ("track-record", "Track record", "Evidence", "Track record · Route Radar",
     "Route Radar's past predictions checked against what airlines really did, and new picks frozen in public before airlines decide."),
    ("method", "Method and data", "Evidence", "Method and data · Route Radar",
     "How Route Radar estimates what every route earns and costs, how its models learn from airline decisions, and the data behind it."),
    ("validation", "Validation report", "Evidence", "Model validation report · Route Radar",
     "Each Route Radar model's purpose, data, tests, monitoring and limits, set out the way model-risk guidelines ask for."),
    ("sql", "Query the data", "Evidence", "Query the data · Route Radar",
     "Run SQL on Route Radar's published tables in your browser with DuckDB: launch ideas, route actions, airports and new routes worldwide."),
    ("about", "About this build", "Evidence", "About this build · Route Radar",
     "Who built Route Radar, how it was built with Claude Code and automated quality gates, and what it shows."),
]


# where each page leads next: the three most natural follow-on questions (the home page shows all)
NEXT = {
    "index": ["ultra", "india", "us-routes"],
    "check": ["world", "ultra", "track-record"],
    "world": ["india", "europe", "track-record"],
    "airlines": ["us-routes", "canada", "track-record"],
    "us-routes": ["airlines", "india", "europe"],
    "canada": ["airlines", "us-routes", "world"],
    "india": ["europe", "world", "check"],
    "europe": ["india", "ultra", "check"],
    "track-record": ["method", "forecast", "world"],
    "forecast": ["track-record", "us-routes", "world"],
    "method": ["track-record", "validation", "check"],
    "validation": ["track-record", "method", "about"],
    "about": ["check", "validation", "track-record"],
    "sql": ["validation", "method", "check"],
}


def href(name: str) -> str:
    return "./" if name == "index" else f"{name}.html"


def rail(current: str) -> str:
    out, group = [], None
    for name, label, grp, *_ in PAGES:
        if grp != group and grp:
            out.append(f'    <span class="rail-group" aria-hidden="true">{grp}</span>')
        group = grp
        cur = ' aria-current="page"' if name == current else ""
        out.append(f'    <a href="{href(name)}"{cur}>{html.escape(label)}</a>')
    return "\n".join(out)


def page(name: str, label: str, title: str, desc: str, body: str) -> str:
    url = SITE if name == "index" else f"{SITE}{name}.html"
    t, d = html.escape(title), html.escape(desc)
    skip = "Skip to the route checker" if name == "check" else "Skip to content"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<!-- Written by scripts/build_pages.py from pages/{name}.html: edit those, then run it. -->
<title>{t}</title>
<meta name="description" content="{d}">
<meta name="theme-color" content="#13294b">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="apple-touch-icon.png">
<link rel="canonical" href="{url}">
<meta property="og:type" content="website">
<meta property="og:title" content="{t}">
<meta property="og:description" content="{d}">
<meta property="og:url" content="{url}">
<meta property="og:image" content="{SITE}og.png">
<meta property="og:image:width" content="1280">
<meta property="og:image:height" content="640">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{t}">
<meta name="twitter:description" content="{d}">
<meta name="twitter:image" content="{SITE}og.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Barlow+Semi+Condensed:wght@500;600;700&family=Barlow:wght@400;500;600&display=swap" rel="stylesheet">
<link rel="stylesheet" href="css/site.css">
</head>
<body data-page="{name}">
<a class="skip" href="#main">{skip}</a>
<header class="rail">
  <a class="brand" href="./"><img src="img/logo-mark.svg" alt="" width="36" height="36">Route Radar</a>
  <p class="rail-tag">Which airline routes should exist, anywhere in the world, and would they pay?</p>
  <nav aria-label="Pages">
{rail(name)}
  </nav>
  <a class="rail-foot" href="https://github.com/ankitmishra01/route-radar">Source code and data</a>
</header>

<main id="main" class="page-{name}">
{body.rstrip()}

<section class="explore" aria-labelledby="explore-h">
  <h2 id="explore-h">{"This month's findings" if name == "index" else "Keep exploring"}</h2>
  <div id="explore" class="explore-grid" data-next="{" ".join(NEXT.get(name, []))}"></div>
</section>
</main>

<footer class="foot">
  <p>Built by <a href="https://www.ankitmishra.ca">Ankit Mishra</a>, economist and AI builder, with Claude Code, from public data: US DOT, Statistics Canada, national aviation statistics and airport timetables (see <a href="method.html#m-data">Data sources</a>). Estimates, not airline guidance.</p>
  <p><a href="https://github.com/ankitmishra01/route-radar">Source code</a> · <a href="https://github.com/ankitmishra01/route-radar/releases/latest">Download the database</a> · <a href="https://github.com/ankitmishra01/route-radar/blob/main/notebooks/route_radar_exercises.ipynb">Teaching notebook</a> · <a href="https://github.com/ankitmishra01/route-radar/blob/main/docs/teaching_case.md">Teaching case</a> · <a href="validation.html">Validation report</a> · <a href="about.html">About this build</a></p>
</footer>

<div id="tooltip" class="tooltip" role="tooltip" hidden></div>
<script defer src="https://cdn.jsdelivr.net/npm/d3@7.9.0/dist/d3.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/topojson-client@3.1.0/dist/topojson-client.min.js"></script>
<script type="module" src="js/app.js"></script>
</body>
</html>
"""


def build() -> dict[str, str]:
    out = {f"site/{name}.html": page(name, label, title, desc, (ROOT / "pages" / f"{name}.html").read_text())
           for name, label, _g, title, desc in PAGES}
    urls = "".join(f"  <url><loc>{SITE if n == 'index' else f'{SITE}{n}.html'}</loc></url>\n" for n, *_ in PAGES)
    out["site/sitemap.xml"] = f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n{urls}</urlset>\n'
    out["site/robots.txt"] = f"User-agent: *\nAllow: /\nSitemap: {SITE}sitemap.xml\n"
    return out


def main() -> int:
    out = build()
    if "--check" in sys.argv:
        stale = [p for p, s in out.items() if not (ROOT / p).exists() or (ROOT / p).read_text() != s]
        if stale:
            print("out of date, run scripts/build_pages.py:", ", ".join(stale))
            return 1
        print(f"{len(out)} files up to date")
        return 0
    for p, s in out.items():
        (ROOT / p).write_text(s)
    print("wrote", ", ".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
