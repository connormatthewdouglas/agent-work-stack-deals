"""Regenerate the site in a temp copy and diff it against the pages on disk.

Nothing in the source tree is written. The comparison is the current files, not git HEAD,
so a workflow that has already regenerated from this same feed still passes. On a clean
checkout those files are the committed pages. The clock is always the tree's own
feed_updated_at, not a leftover parent LW_AVAIL_NOW and not the wall clock. A parent
pin (import start, or a clock moved 24-72h forward) can sit on the other side of a
1h claim's 25-min build horizon and would otherwise fail a consistent tree.
A hand-edited page still fails.
"""
from __future__ import annotations

import json
import re
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Checkout noise and local secrets. The generator does not own these.
_SKIP_PARTS = {".git", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}


def _stamp(root: Path) -> str:
    # Always the tree's feed_updated_at. That stamp is the clock that must reproduce
    # the published rows (see _finalize_feed_updated_at). A parent LW_AVAIL_NOW is
    # ignored: the 2026-12-04 02:23 scout import left the start clock exported while
    # the committed feed had already advanced, and pages-match rebuilt at the earlier
    # clock and failed a consistent tree.
    feed = json.loads((root / "api" / "v1" / "gpu-prices.json").read_text(encoding="utf-8"))
    stamp = feed.get("feed_updated_at")
    if not stamp:
        raise SystemExit("gpu-prices.json has no feed_updated_at")
    return stamp


def _overlay(src: Path, dest: Path) -> None:
    """Make dest's files match src, leaving dest's .git (a worktree file) in place."""
    for path in src.rglob("*"):
        rel = path.relative_to(src)
        if _SKIP_PARTS.intersection(rel.parts):
            continue
        target = dest / rel
        if path.is_symlink() or path.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target, follow_symlinks=False)
        elif path.is_dir():
            target.mkdir(parents=True, exist_ok=True)
    extras = []
    for path in dest.rglob("*"):
        rel = path.relative_to(dest)
        if not rel.parts or _SKIP_PARTS.intersection(rel.parts):
            continue
        if not (src / rel).exists():
            extras.append(path)
    for path in sorted(extras, key=lambda p: len(p.parts), reverse=True):
        if path.is_dir() and not path.is_symlink():
            path.rmdir() if not any(path.iterdir()) else shutil.rmtree(path, ignore_errors=True)
        elif path.exists() or path.is_symlink():
            path.unlink()


# Git provenance, not generated content: gpu_index.py records the last commit that touched the
# feed. A commit that changes the feed can never contain its own sha, so this field always lags
# one commit behind on the commit that changes the feed. Compare everything else in the file.
_GIT_PROVENANCE_KEYS = {"feed_commit_for_listing_counts"}
_PROVENANCE_FILES = {"api/v1/gpu-price-index.json"}


def _strip(obj):
    if isinstance(obj, dict):
        return {k: _strip(v) for k, v in obj.items() if k not in _GIT_PROVENANCE_KEYS}
    if isinstance(obj, list):
        return [_strip(v) for v in obj]
    return obj


def _same_except_provenance(a: Path, b: Path) -> bool:
    try:
        return _strip(json.loads(a.read_text(encoding="utf-8"))) == _strip(json.loads(b.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return False


# sitemap.xml <lastmod> comes from each page's last git commit date, so a squash merge of an older
# branch moves it on main without any content change. Compare the sitemap with lastmod values
# blanked: added, removed or changed URLs (and anything else) still fail.
_SITEMAP = "sitemap.xml"
_LASTMOD = re.compile(r"<lastmod>[^<]*</lastmod>")


def _same_sitemap_except_lastmod(a: Path, b: Path) -> bool:
    try:
        return _LASTMOD.sub("<lastmod/>", a.read_text(encoding="utf-8")) == _LASTMOD.sub("<lastmod/>", b.read_text(encoding="utf-8"))
    except OSError:
        return False


# GNU diff -rq reports a dir that exists only on one side as
# "Only in /tmp/lw-pages-…/data: snapshots" (parent path, then the basename),
# not as a "data/snapshots" substring. Match that form and files under the
# generated publish dir, without skipping data/gpu_pricing/snapshots.
_ONLY_IN = re.compile(r"^Only in (.+): (.+)$")
_FILES_DIFFER = re.compile(r"^Files (.+) and (.+) differ$")


def _is_generated_publish_dir(path: str) -> bool:
    """True if path is data/snapshots or a file under it; not data/gpu_pricing/snapshots."""
    norm = path.replace("\\", "/").rstrip("/")
    return bool(re.search(r"(?:^|/)data/snapshots(?:/|$)", norm))


def _is_generated_snapshot_diff(line: str) -> bool:
    only = _ONLY_IN.match(line)
    if only:
        return _is_generated_publish_dir(str(Path(only.group(1)) / only.group(2)))
    files = _FILES_DIFFER.match(line)
    if files:
        return _is_generated_publish_dir(files.group(1)) and _is_generated_publish_dir(files.group(2))
    return _is_generated_publish_dir(line)


def _diff_names(src: Path, dest: Path) -> list[str]:
    proc = subprocess.run(
        ["diff", "-rq", "--exclude=.git", "--exclude=__pycache__", "--exclude=.pytest_cache",
         "--exclude=.mypy_cache", "--exclude=.ruff_cache", str(src), str(dest)],
        capture_output=True, text=True,
    )
    names = []
    for line in proc.stdout.splitlines():
        if "scout/secrets" in line or line.endswith(": secrets"):
            continue
        if _is_generated_snapshot_diff(line):
            continue
        rel = next((f for f in _PROVENANCE_FILES if line == f"Files {src / f} and {dest / f} differ"), None)
        if rel and _same_except_provenance(src / rel, dest / rel):
            continue
        if line == f"Files {src / _SITEMAP} and {dest / _SITEMAP} differ" and _same_sitemap_except_lastmod(src / _SITEMAP, dest / _SITEMAP):
            continue
        names.append(line)
    return names


def check(root: Path | None = None) -> int:
    """Return 0 when a pinned regenerate of root matches the files already there."""
    root = (root or ROOT).resolve()
    stamp = _stamp(root)
    dest = Path(tempfile.mkdtemp(prefix="lw-pages-"))
    try:
        subprocess.check_call(
            ["git", "-C", str(root), "worktree", "add", "--detach", "--quiet", str(dest), "HEAD"],
            stdout=subprocess.DEVNULL,
        )
        _overlay(root, dest)
        env = os.environ.copy()
        env["LW_AVAIL_NOW"] = stamp
        subprocess.check_call(
            [sys.executable, str(dest / "scripts" / "generate_seo_pages.py")],
            cwd=dest, env=env, stdout=subprocess.DEVNULL,
        )
        names = _diff_names(root, dest)
    finally:
        subprocess.call(
            ["git", "-C", str(root), "worktree", "remove", "--force", str(dest)],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        if dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
    if names:
        print("generated pages differ from the files on disk:", file=sys.stderr)
        print("\n".join(names[:80]), file=sys.stderr)
        return 1
    print("generated pages match the files on disk at", stamp)
    return 0


def main() -> int:
    return check(ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
