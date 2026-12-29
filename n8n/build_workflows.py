"""Write the n8n workflow JSON files in n8n/workflows/ from this script, so they are reviewable
and reproducible. Import them with:  n8n import:workflow --separate --input=/workflows
No credentials are written: the OpenRouter key and GitHub token are added in the n8n UI."""
from __future__ import annotations

import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "workflows"
MODEL = "z-ai/glm-5.3:free"  # free OpenRouter model with tool calling (checked 2026-12-28)
TOOL_WF_ID = "RRdataTool000001"

TOOLS = {
    "best_new_routes": ("Likeliest new nonstop routes nobody flies today, worldwide, by region "
                        "(Africa, South Asia, Middle East, East Asia, Europe, Latin America, North America, Oceania). "
                        "Optional region name and airport IATA code.", ["region", "airport"]),
    "us_launch_ideas": ("Routes a US airline is most likely to launch next, with launch and profit chances. "
                        "Optional airline (name or code, e.g. 'Breeze' or 'MX') and airport IATA code.", ["airline", "airport"]),
    "us_route_actions": ("What the model would do with routes US airlines fly today (keep, grow, reprice, cut). "
                         "Optional airline and airport IATA code.", ["airline", "airport"]),
    "canada_us_ideas": ("Canada-US routes with no nonstop today, likeliest first, with the airline best placed to fly them. "
                        "Optional airline (e.g. 'Air Canada', 'Porter') and airport IATA code (e.g. YUL for Montreal).",
                        ["airline", "airport"]),
    "forecast_record": ("The frozen, public forecast lists and how many picks have come true so far.", []),
    "data_freshness": ("How current the data is (latest months per source) and whether the last refresh passed its checks.", []),
}
HINT = {"region": "Region name, e.g. Europe or Oceania. Empty for all regions.",
        "airport": "Three-letter IATA airport code, e.g. YUL. Empty for none.",
        "airline": "Airline name or two-letter code. Empty for all airlines."}
FIELDS = ["tool", "airline", "airport", "region"]
SYSTEM = ("You are the Route Radar analyst. Answer questions about airline routes only from the tools, which read "
          "Route Radar's published data (US DOT, UK CAA, Eurostat and other national sources). Use IATA codes "
          "(Montreal = YUL, Toronto = YYZ, Vancouver = YVR). Quote the numbers the tools return, say what they "
          "mean in plain words, and never invent a figure. If a tool returns nothing relevant, say so. End with "
          "the source line: Route Radar, ankitmishra01.github.io/route-radar.")


def node(name, type_, version, pos, params, **extra):
    return {"parameters": params, "name": name, "type": type_, "typeVersion": version, "position": pos, **extra}


def tool_node(name, pos):
    desc, args = TOOLS[name]
    value = {f: "" for f in FIELDS}
    value["tool"] = name
    for a in args:
        value[a] = "={{ $fromAI('%s', `%s`, 'string') }}" % (a, HINT[a])
    schema = [{"id": f, "displayName": f, "required": False, "defaultMatch": False, "display": True,
               "canBeUsedToMatch": True, "type": "string", "removed": False} for f in FIELDS]
    return node(name, "@n8n/n8n-nodes-langchain.toolWorkflow", 2.1, pos, {
        "name": name,
        "description": desc,
        "workflowId": {"__rl": True, "value": TOOL_WF_ID, "mode": "id"},
        "workflowInputs": {"mappingMode": "defineBelow", "value": value, "matchingColumns": [], "schema": schema,
                           "attemptToConvertTypes": False, "convertFieldsToString": False},
    })


def tool_workflow():
    code = (HERE / "code" / "route_radar_tool.js").read_text()
    return {
        "id": TOOL_WF_ID, "name": "Route Radar · data tool (sub-workflow)", "active": False,
        "nodes": [
            node("When called by a tool", "n8n-nodes-base.executeWorkflowTrigger", 1.1, [0, 0],
                 {"workflowInputs": {"values": [{"name": f} for f in FIELDS]}}),
            node("Query published data", "n8n-nodes-base.code", 2, [260, 0], {"jsCode": code}),
        ],
        "connections": {"When called by a tool": {"main": [[{"node": "Query published data", "type": "main", "index": 0}]]}},
        "settings": {"executionOrder": "v1", "callerPolicy": "workflowsFromSameOwner"},
    }


