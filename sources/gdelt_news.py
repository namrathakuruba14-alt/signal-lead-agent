"""
SOURCE: GDELT news search (free, no key)
========================================
Finds news articles from the last ~3 months that match the queries in the
config. One request every 6 seconds (GDELT asks for 1 per 5 seconds).
Returns plain article rows. Deciding WHICH COMPANY an article is about is
the fit check's job (step 3 in v2), not this file's.
Trade-offs: noisy; small companies rarely appear; only recent months;
published dates come from GDELT's crawl, not the article.
"""
import time
import requests

URL = "https://api.gdeltproject.org/api/v2/doc/doc"


def fetch(cfg, src):
    wait = cfg["politeness"]["seconds_between_requests"]
    rows = []
    for q in src["queries"]:
        params = {"query": q + " sourcelang:english", "mode": "artlist", "format": "json",
                  "maxrecords": src.get("max_per_query", 40), "sort": "datedesc",
                  "timespan": src.get("timespan", "3months")}
        for attempt in range(3):
            time.sleep(wait)
            r = requests.get(URL, params=params, timeout=cfg["politeness"]["timeout_seconds"],
                             headers={"User-Agent": cfg["politeness"]["user_agent"]})
            if r.status_code == 200 and r.text.strip().startswith("{"):
                for a in r.json().get("articles", []):
                    rows.append({"title": a["title"], "url": a["url"], "domain": a["domain"],
                                 "date": a["seendate"][:8], "query": q,
                                 "publisher_site": "https://" + a["domain"]})
                break
            time.sleep(wait * 2)           # rate-limited or empty: back off, retry
        else:
            print("gave up on query:", q[:60])
    return rows
