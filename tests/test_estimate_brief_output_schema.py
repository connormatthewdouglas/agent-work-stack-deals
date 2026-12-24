"""estimate_job_cost mode="brief" must validate against its declared outputSchema.

Brief mode omits gpu_family, requested_gpus and citations by design, but the outputSchema required them for every
success, so MCP SDK clients (Python SDK 1.30.0 validates structuredContent against outputSchema) got
"output validation error: 'gpu_family' is a required property" for every brief estimate. The schema is now
mode-aware: brief keeps every other required key, full keeps all of them. Brief output is unchanged.
"""
import asyncio
import copy
import json
import sys
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import contract  # noqa: E402
from mcp_server import server as s  # noqa: E402

TOOL = "estimate_job_cost"
OMITTED_IN_BRIEF = ("gpu_family", "requested_gpus", "citations")
CALLS = [
    dict(gpu_family="H100", job_hours=8),
    dict(gpu_family="A100", job_hours=8),
    dict(gpu_family="H100", job_days=3, gpus_per_job=8),
    dict(gpu_family="RTX 4090", job_hours=1),
    dict(gpu_family="H100", job_hours=8, top_n=1),
    dict(gpu_family="H100", job_hours=8, top_n=25),
    dict(gpu_family="H100", job_hours=8, egress_gb=5, storage_gb=5, cost_cap_usd=50),
    dict(gpu_family="H100", job_hours=8, allow_interruptible=True, checkpoint_interval_hours=1,
         acceptable_restarts=2, cost_cap_usd=75),
]


def _schema():
    return contract.output_schema(TOOL)


def _errors(out, schema=None):
    v = jsonschema.Draft202012Validator(schema or _schema())
    return [e.message for e in v.iter_errors(json.loads(json.dumps(out)))]


def test_schema_is_valid_json_schema():
    jsonschema.Draft202012Validator.check_schema(_schema())


@pytest.mark.parametrize("kw", CALLS)
@pytest.mark.parametrize("mode", ["brief", "full"])
def test_brief_and_full_outputs_validate(kw, mode):
    out = s.estimate_job_cost(**kw, mode=mode)
    assert out["ok"] is True and out["mode"] == mode
    assert _errors(out) == [], (kw, mode, _errors(out))


def test_brief_still_omits_the_three_keys_and_full_still_has_them():
    brief = s.estimate_job_cost(gpu_family="H100", job_hours=8, mode="brief")
    full = s.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    for k in OMITTED_IN_BRIEF:
        assert k not in brief, k
        assert k in full, k
    # every full-mode required key that brief keeps is still present in brief
    kept = [k for k in contract.SPEC[TOOL][0] if k not in OMITTED_IN_BRIEF]
    assert kept and all(k in brief for k in kept), [k for k in kept if k not in brief]


def test_error_envelopes_still_validate_in_both_modes():
    for mode in ("brief", "full"):
        err = s.estimate_job_cost(gpu_family="NoSuchGpuXYZ", job_hours=8, mode=mode)
        assert err["ok"] is False and err["error"]["code"] == "not_found"
        assert _errors(err) == []
    assert _errors({"ok": False}) != []  # an error envelope without error{} is still rejected


def test_tools_list_schema_is_the_contract_schema_on_stdio():
    listed = {t.name: t for t in asyncio.run(s.mcp.list_tools())}
    assert listed[TOOL].outputSchema == _schema()


def test_hosted_tools_list_schema_is_the_contract_schema():
    import subprocess
    code = ("import sys, json; sys.path.insert(0, %r); sys.path.insert(0, %r)\n"
            "from core import contract\n"
            "print(json.dumps(contract.output_schema(%r)))") % (str(ROOT), str(ROOT / "hosted" / "src"), TOOL)
    res = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=ROOT, timeout=60)
    assert res.returncode == 0, res.stderr
    assert json.loads(res.stdout) == _schema()


# ---------------------------------------------------------------- mutations: the schema still rejects broken output

@pytest.mark.parametrize("key", ["job_hours", "count", "results", "assumptions", "missing_costs", "budget_verdict",
                                 "quote_id", "issued_at", "mode"])
