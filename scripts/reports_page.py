"""Pulse weekly reports: /reports/<slug>/ rendered verbatim from data/reports/<slug>.md (a copy; the source is never edited),
plus a /reports/ index. Canonical is each page's own URL; front-matter canonical_url/published are ignored."""
from __future__ import annotations
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
import sys as _sys
if str(ROOT) not in _sys.path:
    _sys.path.insert(0, str(ROOT))
from core import repo_links as _repo_links  # owner-name checks exempt only the public repo URL
SRC = ROOT / "data" / "reports"
# Report rows for models whose /gpu/ page exists now but was blank in the source table's Page column.
PAGE_LINKS = {"B300 288GB": ("B300", "b300"), "MI300X 192GB": ("MI300X", "mi300x"), "L4 24GB": ("L4", "l4")}
FORBIDDEN = re.compile(r"github\.com|connormatthewdouglas|/workspace/|/home/", re.I)

# Dated weekly cheapest-GPU snapshots generated from the live feed (not verbatim markdown).
# Sort date is the snapshot feed day (UTC).
COMPUTED_REPORTS = [
    ("cheapest-h100-week-of-2026-11-23", "Cheapest H100 rental this week (week of Nov 23, 2026)", "2026-11-28"),
    ("cheapest-l40s-week-of-2026-11-23", "Cheapest L40S rental this week (week of Nov 23, 2026)", "2026-11-28"),
    ("cheapest-a100-week-of-2026-11-23", "Cheapest A100 rental this week (week of Nov 23, 2026)", "2026-11-28"),
]


def computed_reports():
    return list(COMPUTED_REPORTS)



def front_matter(md: str):
    meta = {}
    if md.startswith("---\n"):
        end = md.index("\n---\n", 4)
        for line in md[4:end].splitlines():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip().strip('"')
        md = md[end + 5:]
    return meta, md


_RENTAL_LINK = re.compile(r"\[([^\]]+)\]\((https://thelanternworks\.com)?(/gpu/[a-z0-9-]+-rental-price/?)\)")


def guard_rental_links(md: str, root: Path | None = None) -> str:
    """A model page that was not built must not stay linked. The label remains as text.

    `root` is the site root to check. Tests pass a temp tree; the generator uses the repo.
    """
    base = root or ROOT

    def repl(m):
        path = m.group(3).strip("/")
        if (base / path).is_dir():
            return m.group(0)
        return m.group(1)
    return _RENTAL_LINK.sub(repl, md)


def link_rows(gen, md: str) -> str:
    out = []
    for line in md.splitlines():
        cells = line.split("|")
        if len(cells) >= 7 and cells[1].strip() in PAGE_LINKS and cells[-2].strip() == "":
            label, slug = PAGE_LINKS[cells[1].strip()]
            if (ROOT / "gpu" / f"{slug}-rental-price").is_dir():
                cells[-2] = f" [{label}]({gen.BASE}/gpu/{slug}-rental-price/) "
                line = "|".join(cells)
        out.append(line)
    return "\n".join(out)


def inline(gen, s: str) -> str:
    esc = gen.esc
    parts, pos = [], 0
    for m in re.finditer(r"\[([^\]]+)\]\(([^)]+)\)|\*\*([^*]+)\*\*|\*([^*]+)\*|`([^`]+)`|(https?://[^\s)]+)", s):
        parts.append(esc(s[pos:m.start()]))
        if m.group(1) is not None:
            parts.append(f'<a href="{esc(m.group(2))}">{inline(gen, m.group(1))}</a>')
        elif m.group(3) is not None:
            parts.append(f"<strong>{inline(gen, m.group(3))}</strong>")
        elif m.group(4) is not None:
            parts.append(f"<em>{inline(gen, m.group(4))}</em>")
        elif m.group(5) is not None:
            parts.append(f"<code>{esc(m.group(5))}</code>")
        else:
            parts.append(f'<a href="{esc(m.group(6))}">{esc(m.group(6))}</a>')
        pos = m.end()
    parts.append(esc(s[pos:]))
    return "".join(parts)


