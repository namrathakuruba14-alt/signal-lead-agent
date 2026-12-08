"""
V2 STEP 4 - BUYING SIGNALS (plain code, reads the config)
=========================================================
For each CONFIRMED company (step3_verified.csv):
  A. NEWS signals: the headline signals already quote-checked in step 2
     (signal quote, publisher, date, Google News link, publisher site).
  B. JOB signals: the job board the lead links to from its OWN site (Greenhouse,
     Lever, Ashby, Workable, SmartRecruiters, Recruitee, BambooHR, Pinpoint, Comeet;
     free, no key). If none is linked, the old name guesses on Greenhouse/Lever/Ashby.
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
from sources import ats_jobs, comeet_jobs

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


def guess_confirmed(jobs, website, cfg):
    """A board found by guessing its name counts only if one of its job pages shows the lead's domain."""
    domain = urlparse(website).netloc.lower().removeprefix("www.")
    for _, link, _ in jobs[:3]:
        if not link:
            continue
        try:
            r = net.get(link, cfg, cache_days=1)
        except requests.RequestException:
            continue
        if r.status_code == 200 and domain in r.text.lower():
            return True
    return False


FIELDS = ["company", "signal_id", "strength", "label", "quote", "full_text", "date", "date_type", "link", "source"]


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
                     "date_type": "post date",
                     "source": f'news: {e["publisher"]} ({e["publisher_site"]})'})
    # B. jobs: first the board the lead links to from its own site, then the old name guesses
    jobs, board_used, date_note = ats_jobs.jobs(cfg, name, c["website"])
    if not jobs:
        site = urlparse(c["website"]).netloc.lower().removeprefix("www.").split(".")[0]
        slugs = list(dict.fromkeys([re.sub(r"[^a-z0-9]+", "", name.lower()), site]))
        for b, url in BOARDS.items():
            for sl in slugs:
                r = get(url.format(sl), cfg)
                if r is not None and r.status_code == 200:
                    try:
                        jobs = jobs_for(b, r.json())
                    except ValueError:
                        jobs = []
                    if jobs:
                        board_used = f"{b}/{sl} (name guess)"
                        break
            if jobs:
                break
        if jobs and not guess_confirmed(jobs, c["website"], cfg):
            print(name, "| board", board_used, "not confirmed: no job page shows", c["website"], flush=True)
            jobs, board_used = [], board_used.replace("(name guess)", "(board not confirmed)")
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
                     "date_type": "last updated" if "last updated" in date_note else "post date",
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
    for r in rows:
        r.setdefault("date_type", "post date")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print(f"step 4: {len(rows)} signals so far")
