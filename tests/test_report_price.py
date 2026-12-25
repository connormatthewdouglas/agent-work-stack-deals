"""T40 / AWDE-22: /report-price/ page, gate, prefill, and hosted-form behaviour."""
import re
import sys
from pathlib import Path
from urllib.parse import urlparse, parse_qs

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT))
import report_price_page as rp  # noqa: E402
from core import repo_links  # noqa: E402
from core.report_issue import form_live  # noqa: E402


def test_issue_template_ids_match_page_fields():
    tpl = (ROOT / ".github" / "ISSUE_TEMPLATE" / rp.TEMPLATE).read_text(encoding="utf-8")
    ids = set(re.findall(r"^\s+id: (\w+)", tpl, re.M))
    assert set(rp.FIELDS) <= ids
    for need in ("vendor", "gpu", "shown_price", "observed_price", "source_url"):
        assert need in ids


def test_issue_url_prefills():
    u = rp.issue_url(vendor="RunPod", gpu="H100 SXM 80 GB · On-demand", shown_price="2.69", observed_price="2.99/hr", source_url="https://x")
    q = parse_qs(urlparse(u).query)
    assert q["template"] == [rp.TEMPLATE] and q["vendor"] == ["RunPod"] and q["shown_price"] == ["2.69"]


def test_prefill_from_query_maps_every_form_field():
    q = {
        "rate_id": "r_30e7a5e06e82",
        "series_key": "RunPod|H100 SXM|Secure Cloud|80|1",
        "provider": "RunPod",
        "gpu": "H100 SXM",
        "tier": "Secure Cloud",
        "price_seen": "2.69",
        "observed_at": "2026-12-04T12:00:00Z",
        "reason": "wrong_price",
        "note": "listed higher on the vendor page",
        "email": "should-be-ignored@example.com",
        "deal_id": "ignored-old-field",
    }
    got = rp.prefill_from_query(q)
    assert set(got) == set(rp.FORM_FIELDS)
    assert got["rate_id"] == "r_30e7a5e06e82"
    assert got["price_seen"] == "2.69"
    assert "email" not in got and "deal_id" not in got


def test_prefill_from_query_caps_note_and_skips_blanks():
    got = rp.prefill_from_query({"rate_id": "r_abc", "note": "x" * 600, "provider": "  "})
    assert got["rate_id"] == "r_abc"
    assert got["note"] == "x" * rp.NOTE_MAX
    assert "provider" not in got


def _write(tmp_path, monkeypatch, *, live: bool, self_mode: bool = True) -> str:
    import generate_seo_pages as gen
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "1" if live else "0")
    monkeypatch.setattr(repo_links, "is_self", lambda: self_mode)
    class G:
        ROOT = tmp_path
        BASE = gen.BASE
        page_shell = staticmethod(gen.page_shell)
    rp.write(G)
    return (tmp_path / rp.PATH / "index.html").read_text(encoding="utf-8")



def _assert_honest_ip_wording(s: str):
    """Public copy must not claim we collect or store no IP; it stores a salted hash, not a raw IP."""
    low = s.lower()
    assert "no email" in low and "contact details" in low
    assert "no raw ip" in low
    assert "salted" in low and "hash" in low
    assert "does not collect email, contact details, or ip addresses" not in low
    assert "contact details or ip address" not in low
    assert "contact details or your ip" not in low
    assert "or ip address is accepted as a field or stored" not in low
    assert "or ip is collected" not in low


def test_gate_off_coming_soon_no_form(monkeypatch, tmp_path):
    assert form_live() is False  # committed default, before we touch env
    s = _write(tmp_path, monkeypatch, live=False)
    assert "coming soon" in s.lower()
    assert "<form" not in s and "issues/new" not in s
    assert "Submit report" not in s
    assert rp.ENDPOINT not in s  # do not point a coming-soon page at a live POST
    assert "Frosty" not in s and "Connor" not in s
    assert "email" not in s.lower() or "no email" in s.lower()
    _assert_honest_ip_wording(s)
    body = s.split("<h1>", 1)[1]
    assert not re.search(r"\$\d", body)


def _configured_mode() -> str:
    import json
    return json.loads((ROOT / "site_config.json").read_text(encoding="utf-8"))["REPO_LINKS"]


def test_committed_page_is_coming_soon_while_flag_is_off():
    assert form_live() is False
    assert "REPORT_FORM_LIVE" not in (ROOT / "site_config.json").read_text(encoding="utf-8")
    s = (ROOT / rp.PATH / "index.html").read_text(encoding="utf-8")
    if _configured_mode() == "github":
        # REPO_LINKS=github (approved 2026-12-24): the page sends reports to the public GitHub issue form.
        assert not repo_links.is_self()
        assert f'href="{repo_links.GITHUB}/issues/new?template=wrong-price.yml' in s
        assert "Frosty" not in s and "Connor" not in s
        assert "/report-price/" in (ROOT / "sitemap.xml").read_text(encoding="utf-8")
        return
    assert repo_links.is_self()
    assert "coming soon" in s.lower()
    assert "<form" not in s and "issues/new" not in s
    assert rp.ENDPOINT not in s
    assert "Frosty" not in s and "Connor" not in s
    _assert_honest_ip_wording(s)
    body = s.split("<h1>", 1)[1]
    assert not re.search(r"\$\d", body)
    assert "/report-price/" in (ROOT / "sitemap.xml").read_text(encoding="utf-8")


