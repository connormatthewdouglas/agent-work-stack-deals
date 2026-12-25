"""One switch for every link to the project's source repository.

Flag: site_config.json -> "REPO_LINKS" = "self" | "github" (env LW_REPO_LINKS overrides, used by tests).
  github  links point at github.com/connormatthewdouglas/agent-work-stack-deals (the original output).
  self    links point at copies published from this repo by scripts/selfhost_files.py (/legal/, /demos/)
          or at files already published at the site root (examples/, SKILL.md, query_deals.py).
If site_config.json is absent or unreadable (the packaged wheel), mode defaults to 'self'.
Repo things with no on-site equivalent (repo home, issue tracker) resolve to None / the report page in self mode.
Flip back: set "REPO_LINKS": "github" in site_config.json, regenerate twice. Install commands that name the repo
(git clone, /plugin marketplace add, npx skills add) are commands, not links, and are not touched by the flag.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

SLUG = "connormatthewdouglas/agent-work-stack-deals"
GITHUB = f"https://github.com/{SLUG}"
RAW = f"https://raw.githubusercontent.com/{SLUG}/main"
BASE = "https://thelanternworks.com"
CONFIG = Path(__file__).resolve().parents[1] / "site_config.json"

# repo path -> site path, for files copied/published at build time (single source of truth for selfhost_files.py)
LEGAL = {  # repo source -> /legal/<name>
    "LICENSE": "LICENSE.txt",
    "LICENSE-DATA": "LICENSE-DATA.txt",
    "PRIVACY.md": "PRIVACY.txt",
    "docs/REPORT-WRONG-PRICE.md": "REPORT-WRONG-PRICE.txt",
    "docs/MEASUREMENT.md": "MEASUREMENT.txt",
}
DEMOS = {  # repo source -> /demos/<name>
    "docs/demo/cheapest-h100-100h.cast": "cheapest-h100-100h.cast",
    "docs/demo/demo.py": "demo.py",
    "examples/first_quote.py": "first_quote.py",
}
OTHER = {"skills/lantern-works-deals/SKILL.md": "/SKILL.md", "query_deals.py": "/query_deals.py"}

# Legacy gist of deals.json / query_deals helpers (404 while the GitHub account/gists are hidden).
GIST = "https://gist.github.com/connormatthewdouglas/ab5c3a8dceaf396d8f0c631913433a5e"
GIST_RAW = GIST.replace("https://gist.github.com/", "https://gist.githubusercontent.com/") + "/raw/deals.json"


# Owner-name privacy checks may see the public repository URL once REPO_LINKS=github (approved
# 2026-12-24). Only the exact repository URL prefix (optionally followed by .git) is removed, and only
# when it ends at a delimiter or the end of the text, so a look-alike repository such as
# agent-work-stack-deals-evil is not exempt. Anything after the prefix (subpaths, queries, fragments)
# stays in the text and is still checked, as are the bare handle, the owner profile, other
# repositories, raw.githubusercontent.com and gist URLs.
PUBLIC_REPO_URL_RE = re.compile(
    r"https://github\.com/connormatthewdouglas/agent-work-stack-deals(?:\.git)?(?=$|[/?#\"\'<>\s),.;:])"
)


def strip_public_repo_urls(text: str) -> str:
    """Remove only the exact public repository URL prefix before an owner-name privacy check."""
    return PUBLIC_REPO_URL_RE.sub("", text)


def mode() -> str:
    m = os.environ.get("LW_REPO_LINKS")
    if not m:
        try:
            m = json.loads(CONFIG.read_text(encoding="utf-8")).get("REPO_LINKS", "github")
        except (OSError, ValueError):
            m = "self"  # packaged wheel has no site_config.json; do not emit hidden-repo links
    if m not in ("self", "github"):
        raise ValueError(f"REPO_LINKS must be 'self' or 'github', got {m!r}")
    return m


def is_self() -> bool:
    return mode() == "self"


def gist_raw_url() -> str | None:
    """Retired raw deals.json gist. Always None, in both modes: the gist is dead, and the canonical
    feed https://thelanternworks.com/deals.json is already published, so no mirror is emitted."""
    return None


def gist_page_url() -> str | None:
    """Retired gist page (query_deals helpers). Always None, in both modes: the gist is dead;
    callers link the published https://thelanternworks.com/query_deals.py instead."""
    return None


def query_deals_url() -> str:
    """Where to get query_deals helpers: the published script (the old gist is retired, both modes)."""
    return f"{BASE}/query_deals.py"


