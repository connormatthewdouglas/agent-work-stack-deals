"""P111: the changelog records when provider_partial_outages first fired on live data."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TIMESTAMP = "2026-12-15T15:45:13Z"


def _unreleased_section(md: str) -> str:
    start = md.index("## Unreleased (site)")
    end = md.index("\n## ", start + 1)
    return md[start:end]


def test_changelog_md_has_first_fired_marker():
    md = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    section = _unreleased_section(md)
    lines = [ln for ln in section.splitlines() if "first fired" in ln and TIMESTAMP in ln]
    assert lines, "first-fired marker with 2026-12-15T15:45:13Z missing from Unreleased (site)"
    line = lines[0]
    assert "provider_partial_outages" in line
    assert "2026-12-14" in line
    assert "first_fired" in line
    assert "10:45 AM ET" in line


def test_generated_changelog_page_has_first_fired_marker():
    html = (ROOT / "changelog" / "index.html").read_text(encoding="utf-8")
    assert TIMESTAMP in html
    assert "first fired" in html
    assert "<strong>first fired</strong>" in html
    assert "first_fired" in html


def test_unreleased_bullets_have_no_new_blank_lines_around_marker():
    md = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    lines = _unreleased_section(md).splitlines()
    idx = next(i for i, ln in enumerate(lines) if "first fired" in ln and TIMESTAMP in ln)
    assert lines[idx - 1].strip() != ""
    assert lines[idx + 1].strip() != ""
