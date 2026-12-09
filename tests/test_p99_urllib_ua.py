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



def _urlopen_calls(text: str):
    """Yield (offset, argument_text) for each urlopen( ... ) call."""
    import re
    for m in re.finditer(r"urlopen\s*\(", text):
        i = m.end()
        depth = 1
        j = i
        while j < len(text) and depth:
            if text[j] == "(":
                depth += 1
            elif text[j] == ")":
                depth -= 1
            j += 1
        yield m.start(), text[i:j - 1]


def _request_sets_user_agent(text: str, call_start: int, arg: str) -> bool:
    import re
    arg = arg.strip()
    if "User-Agent" in arg:
        return True
    # first positional argument only
    first = arg.split(",", 1)[0].strip()
    if first.startswith(("&quot;", '"', "'", "f&quot;", 'f"', "f'")):
        return False
    name = first.split(".", 1)[0]
    if not re.fullmatch(r"[A-Za-z_]\w*", name):
        return False
    before = text[max(0, call_start - 800):call_start]
    assigns = list(re.finditer(rf"\b{re.escape(name)}\s*=\s*urllib\.request\.Request\(", before))
    if not assigns:
        return False
    req_text = before[assigns[-1].start():]
    if "User-Agent" in req_text:
        return True
    # headers=<name>: the header dict may be built earlier (e.g. self.headers)
    hm = re.search(r"headers\s*=\s*([A-Za-z_][\w.]*)", req_text)
    if not hm:
        return False
    hname = hm.group(1)
    file_before = text[:call_start]
    for am in re.finditer(rf"\b{re.escape(hname)}\s*=\s*\{{", file_before):
        chunk = file_before[am.start(): am.start() + 600]
        if "User-Agent" in chunk:
            return True
    return False


def test_published_pages_and_docs_urlopen_examples_send_user_agent():
    """No published page, doc, or example calls urlopen without a User-Agent."""
    published_suffixes = {".html", ".md", ".txt"}
    example_prefixes = ("examples/", "demos/")
    example_files = {"query_deals.py"}
    skip_prefixes = ("core/", "hosted/", "scout/", "tests/", "docs/gate-failed-snapshots/")
    hits = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith(skip_prefixes) or "/.git/" in rel or rel.startswith(".git/"):
            continue
        is_doc = path.suffix in published_suffixes
        is_example = rel.startswith(example_prefixes) or rel in example_files
        if not (is_doc or is_example):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "urlopen" not in text:
            continue
        for start, arg in _urlopen_calls(text):
            if not _request_sets_user_agent(text, start, arg):
                line = text.count("\n", 0, start) + 1
                hits.append(f"{rel}:{line}: urlopen({arg.strip()[:80]})")
    assert hits == [], hits