def site_path(repo_path: str) -> str:
    """Site path (no host) serving repo file/dir `repo_path`, or '' if none."""
    if repo_path in LEGAL:
        return "/legal/" + LEGAL[repo_path]
    if repo_path in DEMOS:
        return "/demos/" + DEMOS[repo_path]
    if repo_path in OTHER:
        return OTHER[repo_path]
    if re.fullmatch(r"examples/[a-z0-9-]+", repo_path):
        return "/" + repo_path + "/README.md"
    return ""


def file_url(repo_path: str, kind: str = "blob") -> str:
    """Link to a repo file (kind='blob'|'tree') or, for kind='raw', its raw download."""
    if is_self():
        p = site_path(repo_path)
        if not p:
            raise KeyError(f"no self-hosted copy of {repo_path}; add it to core/repo_links.py")
        return BASE + p
    if kind == "blob" and re.fullmatch(r"examples/[a-z0-9-]+", repo_path):
        kind = "tree"  # a directory
    return f"{RAW}/{repo_path}" if kind == "raw" else f"{GITHUB}/{kind}/main/{repo_path}"


def issue_url(query: str = "") -> str:
    """New wrong-price issue (query already urlencoded, no leading '?'). Self: the on-site report page."""
    if is_self():
        return f"{BASE}/report-price/"
    return f"{GITHUB}/issues/new" + (f"?{query}" if query else "")


def issues_url() -> str:
    return f"{BASE}/report-price/" if is_self() else f"{GITHUB}/issues"


def root_url() -> str | None:
    """Repo home. None in self mode (there is no public source tree on the site)."""
    return None if is_self() else GITHUB


def root_link(text: str, attrs: str = "") -> str:
    """Anchor to the repo home, or just the text in self mode."""
    u = root_url()
    return text if u is None else f'<a href="{u}"{attrs}>{text}</a>'


_GH_FILE = re.compile(re.escape(GITHUB) + r"/(?:blob|tree)/main/([A-Za-z0-9_./-]*[A-Za-z0-9_-])")
_GH_RAW = re.compile(re.escape(RAW) + r"/([A-Za-z0-9_./-]*[A-Za-z0-9_-])")


def rewrite(text: str) -> str:
    """Repoint hand-written GitHub file links in long-form text (e.g. rendered CHANGELOG.md). No-op in github mode."""
    if not is_self():
        return text

    def sub(m):
        p = site_path(m.group(1))
        return BASE + p if p else m.group(0)
    return _GH_RAW.sub(sub, _GH_FILE.sub(sub, text))


def sep_root_link(text: str, sep: str = " · ", attrs: str = "") -> str:
    """` · <a>text</a>` to the repo home, or '' in self mode."""
    u = root_url()
    return "" if u is None else f'{sep}<a href="{u}"{attrs}>{text}</a>'


def issue_form_html(attrs: str = "") -> str:
    """`or the <a>GitHub issue form</a>; ` clause. Empty in self mode (the report page is already linked)."""
    if is_self():
        return ""
    return f'or the <a href="{issue_url("template=wrong-price.yml")}"{attrs}>GitHub issue form</a>; '


# On-site daily files and index: https://thelanternworks.com/data/snapshots/YYYY-MM-DD.json
# Live as of 2026-11-30. Set LW_SNAPSHOTS_PUBLISHED=0 to hide the links.
SNAPSHOTS_PUBLISHED = True
SNAPSHOT_SITE_PATH = "/data/snapshots/{date}.json"


def snapshots_published() -> bool:
    v = os.environ.get("LW_SNAPSHOTS_PUBLISHED")
    if v is not None:
        return v.strip().lower() in ("1", "true", "yes", "on")
    return SNAPSHOTS_PUBLISHED


def snapshot_url(date: str) -> str | None:
    """Public URL of the daily GPU price snapshot for YYYY-MM-DD, or None.

    In self mode this is the on-site URL when snapshots_published() is on (live as of
    2026-11-30), else None. In github mode this is the raw.githubusercontent.com object.
    """
    if not date:
        return None
    if is_self():
        if not snapshots_published():
            return None
        return BASE + SNAPSHOT_SITE_PATH.format(date=date)
    return f"{RAW}/data/gpu_pricing/snapshots/{date}.json"


def stats_source_html() -> str:
    """Trailing ' Source: …' clause for the hosted /stats page. Empty in self mode."""
    if is_self():
        return ""
    return f' Source: <a href="{GITHUB}/tree/main/hosted">hosted/</a>.'

