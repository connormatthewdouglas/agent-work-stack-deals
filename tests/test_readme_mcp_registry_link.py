"""README MCP Registry badge points at the current com.thelanternworks listing (2026-12-24)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NEW_ID = "com.thelanternworks/lantern-works-deals"
OLD_ID = "io.github.connormatthewdouglas/lantern-works-deals"


def _badge() -> str:
    text = (ROOT / "README.md").read_text(encoding="utf-8")
    m = re.findall(r"\[!\[MCP Registry\]\([^)]*\)\]\([^)]*\)", text)
    assert len(m) == 1, m
    return m[0]


def _badge_image() -> str:
    m = re.findall(r"\[!\[MCP Registry\]\(([^)]*)\)\]", _badge())
    assert len(m) == 1, m
    return m[0]


def test_readme_mcp_registry_badge_uses_current_listing():
    badge = _badge()
    assert NEW_ID.replace("/", "%2F") in badge
    assert "registry.modelcontextprotocol.io/v0/servers/com.thelanternworks%2Flantern-works-deals/versions/latest" in badge


def test_readme_mcp_registry_badge_drops_old_listing():
    badge = _badge()
    assert OLD_ID not in badge
    assert OLD_ID.replace("/", "%2F") not in badge
    assert "servers?search=" not in badge


def test_readme_mcp_registry_badge_image_shows_current_listing():
    image = _badge_image()
    assert image.startswith("https://img.shields.io/badge/")
    assert "MCP_Registry-com.thelanternworks%2Flantern--works--deals" in image
    assert "io.github" not in image
