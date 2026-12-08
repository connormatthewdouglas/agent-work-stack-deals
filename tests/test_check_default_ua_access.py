"""P99: the default-UA check passes only when every URL answers 200 to a request that carries no User-Agent override."""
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


def make_opener(blocked=(), seen=None):
    def opener(req, timeout=None):
        if seen is not None:
            seen.append(req)
        if any(b in req.full_url for b in blocked):
            raise urllib.error.HTTPError(req.full_url, 403, "Forbidden", {}, io.BytesIO(b"error code: 1010\n"))
        return Resp(200)
    return opener


def test_all_200_passes():
    assert c.run("https://x.test", opener=make_opener()) == []


def test_request_never_sets_a_user_agent():
    seen = []
    c.run("https://x.test", hosted=True, opener=make_opener(seen=seen))
    assert len(seen) == len(c.SITE_PATHS) + 2
    assert all("user-agent" not in {k.lower() for k in r.headers} for r in seen)
    assert all(r.get_header("User-agent") is None for r in seen)


def test_one_403_fails_and_names_the_url_and_1010():
    fails = c.run("https://x.test", opener=make_opener(blocked=("/llms.txt",)))
    assert len(fails) == 1 and "/llms.txt" in fails[0] and "403" in fails[0] and "1010" in fails[0]


def test_non_200_success_status_fails():
    def opener(req, timeout=None):
        return Resp(204)
    assert len(c.run("https://x.test", opener=opener)) == len(c.SITE_PATHS)


def test_network_error_is_a_failure_not_a_pass():
    def opener(req, timeout=None):
        raise TimeoutError("timed out")
    fails = c.run("https://x.test", opener=opener)
    assert len(fails) == len(c.SITE_PATHS) and all("ERR" in f for f in fails)


def test_hosted_checks_are_opt_in_and_post_the_mcp_initialize():
    seen = []
    c.run("https://x.test", opener=make_opener(seen=seen))
    assert not any("workers.dev" in r.full_url for r in seen)
    seen.clear()
    c.run("https://x.test", hosted=True, opener=make_opener(seen=seen))
    mcp = [r for r in seen if r.full_url.endswith("/mcp")]
    assert len(mcp) == 1 and mcp[0].data and b"initialize" in mcp[0].data and mcp[0].get_method() == "POST"


def test_main_exit_codes(monkeypatch):
    monkeypatch.setattr(c.urllib.request, "urlopen", make_opener())
    assert c.main(["--site", "https://x.test"]) == 0
    monkeypatch.setattr(c.urllib.request, "urlopen", make_opener(blocked=("/stats.json",)))
    assert c.main(["--site", "https://x.test"]) == 1
