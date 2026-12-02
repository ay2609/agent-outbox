"""Tiny stdlib HTTP client with retries, gzip and per-host pacing."""
import gzip
import json
import os
import ssl
import time
import urllib.error
import urllib.request
from urllib.parse import urlparse

UA = os.environ.get("TRACKER_USER_AGENT", "funding-tracker/1.0 (personal research; contact: you@example.com)")
_last_hit = {}
_MIN_GAP = {"www.sec.gov": 0.15, "efts.sec.gov": 0.15, "news.google.com": 1.0}

try:
    import certifi  # optional; macOS python.org builds sometimes lack system certs
    _CTX = ssl.create_default_context(cafile=certifi.where())
except Exception:  # noqa: BLE001
    _CTX = ssl.create_default_context()


def get(url, headers=None, timeout=25, retries=3, as_json=False):
    host = urlparse(url).netloc
    gap = _MIN_GAP.get(host, 0.3)
    wait = gap - (time.time() - _last_hit.get(host, 0))
    if wait > 0:
        time.sleep(wait)
    h = {"User-Agent": UA, "Accept-Encoding": "gzip", "Accept": "*/*"}
    h.update(headers or {})
    err = None
    for attempt in range(retries):
        try:
            _last_hit[host] = time.time()
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout, context=_CTX) as r:
                data = r.read()
                if r.headers.get("Content-Encoding") == "gzip":
                    data = gzip.decompress(data)
                text = data.decode("utf-8", errors="replace")
                return json.loads(text) if as_json else text
        except urllib.error.HTTPError as e:
            err = e
            if e.code in (403, 404, 410):
                raise
            time.sleep(2 ** attempt * (5 if e.code == 429 else 1))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            err = e
            time.sleep(2 ** attempt)
    raise err