def test_gate_on_live_form_fields_prefill_and_endpoint(monkeypatch, tmp_path):
    s = _write(tmp_path, monkeypatch, live=True)
    assert "<form" in s and 'id="rp"' in s
    assert rp.ENDPOINT in s
    assert "coming soon" not in s.lower()
    assert "issues/new" not in s
    for field in rp.FORM_FIELDS:
        assert f'id="rp-{field}"' in s
        assert f'for="rp-{field}"' in s
    # Prefill walks FORM_FIELDS and reads each key from the query string.
    assert "new URLSearchParams(location.search)" in s
    assert "p.get(k)" in s
    assert "FIELDS=" in s or "FIELDS =" in s
    for reason in rp.REASONS:
        assert f'value="{reason}"' in s
    assert 'maxlength="500"' in s
    assert 'name="email"' not in s and 'id="rp-email"' not in s
    assert 'name="contact"' not in s and 'name="ip"' not in s
    assert "too many reports, try later" in s
    assert "try later" in s
    assert "Thank you" in s
    assert "aria-live" in s
    assert "Frosty" not in s and "Connor" not in s
    _assert_honest_ip_wording(s)


def test_live_form_note_never_assigned_as_innerhtml(monkeypatch, tmp_path):
    s = _write(tmp_path, monkeypatch, live=True)
    # The hosted-form script must never write user or server text through innerHTML.
    start = s.find("const ENDPOINT=")
    assert start != -1
    script = s[start:s.find("</script>", start)]
    assert "innerHTML" not in script
    assert "textContent" in script
    assert "createTextNode" in script
    # Prefill and the thank-you list go through value / text nodes, including note.
    assert 'el.value=v' in script or "el.value = v" in script
    assert "el.maxLength" in script and "el.value.slice(0,max)" in script
    assert "rp-note" in s


def test_headers_connect_src_allows_worker_origin():
    headers = (ROOT / "_headers").read_text(encoding="utf-8")
    assert "/report-price/" in headers
    assert "Content-Security-Policy:" in headers
    assert f"connect-src 'self' {rp.WORKER_ORIGIN}" in headers
    assert rp.WORKER_ORIGIN in headers


def test_row_wrong_price_link_only_when_form_is_live(monkeypatch):
    import gpu_pages
    from types import SimpleNamespace
    gen = SimpleNamespace(BASE="https://thelanternworks.com", esc=lambda x: str(x))
    row = {"advertiser": "RunPod", "gpu": "H100 SXM", "vram_gb": 80, "tier": "Secure Cloud",
           "hourly_equiv_usd": 2.69, "deal_id": "deal-runpod-001", "gpu_count": 1,
           "checked_at": "2026-12-04T12:00:00Z"}
    monkeypatch.setattr(repo_links, "is_self", lambda: True)
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "0")
    assert gpu_pages._report_link_html(gen, row) == ""
    monkeypatch.setenv("LW_REPORT_FORM_LIVE", "1")
    html = gpu_pages._report_link_html(gen, row)
    assert "Wrong price?" in html
    assert "/report-price/?" in html
    assert "rate_id=" in html and "provider=RunPod" in html
    assert "price_seen=2.69" in html
    assert "email" not in html.lower()


def test_committed_gpu_rows_do_not_link_the_form_while_flag_is_off():
    assert form_live() is False
    sample = ROOT / "gpu" / "cheapest-h100-rental" / "index.html"
    if sample.is_file():
        text = sample.read_text(encoding="utf-8")
        if _configured_mode() == "github":
            # REPO_LINKS=github: rows may show "Wrong price?", but only as links to the on-site
            # /report-price/ page (which offers the public GitHub issue form); never a direct GitHub link.
            hrefs = re.findall(r'href="([^"]*)"[^>]*>Wrong price\?', text)
            assert len(hrefs) == text.count("Wrong price?")
            assert all(h.startswith("https://thelanternworks.com/report-price/") for h in hrefs), hrefs
            assert "github.com" not in " ".join(hrefs)
            return
        assert "Wrong price?" not in text

def test_docs_and_legal_describe_hashed_ip_not_no_ip():
    docs = (ROOT / "docs" / "REPORT-WRONG-PRICE.md").read_text(encoding="utf-8")
    legal = (ROOT / "legal" / "REPORT-WRONG-PRICE.txt").read_text(encoding="utf-8")
    for text in (docs, legal):
        _assert_honest_ip_wording(text)
        assert "sha256(salt | IP | user-agent)" in text
        assert "180 days" in text
        assert "deleted after the day ends" in text

