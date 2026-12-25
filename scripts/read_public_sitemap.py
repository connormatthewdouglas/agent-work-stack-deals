"""Bounded retries for the site's own public sitemap. Every final failure reaches CI."""
import time
import urllib.error
import urllib.request
from xml.etree import ElementTree


# Same User-Agent as check_public_raw_data.get(). Cloudflare answers the bare default
# Python-urllib User-Agent with HTTP 403 "error code: 1010" (Brain #1807).
USER_AGENT = "lantern-works-ci"


def read_public_sitemap(url, *, fetch=urllib.request.urlopen, sleep=time.sleep):
    for attempt in range(3):
        delay = 2 ** attempt
        try:
            request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with fetch(request, timeout=20) as res:
                text = res.read().decode('utf-8')
            root = ElementTree.fromstring(text)
            if root.tag.split('}')[-1] != 'urlset' or not any(
                e.tag.split('}')[-1] == 'loc' and (e.text or '').strip() for e in root.iter()
            ):
                raise ValueError("unexpected or empty sitemap")
            return text
        except urllib.error.HTTPError as err:
            if attempt == 2 or err.code not in (429, 500, 502, 503, 504):
                raise
            after = (err.headers or {}).get('Retry-After')
            if after is not None:
                # Defer long or date-based windows to the next run. Never retry early.
                if not after.strip().isdigit() or int(after) > 15:
                    raise
                delay = max(delay, int(after))
        except (TimeoutError, ConnectionResetError):
            if attempt == 2:
                raise
        except urllib.error.URLError as err:
            if attempt == 2 or not isinstance(err.reason, (TimeoutError, ConnectionResetError)):
                raise
        sleep(delay)
