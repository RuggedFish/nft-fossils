"""Tiny stdlib HTTP layer: JSON GET with retries/backoff, rate limiting, key rotation."""
import json
import time
import urllib.error
import urllib.request

from . import __version__

UA = f"nft-fossils/{__version__}"


def get_json(url, headers=None, timeout=30, retries=4, backoff=3.0):
    """GET url, parse JSON. Retries on 429 and network errors; raises on other HTTP codes."""
    last = None
    for attempt in range(retries):
        req = urllib.request.Request(url)
        req.add_header("accept", "application/json")
        req.add_header("User-Agent", UA)
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429:
                last = e
                time.sleep(backoff * (attempt + 1) * 3)
                continue
            raise
        except Exception as e:
            last = e
            time.sleep(backoff * (attempt + 1))
    raise last


def post_json(url, payload, timeout=30, retries=3, backoff=2.0):
    """POST JSON, parse JSON response (for JSON-RPC endpoints)."""
    last = None
    body = json.dumps(payload).encode()
    for attempt in range(retries):
        req = urllib.request.Request(url, data=body, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("User-Agent", UA)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except Exception as e:
            last = e
            time.sleep(backoff * (attempt + 1))
    raise last


def url_alive(url, timeout=10):
    """Probe a media URL: True if it answers with a non-error status."""
    req = urllib.request.Request(url)
    req.add_header("User-Agent", UA)
    req.add_header("Range", "bytes=0-64")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(1)
            return True
    except Exception:
        return False


class RateLimiter:
    def __init__(self, per_minute):
        self.interval = 60.0 / per_minute
        self._next = 0.0

    def wait(self):
        now = time.monotonic()
        if now < self._next:
            time.sleep(self._next - now)
            now = time.monotonic()
        self._next = now + self.interval


class KeyRing:
    """Rotates API keys; overall rate = per_key_per_minute × number of keys."""

    def __init__(self, keys, per_key_per_minute):
        if not keys:
            raise ValueError("no API keys")
        self.keys = list(keys)
        self._i = 0
        self.rpm = per_key_per_minute * len(keys)
        self.limiter = RateLimiter(self.rpm)

    def next(self):
        self.limiter.wait()
        key = self.keys[self._i % len(self.keys)]
        self._i += 1
        return key
