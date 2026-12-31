
import subprocess
import sys
from pathlib import Path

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
        "Docs/EOD-Snapshot-Rescue/README.MD",
        "Roadmap/log.MD",
        "Scripts/Import_Scout_Availability.py",
    ]
    public = [
        "index.html", "llms.txt", "legal/LICENSE.txt", "LICENSE-DATA",
        "api/v1/gpu-prices.json", "api/v1/receipts.json",
        ".well-known/ai-catalog.json", "install/index.html", "SKILL.md",
        "data/deal_gotchas.json", "docs/SCOUT-DATA.md",
        "Core-public/index.html", "README.md",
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
