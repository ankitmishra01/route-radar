#!/usr/bin/env bash
# Regenerate the README images and the social preview from the built site, so pictures never
# show stale numbers. Needs gstack browse (headless Chromium). Run from the repo root after export.
set -euo pipefail
B="${BROWSE:-$HOME/.claude/skills/gstack/browse/dist/browse}"
PORT=8791
python3 -m http.server -d site "$PORT" >/dev/null 2>&1 & SERVER=$!  # the server itself, so the trap stops it
trap 'kill $SERVER' EXIT
timeout 30 "$B" restart >/dev/null 2>&1 || true  # fresh browser: a cached older script once put a stale number in the images
sleep 1
BASE="http://localhost:$PORT/?shot=$(date +%s)"  # each shot gets its own query so the page reloads

shot() {  # viewport, url, wait seconds, output, [selector]
  "$B" viewport "$1" >/dev/null
  "$B" goto "$2" >/dev/null
  # lower sections load their data only when scrolled near: bring the target into view first
  if [ -n "${5:-}" ]; then sleep 3; "$B" js "document.querySelector('$5')?.scrollIntoView()" >/dev/null; fi
  sleep "$3"
  if [ -n "${5:-}" ]; then "$B" screenshot --selector "$5" "$4" >/dev/null
  else "$B" screenshot --viewport "$4" >/dev/null; fi
  echo "wrote $4"
}

shot 1440x900 "$BASE-hero" 8 docs/img/hero.png
shot 1280x640 "$BASE-social" 8 docs/img/social.png
cp docs/img/social.png site/og.png
shot 1440x900 "$BASE-checker#check=BOS-AUS" 6 docs/img/checker.png "#verdict"
shot 1440x900 "http://localhost:$PORT/us-routes.html?shot=$(date +%s)" 12 docs/img/national.png ".nat-cols > div:first-child"

# numbers inside the images (data-quality check 19): print what the example shows next to the data
"$B" goto "$BASE-numbers#check=BOM-NBO" >/dev/null; sleep 8
"$B" js "document.querySelector('#verdict .route-name')?.innerText + ' | ' + [...document.querySelectorAll('#verdict .figs b, #verdict .fig b')].map(b=>b.innerText).join(' / ') + ' | proof: ' + [...document.querySelectorAll('#proof-list b')].map(b=>b.innerText).join(' / ')" | grep -v UNTRUSTED