def tools_block(x0, y0):
    nodes = [tool_node(n, [x0 + 180 * i, y0]) for i, n in enumerate(TOOLS)]
    return nodes, [n["name"] for n in nodes]


def agent_workflow():
    tools, names = tools_block(-200, 260)
    nodes = [
        node("Chat with Route Radar", "@n8n/n8n-nodes-langchain.chatTrigger", 1.1, [-200, 0],
             {"public": False, "options": {}}, webhookId="5b0d6a52-6f3e-4f0a-9a43-3c1d2e4f5a6b"),
        node("Route analyst", "@n8n/n8n-nodes-langchain.agent", 2, [60, 0], {"options": {"systemMessage": SYSTEM}}),
        node("OpenRouter (free model)", "@n8n/n8n-nodes-langchain.lmChatOpenRouter", 1, [-260, 200],
             {"model": MODEL, "options": {"temperature": 0.2}}),
        node("Conversation memory", "@n8n/n8n-nodes-langchain.memoryBufferWindow", 1.3, [-80, 200], {"contextWindowLength": 6}),
        *tools,
    ]
    conns = {
        "Chat with Route Radar": {"main": [[{"node": "Route analyst", "type": "main", "index": 0}]]},
        "OpenRouter (free model)": {"ai_languageModel": [[{"node": "Route analyst", "type": "ai_languageModel", "index": 0}]]},
        "Conversation memory": {"ai_memory": [[{"node": "Route analyst", "type": "ai_memory", "index": 0}]]},
        **{n: {"ai_tool": [[{"node": "Route analyst", "type": "ai_tool", "index": 0}]]} for n in names},
    }
    return {"id": "RRanalystAgent01", "name": "Route Radar · analyst agent (chat)", "active": False,
            "nodes": nodes, "connections": conns, "settings": {"executionOrder": "v1"}}


def mcp_workflow():
    tools, names = tools_block(-200, 220)
    nodes = [node("Route Radar MCP server", "@n8n/n8n-nodes-langchain.mcpTrigger", 2, [0, 0],
                  {"path": "route-radar"}, webhookId="0e7c3f7a-7d1b-4c55-9f1e-6a1f2b3c4d5e"), *tools]
    conns = {n: {"ai_tool": [[{"node": "Route Radar MCP server", "type": "ai_tool", "index": 0}]]} for n in names}
    return {"id": "RRmcpServer00001", "name": "Route Radar · MCP server", "active": False,
            "nodes": nodes, "connections": conns, "settings": {"executionOrder": "v1"}}


# ---------------------------------------------------------------- automation (01-03)
REPO = "ankitmishra01/route-radar"


def code_node(name, file, pos):
    return node(name, "n8n-nodes-base.code", 2, pos, {"jsCode": (HERE / "code" / file).read_text()})


def gate(name, statuses, pos):
    """Pass items on only when their status is one of `statuses` (an explicit, readable branch)."""
    js = f"return $input.all().filter((i) => {json.dumps(statuses)}.includes(i.json.status));"
    return node(name, "n8n-nodes-base.code", 2, pos, {"jsCode": js})


def schedule(name, cron, pos):
    return node(name, "n8n-nodes-base.scheduleTrigger", 1.2, pos,
                {"rule": {"interval": [{"field": "cronExpression", "expression": cron}]}})


def github_call(name, method, path, body, pos):
    """GitHub API call with the GitHub credential. Shipped DISABLED: enable it in the editor
    once the dry runs look right (it dispatches a workflow or opens an issue)."""
    return node(name, "n8n-nodes-base.httpRequest", 4.2, pos, {
        "method": method, "url": f"https://api.github.com/repos/{REPO}{path}",
        "authentication": "predefinedCredentialType", "nodeCredentialType": "githubApi",
        "sendHeaders": True, "headerParameters": {"parameters": [{"name": "Accept", "value": "application/vnd.github+json"}]},
        "sendBody": True, "specifyBody": "json", "jsonBody": body, "options": {}}, disabled=True)