def render(gen, md: str) -> str:
    out, para, lst, tbl = [], [], [], []

    def flush():
        if para:
            out.append(f"<p>{inline(gen, ' '.join(para))}</p>"); para.clear()
        if lst:
            out.append("<ul>" + "".join(f"<li>{inline(gen, x)}</li>" for x in lst) + "</ul>"); lst.clear()
        if tbl:
            rows = [[c.strip() for c in r.strip().strip("|").split("|")] for r in tbl if not re.match(r"^\|[\s\-|:]+\|$", r.strip())]
            head, body = rows[0], rows[1:]
            out.append('<div class="tscroll"><table class="howto"><thead><tr>' + "".join(f"<th>{inline(gen, c)}</th>" for c in head)
                       + "</tr></thead><tbody>" + "".join("<tr>" + "".join(f"<td>{inline(gen, c)}</td>" for c in r) + "</tr>" for r in body)
                       + "</tbody></table></div>"); tbl.clear()

    for line in md.splitlines():
        s = line.rstrip()
        if s.startswith("|"):
            if para or lst:
                flush()
            tbl.append(s); continue
        if tbl:
            flush()
        if not s.strip():
            flush(); continue
        mimg = re.match(r"^!\[([^\]]*)\]\(([^)]+)\)$", s.strip())
        if mimg:
            flush()
            alt, src = mimg.group(1), mimg.group(2).strip()
            if re.search(r"://|^/|\\|\.\.", src):
                raise ValueError(f"report image src must be a same-directory relative file, got {src!r}")
            esc = gen.esc
            out.append(f'<p><img src="{esc(src)}" alt="{esc(alt)}" /></p>')
            continue
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            flush(); n = len(m.group(1)) + 1
            out.append(f"<h{n}>{inline(gen, m.group(2))}</h{n}>"); continue
        if s.startswith("- "):
            if para:
                flush()
            lst.append(s[2:]); continue
        para.append(s.strip())
    flush()
    return "\n  ".join(out)


def _report_date(p: Path) -> str:
    """Sort key: front-matter date, else a YYYY-MM-DD stamp in the filename."""
    meta, _ = front_matter(p.read_text(encoding="utf-8"))
    m = (re.search(r"(\d{4}-\d{2}-\d{2})", meta.get("date") or "")
         or re.search(r"(\d{4}-\d{2}-\d{2})", meta.get("post_unfreeze_snapshot") or "")
         or re.search(r"(\d{4}-\d{2}-\d{2})", p.stem))
    return m.group(1) if m else ""


def reports():
    return sorted(SRC.glob("*.md"), key=lambda p: (_report_date(p), p.stem), reverse=True)



def _llms_update(root: Path | None = None) -> None:
    """Keep weekly report bullets in llms.txt in date order (newest first)."""
    path = (root or ROOT) / "llms.txt"
    if not path.is_file():
        return
    text = path.read_text(encoding="utf-8")
    bullets = []
    listed = []
    for p in reports():
        meta, _ = front_matter(p.read_text(encoding="utf-8"))
        title = meta.get("title") or p.stem
        listed.append((_report_date(p), p.stem, title))
    for slug, title, day in computed_reports():
        listed.append((day, slug, title))
    listed.sort(key=lambda x: (x[0], x[1]), reverse=True)
    for _, slug, title in listed:
        bullets.append(f"- [{title}](https://thelanternworks.com/reports/{slug}/)")
    weekly = "\n".join(bullets)
    text = re.sub(
        r"\n- \[[^\]]+\]\(https://thelanternworks\.com/reports/(?!vendors/)[^/]+/\)[^\n]*",
        "",
        text,
    )
    marker = "- [Vendor sample reports]"
    if marker in text:
        def repl(m):
            return m.group(0) + (("\n" + weekly) if weekly else "")
        text, n = re.subn(r"^- \[Vendor sample reports\][^\n]*$", repl, text, count=1, flags=re.M)
        if n != 1:
            return
    elif "- [GPU price reports]" in text:
        text = text.replace(
            "- [GPU price reports](https://thelanternworks.com/reports/): weekly, newest first",
            "- [GPU price reports](https://thelanternworks.com/reports/): weekly, newest first\n" + weekly,
            1,
        )
    else:
        return
    path.write_text(text, encoding="utf-8")


# Relaunch movers report (cleared copy, 2026-12-24). Rendered verbatim from its committed markdown, with
# three build-time adjustments only: the draft front matter is not published, the markdown H1 becomes the
# page H1 (not a repeated H2), fenced code blocks are kept as <pre>, and the 2026-12-16 baseline table gets
# its own H3 so it does not read as part of the live-feed coverage section.
RELAUNCH_MOVERS_SLUG = "gpu-prices-that-moved-relaunch-2026-12"
RELAUNCH_MOVERS_SHA256 = "ddd86eaf742600fbaae7c0961e5c331b2adbebd650a334d4daf30c9951d92ebf"
_BASELINE_INTRO = "Cheapest single-GPU rates at the baseline snapshot, by bucket."
BASELINE_H3 = "Cheapest single-GPU rates at the 2026-12-16 baseline snapshot"


def relaunch_movers_body(md: str) -> tuple[str, str]:
    """Return (h1, body markdown) for the relaunch movers report."""
    lines = md.strip("\n").splitlines()
    h1 = ""
    if lines and lines[0].startswith("# "):
        h1 = lines[0][2:].strip()
        lines = lines[1:]
    out, inserted = [], False
    for line in lines:
        if not inserted and line.startswith(_BASELINE_INTRO):
            out += [f"### {BASELINE_H3}", ""]
            inserted = True
        out.append(line)
    if not inserted:
        raise ValueError("relaunch movers report: baseline table intro not found")
    return h1, "\n".join(out).strip("\n")


