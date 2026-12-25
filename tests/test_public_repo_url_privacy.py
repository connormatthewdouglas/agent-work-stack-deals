"""Owner-name privacy checks exempt only the public repository URL (REPO_LINKS=github, approved 2026-12-24).

Arbitrary personal names, the bare handle, the owner profile, other repositories and look-alike
repository names stay blocked. Only the exact repository URL prefix is exempt: anything appended after
it (a name segment, a query string carrying the handle, a ../ traversal) is still checked."""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from core import repo_links as rl  # noqa: E402
import relaunch_pages  # noqa: E402
import vendor_sample_reports as vsr  # noqa: E402

REPO = "https://github.com/connormatthewdouglas/agent-work-stack-deals"

ALLOWED = [
    REPO,
    REPO + "/",
    REPO + ".git",
    REPO + "/blob/main/LICENSE",
    REPO + "/tree/main/examples/crewai-cheapest-gpu",
    REPO + "/issues/new?template=wrong-price.yml",
    REPO + "/commit/2c99e17911",
    f'<a class="gh-star" href="{REPO}" rel="noopener">Star on GitHub</a>',
    f"git clone {REPO}.git",
]

REJECTED = [
    "Connor",
    "Douglas",
    "Frosty",
    "connormatthewdouglas",
    "github.com/connormatthewdouglas",
    "https://github.com/connormatthewdouglas",
    "https://github.com/connormatthewdouglas/other-repo",
    "https://github.com/connormatthewdouglas/agent-work-stack-deals-evil",
    "https://github.com/connormatthewdouglas/agent-work-stack-dealsx",
    "https://gist.github.com/connormatthewdouglas/ab5c3a8dceaf396d8f0c631913433a5e",
    REPO + "/Frosty",
    REPO + "/issues/new?q=connormatthewdouglas",
    REPO + "/../../connormatthewdouglas",
    REPO + " Connor",
    "Douglas " + REPO + "/blob/main/LICENSE connormatthewdouglas",
]


def _leaks(text: str) -> bool:
    return bool(relaunch_pages.PERSONAL_RE.search(rl.strip_public_repo_urls(text)))


def test_strip_removes_only_the_public_repo_url():
    for text in ALLOWED:
        assert "connormatthew" not in rl.strip_public_repo_urls(text).lower(), text
    for text in ("connormatthewdouglas", "https://github.com/connormatthewdouglas",
                 "https://github.com/connormatthewdouglas/other-repo",
                 "https://github.com/connormatthewdouglas/agent-work-stack-deals-evil"):
        assert rl.strip_public_repo_urls(text) == text


@pytest.mark.parametrize("text", ALLOWED)
def test_public_repo_url_is_allowed(text):
    assert not _leaks(text), text
    vsr._assert_clean(text, "allowed")


@pytest.mark.parametrize("text", REJECTED)
def test_personal_names_and_other_handles_are_still_rejected(text):
    assert _leaks(text), text
    with pytest.raises(SystemExit):
        vsr._assert_clean(text, "rejected")


def test_strip_removes_only_the_exact_prefix_and_keeps_the_tail():
    assert rl.strip_public_repo_urls(REPO + "/blob/main/README.md") == "/blob/main/README.md"
    assert rl.strip_public_repo_urls(REPO + "/Frosty") == "/Frosty"
    assert rl.strip_public_repo_urls(REPO + "/issues/new?q=connormatthewdouglas") == "/issues/new?q=connormatthewdouglas"
    assert rl.strip_public_repo_urls(REPO + "/../../connormatthewdouglas") == "/../../connormatthewdouglas"
    assert rl.strip_public_repo_urls(REPO + "-evil") == REPO + "-evil"
