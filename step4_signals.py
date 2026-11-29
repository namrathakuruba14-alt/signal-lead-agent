"""
V2 STEP 4 - BUYING SIGNALS (plain code, reads the config)
=========================================================
For each CONFIRMED company (step3_verified.csv):
  A. NEWS signals: the headline signals already quote-checked in step 2
     (signal quote, publisher, date, Google News link, publisher site).
  B. JOB signals: public job boards (Greenhouse, Lever, Ashby; free, no key).
     If none of those has the company, its Comeet page (linked from its own site).
     Board names tried: the company name and the website name.
     A job counts for a "jobs" signal if its title contains one of that
     signal's phrases. Quote = the job title, link = the job post, date =
     the date the board gives (or "not found").
     A signal with `min_count` needs that many matching jobs (a "spree").
Signals older than their max age (config) are dropped.
Output: <data>/step4_signals.csv (one row per signal found). Called by run.py.
"""
import csv
import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

import requests

import net
from config import load_config
from sources import comeet_jobs

BOARDS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
}

def get(url, cfg):
    try:
        return net.get(url, cfg, cache_days=1)          # job posts change daily
    except requests.RequestException:
        return None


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


FIELDS = ["company", "signal_id", "strength", "label", "quote", "full_text", "date", "link", "source"]


def signals_for(c, evidence, cfg):
    miss = cfg["missing_value_text"]
    default_age = cfg["scoring"]["signal_max_age_days"]
    sigs = {s["id"]: s for s in cfg["signals"]}
    name, rows = c["company"], []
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
    date_note = ""
    if not jobs and cfg.get("job_boards", {}).get("comeet", True):
        jobs, url = comeet_jobs.jobs(c["website"], cfg)
        if jobs:
            board_used, date_note = "comeet/" + url.split("/jobs/")[1], ", date = last updated"
    for s in cfg["signals"]:
        if s["source_type"] != "jobs":
            continue
        hits = [j for j in jobs if any(p in j[0].lower() for p in s["phrases"])]
        hits = [j for j in hits if not j[2] or age(j[2]) <= s.get("max_age_days", default_age)]
        if not hits or len(hits) < s.get("min_count", 1):
            continue
        hits.sort(key=lambda j: j[2], reverse=True)
        t, link, d = hits[0]
        full = t if len(hits) == 1 else f"{t} (+{len(hits) - 1} more matching jobs)"
        rows.append({"company": name, "signal_id": s["id"], "strength": s["strength"], "label": s["label"],
                     "quote": t, "full_text": full, "date": d or miss, "link": link,
                     "source": f"jobs: {board_used}, {len(hits)} matching{date_note}"})
    print(name, "| jobs board:", board_used or "none", "| signals:", len(rows), flush=True)
    return rows


def run(cfg, names):
    """Add signals for these confirmed companies to step4_signals.csv."""
    data = Path(cfg["output"]["data_folder"])
    confirmed = [r for r in csv.DictReader(open(data / "step3_verified.csv", encoding="utf-8"))
                 if r["status"] == "confirmed" and r["company"] in names]
    evidence = {r["company"]: json.loads(r["evidence_json"])
                for r in csv.DictReader(open(data / "step2_companies.csv", encoding="utf-8"))}
    path = data / "step4_signals.csv"
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8")) if r["company"] not in names] if path.exists() else []
    with ThreadPoolExecutor(max_workers=8) as pool:
        for found in pool.map(lambda c: signals_for(c, evidence, cfg), confirmed):
            rows += found
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    print(f"step 4: {len(rows)} signals so far")
