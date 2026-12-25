"""REPO_LINKS flag (core/repo_links.py): with 'self' no generated page links to the hidden GitHub repo, every
self-hosted target is published, and 'github' restores the original URLs."""
import importlib
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import repo_links as rl  # noqa: E402

GH_URL = re.compile(r"https://(?:github\.com|raw\.githubusercontent\.com)/connormatthewdouglas/agent-work-stack-deals[^\"\'<>\s)`]*")
# Full or truncated gist id (e.g. ab5c3a8\u2026), optional scheme, either gist host.
GIST_URL = re.compile(
    r"(?:https?://)?(?:gist\.github\.com|gist\.githubusercontent\.com)/"
    r"[^\s\x22\x27<>)`]*ab5c3a8(?:[0-9a-f]*|\u2026|\.\.\.)?",
    re.I,
)
CHANGELOG_HANDLE = re.compile(r"connormatthewdouglas", re.I)
# Repo-install commands that 404 while the repo is hidden. Registry metadata (lhm.plugin.json, server.json) is out of scope.
REPO_CMD = re.compile(
    r"git clone\s+https://github\.com/connormatthewdouglas/agent-work-stack-deals"
    r"|/plugin marketplace add connormatthewdouglas/agent-work-stack-deals"
    r"|npx skills add connormatthewdouglas/agent-work-stack-deals"
)
GENERATED = [p for pat in ("*/index.html", "index.html", "*/*/index.html", "*/*/*/index.html", "agent.json", "api/v1/*.json", "llms.txt")
             for p in ROOT.glob(pat)]


@pytest.fixture
def mode(monkeypatch):
    def set_(m):
        monkeypatch.setenv("LW_REPO_LINKS", m)
    return set_


def _repo_url_hits(p):
    return GH_URL.findall(p.read_text(encoding="utf-8"))


def _configured_mode() -> str:
    return json.loads((ROOT / "site_config.json").read_text())["REPO_LINKS"]


def test_flag_is_github_in_repo_config():
    # 2026-12-24: REPO_LINKS flipped to "github" (approved). Committed-output checks below follow this value.
    assert _configured_mode() == "github"


def test_self_mode_no_github_repo_links_in_generated_output():
    assert GENERATED
    if _configured_mode() == "github":
        # github mode: repo links are expected; every GitHub repo URL must be the public repository itself.
        hits = [u for p in GENERATED for u in _repo_url_hits(p)]
        assert hits, "github mode should link the public repository"
        # Only the exact public repository URL prefix is exempt; anything after it is still checked.
        assert all(
            (u.startswith(rl.RAW + "/") and ".." not in u and "?" not in u and "#" not in u
             and not CHANGELOG_HANDLE.search(u[len(rl.RAW):]))
            or (not u.startswith(rl.RAW + "/") and not CHANGELOG_HANDLE.search(rl.strip_public_repo_urls(u)))
            for u in hits)
        return
    bad = {str(p.relative_to(ROOT)): _repo_url_hits(p) for p in GENERATED if _repo_url_hits(p)}
    assert not bad, bad


def test_no_dead_gist_links_in_generated_output():
    # Always scans the committed output, in self mode and in github mode alike: the retired gist
    # must not appear anywhere (0 gist.github.com / gist.githubusercontent.com URLs).
    # Pages, served feeds, the MCP manifest, docs that named the old gist, and changelog source/output.
    paths = list(GENERATED) + [
        ROOT / "mcp" / "tools.manifest.json",
        ROOT / "deals.json",
        ROOT / "README.md",
        ROOT / "USAGE.md",
        ROOT / "CHANGELOG.md",
        *sorted((ROOT / "changelog").rglob("*")),
    ]
    bad = {}
    for p in paths:
        if not p.is_file():
            continue
        hits = GIST_URL.findall(p.read_text(encoding="utf-8"))
        if hits:
            bad[str(p.relative_to(ROOT))] = hits
    assert not bad, bad


def test_public_changelog_has_no_github_handle():
    # Frosty: keep the GitHub handle off public Lantern Works changelog pages (and their source).
    paths = [ROOT / "CHANGELOG.md", *sorted((ROOT / "changelog").rglob("*"))]
    bad = {}
    for p in paths:
        if not p.is_file():
            continue
        # The approved public repository URL (header "Star on GitHub" link) is exempt; any other handle is not.
        hits = CHANGELOG_HANDLE.findall(rl.strip_public_repo_urls(p.read_text(encoding="utf-8")))
        if hits:
            bad[str(p.relative_to(ROOT))] = hits
    assert not bad, bad


def test_gist_url_helpers_never_return_the_retired_gist(mode):
    # The gist is retired in both modes; helpers point at the canonical site URLs instead.
    for m in ("github", "self"):
        mode(m)
        assert rl.gist_raw_url() is None and rl.gist_page_url() is None
        assert rl.query_deals_url() == f"{rl.BASE}/query_deals.py"


