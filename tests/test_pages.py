"""The site's pages are written from pages/*.html by scripts/build_pages.py: they must be current."""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_pages_up_to_date():
    r = subprocess.run([sys.executable, str(ROOT / "scripts/build_pages.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_every_page_links_every_page():
    pages = sorted(p.name for p in (ROOT / "site").glob("*.html"))
    for p in pages:
        s = (ROOT / "site" / p).read_text()
        assert s.count('aria-current="page"') == 1, p
        for q in pages:
            assert (f'href="{q}"' in s) or (q == "index.html" and 'href="./"' in s), (p, q)