def _write_relaunch_movers(gen, p: Path) -> None:
    import hashlib
    import json
    raw = p.read_bytes()
    if hashlib.sha256(raw).hexdigest() != RELAUNCH_MOVERS_SHA256:
        raise ValueError(f"{p.name}: source differs from the cleared relaunch movers copy")
    meta, md = front_matter(raw.decode("utf-8"))
    md = guard_rental_links(md)
    h1, body_md = relaunch_movers_body(md)
    import relaunch_pages
    html = relaunch_pages.md_to_html(gen, body_md)
    assert not FORBIDDEN.search(html), f"forbidden link/path in report {p.stem}"
    url = f"{gen.BASE}/reports/{p.stem}/"
    title = meta.get("title") or h1
    desc = meta.get("meta_description") or title
    crumbs = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{gen.BASE}/"},
        {"@type": "ListItem", "position": 2, "name": "Reports", "item": f"{gen.BASE}/reports/"},
        {"@type": "ListItem", "position": 3, "name": h1, "item": url}]}
    ld = '<script type="application/ld+json">' + json.dumps(crumbs, ensure_ascii=False).replace('</', '<' + chr(92) + '/') + '</script>'
    body = (f'  <p class="crumbs"><a href="{gen.BASE}/">Home</a> · <a href="{gen.BASE}/reports/">Reports</a></p>\n'
            f"  <h1>{gen.esc(h1)}</h1>\n  {html}\n  {ld}\n")
    out = ROOT / "reports" / p.stem
    out.mkdir(parents=True, exist_ok=True)
    (out / "index.html").write_text(gen.page_shell(f"{title} | Lantern Works", desc, url, body), encoding="utf-8")


def write_all(gen) -> list[str]:
    paths, items = [], []
    for p in reports():
        slug = p.stem
        if slug == RELAUNCH_MOVERS_SLUG:
            _write_relaunch_movers(gen, p)
            meta, _ = front_matter(p.read_text())
            paths.append(f"reports/{slug}")
            items.append((_report_date(p), slug, meta.get("title") or slug))
            continue
        meta, md = front_matter(p.read_text())
        md = guard_rental_links(link_rows(gen, md))
        title = meta.get("title") or slug
        url = f"{gen.BASE}/reports/{slug}/"
        html = render(gen, md)
        assert not FORBIDDEN.search(_repo_links.strip_public_repo_urls(html)), f"forbidden link/path in report {slug}"
        body = (f'  <p class="crumbs"><a href="{gen.BASE}/">Home</a> · <a href="{gen.BASE}/reports/">Reports</a></p>\n'
                f"  <h1>{gen.esc(title)}</h1>\n  {html}\n")
        desc = "Weekly GPU rental price report from Lantern Works: what moved, cheapest on-demand, spot and community rates per GPU, from the public feeds."
        out = ROOT / "reports" / slug
        out.mkdir(parents=True, exist_ok=True)
        (out / "index.html").write_text(gen.page_shell(f"{title} | Lantern Works", desc, url, body))
        asset_dir = SRC / slug
        if asset_dir.is_dir():
            for f in asset_dir.iterdir():
                if f.is_file() and f.suffix.lower() in {".svg", ".png", ".json", ".csv"}:
                    (out / f.name).write_bytes(f.read_bytes())
        paths.append(f"reports/{slug}")
        items.append((_report_date(p), slug, title))
    for slug, title, day in computed_reports():
        items.append((day, slug, title))
    items.sort(key=lambda x: (x[0], x[1]), reverse=True)
    url = f"{gen.BASE}/reports/"
    lis = "".join(f'<li><a href="{gen.BASE}/reports/{s}/">{gen.esc(t)}</a></li>' for _, s, t in items)
    body = (f'  <p class="crumbs"><a href="{gen.BASE}/">Home</a> · Reports</p>\n  <h1>GPU price reports</h1>\n'
            f"  <p>Weekly GPU rental price reports, newest first. Each one is built from the public "
            f'<a href="{gen.BASE}/api/v1/gpu-prices.json">gpu-prices.json</a> and '
            f'<a href="{gen.BASE}/api/v1/gpu-price-changes.json">gpu-price-changes.json</a> feeds on its date. '
            f'Price data is licensed <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a> (attribution: Lantern Works). '
            f"Some vendor links are referral links; affiliate status does not affect rankings.</p>\n"
            f'  <p>Also: <a href="{gen.BASE}/reports/vendors/">vendor sample reports</a> — one generated page per tracked instance vendor, with rank per GPU, 14-day undercuts, and a chart.</p>\n'
            f"  <ul>{lis}</ul>\n")
    (ROOT / "reports").mkdir(exist_ok=True)
    (ROOT / "reports" / "index.html").write_text(gen.page_shell("GPU price reports | Lantern Works",
                                                                "Weekly GPU rental price reports from Lantern Works, newest first.", url, body))
    _llms_update(ROOT)
    return ["reports"] + paths
