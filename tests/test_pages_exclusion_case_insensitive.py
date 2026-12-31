
import subprocess
import sys
from pathlib import Path

from contextlib import contextmanager
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.request import urlopen

import pytest

@contextmanager
def serve(site):
    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), partial(QuietHandler, directory=str(site)))
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "guard_site_raw_data.py"


def test_exclusion_is_case_insensitive_and_check_detects_every_variant(tmp_path):
    excluded = [
        "staged.ORIG",
        "staged.Patch",
        "docs/a/b/c/scheduler.py.PaTcHeD",
        "DOCS/new/file.BAK",
        "SCRIPTS/new/run.LOG",
        "Core/agent_stack.py",
        "HOSTED/src/entry.py",
        "Collector/README.md",
        "MCP_SERVER/smoke/inspector_cli_transcript.txt",
        "license",
        "README.md",
        "Docs/EOD-Snapshot-Rescue/README.MD",
        "Roadmap/log.MD",
        "Scripts/Import_Scout_Availability.py",
    ]
    public = [
        "index.html", "llms.txt", "legal/LICENSE.txt", "LICENSE-DATA",
        "api/v1/gpu-prices.json", "api/v1/receipts.json",
        ".well-known/ai-catalog.json", "install/index.html", "SKILL.md",
        "data/deal_gotchas.json", "docs/SCOUT-DATA.md",
        "Core-public/index.html", "mcp/README.md", "examples/core/README.md",
    ]
    for rel in excluded + public:
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("{}")

    def run(*args):
        return subprocess.run([sys.executable, str(SCRIPT), *args, str(tmp_path)],
                              capture_output=True, text=True)

    before = run("--check")
    assert before.returncode == 1
    for rel in excluded:
        assert rel + " (internal file published)" in before.stdout

    cleaned = run()
    assert cleaned.returncode == 0, cleaned.stdout + cleaned.stderr
    for rel in excluded:
        assert not (tmp_path / rel).exists(), rel
    assert not (tmp_path / "Core").exists()
    for rel in public:
        assert (tmp_path / rel).read_text() == "{}", rel
    assert run("--check").returncode == 0

    p = tmp_path / "CoRe" / "returned.py"
    p.parent.mkdir()
    p.write_text("source")
    assert run("--check").returncode == 1


@pytest.mark.parametrize("name", ["README.md", "readme.md", "ReadMe.MD"])
def test_root_readme_is_excluded_and_check_fails_if_it_returns(tmp_path, name):
    site = tmp_path / "site"
    site.mkdir()
    kept = {
        "mcp/README.md": b"mcp readme",
        "examples/core/README.md": b"example readme",
        "README-extra.md": b"other document",
    }
    for rel, data in kept.items():
        p = site / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    root_readme = (ROOT / "README.md").read_bytes()
    (site / name).write_bytes(root_readme)

    def run(*args):
        return subprocess.run([sys.executable, str(SCRIPT), *args, str(site)],
                              capture_output=True, text=True)

    before = run("--check")
    assert before.returncode == 1
    assert name + " (internal file published)" in before.stdout
    assert (site / name).read_bytes() == root_readme

    cleaned = run()
    assert cleaned.returncode == 0, cleaned.stdout + cleaned.stderr
    assert not (site / name).exists()
    for rel, data in kept.items():
        assert (site / rel).read_bytes() == data, rel
    assert run("--check").returncode == 0

    with serve(site) as base:
        with pytest.raises(HTTPError) as err:
            urlopen(base + "/" + name, timeout=10)
        assert err.value.code == 404
        with urlopen(base + "/mcp/README.md", timeout=10) as response:
            assert response.status == 200
            assert response.read() == kept["mcp/README.md"]

    (site / name).write_bytes(root_readme)
    returned = run("--check")
    assert returned.returncode == 1
    assert name + " (internal file published)" in returned.stdout
    assert (ROOT / "README.md").read_bytes() == root_readme


def test_contract_links_to_readme_on_github():
    text = (ROOT / "docs" / "CONTRACT.md").read_text(encoding="utf-8")
    assert "[README](https://github.com/connormatthewdouglas/agent-work-stack-deals#readme)" in text
    assert "](../README.md)" not in text