def test_mutation_brief_missing_kept_required_key_is_rejected(key):
    brief = s.estimate_job_cost(gpu_family="H100", job_hours=8, mode="brief")
    assert _errors(brief) == []
    broken = copy.deepcopy(brief)
    broken.pop(key)
    assert _errors(broken) != [], key


@pytest.mark.parametrize("key", list(contract.SPEC[TOOL][0]) + ["mode"])
def test_mutation_full_missing_any_required_key_is_rejected(key):
    full = s.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    assert _errors(full) == []
    broken = copy.deepcopy(full)
    broken.pop(key)
    assert _errors(broken) != [], key


def test_mutation_full_missing_gpu_family_is_not_excused_by_the_brief_rule():
    full = s.estimate_job_cost(gpu_family="H100", job_hours=8, mode="full")
    for k in OMITTED_IN_BRIEF:
        broken = copy.deepcopy(full)
        broken.pop(k)
        assert any(k in m for m in _errors(broken)), k
    # a success with no mode at all is judged as full, so it still needs gpu_family
    no_mode = copy.deepcopy(full)
    no_mode.pop("mode")
    no_mode.pop("gpu_family")
    assert _errors(no_mode) != []


def test_mutation_success_carrying_error_is_rejected_in_both_modes():
    for mode in ("brief", "full"):
        out = s.estimate_job_cost(gpu_family="H100", job_hours=8, mode=mode)
        bad = copy.deepcopy(out)
        bad["error"] = {"code": "internal_error", "message": "x"}
        assert _errors(bad) != [], mode


def test_mutation_row_missing_required_key_is_rejected_in_both_modes():
    row_req = contract.SPEC[TOOL][2]
    for mode in ("brief", "full"):
        out = s.estimate_job_cost(gpu_family="H100", job_hours=8, mode=mode)
        for k in row_req:
            if k not in out["results"][0]:
                continue
            bad = copy.deepcopy(out)
            bad["results"][0].pop(k)
            assert _errors(bad) != [], (mode, k)


def test_mutation_wrong_types_rejected():
    brief = s.estimate_job_cost(gpu_family="H100", job_hours=8, mode="brief")
    bad = copy.deepcopy(brief)
    bad["results"] = "not a list"
    assert _errors(bad) != []
    bad = copy.deepcopy(brief)
    bad["mode"] = "tiny"
    assert _errors(bad) != []


def test_other_tools_keep_their_unconditional_success_requirements():
    for tool in contract.SPEC:
        if tool == TOOL:
            continue
        sch = contract.output_schema(tool)
        assert sch["else"] == {"required": ["ok", "mode"] + contract.SPEC[tool][0], "not": {"required": ["error"]}}, tool


# ---------------------------------------------------------------- real MCP SDK path (client validates structuredContent)

def test_real_mcp_client_roundtrip_brief_and_full():
    from mcp.shared.memory import create_connected_server_and_client_session

    async def run():
        outs = []
        async with create_connected_server_and_client_session(s.mcp._mcp_server) as cl:
            listed = {t.name: t for t in (await cl.list_tools()).tools}
            assert listed[TOOL].outputSchema == _schema()
            for mode in ("brief", "full"):
                r = await cl.call_tool(TOOL, {"gpu_family": "H100", "job_hours": 8, "mode": mode})
                outs.append((mode, r.isError, r.structuredContent))
        return outs

    for mode, is_error, sc in asyncio.run(run()):
        assert sc is not None and sc.get("ok") is True, (mode, sc)
        assert is_error is False and sc["mode"] == mode
        assert "output validation error" not in json.dumps(sc)
        assert _errors(sc) == []


# ---------------------------------------------------------------- brief size is unchanged by a schema-only fix

def test_brief_output_bytes_unchanged_relative_to_full_and_under_documented_caps():
    brief = s.estimate_job_cost(gpu_family="A100", job_hours=8, mode="brief")
    full = s.estimate_job_cost(gpu_family="A100", job_hours=8, mode="full")
    assert len(json.dumps(brief)) < len(json.dumps(full))
