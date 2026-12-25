"""REPO_LINKS=self: publish the repo files the site links to at stable site paths (/legal/, /demos/).

Copied from their repo sources at generate time (never hand-edited), so they cannot drift. In github mode the
generated dirs are removed so a flip back leaves no stale copies. The path map lives in core/repo_links.py.
Two deliberate edits to the published copies, both flagged in CHANGELOG.md:
  * LICENSE.txt: the personal copyright holder line is shown as 'Lantern Works' (no personal names on public pages).
  * REPORT-WRONG-PRICE.txt: when the on-site form is not live, a coming-soon notice is prepended (the public form does not take submissions yet).
"""
from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core import repo_links as rl  # noqa: E402

SCRUB = {"Copyright (c) 2026 Connor Douglas / Lantern Works": "Copyright (c) 2026 Lantern Works"}
REPORT_NOTICE = (
    "NOTE (REPO_LINKS=self): the public report form at https://thelanternworks.com/report-price/ is coming soon\n"
    "and is not taking submissions yet. The rest of this document describes the form and how reports are handled.\n\n"
)


def _render(src: str, text: str) -> str:
    for a, b in SCRUB.items():
        text = text.replace(a, b)
    if src == "docs/REPORT-WRONG-PRICE.md":
        from core.report_issue import form_live
        if not form_live():
            text = REPORT_NOTICE + text
    return text


def write_all(g) -> list[str]:
    root = Path(g.ROOT)
    for d in ("legal", "demos"):
        shutil.rmtree(root / d, ignore_errors=True)
    # Publish the copies in both modes. Historical changelog entries and the PyPI readme link to
    # https://thelanternworks.com/legal/PRIVACY.txt directly (not through repo_links), so removing the
    # copies in github mode would leave those links broken. The copies are regenerated from the repo
    # sources on every build, so they cannot go stale.
    out = []
    for table, d in ((rl.LEGAL, "legal"), (rl.DEMOS, "demos")):
        (root / d).mkdir(exist_ok=True)
        for src, name in table.items():
            data = (root / src).read_bytes()
            if d == "legal":
                data = _render(src, data.decode("utf-8")).encode("utf-8")
            (root / d / name).write_bytes(data)
            out.append(f"{d}/{name}")
    return out