def manual(pos):
    return node("Run by hand", "n8n-nodes-base.manualTrigger", 1, pos, {})


def link(*names):
    return {a: {"main": [[{"node": b, "type": "main", "index": 0}]]} for a, b in zip(names, names[1:])}


def watcher_workflow():
    nodes = [
        schedule("Every morning 8:00", "0 8 * * *", [0, 0]),
        manual([0, 160]),
        code_node("Compare BTS with the site", "release_watcher.js", [220, 0]),
        gate("New month published?", ["new_month"], [440, -120]),
        github_call("Start the monthly refresh", "POST", "/actions/workflows/refresh.yml/dispatches",
                    '{"ref": "main", "inputs": {"world": "false"}}', [660, -120]),
        gate("New year needs a config change?", ["year_bump_needed"], [440, 120]),
        node("Write the issue text", "n8n-nodes-base.code", 2, [660, 120], {"jsCode": (
            "const j = $input.first().json;\n"
            "return [{ json: { title: `BTS published ${j.bts_label}: raise DATA_LAST_YEAR to ${Math.floor(j.bts_latest / 100)}`,\n"
            "  body: `The release watcher found T-100 data for ${j.bts_label}, but src/route_radar/config.py fetches years up to ${j.data_last_year}.\\n\\n`\n"
            "    + 'Raise DATA_LAST_YEAR, run the tests, then run the monthly refresh. Opened by the n8n release watcher.' } }];")}),
        github_call("Open a GitHub issue", "POST", "/issues",
                    '={{ JSON.stringify({ title: $json.title, body: $json.body, labels: ["bot"] }) }}', [880, 120]),
    ]
    conns = link("Every morning 8:00", "Compare BTS with the site")
    conns.update(link("Run by hand", "Compare BTS with the site"))
    conns["Compare BTS with the site"] = {"main": [[{"node": "New month published?", "type": "main", "index": 0},
                                                   {"node": "New year needs a config change?", "type": "main", "index": 0}]]}
    conns.update(link("New month published?", "Start the monthly refresh"))
    conns.update(link("New year needs a config change?", "Write the issue text", "Open a GitHub issue"))
    return {"id": "RRreleaseWatch01", "name": "Route Radar · 01 release watcher", "active": False,
            "nodes": nodes, "connections": conns, "settings": {"executionOrder": "v1"}}


def model_node(name, pos):
    return node(name, "@n8n/n8n-nodes-langchain.lmChatOpenRouter", 1, pos, {"model": MODEL, "options": {"temperature": 0.2}})


def monitor_workflow():
    triage_prompt = ("=The monthly data refresh of Route Radar, an open airline route model, did not pass. "
                     "Run: {{ $json.run_url }} (conclusion: {{ $json.conclusion }}). Checks: {{ JSON.stringify($json.checks) }}. "
                     "Failing checks: {{ JSON.stringify($json.failing_checks) }}.\n\n"
                     "Write a GitHub issue body in plain English, under 150 words: what failed (check numbers and areas), "
                     "the most likely cause in one or two sentences, and the first thing to look at. "
                     "Do not invent check names or numbers that are not listed above.")
    nodes = [
        schedule("Every hour", "15 * * * *", [0, 0]),
        manual([0, 160]),
        code_node("Read the latest refresh run", "refresh_monitor.js", [220, 0]),
        gate("Refresh failed?", ["failed"], [440, -120]),
        node("Triage the failure", "@n8n/n8n-nodes-langchain.chainLlm", 1.5, [660, -120],
             {"promptType": "define", "text": triage_prompt}),
        model_node("OpenRouter (free model)", [660, 60]),
        node("Issue text", "n8n-nodes-base.code", 2, [880, -120], {"jsCode": (
            "const run = $('Read the latest refresh run').first().json;\n"
            "return [{ json: { title: `Monthly refresh needs attention (run ${run.run_id})`, body: `${$json.text}\\n\\n${run.run_url}\\n\\nWritten by the n8n refresh monitor.` } }];")}),
        github_call("Open a GitHub issue", "POST", "/issues",
                    '={{ JSON.stringify({ title: $json.title, body: $json.body, labels: ["bot"] }) }}', [1100, -120]),
        gate("Refresh passed?", ["passed"], [440, 120]),
        node("Write the monthly digest", "n8n-nodes-base.executeWorkflow", 1.2, [660, 220],
             {"workflowId": {"__rl": True, "value": "RRmonthlyDigest1", "mode": "id"}, "options": {"waitForSubWorkflow": False}}),
    ]
    conns = link("Every hour", "Read the latest refresh run")
    conns.update(link("Run by hand", "Read the latest refresh run"))
    conns["Read the latest refresh run"] = {"main": [[{"node": "Refresh failed?", "type": "main", "index": 0},
                                                     {"node": "Refresh passed?", "type": "main", "index": 0}]]}
    conns.update(link("Refresh failed?", "Triage the failure", "Issue text", "Open a GitHub issue"))
    conns.update(link("Refresh passed?", "Write the monthly digest"))
    conns["OpenRouter (free model)"] = {"ai_languageModel": [[{"node": "Triage the failure", "type": "ai_languageModel", "index": 0}]]}
    return {"id": "RRrefreshMonit01", "name": "Route Radar · 02 refresh monitor", "active": False,
            "nodes": nodes, "connections": conns, "settings": {"executionOrder": "v1"}}


