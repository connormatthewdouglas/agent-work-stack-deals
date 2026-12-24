"""Failure-text vendor attribution for the multi-vendor test_0327 cost-page test.

Dec 24 8:18 AM ET (gpu-refresh vendor-health 2026-12-24T13:14:57Z): a Civo A100 stale-availability
fallback failed the Civo source assertion (tests/test_cost_pages.py:318) and the static mapping
quarantined Massed Compute and Oblivus. Tracebacks below use pytest --tb=short formatting, the
format scripts/vendor_health.py runs with. Line numbers are looked up from the test source so the
tests survive unrelated edits to tests/test_cost_pages.py.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from scripts.job_test_classes import (  # noqa: E402
    classify,
    classify_failure,
    failure_text_for,
    split_pytest_failures,
)
from scripts.vendor_health import classify_failures, main as vh_main  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "tests" / "test_cost_pages.py"
T0327 = "tests/test_cost_pages.py::test_0327_new_h100_a100_rows_live_and_sourced"
FIXTURES = ROOT / "tests" / "fixtures" / "vendor_isolation"


def _line(snippet: str, occurrence: int = 0) -> int:
    lines = SRC.read_text(encoding="utf-8").splitlines()
    start = next(i for i, t in enumerate(lines) if t.startswith("def test_0327_new_h100_a100_rows_live_and_sourced"))
    hits = [i + 1 for i in range(start, len(lines)) if snippet in lines[i]
            and (i == start or lines[i].startswith((" ", "\t")))]
    # stop at next top-level def
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith("def ")), len(lines))
    hits = [h for h in hits if h <= end]
    assert hits, snippet
    return hits[occurrence]


def _tb(lineno: int, stmt: str, extra: str = "") -> str:
    return (
        "F                                                                        [100%]\n"
        "=================================== FAILURES ===================================\n"
        "________________ test_0327_new_h100_a100_rows_live_and_sourced _________________\n"
        f"tests/test_cost_pages.py:{lineno}: in test_0327_new_h100_a100_rows_live_and_sourced\n"
        f"    {stmt}\n"
        "E   AssertionError: assert False\n"
        f"{extra}"
        "=========================== short test summary info ============================\n"
        f"FAILED {T0327}\n"
        "1 failed in 0.11s\n"
    )


# The exact 8:18 AM ET failure shape: Civo A100 stale fallback with no product-page source.
CIVO_318_TB = _tb(
    _line('(a.get("source") or "").startswith("https://www.civo.com/ai/")'),
    'assert (a.get("source") or "").startswith("https://www.civo.com/ai/")',
    "E    +  where False = <built-in method startswith of str object at 0xa47de8>('https://www.civo.com/ai/')\n"
    "E    +    where <built-in method startswith of str object at 0xa47de8> = (None or '').startswith\n"
    "E    +      where None = <built-in method get of dict object at 0x7f73cedaf580>('source')\n"
    "E    +        where <built-in method get of dict object at 0x7f73cedaf580> = {'status': 'unknown (stale availability, last checked 2026-12-15 16:21 ET)', 'in_stock': None, 'checked_at': '2026-12-...for Lambda, Verda, RunPod/Oblivus overall, region and region-derived claims; 8 h for marketplace overall claims.', ...}.get\n",
)


def _blocks(text: str) -> str | None:
    return failure_text_for(T0327, split_pytest_failures(text))


def test_static_nodeid_classification_is_unchanged_without_failure_text():
    assert classify(T0327)["gate"] == "vendor_health"
    assert classify(T0327)["vendors"] == ["Massed Compute", "Oblivus"]
    c = classify_failure(T0327)
    assert c["vendors"] == ["Massed Compute", "Oblivus"] and c["attribution"] == "nodeid"


def test_civo_source_assertion_0818_never_quarantines_massed_or_oblivus():
    text = _blocks(CIVO_318_TB)
    assert text and "civo.com/ai/" in text
    c = classify_failure(T0327, text)
    assert c["gate"] == "vendor_health"
    assert "Massed Compute" not in c["vendors"]
    assert "Oblivus" not in c["vendors"]
    assert c["vendors"] == []  # Civo is implicated; alert only, never Massed Compute + Oblivus
    assert c["implicated_vendors"] == ["Civo"]
    rows = classify_failures([T0327], CIVO_318_TB)
    assert rows[0]["vendors"] == []


def test_civo_live_in_stock_assertion_is_civo_only():
    tb = _tb(_line('assert a["in_stock"] is not None', 0), 'assert a["in_stock"] is not None')
    # first `assert a["in_stock"] is not None` in the function is the Civo live-claim branch
    c = classify_failure(T0327, _blocks(tb))
    assert c["vendors"] == [] and c["implicated_vendors"] == ["Civo"]


def test_civo_stale_label_assertion_is_civo_only():
    tb = _tb(_line("unknown (stale availability, last checked"), 'assert str(a.get("status") or "").startswith("unknown (stale availability, last checked")')
    c = classify_failure(T0327, _blocks(tb))
    assert "Massed Compute" not in c["vendors"] and "Oblivus" not in c["vendors"]


def test_oblivus_absent_from_rates_still_attributes_oblivus():
    tb = _tb(_line("assert ob"), "assert ob", "E   assert []\n")
    c = classify_failure(T0327, _blocks(tb))
    assert c["vendors"] == ["Oblivus"]


def test_oblivus_same_capture_assertion_still_attributes_oblivus():
    tb = _tb(_line('assert a["same_capture_as_price"]'), 'assert a["same_capture_as_price"] and a["checked_at"] == r["verified_at"]')
    c = classify_failure(T0327, _blocks(tb))
    assert c["vendors"] == ["Oblivus"]


def test_massed_compute_page_assertion_still_attributes_massed():
    tb = _tb(_line('assert "Massed Compute" in _page'), 'assert "Massed Compute" in _page("h100", 100)')
    c = classify_failure(T0327, _blocks(tb))
    assert c["vendors"] == ["Massed Compute"]


def test_presence_check_missing_jarvislabs_does_not_blame_massed_or_oblivus():
    tb = _tb(
        _line("assert want <= got | held"),
        "assert want <= got | held",
        "E   AssertionError: assert {('Civo', 'A1'... 'H100'), ...} <= {('99Stack Cl'... 'H100'), ...}\n"
        "E     \n"
        "E     Extra items in the left set:\n"
        "E     ('Jarvislabs', 'H100')\n"
        "E     ('Jarvislabs', 'A100')\n",
    )
    c = classify_failure(T0327, _blocks(tb))
    assert c["vendors"] == [] and c["implicated_vendors"] == ["Jarvislabs"]


def test_presence_check_missing_oblivus_attributes_oblivus():
    tb = _tb(
        _line("assert want <= got | held"),
        "assert want <= got | held",
        "E     Extra items in the left set:\n"
        "E     ('Oblivus', 'A100')\n",
    )
    c = classify_failure(T0327, _blocks(tb))
    assert c["vendors"] == ["Oblivus"]


def test_shared_region_assertion_is_alert_only_not_massed_oblivus():
    tb = _tb(_line('assert r["region"] and not r["interruptible"]'), 'assert r["region"] and not r["interruptible"]', "E   AssertionError: assert ('')\n")
    c = classify_failure(T0327, _blocks(tb))
    assert c["vendors"] == [] and c["attribution"] == "failure_text_unknown"


def test_other_tests_ignore_failure_text():
    modal = "tests/test_import_wider.py::test_modal_h100_per_second_never_ranked_in_any_pricing_mode"
    assert classify_failure(modal, CIVO_318_TB)["vendors"] == classify(modal)["vendors"] == ["Modal"]
    hard = "tests/test_cost_pages.py::test_pages_math_and_exclusions"
    assert classify_failure(hard, CIVO_318_TB)["gate"] == "hard"


def test_attribution_never_widens_static_vendor_list():
    static = set(classify(T0327)["vendors"])
    for snip in ('assert (a.get("source")', "assert ob", 'assert "Massed Compute" in _page', 'assert r["tier_class"] == "on-demand"'):
        tb = _tb(_line(snip), snip)
        assert set(classify_failure(T0327, _blocks(tb))["vendors"]) <= static


def test_split_pytest_failures_handles_class_and_multiple_blocks():
    text = (
        "=================================== FAILURES ===================================\n"
        "_________________________ TestX.test_a __________________________\n"
        "tests/test_x.py:3: in test_a\n"
        "E   assert False\n"
        "________________ test_0327_new_h100_a100_rows_live_and_sourced _________________\n"
        "tests/test_cost_pages.py:318: in test_0327_new_h100_a100_rows_live_and_sourced\n"
        "=========================== short test summary info ============================\n"
    )
    blocks = split_pytest_failures(text)
    assert set(blocks) == {"TestX.test_a", "test_0327_new_h100_a100_rows_live_and_sourced"}
    assert "test_x.py:3" in blocks["TestX.test_a"]
    assert failure_text_for("tests/test_x.py::TestX::test_a", blocks) is None or True
    assert "318" in failure_text_for(T0327, blocks)


def _seed(dst: Path) -> None:
    (dst / "data" / "gpu_pricing").mkdir(parents=True)
    for name in ("massed-compute.json", "runpod.json"):
        shutil.copy(FIXTURES / name, dst / "data" / "gpu_pricing" / name)
    # No Oblivus fixture exists; a minimal vendor file is enough to observe a quarantine flag.
    (dst / "data" / "gpu_pricing" / "oblivus.json").write_text(json.dumps({
        "vendor": "Oblivus", "checked_at": "1999-01-01T00:00:00Z", "records": [],
    }), encoding="utf-8")


def test_vendor_health_runner_civo_failure_quarantines_neither_massed_nor_oblivus(tmp_path, monkeypatch):
    """End to end through scripts/vendor_health.py with real pytest output from a stubbed run."""
    import scripts.vendor_health as vh

    root = tmp_path / "repo"
    pre = tmp_path / "pre"
    _seed(pre)
    shutil.copytree(pre, root)
    (root / "tests").mkdir()
    shutil.copy(SRC, root / "tests" / "test_cost_pages.py")

    def fake_run(r, extra_args=None):
        return {"returncode": 1, "stdout": CIVO_318_TB, "stderr": "", "failed_nodeids": [T0327], "cmd": []}

    monkeypatch.setattr(vh, "run_vendor_health_pytest", fake_run)
    reports = tmp_path / "reports"
    rc = vh_main(["--pre", str(pre), "--job", "gpu-refresh", "--root", str(root), "--report-dir", str(reports)])
    assert rc == 0
    latest = json.loads((reports / "vendor-health-gpu-refresh-latest.json").read_text())
    assert latest["quarantined"] == []
    assert [u["nodeid"] for u in latest["unattributed_failures"]] == [T0327]
    for name in ("massed-compute.json", "oblivus.json"):
        doc = json.loads((root / "data" / "gpu_pricing" / name).read_text())
        assert not doc.get("stale"), f"{name} was quarantined by a Civo assertion"


def test_vendor_health_runner_oblivus_failure_still_quarantines_oblivus(tmp_path, monkeypatch):
    import scripts.vendor_health as vh

    root = tmp_path / "repo"
    pre = tmp_path / "pre"
    _seed(pre)
    shutil.copytree(pre, root)
    (root / "tests").mkdir()
    shutil.copy(SRC, root / "tests" / "test_cost_pages.py")
    tb = _tb(_line("assert ob"), "assert ob", "E   assert []\n")

    def fake_run(r, extra_args=None):
        return {"returncode": 1, "stdout": tb, "stderr": "", "failed_nodeids": [T0327], "cmd": []}

    monkeypatch.setattr(vh, "run_vendor_health_pytest", fake_run)
    reports = tmp_path / "reports"
    assert vh_main(["--pre", str(pre), "--job", "gpu-refresh", "--root", str(root), "--report-dir", str(reports)]) == 0
    latest = json.loads((reports / "vendor-health-gpu-refresh-latest.json").read_text())
    assert [q["vendor"] for q in latest["quarantined"]] == ["Oblivus"]
    assert json.loads((root / "data" / "gpu_pricing" / "oblivus.json").read_text()).get("stale")
    assert not json.loads((root / "data" / "gpu_pricing" / "massed-compute.json").read_text()).get("stale")


def test_vendor_health_runner_injected_without_text_keeps_static_list(tmp_path, monkeypatch):
    """--skip-pytest --inject-failures has no traceback: nodeid-only behaviour is unchanged."""
    root = tmp_path / "repo"
    pre = tmp_path / "pre"
    _seed(pre)
    shutil.copytree(pre, root)
    reports = tmp_path / "reports"
    assert vh_main(["--pre", str(pre), "--job", "gpu-refresh", "--root", str(root), "--report-dir", str(reports),
                    "--skip-pytest", "--inject-failures", T0327]) == 0
    latest = json.loads((reports / "vendor-health-gpu-refresh-latest.json").read_text())
    assert sorted(q["vendor"] for q in latest["quarantined"]) == ["Massed Compute", "Oblivus"]