def test_self_mode_no_hidden_repo_commands():
    bad = {}
    for p in GENERATED:
        found = REPO_CMD.findall(p.read_text(encoding="utf-8"))
        if found:
            bad[str(p.relative_to(ROOT))] = found
    if _configured_mode() == "github":
        # Repo is public in github mode: install commands may name only the exact public repository
        # (its URL, e.g. the git clone fallback, or the bare slug on /install/). Any other slug fails.
        slug = re.compile(r"connormatthewdouglas/agent-work-stack-deals(?![A-Za-z0-9._-])")
        for rel, found in bad.items():
            for cmd in found:
                assert slug.search(cmd), (rel, cmd)
                rest = rl.strip_public_repo_urls(slug.sub("", cmd))
                assert "connormatthewdouglas" not in rest.lower(), (rel, cmd)
        install = ROOT / "install" / "index.html"
        if install.is_file():
            # Any other handle on /install/ must be the approved public repository URL or the
            # pre-existing MCP Registry id (io.github.connormatthewdouglas/...), nothing else.
            text = install.read_text(encoding="utf-8")
            rest = rl.strip_public_repo_urls(slug.sub("", text)).replace(
                "io.github.connormatthewdouglas/lantern-works-deals", "")
            assert "connormatthewdouglas" not in rest.lower()
        return
    assert not bad, bad


def test_self_hosted_link_targets_are_published():
    seen = set()
    for p in GENERATED:
        for u in re.findall(r"https://thelanternworks\.com(/(?:legal|demos|examples)/[^\"'<>\s)`#?]+|/query_deals\.py|/SKILL\.md)", p.read_text(encoding="utf-8")):
            seen.add(u)
            assert (ROOT / u.lstrip("/")).is_file(), f"{p.name} links {u} but it is not published"
    for u in ("/legal/PRIVACY.txt", "/legal/LICENSE.txt", "/legal/LICENSE-DATA.txt", "/legal/REPORT-WRONG-PRICE.txt"):
        assert (ROOT / u.lstrip("/")).is_file(), f"{u} is not published"
    if _configured_mode() == "self":
        assert {"/legal/PRIVACY.txt", "/legal/LICENSE.txt", "/legal/LICENSE-DATA.txt", "/legal/REPORT-WRONG-PRICE.txt"} <= seen
        assert any(u.startswith("/demos/") for u in seen)


def test_published_copies_match_repo_sources():
    sys.path.insert(0, str(ROOT / "scripts"))
    sf = importlib.import_module("selfhost_files")
    for table, d in ((rl.LEGAL, "legal"), (rl.DEMOS, "demos")):
        for src, name in table.items():
            copy, orig = (ROOT / d / name).read_bytes(), (ROOT / src).read_bytes()
            want = sf._render(src, orig.decode()).encode() if d == "legal" else orig
            assert copy == want, f"{d}/{name} is stale: regenerate"
    assert b"Connor" not in b"".join((ROOT / "legal" / n).read_bytes() for n in rl.LEGAL.values())


def test_github_mode_restores_original_links(mode):
    mode("github")
    assert rl.file_url("LICENSE") == f"{rl.GITHUB}/blob/main/LICENSE"
    assert rl.file_url("docs/REPORT-WRONG-PRICE.md") == f"{rl.GITHUB}/blob/main/docs/REPORT-WRONG-PRICE.md"
    assert rl.file_url("examples/open-webui") == f"{rl.GITHUB}/tree/main/examples/open-webui"
    assert rl.file_url("examples/first_quote.py", "raw") == f"{rl.RAW}/examples/first_quote.py"
    assert rl.issue_url("template=wrong-price.yml") == f"{rl.GITHUB}/issues/new?template=wrong-price.yml"
    assert rl.issues_url() == f"{rl.GITHUB}/issues" and rl.root_url() == rl.GITHUB
    assert "GitHub issue form" in rl.issue_form_html() and rl.sep_root_link("Source code").endswith("Source code</a>")
    txt = f"x {rl.GITHUB}/blob/main/PRIVACY.md y"
    assert rl.rewrite(txt) == txt
    assert rl.snapshot_url("2026-11-29") == f"{rl.RAW}/data/gpu_pricing/snapshots/2026-11-29.json"
    assert "github.com/connormatthewdouglas/agent-work-stack-deals/tree/main/hosted" in rl.stats_source_html()


