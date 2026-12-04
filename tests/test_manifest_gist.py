"""tools.manifest.json must not point at the retired gist."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_tools_manifest_has_no_gist_github_links():
    text = (ROOT / "mcp" / "tools.manifest.json").read_text(encoding="utf-8")
    assert "gist.github.com" not in text
    assert "gist.githubusercontent.com" not in text
