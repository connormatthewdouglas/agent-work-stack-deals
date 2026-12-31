import os
import re
import tempfile
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlsplit


ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "guard_site_raw_data.py"
sys.path.insert(0, str(ROOT / "scripts"))
import guard_site_raw_data as guard


def run(site, *args):
    return subprocess.run([sys.executable, str(SCRIPT), *args, str(site)], capture_output=True, text=True)


def put(site, rel, data=b"test content"):
    p = site / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


STAGED = [
    "docs/eod-snapshot-rescue/scheduler.py.orig",
    "docs/eod-snapshot-rescue/scheduler.py.patched",
    "docs/eod-snapshot-rescue/scheduler.py.patch",
]

REPO_WIDE_ARTIFACTS = [
    prefix + suffix
    for prefix in (
        "staged",
        "docs/hardgate-repeat-watch/scheduler.py",
        "docs/a/b/c/scheduler.py",
        "examples/one/two/snapshot.sh",
        "api/v1/staged.json",
    )
    for suffix in (".orig", ".patched", ".patch")
]

FUTURE_ARTIFACTS = [
    f"{root}/{name}{suffix}"
    for root in ("docs", "docs/new-ops", "docs/new-ops/nested", "scripts", "scripts/nested")
    for suffix in (".orig", ".patched", ".patch", ".bak", ".log")
    for name in ("example.py",)
]

OTHER_INTERNAL = [
    "docs/eod-snapshot-rescue/README.md",
    "docs/eod-snapshot-rescue/eod-snapshot-rescue.sh",
    "docs/gate-failed-snapshots/README.md",
    "docs/observation-preservation/README.md",
    "docs/scheduler-keepalive/scheduler_keepalive.py",
    "docs/scout-multi-refresh/README.md",
    "docs/scout-scheduler/README.md",
    "docs/vendor-isolation/CLASSIFICATION.md",
    "docs/BACKUP.md",
    "docs/RELEASE-0.3.33.md",
    "docs/RELEASE-GATE-T41-21-24.md",
    "roadmap/LOG.md",
    "hosted/demand-storage-design.md",
    "cron-dispatch/README.md",
    "cron-dispatch/worker.js",
    "cron-dispatch/wrangler.toml",
    "scripts/append_private_availability_history.py",
    "scripts/backup_price_history.py",
    "scripts/check_publication_monitor.py",
    "scripts/click_report.py",
    "scripts/dispatch_deploy_after_push.sh",
    "scripts/pipeline_issue.sh",
    "scripts/push_scout_snapshot.sh",
    "scripts/quarantine_gate_failed_observations.py",
    "scripts/quarantine_gate_failed_snapshots.py",
    "scripts/rebase_push_main.sh",
    "scripts/rescue_eod_quarantined_snapshot.py",
    "scripts/restore_price_history.py",
    "scripts/restore_quarantined_snapshots.py",
    "scripts/stage_vendor_observations.py",
]

PUBLIC = [
    "index.html",
    "404.html",
    "_headers",
    "llms.txt",
    "robots.txt",
    "sitemap.xml",
    "openapi.json",
    "agent.json",
    "deals.json",
    "schema.json",
    "query_deals.py",
    "SKILL.md",
    "SKILL.html",
    "api/index.html",
    "api/v1/gpu-prices.json",
    "api/v1/deals.json",
    "api/v1/receipts.json",
    "data/deal_gotchas.json",
    "data/snapshots/index.json",
    ".well-known/ai-catalog.json",
    "install/index.html",
    "quickstart/index.html",
    "receipts/index.html",
    "mcp/server-card.json",
    "skills/lantern-works-deals/SKILL.md",
    "plugins/lantern-works-deals/skills/lantern-works-deals/SKILL.md",
    "legal/LICENSE.txt",
    "demos/demo.py",
    "docs/watch-gpu-prices/index.html",
    "docs/CONTRACT.md",
    "docs/INTEGRATING.md",
    "docs/GPU-PRICES-FIELDS.md",
    "docs/GPU-INDEX-METHODOLOGY.md",
    "docs/MEASUREMENT.md",
    "docs/REPORT-WRONG-PRICE.md",
    "docs/SCOUT-DATA.md",
    "docs/demo/demo.py",
    "docs/assets/demo.gif",
    "scripts/generate_seo_pages.py",
]


def tracked():
    out = subprocess.check_output(["git", "-C", str(ROOT), "ls-files", "-z"])
    return [p for p in out.decode().split("\0") if p]