def test_self_mode_resolves_to_site(mode):
    mode("self")
    assert rl.file_url("PRIVACY.md") == "https://thelanternworks.com/legal/PRIVACY.txt"
    assert rl.file_url("examples/open-webui") == "https://thelanternworks.com/examples/open-webui/README.md"
    assert rl.file_url("examples/first_quote.py", "raw") == "https://thelanternworks.com/demos/first_quote.py"
    assert rl.root_url() is None and rl.root_link("x") == "x" and rl.sep_root_link("x") == "" and rl.issue_form_html() == ""
    assert rl.issue_url("template=wrong-price.yml") == "https://thelanternworks.com/report-price/"
    assert rl.rewrite(f"see {rl.GITHUB}/blob/main/PRIVACY.md.") == "see https://thelanternworks.com/legal/PRIVACY.txt."
    with pytest.raises(KeyError):
        rl.file_url("no/such/file.md")
    assert rl.snapshot_url("2026-11-29") == "https://thelanternworks.com/data/snapshots/2026-11-29.json"
    assert rl.stats_source_html() == ""


def test_bad_flag_value_rejected(mode):
    mode("bogus")
    with pytest.raises(ValueError):
        rl.mode()


def test_selfhost_files_published_in_github_mode(mode, tmp_path):
    # Copies stay published in github mode: historical changelog entries and the PyPI readme link
    # https://thelanternworks.com/legal/PRIVACY.txt directly. Stale files are still cleared each build.
    sys.path.insert(0, str(ROOT / "scripts"))
    sf = importlib.import_module("selfhost_files")
    for table, d in ((rl.LEGAL, "legal"), (rl.DEMOS, "demos")):
        (tmp_path / d).mkdir()
        (tmp_path / d / "stale.txt").write_text("x")
        for src in table:
            dst = tmp_path / src
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes((ROOT / src).read_bytes())
    g = type("G", (), {"ROOT": tmp_path})
    mode("github")
    out = sf.write_all(g)
    assert out and (tmp_path / "legal" / "PRIVACY.txt").is_file()
    assert not (tmp_path / "legal" / "stale.txt").exists() and not (tmp_path / "demos" / "stale.txt").exists()
    mode("self")
    assert sorted(sf.write_all(g)) == sorted(out)

GH_LINK = re.compile(r"https?://(?:www\.)?(?:github\.com|raw\.githubusercontent\.com)/")


def test_wheel_defaults_to_self_when_site_config_absent(monkeypatch, tmp_path):
    monkeypatch.delenv("LW_REPO_LINKS", raising=False)
    monkeypatch.setattr(rl, "CONFIG", tmp_path / "no-such-site_config.json")
    assert rl.mode() == "self" and rl.is_self()
    assert rl.snapshot_url("2026-11-29") == "https://thelanternworks.com/data/snapshots/2026-11-29.json"
    assert rl.stats_source_html() == ""


def test_report_issue_follows_mode_at_lookup(mode):
    import core.data_license as dl
    mode("self")
    assert "issue_form" not in dl.REPORT_ISSUE and "GitHub issue form" not in dl.REPORT_ISSUE_NOTE
    mode("github")
    assert dl.REPORT_ISSUE["issue_form"].startswith(rl.GITHUB) and "GitHub issue form" in dl.REPORT_ISSUE_NOTE
    mode("self")
    assert "issue_form" not in dl.REPORT_ISSUE


def test_self_mode_snapshot_url_enabled_by_flag(mode, monkeypatch):
    mode("self")
    monkeypatch.setenv("LW_SNAPSHOTS_PUBLISHED", "1")
    assert rl.snapshot_url("2026-11-29") == "https://thelanternworks.com/data/snapshots/2026-11-29.json"
    assert rl.SNAPSHOT_SITE_PATH == "/data/snapshots/{date}.json"


def test_self_mode_snapshot_url_hidden_by_env(mode, monkeypatch):
    mode("self")
    monkeypatch.setenv("LW_SNAPSHOTS_PUBLISHED", "0")
    assert rl.snapshot_url("2026-11-29") is None
    assert rl.snapshots_published() is False


def test_hosted_stats_html_has_no_hidden_repo_links(mode):
    mode("self")
    html = _stats_html([])
    assert GH_LINK.search(html) is None
    assert "connormatthewdouglas/agent-work-stack-deals" not in html
    mode("github")
    gh = _stats_html([])
    assert f"{rl.GITHUB}/tree/main/hosted" in gh


def test_pypi_readme_has_no_hidden_repo_links():
    text = (ROOT / "mcp_server/README.md").read_text(encoding="utf-8")
    # 0.6.9: the repository is public and the PyPI description links it as the source.
    # Only the exact public repository URL is allowed; every other GitHub/raw link is still rejected.
    assert GH_LINK.search(rl.strip_public_repo_urls(text)) is None
    assert "git clone" not in text
    # registry id io.github.connormatthewdouglas/... is not a repo URL
    assert "https://thelanternworks.com/legal/PRIVACY.txt" in text


def _stats_html(rows):
    """Run hosted/src/entry.py:_stats_html without importing the Worker entrypoint."""
    src = (ROOT / "hosted/src/entry.py").read_text(encoding="utf-8")
    start = src.index("def _stats_html")
    end = src.index("\nclass Default")
    ns = {}
    exec(src[start:end], ns)  # function body only; no Worker imports
    return ns["_stats_html"](rows)
