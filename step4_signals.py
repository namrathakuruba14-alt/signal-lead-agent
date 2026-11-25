"""
V2 STEP 4 - BUYING SIGNALS (plain code, reads the config)
=========================================================
For each CONFIRMED company (step3_verified.csv):
  A. NEWS signals: the headline signals already quote-checked in step 2
     (signal quote, publisher, date, Google News link, publisher site).
  B. JOB signals: public job boards (Greenhouse, Lever, Ashby; free, no key).
     Board names tried: the company name and the website name.
     A job counts for a "jobs" signal if its title contains one of that
     signal's phrases. Quote = the job title, link = the job post, date =
     the date the board gives (or "not found").
     A signal with `min_count` needs that many matching jobs (a "spree").
Signals older than their max age (config) are dropped.
Output: <data>/step4_signals.csv  (one row per signal found)
Run:  $env:LEAD_CONFIG="configs/gather.yaml"; python step4_signals.py
"""
import csv
import json
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

from config import load_config

BOARDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
}
last = [0.0]


def get(url, cfg, gap=3):
    w = gap - (time.time() - last[0])
    if w > 0:
        time.sleep(w)
    try:
        return requests.get(url, timeout=cfg["politeness"]["timeout_seconds"],
                            headers={"User-Agent": cfg["politeness"]["user_agent"]})
    except requests.RequestException:
        return None
    finally:
        last[0] = time.time()


def jobs_for(board, data):
    """Returns list of (title, url, yyyymmdd or '')."""
    out = []
    if board == "greenhouse":
        for j in data.get("jobs", []):
            out.append((j["title"], j.get("absolute_url", ""), (j.get("first_published") or j.get("updated_at") or "")[:10].replace("-", "")))
    elif board == "lever":
        for j in data if isinstance(data, list) else []:
            d = datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc).strftime("%Y%m%d") if j.get("createdAt") else ""
            out.append((j["text"], j.get("hostedUrl", ""), d))
    elif board == "ashby":
        for j in data.get("jobs", []):
            out.append((j["title"], j.get("jobUrl", ""), (j.get("publishedAt") or "")[:10].replace("-", "")))
    return out


def age(d):
    return (date.today() - datetime.strptime(d, "%Y%m%d").date()).days if d else None


def main():
    cfg = load_config()
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    default_age = cfg["scoring"]["signal_max_age_days"]
    sigs = {s["id"]: s for s in cfg["signals"]}
    confirmed = [r for r in csv.DictReader(open(data / "step3_verified.csv", encoding="utf-8")) if r["status"] == "confirmed"]
    evidence = {r["company"]: json.loads(r["evidence_json"]) for r in csv.DictReader(open(data / "step2_companies.csv", encoding="utf-8"))}
    rows = []
    for c in confirmed:
        name = c["company"]
        # A. news
        for e in evidence.get(name, []):
            s = sigs.get(e["signal_id"])
            if not s or age(e["date"]) > s.get("max_age_days", default_age):
                continue
            rows.append({"company": name, "signal_id": s["id"], "strength": s["strength"], "label": s["label"],
                         "quote": e["signal_quote"], "full_text": e["title"], "date": e["date"], "link": e["url"],
                         "source": f'news: {e["publisher"]} ({e["publisher_site"]})'})
        # B. jobs
        site = urlparse(c["website"]).netloc.lower().removeprefix("www.").split(".")[0]
        slugs = list(dict.fromkeys([re.sub(r"[^a-z0-9]+", "", name.lower()), site]))
        jobs, board_used = [], ""
        for b, url in BOARDS.items():
            for sl in slugs:
                r = get(url.format(sl), cfg)
                if r is not None and r.status_code == 200:
                    try:
                        jobs = jobs_for(b, r.json())
                    except ValueError:
                        jobs = []
                    if jobs:
                        board_used = f"{b}/{sl}"
                        break
            if jobs:
                break
        for s in cfg["signals"]:
            if s["source_type"] != "jobs":
                continue
            hits = [j for j in jobs if any(p in j[0].lower() for p in s["phrases"])]
            hits = [j for j in hits if not j[2] or age(j[2]) <= s.get("max_age_days", default_age)]
            if not hits or len(hits) < s.get("min_count", 1):
                continue
            hits.sort(key=lambda j: j[2], reverse=True)
            t, link, d = hits[0]
            quote = t if len(hits) == 1 else f"{t} (+{len(hits) - 1} more matching jobs)"
            rows.append({"company": name, "signal_id": s["id"], "strength": s["strength"], "label": s["label"],
                         "quote": t, "full_text": quote, "date": d or miss, "link": link,
                         "source": f"jobs: {board_used}, {len(hits)} matching"})
        print(name, "| jobs board:", board_used or "none found", "| signals:",
              [r["signal_id"] for r in rows if r["company"] == name], flush=True)
    with open(data / "step4_signals.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"{len(rows)} signals for {len({r['company'] for r in rows})} of {len(confirmed)} companies")


if __name__ == "__main__":
    main()
