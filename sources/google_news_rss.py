"""
SOURCE: Google News RSS (free, no key)
======================================
Headlines + links + dates for each query, newest first, last N days.
Be polite: one request per few seconds, a handful of queries per run.
Google's terms limit this feed to personal, non-commercial use.
Links: Google hides the real article address behind an encrypted token that
a plain fetch cannot decode, so we keep Google's link (it redirects in a
browser) AND the publisher's site (publisher_site column).
Trade-offs: only headline + publisher + date (no article text); about 100
results per query; small companies rarely appear.
"""
import time
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from urllib.parse import quote

import requests


def fetch(cfg, src):
    wait = cfg["politeness"]["seconds_between_requests"]
    days = src.get("days", 90)
    rows = []
    for q in src["queries"]:
        time.sleep(wait)
        url = (f"https://news.google.com/rss/search?q={quote(q + f' when:{days}d')}"
               "&hl=en-US&gl=US&ceid=US:en")
        r = requests.get(url, timeout=cfg["politeness"]["timeout_seconds"],
                         headers={"User-Agent": cfg["politeness"]["user_agent"]})
        if r.status_code != 200:
            print("query failed", r.status_code, q[:60]); continue
        for item in ET.fromstring(r.content).iter("item"):
            title = item.findtext("title", "")
            pub = item.findtext("source", "")
            src_el = item.find("source")
            pub_site = src_el.get("url", "") if src_el is not None else ""
            if pub and title.endswith(" - " + pub):
                title = title[: -len(pub) - 3]
            d = parsedate_to_datetime(item.findtext("pubDate")).strftime("%Y%m%d")
            rows.append({"title": title, "url": item.findtext("link", ""), "domain": pub,
                         "date": d, "query": q, "publisher_site": pub_site})
            if len([x for x in rows if x["query"] == q]) >= src.get("max_per_query", 40):
                break
    return rows