def digest_workflow():
    prompt = ("=Here are this month's headline numbers from Route Radar, an open airline route model built on public "
              "data from 7 national sources: {{ JSON.stringify($json) }}\n\n"
              "Write a plain, factual note of about 120 words on what the model shows this month: one or two of the "
              "likeliest new routes (with the estimated travellers a year), the forecast record (picks and hits so far), "
              "and that all automated checks passed or not. Use only numbers given above. No hype, no emojis, no hashtags. "
              "End with: ankitmishra01.github.io/route-radar")
    nodes = [
        node("When called or run by hand", "n8n-nodes-base.executeWorkflowTrigger", 1.1, [0, 0], {"inputSource": "passthrough"}),
        code_node("Collect this month's numbers", "digest_inputs.js", [220, 0]),
        node("Write the note", "@n8n/n8n-nodes-langchain.chainLlm", 1.5, [440, 0], {"promptType": "define", "text": prompt}),
        model_node("OpenRouter (free model)", [440, 180]),
        node("Digest", "n8n-nodes-base.code", 2, [660, 0], {"jsCode": (
            "const ym = new Date().toISOString().slice(0, 7);\n"
            "const markdown = `# Route Radar, ${ym}\\n\\n${$json.text}\\n`;\n"
            "return [{ json: { file: `digest-${ym}.md`, markdown },\n"
            "  binary: { data: { data: Buffer.from(markdown).toString('base64'), mimeType: 'text/markdown', fileName: `digest-${ym}.md` } } }];")}),
        node("Save to n8n/out", "n8n-nodes-base.readWriteFile", 1, [880, 0],
             {"operation": "write", "fileName": "=/home/node/out/{{ $json.file }}", "dataPropertyName": "data", "options": {}}),
    ]
    conns = link("When called or run by hand", "Collect this month's numbers", "Write the note", "Digest", "Save to n8n/out")
    conns["OpenRouter (free model)"] = {"ai_languageModel": [[{"node": "Write the note", "type": "ai_languageModel", "index": 0}]]}
    return {"id": "RRmonthlyDigest1", "name": "Route Radar · 03 monthly digest", "active": False,
            "nodes": nodes, "connections": conns, "settings": {"executionOrder": "v1"}}


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    for fname, wf in (("00-data-tool.json", tool_workflow()), ("01-release-watcher.json", watcher_workflow()),
                      ("02-refresh-monitor.json", monitor_workflow()), ("03-monthly-digest.json", digest_workflow()),
                      ("04-route-analyst-agent.json", agent_workflow()), ("05-mcp-server.json", mcp_workflow())):
        (OUT / fname).write_text(json.dumps(wf, indent=2, ensure_ascii=False) + "\n")
        print("wrote", fname)
