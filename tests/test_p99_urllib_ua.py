"""P99: docs tell plain Python urllib to set a User-Agent (Cloudflare 403 / error code 1010)."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = 'urllib.request.Request(url, headers={"User-Agent": "my-agent/1.0"})'


def _assert_note(text: str, label: str) -> None:
    assert "User-Agent" in text, label
    assert "1010" in text, label
    assert "403" in text, label
    assert "Python-urllib" in text or "python-urllib" in text.lower(), label
    assert EXAMPLE in text or EXAMPLE.replace('"', "&quot;") in text, label
    assert "Frosty" not in text


def test_p99_urllib_user_agent_note_in_docs():
    for rel in ("llms.txt", "USAGE.md", "api/index.html", "for-agents/index.html"):
        _assert_note((ROOT / rel).read_text(encoding="utf-8"), rel)
