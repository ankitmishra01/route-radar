#!/usr/bin/env bash
# Give every frozen forecast list in site/data/ledger/ its own GitHub release, once.
# The release date and the SHA-256 in its notes show the list existed, unchanged, before
# the outcome data. Existing releases are never touched. Needs gh and GH_TOKEN.
set -euo pipefail
cd "$(dirname "$0")/.."
for f in site/data/ledger/*.json; do
  name=$(basename "$f" .json)
  case "$name" in *index|*.withdrawn|hashes) continue ;; esac
  tag="ledger-$name"
  if gh release view "$tag" >/dev/null 2>&1; then continue; fi
  sha=$(shasum -a 256 "$f" | cut -d' ' -f1)
  gh release create "$tag" "$f" --latest=false --title "Forecast list $name" --target "$(git rev-parse HEAD)" \
    --notes "Frozen Route Radar forecast list \`$name.json\`, published before the outcome data exists.

SHA-256: \`$sha\`

Check it: \`shasum -a 256 $f\` on any later commit must print the same hash. Withdrawals go in \`$name.withdrawn.json\` beside it, never in this file. \`route-radar verify\` (check 14) fails if the file stops matching this hash."
  python3 - "$name.json" "$sha" <<'PY'
import json, sys
p = "site/data/ledger/hashes.json"
d = json.load(open(p))
d["sha256"].setdefault(sys.argv[1], sys.argv[2])
json.dump(d, open(p, "w"), indent=1)
PY
  echo "released $tag $sha"
done
