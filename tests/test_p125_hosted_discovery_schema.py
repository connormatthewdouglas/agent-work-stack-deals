"""P125 (#2224): hosted discovery documents and the opt-in lean tools/list profile."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
HOST = "https://lantern-works-mcp.lantern-works.workers.dev"

_CHILD = r"""
import sys, types, json, asyncio, importlib.util
ROOT = sys.argv[1]
sys.path.insert(0, ROOT); sys.path.insert(0, ROOT + "/hosted/src")
class Response:
    def __init__(self, body="", status=200, headers=None):
        self.body, self.status, self.headers = body, status, headers or {}
w = types.ModuleType("workers"); w.Response = Response; w.WorkerEntrypoint = object; w.fetch = None
sys.modules["workers"] = w
spec = importlib.util.spec_from_file_location("hosted_entry", ROOT + "/hosted/src/entry.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
from core import contract
import schema_lean
HOST = "https://lantern-works-mcp.lantern-works.workers.dev"
class Req:
    def __init__(self, path, method):
        self.url, self.method, self.headers = HOST + path, method, {}
    async def text(self):
        return None
d = m.Default(); d.env = None
routes = {}
for p in ["/.well-known/mcp.json", "/.well-known/agent-card.json", "/llms.txt", "/.well-known/other.json"]:
    for meth in ("GET", "HEAD", "POST"):
        r = asyncio.run(d.fetch(Req(p, meth)))
        routes[meth + " " + p] = {"status": r.status, "body": r.body, "headers": dict(r.headers)}
for p in ["/.well-known/mcp.json?ref=test", "/llms.txt?ref=test"]:
    r = asyncio.run(d.fetch(Req(p, "GET")))
    routes["GET " + p] = {"status": r.status, "body": r.body, "headers": dict(r.headers)}
def lst(params=None, lean=False):
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    if params is not None:
        msg["params"] = params
    return asyncio.run(m._handle(msg, None, "none", lean=lean))
lists = {"default": lst(), "empty": lst({}), "full": lst({"profile": "full"}),
         "lean_param": lst({"profile": "lean"}), "lean_query": lst(lean=True)}
fns = {f.__name__: f for f, _ in m.TOOLS}
calls = {"estimate_job_cost": {"gpu_family": "H100", "job_hours": 8}, "compare_gpu_prices": {"gpu": "H100"},
         "find_available_gpus": {"gpu": "RTX 4090"}, "get_price_changes": {}, "search_deals": {}}
outputs = {}
for name, args in calls.items():
    for mode in ("brief", "full"):
        outputs[name + "|" + mode] = json.loads(json.dumps(fns[name](**args, mode=mode)))
expanded = {t["name"]: schema_lean.expand(t["outputSchema"])
            for t in lists["lean_param"]["result"]["tools"] if "outputSchema" in t}
print(json.dumps({"tool_names": [t["name"] for t in m._tool_list()],
                  "contract": {n: contract.output_schema(n) for n in contract.SPEC},
                  "routes": routes, "lists": lists, "outputs": outputs, "expanded": expanded}))
"""


@pytest.fixture(scope="module")
def entry():
    """Hosted worker loaded in a fresh interpreter, like the deployed worker, so in-process stubs from other
    test modules cannot change what these tests see."""
    res = subprocess.run([sys.executable, "-c", _CHILD, str(ROOT)], capture_output=True, text=True, timeout=120,
                         env=dict(os.environ))
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout.strip().splitlines()[-1])


def _route(entry, method, path):
    return entry["routes"][f"{method} {path}"]


def _tools(entry, key):
    return entry["lists"][key]["result"]["tools"]


HYGIENE = ("connor", "douglas", "frosty", "brain #", "bjorn", "gauge", "murmur", "atrium")


def _clean(text):
    low = text.lower()
    return [w for w in HYGIENE if w in low]


@pytest.mark.parametrize("path", ["/.well-known/mcp.json", "/.well-known/agent-card.json", "/llms.txt"])
def test_discovery_paths_answer_200_on_get_and_head(entry, path):
    r = _route(entry, "GET", path)
    assert r["status"] == 200 and r["body"]
    assert r["headers"]["access-control-allow-origin"] == "*"
    h = _route(entry, "HEAD", path)
    assert h["status"] == 200 and h["body"] == ""
    assert h["headers"]["content-type"] == r["headers"]["content-type"]
    assert _clean(r["body"]) == []


@pytest.mark.parametrize("path", ["/.well-known/mcp.json?ref=test", "/llms.txt?ref=test"])
def test_discovery_paths_ignore_query_string(entry, path):
    assert _route(entry, "GET", path)["status"] == 200


def test_mcp_json_is_a_server_card_for_this_host(entry):
    from core.deals import VERSION
    r = _route(entry, "GET", "/.well-known/mcp.json")
    assert r["headers"]["content-type"] == "application/json"
    card = json.loads(r["body"])
    assert card["name"] == "lantern-works-deals"  # live serverInfo.name
    assert card["description"] and card["version"] == VERSION
    assert card["remotes"] == [{"type": "streamable-http", "url": HOST + "/mcp"}]
    assert "repository" not in card
    site = json.loads((ROOT / "mcp" / "server-card.json").read_text())
    assert card["$schema"] == site["$schema"]
    assert card["remotes"][0]["url"] == site["remotes"][0]["url"]


def test_agent_card_is_honest_about_mcp_and_lists_real_tools(entry):
    from core.deals import VERSION
    r = _route(entry, "GET", "/.well-known/agent-card.json")
    assert r["headers"]["content-type"] == "application/json"
    card = json.loads(r["body"])
    for k in ("name", "description", "version"):
        assert isinstance(card[k], str) and card[k]
    assert card["version"] == VERSION
    assert card["provider"]["organization"] == "Lantern Works"
    # No A2A endpoint exists, so the card must not advertise one.
    assert card["a2a"] is False and card["protocol"] == "mcp"
    assert "supportedInterfaces" not in card and "url" not in card
    assert "does not serve an A2A endpoint" in card["description"]
    assert card["mcp"]["url"] == HOST + "/mcp"
    assert card["mcp"]["transport"] == "streamable-http"
    assert [s["id"] for s in card["skills"]] == entry["tool_names"]
    for s in card["skills"]:
        assert s["name"] and s["description"] and s["tags"]


def test_llms_txt_follows_the_llms_txt_shape_and_points_to_mcp(entry):
    r = _route(entry, "GET", "/llms.txt")
    assert r["headers"]["content-type"].startswith("text/plain")
    lines = r["body"].splitlines()
    assert lines[0] == "# Lantern Works hosted MCP"
    assert any(l.startswith("> ") for l in lines[:4])
    assert HOST + "/mcp" in r["body"]
    assert HOST + "/.well-known/mcp.json" in r["body"]
    assert "https://thelanternworks.com/llms.txt" in r["body"]
    assert 'params.profile "lean"' in r["body"]
    for n in entry["tool_names"]:
        assert n in r["body"]


def test_unknown_paths_still_404(entry):
    assert _route(entry, "GET", "/.well-known/other.json")["status"] == 404
    assert _route(entry, "POST", "/llms.txt")["status"] == 404


def test_default_tools_list_is_unchanged(entry):
    full = entry["lists"]["default"]
    rows = full["result"]["tools"]
    assert len(rows) == 19
    for t in rows:
        if t["name"] in entry["contract"]:
            assert t["outputSchema"] == entry["contract"][t["name"]], t["name"]
        assert "$defs" not in json.dumps(t.get("outputSchema", {}))
    assert entry["lists"]["full"] == full
    assert entry["lists"]["empty"] == full
    # Default serialization keeps the existing json.dumps spacing.


def test_lean_profile_is_smaller_and_equivalent(entry):
    full = _tools(entry, "default")
    for key in ("lean_param", "lean_query"):
        lean = _tools(entry, key)
        assert [t["name"] for t in lean] == [t["name"] for t in full]
        for a, b in zip(lean, full):
            assert {k: v for k, v in a.items() if k != "outputSchema"} == \
                {k: v for k, v in b.items() if k != "outputSchema"}
            if "outputSchema" in b:
                jsonschema.Draft202012Validator.check_schema(a["outputSchema"])
                assert entry["expanded"][a["name"]] == b["outputSchema"], a["name"]
    wire_full = len(json.dumps(entry["lists"]["default"]).encode())
    wire_lean = len(json.dumps(entry["lists"]["lean_param"], separators=(",", ":")).encode())
    assert wire_lean <= wire_full * 0.75, (wire_lean, wire_full)
    find_full = next(t for t in full if t["name"] == "find_available_gpus")["outputSchema"]
    find_lean = next(t for t in _tools(entry, "lean_param") if t["name"] == "find_available_gpus")["outputSchema"]
    assert "$defs" in find_lean
    assert len(json.dumps(find_lean, separators=(",", ":"))) < len(json.dumps(find_full, separators=(",", ":"))) * 0.5


def test_lean_output_schemas_validate_the_same_results(entry):
    from jsonschema import Draft202012Validator
    full = {t["name"]: t for t in _tools(entry, "default")}
    lean = {t["name"]: t for t in _tools(entry, "lean_param")}
    for key, out in entry["outputs"].items():
        name = key.split("|")[0]
        a = sorted(e.message for e in Draft202012Validator(full[name]["outputSchema"]).iter_errors(out))
        b = sorted(e.message for e in Draft202012Validator(lean[name]["outputSchema"]).iter_errors(out))
        assert a == [] and b == [], (key, a, b)
        bad = dict(out, ok=False)
        bad.pop("error", None)
        ra = bool(list(Draft202012Validator(full[name]["outputSchema"]).iter_errors(bad)))
        rb = bool(list(Draft202012Validator(lean[name]["outputSchema"]).iter_errors(bad)))
        assert ra and rb, key


def test_lean_http_response_is_serialized_compactly():
    src = (ROOT / "hosted" / "src" / "entry.py").read_text()
    assert "_lean_requested(body, lean)" in src
    assert 'json.dumps(r, separators=(",", ":"))' in src