def test_staged_scheduler_copies_remain_in_git_but_leave_site_output(tmp_path):
    files = tracked()
    staged_suffixes = [
        p for p in files
        if p.startswith("docs/") and p.endswith((".orig", ".patched", ".patch"))
    ]
    assert set(STAGED) <= set(staged_suffixes)
    excluded = sorted(set(staged_suffixes + REPO_WIDE_ARTIFACTS + FUTURE_ARTIFACTS + OTHER_INTERNAL + [p for p in files if guard.is_internal(p)]))
    for rel in excluded:
        assert guard.is_internal(rel), rel
        source = ROOT / rel
        put(tmp_path, rel, source.read_bytes() if source.is_file() else b"internal")
    kept_public = []
    for rel in PUBLIC:
        assert not guard.is_internal(rel), rel
        # Public JSON is validated by the existing raw-data guard; use neutral content.
        data = b"null" if rel.endswith(".json") else b"public"
        if rel.startswith("data/"):
            data = b"{}"
        put(tmp_path, rel, data)
        kept_public.append((rel, data))

    before = run(tmp_path, "--check")
    assert before.returncode == 1
    for rel in excluded:
        assert rel + " (internal file published)" in before.stdout
        assert (tmp_path / rel).exists(), "check mode must not change the output"

    cleaned = run(tmp_path)
    assert cleaned.returncode == 0, cleaned.stdout + cleaned.stderr
    assert not [rel for rel in excluded if (tmp_path / rel).exists()]
    for rel, data in kept_public:
        if rel.startswith("data/"):
            assert (tmp_path / rel).exists()
        else:
            assert (tmp_path / rel).read_bytes() == data
    for rel in STAGED + staged_suffixes:
        assert (ROOT / rel).is_file()

    after = run(tmp_path, "--check")
    assert after.returncode == 0, after.stdout + after.stderr

    put(tmp_path, STAGED[0])
    assert run(tmp_path, "--check").returncode == 1


def test_all_tracked_public_api_install_and_skill_files_are_kept():
    for rel in tracked():
        p = Path(rel)
        top = rel.split("/")[0]
        if (
            top in {"api", ".well-known", "install", "quickstart", "skills", "plugins", "legal", "demos", "examples"}
            or p.name in {"SKILL.md", "openapi.json", "llms.txt"}
            or (top not in {"docs"} and p.suffix == ".html")
        ):
            assert not guard.is_internal(rel), rel
    assert not guard.is_internal("docs/eod-snapshot-rescue-public/index.html")
    assert not guard.is_internal("api/v1/example.patch.json")
    assert not guard.is_internal("docs/a/b/c/public.md")


def test_public_pages_do_not_link_to_excluded_files():
    attr = re.compile(r"""(?:href|src)\s*=\s*["']([^"']+)["']""", re.I)
    absolute = re.compile(r"""https?://(?:www\.)?thelanternworks\.com(/[^\s)"'<>\]]*)""")
    broken = []
    for rel in tracked():
        if guard.is_internal(rel):
            continue
        is_html = rel.endswith(".html")
        if not (is_html or rel in {"llms.txt", "sitemap.xml", "robots.txt", "openapi.json", "agent.json"}):
            continue
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        urls = ["https://thelanternworks.com" + m for m in absolute.findall(text)]
        if is_html:
            urls += attr.findall(text)
        for url in urls:
            sp = urlsplit(url)
            if sp.scheme or sp.netloc:
                if sp.netloc.lower() not in {"thelanternworks.com", "www.thelanternworks.com"}:
                    continue
            path = unquote(sp.path)
            if not path:
                continue
            target = path.lstrip("/") if path.startswith("/") else os.path.join(os.path.dirname(rel), path)
            target = os.path.normpath(target).replace(os.sep, "/")
            if guard.is_internal(target) or guard.is_internal(target + "/"):
                broken.append((rel, url))
    assert not broken, broken


def test_filtering_refuses_to_remove_internal_files_from_source_checkout():
    source = ROOT / STAGED[0]
    original = source.read_bytes()
    # A copy of the guard in a temporary source repository proves the refusal
    # without risking the real checkout.
    with tempfile.TemporaryDirectory() as d:
        fake = Path(d)
        for name in ("guard_site_raw_data.py", "publish_snapshots.py"):
            put(fake, "scripts/" + name, (ROOT / "scripts" / name).read_bytes())
        target = put(fake, STAGED[0], original)
        result = subprocess.run(
            [sys.executable, str(fake / "scripts" / SCRIPT.name), str(fake)],
            capture_output=True, text=True,
        )
        assert result.returncode != 0
        assert "Refusing to filter the source repository" in result.stderr
        assert target.read_bytes() == original


def test_legacy_deploy_workflow_uses_the_same_preupload_filter():
    workflow = (ROOT / ".github/workflows/validate-and-deploy.yml").read_text(encoding="utf-8")
    assert "python3 scripts/guard_site_raw_data.py _site && python3 scripts/guard_site_raw_data.py --check _site" in workflow
