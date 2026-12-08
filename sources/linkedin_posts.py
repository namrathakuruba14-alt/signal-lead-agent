"""
SOURCE: posts on a lead's LinkedIn COMPANY page (paid, harvestapi/linkedin-company-posts)
==========================================================================================
Company LinkedIn page data only: no personal profiles, founder posts,
reactions or comments. Reposts and quote-posts (other people's posts) are off.
- Company page URL: the one the lead links to from its own homepage.
- Last 30 days only (site_news.max_age_days), at most N posts per company.
- Kept per post: company, post link, date, text. Author fields are dropped.
  Saved in <data>/linkedin_posts.json (gitignored), reused for 14 days.
- A signal from a post needs the post link and an EXACT quote (checked), and
  never carries a person's name into the leads file (names are blanked).
"""
import json
import time
from datetime import date, datetime, timezone
from pathlib import Path

import requests

from sources import linkedin_company
from step3_websites import APIFY, credit_used, token

ACTOR = "harvestapi~linkedin-company-posts"


def saved(cfg):
    p = Path(cfg["output"]["data_folder"]) / "linkedin_posts.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def post_date(item):
    for k in ("postedAt", "posted_at", "date", "createdAt"):
        v = item.get(k)
        if isinstance(v, dict):
            v = v.get("timestamp") or v.get("date")
        if isinstance(v, (int, float)):
            return datetime.fromtimestamp(v / 1000, timezone.utc).date().isoformat()
        if isinstance(v, str) and len(v) >= 10:
            return v[:10]
    return ""


def company_post(item):
    """Company-level fields only; any author/person block is dropped."""
    return {"url": item.get("linkedinUrl") or item.get("url") or item.get("postUrl") or "",
            "date": post_date(item), "text": item.get("content") or item.get("text") or ""}


def needed(cfg, leads):
    """leads: [(company, website)] -> [(company, linkedin company url)] not saved in the last 14 days."""
    have, pages = saved(cfg), linkedin_company.saved(cfg)
    days = cfg["politeness"].get("cache_days", 14)
    out = []
    for name, site in leads:
        if name in have and time.time() - have[name]["fetched"] < days * 86400:
            continue
        url = (pages.get(name) or {}).get("linkedin_url") or linkedin_company.company_link(site, cfg)
        if url:
            out.append((name, url))
    return out


def run_actor(cfg, todo, cap_usd, max_posts):
    tok = token()
    h = {"Authorization": f"Bearer {tok}"}
    before, _ = credit_used(tok)
    body = {"targetUrls": [u for _, u in todo], "maxPosts": max_posts, "postedLimit": "month",
            "includeReposts": False, "includeQuotePosts": False, "scrapeReactions": False, "scrapeComments": False}
    r = requests.post(f"{APIFY}/acts/{ACTOR}/runs", headers=h, json=body,
                      params={"maxTotalChargeUsd": cap_usd}, timeout=60)
    if r.status_code >= 400:
        raise SystemExit(f"Apify refused the run ({r.status_code}): {r.text[:300]}. Nothing charged.")
    run = r.json()["data"]
    for _ in range(180):
        if run["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            break
        time.sleep(5)
        run = requests.get(f"{APIFY}/actor-runs/{run['id']}", headers=h, timeout=60).json()["data"]
    items = requests.get(f"{APIFY}/datasets/{run['defaultDatasetId']}/items", headers=h,
                         params={"format": "json", "clean": "true"}, timeout=120).json()
    have = saved(cfg)
    max_age = cfg.get("site_news", {}).get("max_age_days", 30)
    for name, url in todo:
        slug = url.rstrip("/").split("/")[-1].lower()
        mine = [i for i in items if slug in json.dumps(i.get("author") or i.get("company") or i.get("query") or i).lower()]
        posts = [company_post(i) for i in mine]
        posts = [p for p in posts if p["date"] and (date.today() - date.fromisoformat(p["date"])).days <= max_age]
        have[name] = {"fetched": time.time(), "linkedin_url": url, "posts": posts}
    (Path(cfg["output"]["data_folder"]) / "linkedin_posts.json").write_text(json.dumps(have, indent=1), encoding="utf-8")
    time.sleep(15)                      # the run's own cost record is final a few seconds after it ends
    run = requests.get(f"{APIFY}/actor-runs/{run['id']}", headers=h, timeout=60).json()["data"]
    after, _ = credit_used(tok)         # the monthly balance can lag: report the run's own cost
    return run.get("usageTotalUsd"), before, after, run["status"], len(items)
