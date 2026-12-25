import io
from unittest.mock import Mock
from urllib.error import HTTPError
from xml.etree.ElementTree import ParseError
import pytest
from scripts.read_public_sitemap import read_public_sitemap

URL = "https://example.invalid/sitemap.xml"
XML = '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>https://example.invalid/</loc></url></urlset>'


def status(code, after=None):
    return HTTPError(URL, code, "", {"Retry-After": after} if after else {}, None)


def test_transient_read_recovers_within_limit():
    fetch = Mock(side_effect=[TimeoutError(), status(503, '4'), io.BytesIO(XML.encode())])
    delays = []
    assert read_public_sitemap(URL, fetch=fetch, sleep=delays.append) == XML
    assert delays == [1, 4]


@pytest.mark.parametrize('code,after,attempts', [(401,None,1), (403,None,1), (404,None,1),
                                                (429,'120',1), (429,'Wed, 20 Jan 2027 10:00:00 GMT',1),
                                                (429,'2',3), (502,None,3)])
def test_never_turns_a_failure_green(code, after, attempts):
    fetch = Mock(side_effect=status(code,after))
    with pytest.raises(HTTPError):
        read_public_sitemap(URL, fetch=fetch, sleep=lambda _: None)
    assert fetch.call_count == attempts


@pytest.mark.parametrize("body", [b"<html/>", b"<urlset/>", b"truncated!"])
def test_do_not_accept_missing_or_invalid_sitemap(body):
    with pytest.raises((ParseError, ValueError)):
        read_public_sitemap(URL, fetch=Mock(return_value=io.BytesIO(body)))
