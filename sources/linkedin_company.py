"""
SOURCE: LinkedIn COMPANY pages (paid, Apify actor harvestapi/linkedin-company)
==============================================================================
Company LinkedIn page data only. No personal profiles, no founder posts.
- The LinkedIn company URL is taken from the lead's OWN homepage (free), so no
  name search is needed. Leads without such a link are skipped.
- One paid result per company ($0.004, Apify free tier), spending cap per run.
- A size counts only if the LinkedIn page's own website matches the lead's
  verified domain. It is kept as the RANGE LinkedIn shows (e.g. "51-200"),
  never turned into one number.
- Raw results are saved in <data>/linkedin_company.json (gitignored) and
  reused for 14 days, so a company is never paid for twice.
"""
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

import net
from step3_websites import APIFY, credit_used, token

ACTOR = "harvestapi~linkedin-company"
LINK = re.compile(r"https?://(?:[a-z]{2,3}\.)?linkedin\.com/company/[A-Za-z0-9_\-%.]+")
LABEL = "LinkedIn company page, range"


def host(u):
    return urlparse(u if "//" in u else "https://" + u).netloc.lower().removeprefix("www.")


def company_link(website, cfg):
    """The LinkedIn company page the lead links to from its own homepage, or None."""
    try:
        r = net.get(website, cfg)
    except requests.RequestException:
        return None
    links = sorted({m.rstrip("/").replace("://linkedin", "://www.linkedin") for m in LINK.findall(r.text)})
    return links[0] if links else None


def saved(cfg):
    p = Path(cfg["output"]["data_folder"]) / "linkedin_company.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def fresh(entry, cfg):
    return time.time() - entry["fetched"] < cfg["politeness"].get("cache_days", 14) * 86400


def needed(cfg, leads):
    """leads: [(company, website)] -> [(company, website, linkedin url)] not saved yet."""
    have = saved(cfg)
    out = []
    for name, site in leads:
        if name in have and fresh(have[name], cfg):
            continue
        url = company_link(site, cfg)
        if url:
            out.append((name, site, url))
    return out


def run_actor(cfg, todo, cap_usd):
    """Pay for these companies. Returns (cost in USD, credit before, credit after)."""
    tok = token()
    h = {"Authorization": f"Bearer {tok}"}
    before, _ = credit_used(tok)
    r = requests.post(f"{APIFY}/acts/{ACTOR}/runs", headers=h, json={"companies": [u for _, _, u in todo]},
                      params={"maxTotalChargeUsd": cap_usd}, timeout=60)
    if r.status_code >= 400:
        raise SystemExit(f"Apify refused the run ({r.status_code}): {r.text[:300]}. Nothing charged.")
    run = r.json()["data"]
    for _ in range(120):
        if run["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            break
        time.sleep(5)
        run = requests.get(f"{APIFY}/actor-runs/{run['id']}", headers=h, timeout=60).json()["data"]
    items = requests.get(f"{APIFY}/datasets/{run['defaultDatasetId']}/items", headers=h,
                         params={"format": "json", "clean": "true"}, timeout=120).json()
    have = saved(cfg)
    for name, site, url in todo:
        slug = url.rstrip("/").split("/")[-1].lower()
        item = next((i for i in items if slug in json.dumps(i).lower()), None)
        have[name] = {"fetched": time.time(), "linkedin_url": url, "item": company_only(item)}
    (Path(cfg["output"]["data_folder"]) / "linkedin_company.json").write_text(json.dumps(have, indent=1), encoding="utf-8")
    time.sleep(15)                      # the run's own cost record is final a few seconds after it ends
    run = requests.get(f"{APIFY}/actor-runs/{run['id']}", headers=h, timeout=60).json()["data"]
    after, _ = credit_used(tok)         # the monthly balance can lag: report the run's own cost
    return run.get("usageTotalUsd"), before, after, run["status"]


def company_only(item):
    """Keep company-level fields only (no people lists)."""
    if not item:
        return None
    keep = ("name", "universalName", "linkedinUrl", "website", "websiteUrl", "employeeCount",
            "employeeCountRange", "staffCountRange", "staffCount", "companySize", "headquarter", "locations")
    return {k: v for k, v in item.items() if k in keep}


def range_text(item):
    """The employee range exactly as LinkedIn shows it, e.g. '51-200'."""
    for k in ("employeeCountRange", "staffCountRange", "companySize"):
        v = item.get(k)
        if isinstance(v, dict):
            lo, hi = v.get("start"), v.get("end")
            if lo is not None:
                return f"{lo}-{hi}" if hi else f"{lo}+"
        elif v:
            return str(v)
    return None


def size_for(cfg, company, website):
    """(range text, bounds (low, high or None), quote, link) or (None, reason)."""
    entry = saved(cfg).get(company)
    if not entry or not entry.get("item"):
        return None, "no LinkedIn result"
    item = entry["item"]
    site = item.get("website") or item.get("websiteUrl") or ""
    if not site or host(site) != host(website):
        return None, f"LinkedIn website {host(site) or 'missing'} does not match {host(website)}"
    rng = range_text(item)
    if not rng:
        return None, "no employee range on the LinkedIn page"
    nums = [int(x.replace(",", "")) for x in re.findall(r"\d[\d,]*", rng)]
    bounds = (nums[0], nums[1] if len(nums) > 1 else None)
    return rng, bounds, f"Company size {rng} employees (website: {host(site)})", entry["linkedin_url"]
