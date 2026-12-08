"""P99: pass/fail asserts non-default User-Agents get 200; the bare default urllib UA is a known xfail (Brain #1807)."""
import io
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_default_ua_access as c  # noqa: E402


class Resp:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def make_opener(block_default=True, block_ua=None, seen=None):
    """block_default: 403 the request with no User-Agent override. block_ua: 403 requests whose UA equals it."""
    def opener(req, timeout=None):
        if seen is not None:
            seen.append(req)
        ua = req.get_header("User-agent")
        if (ua is None and block_default) or (ua is not None and ua == block_ua):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b"error code: 1010\n"))
        return Resp(200)
    return opener


def test_pass_when_nondefault_uas_200_and_default_blocked_is_xfail(capsys):
    failures, xpass = c.run("https://x.test", opener=make_opener())
    assert failures == [] and xpass == []
    out = capsys.readouterr().out
    assert "XFAIL (Cloudflare-wide UA signature block, Brain #1807)" in out


def test_fail_when_a_nondefault_ua_is_blocked():
    failures, _ = c.run("https://x.test", opener=make_opener(block_ua="python-requests/2.31.0"))
    assert len(failures) == len(c.SITE_PATHS)
    assert all("python-requests/2.31.0" in f for f in failures)


def test_xpass_when_default_urllib_returns_200_does_not_fail(capsys, monkeypatch):
    monkeypatch.setattr(c.urllib.request, "urlopen", make_opener(block_default=False))
    assert c.main(["--site", "https://x.test"]) == 0
    out = capsys.readouterr().out
    assert "XPASS" in out and "DEFAULT_URLLIB_XPASS" in out


def test_main_exit_codes(monkeypatch):
    monkeypatch.setattr(c.urllib.request, "urlopen", make_opener())
    assert c.main(["--site", "https://x.test"]) == 0
    monkeypatch.setattr(c.urllib.request, "urlopen", make_opener(block_ua="curl/8.5.0"))
    assert c.main(["--site", "https://x.test"]) == 1


def test_probes_all_three_nondefault_uas_and_one_default_per_url():
    seen = []
    c.run("https://x.test", opener=make_opener(seen=seen))
    assert len(c.PASS_UAS) >= 3
    assert len(seen) == len(c.SITE_PATHS) * (len(c.PASS_UAS) + 1)
    assert sum(r.get_header("User-agent") is None for r in seen) == len(c.SITE_PATHS)


def test_network_error_on_nondefault_ua_is_a_failure():
    def opener(req, timeout=None):
        raise TimeoutError("timed out")
    failures, _ = c.run("https://x.test", opener=opener)
    assert len(failures) == len(c.SITE_PATHS) * len(c.PASS_UAS) and all("ERR" in f for f in failures)


def test_hosted_checks_are_opt_in_and_post_the_mcp_initialize():
    seen = []
    c.run("https://x.test", opener=make_opener(seen=seen))
    assert not any("workers.dev" in r.full_url for r in seen)
    seen.clear()
    c.run("https://x.test", hosted=True, opener=make_opener(seen=seen))
    mcp = [r for r in seen if r.full_url.endswith("/mcp")]
    assert len(mcp) == len(c.PASS_UAS) + 1 and all(b"initialize" in r.data for r in mcp)
