"""The n8n workflows in n8n/workflows/ are generated, carry no credentials, and ship with
every outward action (GitHub dispatch, GitHub issue) disabled until the owner turns it on."""
import json
import re
import subprocess
import sys
from pathlib import Path

N8N = Path(__file__).resolve().parents[1] / "n8n"
FILES = sorted((N8N / "workflows").glob("*.json"))
SECRET = re.compile(r"sk-or-|ghp_|github_pat_|Bearer\s|xox[bp]-|AKIA[0-9A-Z]{16}")


def test_workflows_exist():
    assert len(FILES) == 6


def test_no_credentials_or_tokens():
    for f in FILES:
        text = f.read_text()
        assert '"credentials"' not in text, f.name
        assert not SECRET.search(text), f.name


def test_outward_actions_ship_disabled():
    for f in FILES:
        for n in json.loads(f.read_text())["nodes"]:
            if "api.github.com" in json.dumps(n["parameters"]) and n["parameters"].get("method") == "POST":
                assert n.get("disabled") is True, f"{f.name}: {n['name']}"


def test_files_match_generator(tmp_path):
    before = {f.name: f.read_text() for f in FILES}
    subprocess.run([sys.executable, str(N8N / "build_workflows.py")], check=True, capture_output=True)
    after = {f.name: f.read_text() for f in sorted((N8N / "workflows").glob("*.json"))}
    assert before == after, "run python3 n8n/build_workflows.py and commit the result"
