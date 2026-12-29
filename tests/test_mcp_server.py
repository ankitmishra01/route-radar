"""The Python MCP server answers exactly as the n8n data tool does, on the same published files."""
import json
import shutil
import subprocess

import pytest

from route_radar import mcp_server
from route_radar.config import ROOT, SITE_DATA

CASES = [
    ("best_new_routes", {}), ("best_new_routes", {"region": "europe"}), ("best_new_routes", {"airport": "DEL"}),
    ("us_launch_ideas", {}), ("us_launch_ideas", {"airline": "Breeze"}), ("us_launch_ideas", {"airline": "dl", "airport": "ATL"}),
    ("us_route_actions", {"airline": "Spirit"}), ("canada_us_ideas", {"airport": "YUL"}),
    ("canada_us_ideas", {"airline": "porter"}), ("forecast_record", {}), ("data_freshness", {}), ("nope", {}),
]

# Runs the n8n Code-node script in Node with its two n8n globals stubbed to read local files.
SHIM = """
const fs = require('fs'); const path = require('path');
const [root, script, input] = process.argv.slice(2);
const ctx = { helpers: { httpRequest: async ({ url }) =>
  JSON.parse(fs.readFileSync(path.join(root, url.replace('https://ankitmishra01.github.io/route-radar/data/', '')))) } };
const $input = { first: () => ({ json: JSON.parse(input) }) };
const body = fs.readFileSync(script, 'utf8');
const fn = new Function('$input', `return (async () => { ${body} }).call(this);`);
fn.call(ctx, $input).then((r) => process.stdout.write(JSON.stringify(r[0].json)));
"""


@pytest.mark.skipif(shutil.which("node") is None or not (SITE_DATA / "global/ideas.json").exists(),
                    reason="needs node and built site data")
@pytest.mark.parametrize(("tool", "args"), CASES)
def test_python_mcp_matches_n8n_tool(tool, args, tmp_path):
    shim = tmp_path / "shim.js"
    shim.write_text(SHIM)
    js = subprocess.run(["node", str(shim), str(SITE_DATA), str(ROOT / "n8n/code/route_radar_tool.js"),
                         json.dumps({"tool": tool, **args})], capture_output=True, text=True, check=True)
    py = mcp_server.query(tool, mcp_server.loader(SITE_DATA), **args)
    assert json.loads(json.dumps(py)) == json.loads(js.stdout)
