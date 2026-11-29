"""
POLITE, SAVED FETCHING (shared by the v2 steps)
===============================================
- ONE request at a time per site, with a gap between two requests to the same
  site (politeness.same_site_seconds). DIFFERENT sites can be fetched at the
  same time, so a run is fast without being rude to anyone.
- Every successful answer (and "page not found") is saved under
  <data>/cache/ and reused for `cache_days`. Reused pages cost no waiting.
"""
import hashlib
import json
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

_locks, _last, _guard = {}, {}, threading.Lock()


class Page:
    def __init__(self, status_code, url, text):
        self.status_code, self.url, self.text = status_code, url, text

    def json(self):
        return json.loads(self.text)


def _site(url):
    return urlparse(url).netloc.lower().removeprefix("www.")


def get(url, cfg, cache_days=None):
    pol = cfg["politeness"]
    days = pol.get("cache_days", 14) if cache_days is None else cache_days
    folder = Path(cfg["output"]["data_folder"]) / "cache"
    path = folder / (hashlib.sha1(url.encode()).hexdigest() + ".json")
    if path.is_file() and time.time() - path.stat().st_mtime < days * 86400:
        d = json.loads(path.read_text(encoding="utf-8"))
        return Page(d["status"], d["url"], d["text"])
    site = _site(url)
    with _guard:
        lock = _locks.setdefault(site, threading.Lock())
    with lock:
        wait = pol.get("same_site_seconds", 5) - (time.time() - _last.get(site, 0))
        if wait > 0:
            time.sleep(wait)
        try:
            r = requests.get(url, timeout=pol["timeout_seconds"], headers={"User-Agent": pol["user_agent"]})
        finally:
            _last[site] = time.time()
    if r.status_code in (200, 404):
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"status": r.status_code, "url": r.url, "text": r.text}), encoding="utf-8")
    return Page(r.status_code, r.url, r.text)
