"""
SOURCE: Comeet public careers pages (free, no key)
==================================================
Comeet pages look like comeet.com/jobs/<company>/<id>. The id cannot be
guessed, so the link is taken from the company's OWN website: homepage ->
careers page -> the Comeet link on it.
Polite: robots.txt is read first (if it cannot be read, the page is skipped),
one request at a time per site, pages saved for a day.
Only job title, job link and "last updated" date are kept. Comeet shows when a
posting was last UPDATED, not when it was first posted.
"""
import json
import re
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

import net
from step3_websites import allowed

BOARD = re.compile(r"https?://(?:www\.)?comeet\.com/jobs/[\w\-]+/[0-9A-Fa-f]{2}\.[0-9A-Fa-f]{3}")


def fetch(url, cfg):
    if not allowed(url, cfg):
        return None
    r = net.get(url, cfg, cache_days=1)
    return r if r.status_code == 200 else None


def find_board(website, cfg):
    home = fetch(website, cfg)
    if home is None:
        return None
    m = BOARD.search(home.text)
    if m:
        return m.group(0)
    host = urlparse(home.url).netloc.removeprefix("www.")
    links = []
    for a in BeautifulSoup(home.text, "html.parser").find_all("a", href=True):
        full = urljoin(home.url, a["href"]).split("#")[0]
        if re.search(r"career|/jobs\b|join-us", full, re.I) and urlparse(full).netloc.removeprefix("www.").endswith(host):
            links.append(full)
    for link in list(dict.fromkeys(links))[:2] or [urljoin(home.url, "/careers")]:
        page = fetch(link, cfg)
        if page is not None:
            m = BOARD.search(page.text)
            if m:
                return m.group(0)
    return None


def parse(html):
    """[(title, url, yyyymmdd last updated)] from a Comeet company page."""
    for m in re.finditer(r"COMPANY_POSITIONS_DATA\s*=\s*", html):
        try:
            data, _ = json.JSONDecoder().raw_decode(html[m.end():])
        except ValueError:
            continue
        return [(p["name"], p.get("url_comeet_hosted_page") or p.get("url_active_page") or "",
                 (p.get("time_updated") or "")[:10].replace("-", "")) for p in data]
    return []


def jobs(website, cfg):
    """Returns (jobs, board_url). ([], "") when the company has no Comeet page."""
    try:
        board = find_board(website, cfg)
        page = fetch(board, cfg) if board else None
    except requests.RequestException:
        return [], ""
    return (parse(page.text), board) if page is not None else ([], "")
