"""Positive and negative checks for all four live scheduler pin tests."""
import hashlib
import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(params=[
    ("test_eod_snapshot_rescue", "test_staged_scheduler_orig_matches_live_and_patch_applies", "LIVE_SCHEDULER"),
    ("test_scheduler_keepalive", "test_orig_hashes_match_live_ops_or_report_drift", "LIVE_OPS"),
    ("test_scheduler_scout_collect", "test_live_scheduler_matches_orig_or_patched", "LIVE"),
    ("test_scheduler_scout_multi_refresh", "test_live_scheduler_matches_orig_or_patched", "LIVE"),
])
def pin(request, tmp_path, monkeypatch):
    name, test_name, attr = request.param
    spec = importlib.util.spec_from_file_location(name + "_pins", ROOT / "tests" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, mod)
    spec.loader.exec_module(mod)

    ops = tmp_path / "ops"
    ops.mkdir()
    if attr == "LIVE_OPS":
        # Isolate the scheduler pin; another test below checks that other files stay pinned.
        scheduler_sum = mod._sums()["scheduler.py"]
        monkeypatch.setattr(mod, "_sums", lambda: {"scheduler.py": scheduler_sum})
        monkeypatch.setattr(mod, attr, ops)
    else:
        monkeypatch.setattr(mod, attr, ops / "scheduler.py")

    def check(content):
        (ops / "scheduler.py").write_bytes(content)
        fn = getattr(mod, test_name)
        if test_name == "test_staged_scheduler_orig_matches_live_and_patch_applies":
            work = tmp_path / ("check-" + str(len(list(tmp_path.glob("check-*")))))
            work.mkdir()
            fn(work)
        else:
            fn()
    return check, attr, mod, ops


@pytest.mark.parametrize("package", ["hardgate-repeat-watch", "eod-snapshot-rescue"])
def test_all_pin_tests_accept_staged_schedulers(pin, package):
    check, _, _, _ = pin
    check((ROOT / "docs" / package / "scheduler.py.patched").read_bytes())


def test_all_pin_tests_reject_unknown_scheduler(pin):
    check, attr, _, _ = pin
    with pytest.raises(AssertionError) as e:
        check(b"unknown scheduler contents for negative pin test\n")
    if attr == "LIVE_OPS":
        assert "['scheduler.py']" in str(e.value)


def test_keepalive_still_rejects_patched_scheduler_content_in_other_files(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "keepalive_other_pins", ROOT / "tests/test_scheduler_keepalive.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    patched = (ROOT / "docs/hardgate-repeat-watch/scheduler.py.patched").read_bytes()
    (tmp_path / "scheduler.py").write_bytes(patched)
    (tmp_path / "watchdog.py").write_bytes(patched)
    original = mod._sums()
    monkeypatch.setattr(mod, "_sums", lambda: {
        "scheduler.py": original["scheduler.py"],
        "watchdog.py": original["watchdog.py"],
    })
    monkeypatch.setattr(mod, "LIVE_OPS", tmp_path)
    with pytest.raises(AssertionError, match=r"['watchdog.py']"):
        mod.test_orig_hashes_match_live_ops_or_report_drift()


def test_shared_helper_uses_only_exact_repo_relative_pattern(tmp_path, monkeypatch):
    from tests import _scheduler_pins as helper

    repo = tmp_path / "repo"
    external = tmp_path / "external"
    external.mkdir()
    monkeypatch.setattr(helper, "ROOT", repo)

    def put(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return hashlib.sha256(data).hexdigest()

    expected = put(repo / "docs/one/scheduler.py.patched", b"accepted")
    put(repo / "docs/scheduler.py.patched", b"too shallow")
    put(repo / "docs/one/nested/scheduler.py.patched", b"too deep")
    put(repo / "docs/one/watchdog.py.patched", b"other file")
    outside = put(external / "scheduler.py.patched", b"outside")
    (repo / "docs/linked").symlink_to(external, target_is_directory=True)
    (repo / "docs/linkfile").mkdir()
    (repo / "docs/linkfile/scheduler.py.patched").symlink_to(external / "scheduler.py.patched")
    put(external / "docs/cwd/scheduler.py.patched", b"cwd")
    monkeypatch.chdir(external)

    actual = helper.staged_scheduler_hashes()
    assert actual == {expected}
    assert outside not in actual


def test_shared_helper_includes_committed_repository_versions():
    from tests._scheduler_pins import staged_scheduler_hashes
    assert {
        sha(ROOT / "docs/hardgate-repeat-watch/scheduler.py.patched"),
        sha(ROOT / "docs/eod-snapshot-rescue/scheduler.py.patched"),
    } <= staged_scheduler_hashes()
