"""PyPI 0.6.9 metadata: version bump and public GitHub source link.

Offline checks only: pyproject.toml, the PyPI long description (mcp_server/README.md),
the runtime package version, and the metadata of a locally built wheel and sdist.
"""
import email
import os
import subprocess
import sys
import tarfile
import tomllib
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_URL = "https://github.com/connormatthewdouglas/agent-work-stack-deals"
VERSION = "0.6.10"
STALE = "The GitHub repository is not public"


def _pyproject():
    return tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def test_pyproject_version_and_source_url():
    project = _pyproject()["project"]
    assert project["version"] == VERSION
    assert project["urls"]["Source"] == SOURCE_URL
    assert project["readme"] == "mcp_server/README.md"


def test_pypi_readme_links_source_near_top_and_drops_stale_line():
    text = (ROOT / _pyproject()["project"]["readme"]).read_text(encoding="utf-8")
    lines = text.splitlines()
    assert STALE not in text
    hits = [i for i, line in enumerate(lines) if SOURCE_URL in line]
    assert hits, "PyPI description does not link the source repository"
    assert hits[0] < 10, f"source link is not near the top (line {hits[0] + 1})"
    assert f"(v{VERSION}," in lines[0]


def test_runtime_version_matches_069():
    sys.path.insert(0, str(ROOT))
    from core.deals import VERSION as core_version
    from mcp_server import server

    assert core_version == VERSION
    assert server.__version__ == VERSION


def _metadata_fields(raw: bytes):
    msg = email.message_from_bytes(raw)
    return msg["Version"], msg.get_all("Project-URL") or []


def test_built_wheel_and_sdist_metadata_match_069(tmp_path):
    pytest.importorskip("setuptools")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LANTERN_", "LW_"))}
    proc = subprocess.run(
        [sys.executable, "-m", "build", "--no-isolation", "--outdir", str(tmp_path), str(ROOT)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=600,
    )
    if proc.returncode != 0 and "No module named build" in proc.stderr:
        pytest.skip("python -m build is not installed")
    assert proc.returncode == 0, proc.stdout + proc.stderr

    wheels = list(tmp_path.glob("lantern_works_deals_mcp-0.6.10-*.whl"))
    sdists = list(tmp_path.glob("lantern_works_deals_mcp-0.6.10.tar.gz"))
    assert len(wheels) == 1 and len(sdists) == 1, sorted(p.name for p in tmp_path.iterdir())

    with zipfile.ZipFile(wheels[0]) as zf:
        meta_name = next(n for n in zf.namelist() if n.endswith(".dist-info/METADATA"))
        wheel_version, wheel_urls = _metadata_fields(zf.read(meta_name))
        wheel_desc = zf.read(meta_name).decode("utf-8")
    with tarfile.open(sdists[0]) as tf:
        member = next(m for m in tf.getmembers() if m.name.endswith("/PKG-INFO") and m.name.count("/") == 1)
        sdist_raw = tf.extractfile(member).read()
    sdist_version, sdist_urls = _metadata_fields(sdist_raw)

    for version, urls in ((wheel_version, wheel_urls), (sdist_version, sdist_urls)):
        assert version == VERSION
        assert f"Source, {SOURCE_URL}" in urls
    for desc in (wheel_desc, sdist_raw.decode("utf-8")):
        assert SOURCE_URL in desc
        assert STALE not in desc
