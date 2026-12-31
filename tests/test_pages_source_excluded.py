
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import guard_site_raw_data as guard

SCRIPT = ROOT / "scripts" / "guard_site_raw_data.py"
SOURCE_DIRS = ("core", "hosted", "collector", "mcp_server")


def put(root, rel, data=b"content"):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def run(site, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *args, str(site)], capture_output=True, text=True)


def test_source_directories_and_root_license_are_removed_only_from_site(tmp_path):
    tracked = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"]).decode().split("\0")
    excluded = ["LICENSE", "README.md"] + [f"{d}/future/nested/file.txt" for d in SOURCE_DIRS]
    for d in SOURCE_DIRS:
        actual = [p for p in tracked if p.startswith(d + "/")]
        assert actual, d
        excluded.extend(actual)
    assert "LICENSE" in tracked
    assert "README.md" in tracked

    public = [
        "index.html", "404.html", "_headers", "llms.txt", "robots.txt", "sitemap.xml",
        "LICENSE-DATA", "PRIVACY.md", "mcp/README.md", "SKILL.md", "SKILL.html",
        "legal/LICENSE.txt", "legal/LICENSE-DATA.txt", "legal/PRIVACY.txt",
        "api/v1/gpu-prices.json", "api/v1/deals.json", "api/v1/receipts.json",
        "deals.json", "openapi.json", ".well-known/ai-catalog.json",
        "data/deal_gotchas.json", "install/index.html",
        "skills/lantern-works-deals/SKILL.md", "mcp/server-card.json",
        "query_deals.py", "docs/watch-gpu-prices/index.html",
        "examples/core/README.md", "core-public/index.html",
    ]
    for rel in excluded:
        assert guard.is_internal(rel), rel
        source = ROOT / rel
        put(tmp_path, rel, source.read_bytes() if source.is_file() else b"source")
    for rel in public:
        assert not guard.is_internal(rel), rel
        put(tmp_path, rel, b"{}")

    before = run(tmp_path, "--check")
    assert before.returncode == 1
    for rel in excluded:
        assert rel + " (internal file published)" in before.stdout
        assert (tmp_path / rel).is_file()

    cleaned = run(tmp_path)
    assert cleaned.returncode == 0, cleaned.stdout + cleaned.stderr
    for d in SOURCE_DIRS:
        assert not (tmp_path / d).exists(), d
    assert not (tmp_path / "LICENSE").exists()
    for rel in public:
        assert (tmp_path / rel).read_bytes() == b"{}", rel

    assert not (tmp_path / "README.md").exists()
    for rel in ["LICENSE", "README.md"] + ["hosted/deploy.sh", "collector/README.md", "mcp_server/README.md"] + ["core/__init__.py"]:
        assert (ROOT / rel).is_file(), rel
    assert run(tmp_path, "--check").returncode == 0

    # Each independent category must fail the check if it reappears.
    for rel in ["LICENSE", "README.md"] + [d + "/__future__.py" for d in SOURCE_DIRS]:
        p = put(tmp_path, rel)
        result = run(tmp_path, "--check")
        assert result.returncode == 1, rel
        assert rel + " (internal file published)" in result.stdout
        p.unlink()


def test_privacy_links_to_public_repository_source():
    expected = "https://github.com/connormatthewdouglas/agent-work-stack-deals/tree/main/collector"
    for rel in ("PRIVACY.md", "legal/PRIVACY.txt"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "(" + expected + ")" in text
        assert "](collector/)" not in text
