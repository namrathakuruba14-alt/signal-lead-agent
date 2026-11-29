"""
V2 STEP 3 - FIND AND VERIFY EACH COMPANY'S WEBSITE (web search via Apify)
=========================================================================
For each company whose fit is "likely" or "unclear":
  1. SEARCH: one query  "<company name>" <sector word from config>  sent to
     Apify's Google search actor (paid per search, from the free monthly
     credit). Results are saved, so a company is never searched twice.
  2. SKIP: directory, news and social sites (config skip list + every news
     publisher seen in step 1). They are never visited.
  3. VERIFY the top N remaining sites (slowly, robots.txt respected).
     A site counts only if BOTH are true, and both quotes are saved:
       NAME   the company name is in the page title, og:site_name, H1 or
              the copyright line            -> name_quote
       SECTOR one of the config's sector_terms is in the top of the page
              (title, description, H1, first N characters of text with
              menus removed)                -> sector_quote
  4. SAVE the full homepage and About page text (menus removed, footer kept).
Different sites are checked in parallel; each site gets one request at a time.
Cost control: run.py shows the estimate and needs your approval; searches are
saved and never paid for twice. No domains are ever guessed. Called by run.py.
Output: <data>/step3_websites.csv, step3_search_raw.json, step3_pages/
"""
import csv
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import requests
import yaml

import llm
import net
from config import load_config
from pagetext import clean_page, page_file_text, squash

APIFY = "https://api.apify.com/v2"
GENERIC_TAIL = {"systems", "security", "software", "technologies", "technology", "labs", "ai", "networks", "group"}


def token():
    llm.load_env()
    t = os.environ.get("APIFY_API_TOKEN", "").strip().strip('"').strip("'")
    if not t:
        raise SystemExit("No APIFY_API_TOKEN in .env. Nothing was run.")
    return t


def credit_used(tok):
    d = requests.get(f"{APIFY}/users/me/limits", headers={"Authorization": f"Bearer {tok}"}, timeout=30).json()["data"]
    return d["current"]["monthlyUsageUsd"], d["limits"]["maxMonthlyUsageUsd"]


def apify_search(queries, ws, tok, full=False):
    h = {"Authorization": f"Bearer {tok}"}
    body = {"queries": "\n".join(queries), "maxPagesPerQuery": 1, "countryCode": "us", "languageCode": "en",
            "mobileResults": False, "includeUnfilteredResults": False, "saveHtml": False,
            "saveHtmlToKeyValueStore": False, "focusOnPaidAds": False, "maximumLeadsEnrichmentRecords": 0}
    r = requests.post(f"{APIFY}/acts/{ws['actor']}/runs", headers=h, json=body, timeout=60,
                      params={"maxTotalChargeUsd": ws["max_charge_usd_per_run"]})
    if r.status_code >= 400:
        raise SystemExit(f"Apify refused the run ({r.status_code}): {r.text[:300]}. Nothing charged.")
    run = r.json()["data"]
    for _ in range(120):
        if run["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            break
        time.sleep(5)
        run = requests.get(f"{APIFY}/actor-runs/{run['id']}", headers=h, timeout=60).json()["data"]
    if run["status"] != "SUCCEEDED":
        raise SystemExit(f"Apify run ended with status {run['status']}.")
    items = requests.get(f"{APIFY}/datasets/{run['defaultDatasetId']}/items", headers=h,
                         params={"format": "json", "clean": "true"}, timeout=120).json()
    res = {i.get("searchQuery", {}).get("term", ""):
           (i.get("organicResults", []) if full else [o.get("url", "") for o in i.get("organicResults", [])])
           for i in items}
    return res, run.get("usageTotalUsd"), run.get("chargedEventCounts")


def allowed(url, cfg):
    p = urlparse(url)
    rp = robotparser.RobotFileParser()
    try:
        for _ in range(3):                  # a server error is often temporary: try again
            r = net.get(f"{p.scheme}://{p.netloc}/robots.txt", cfg)
            if r.status_code < 500:
                break
        if r.status_code >= 500:
            return False                    # robots.txt unreadable: do not fetch (web standard)
        if r.status_code >= 400:
            return True                     # no robots.txt: allowed
        rp.parse(r.text.splitlines())
        return rp.can_fetch(cfg["politeness"]["user_agent"], url)
    except requests.RequestException:
        return True


def name_variants(name):
    words = name.split()
    out = [name]
    while len(words) > 1 and words[-1].lower() in GENERIC_TAIL:
        words = words[:-1]
        out.append(" ".join(words))
    return out


def name_regex(n):
    return re.compile(r"(?<![A-Za-z0-9-])" + r"\s+".join(re.escape(w) for w in n.split()) + r"(?![A-Za-z0-9-])", re.I)


def snippet(text, m, width=70):
    s, e = max(0, m.start() - width), min(len(text), m.end() + width)
    return text[s:e].strip()


def verify(name, head, body, ver):
    """Returns (ok, reason, name_quote, sector_quote, term)."""
    places = [head["title"], head["site_name"], head["h1"]]
    places += [l for l in body.split("\n") if "©" in l or "copyright" in l.lower()]
    name_quote = ""
    for v in name_variants(name):
        rx = name_regex(v)
        for p in places:
            m = rx.search(p)
            if m:
                name_quote = snippet(p, m)
                break
        if name_quote:
            break
    if not name_quote:
        return False, "name not in title, site name, H1 or copyright line", "", "", ""
    top = [head["title"], head["description"], head["h1"]] + body[: ver["top_chars"]].split("\n")
    for term in ver["sector_terms"]:
        rx = re.compile(r"(?<![A-Za-z])" + re.escape(term) + r"(?![A-Za-z])", re.I)
        for p in top:
            m = rx.search(p)
            if m:
                return True, "", name_quote, snippet(p, m), term
    return False, "name found but no config sector term in top of page", name_quote, "", ""


def about_url(home_url, links):
    host = urlparse(home_url).netloc
    for label, href in links:
        path = urlparse(href.lower()).path
        if re.search(r"/(about|about-us|company|who-we-are|our-story)/?$", path) or \
                label.lower() in ("about", "about us", "company", "our story", "who we are"):
            full = urljoin(home_url, href).split("#")[0]
            if urlparse(full).netloc == host:
                return full
    return None


def slug(n):
    return re.sub(r"[^a-z0-9]+", "", n.lower())


def check_company(c, urls, query, cfg, skip, added, pages):
    """Verify one company's site from its saved search results. Runs in parallel."""
    ws, ver, miss = cfg["website_search"], cfg["verification"], cfg["missing_value_text"]
    name = c["company"]
    sites, skipped, netloc = [], [], {}
    for u in urls:
        host = urlparse(u).netloc.lower().removeprefix("www.")
        if not host or host in sites or host in skipped:
            continue
        if any(host == s or host.endswith("." + s) for s in skip):
            skipped.append(host)
        else:
            sites.append(host)
            netloc[host] = urlparse(u).netloc.lower()       # fetch exactly as found (keeps "www.")
    found_by = "search"
    if name in added:                                       # the user's site replaces the search results
        host = urlparse(added[name]).netloc.lower().removeprefix("www.")
        sites, netloc, found_by = [host], {host: urlparse(added[name]).netloc.lower()}, "added by user"
    row = {"company": name, "fit": c["fit"], "query": query, "sites_checked": "", "sites_skipped": " ".join(skipped),
           "website": miss, "status": "failed", "reason": "", "name_quote": "", "sector_quote": "", "sector_term": "",
           "home_file": "", "about_file": "", "about_url": "", "found_by": found_by}
    reasons = []
    if not urls:
        reasons.append("no search results")
    elif not sites:
        reasons.append("all results were news/directory/social sites")
    for host in sites[: ws["results_to_check"]]:
        row["sites_checked"] += host + " "
        url = f"https://{netloc[host]}/"
        try:
            if not allowed(url, cfg):
                reasons.append(f"{host}: blocked by robots.txt")
                continue
            r = net.get(url, cfg)
            if r.status_code != 200:
                reasons.append(f"{host}: HTTP {r.status_code}")
                continue
            head, body, links = clean_page(r.text)
            ok, why, nq, sq, term = verify(name, head, body, ver)
            if not ok:
                reasons.append(f"{host}: {why}")
                continue
            s = slug(name)
            (pages / f"{s}_home.txt").write_text(page_file_text(head, body), encoding="utf-8")
            row.update(website=r.url.split("?")[0], status="verified", name_quote=nq, sector_quote=sq,
                       sector_term=term, home_file=f"{s}_home.txt")
            au = about_url(r.url, links)
            if au and allowed(au, cfg):
                ar = net.get(au, cfg)
                if ar.status_code == 200:
                    ah, ab, _ = clean_page(ar.text)
                    (pages / f"{s}_about.txt").write_text(page_file_text(ah, ab), encoding="utf-8")
                    row.update(about_file=f"{s}_about.txt", about_url=au)
            break
        except requests.RequestException as e:
            reasons.append(f"{host}: {type(e).__name__}")
        except Exception as e:                              # one broken page must not stop the run
            reasons.append(f"{host}: could not read page ({type(e).__name__})")
    if row["status"] != "verified":
        row["reason"] = "; ".join(reasons)
    return row


def queries_for(companies, cfg):
    word = cfg["website_search"]["sector_word"]
    return {c["company"]: f'"{c["company"]}" {word}' for c in companies}


def saved_searches(data):
    p = Path(data) / "step3_search_raw.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def added_websites(cfg):
    p = Path(cfg["output"].get("added_websites", ""))
    if not p.is_file():
        return {}
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("added") or {}


def searches_needed(cfg, companies):
    """Queries that are not saved yet (the only ones that cost anything)."""
    raw, added = saved_searches(cfg["output"]["data_folder"]), added_websites(cfg)
    return [q for n, q in queries_for(companies, cfg).items() if q not in raw and n not in added]


def run(cfg, companies, allow_searches):
    """Search (only what is not saved, up to allow_searches) and verify these companies.
    Returns how many new searches were paid for."""
    ws = cfg["website_search"]
    data = Path(cfg["output"]["data_folder"])
    pages = data / "step3_pages"
    pages.mkdir(parents=True, exist_ok=True)

    raw = saved_searches(data)
    query = queries_for(companies, cfg)
    added = added_websites(cfg)
    todo = searches_needed(cfg, companies)
    if len(todo) > allow_searches:
        raise SystemExit(f"{len(todo)} new searches needed, only {allow_searches} approved. Nothing was run.")
    if todo:
        tok = token()
        before, limit = credit_used(tok)
        print(f"Apify credit used before: ${before:.4f} of ${limit}. Searching {len(todo)} companies...")
        res, cost, _ = apify_search(todo, ws, tok)
        raw.update(res)
        (data / "step3_search_raw.json").write_text(json.dumps(raw, indent=1), encoding="utf-8")
        after, _ = credit_used(tok)
        print(f"Apify run cost: ${cost}. Credit used after: ${after:.4f}")
    else:
        print("All searches already saved: nothing paid.")

    news = {urlparse(r["publisher_site"]).netloc.lower().removeprefix("www.")
            for r in csv.DictReader(open(data / "step1_articles.csv", encoding="utf-8")) if r.get("publisher_site")}
    skip = set(ws["skip_sites"]) | news

    out_path = data / "step3_websites.csv"
    done = {r["company"]: r for r in csv.DictReader(open(out_path, encoding="utf-8"))} if out_path.exists() else {}
    with ThreadPoolExecutor(max_workers=cfg.get("run", {}).get("parallel_sites", 8)) as pool:
        jobs = [pool.submit(check_company, c, raw.get(query[c["company"]], []), query[c["company"]],
                            cfg, skip, added, pages) for c in companies]
        for j in jobs:
            row = j.result()
            done[row["company"]] = row
            print(row["status"], row["company"], "|", row["website"], "|", row["reason"][:60], flush=True)
    if done:
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(next(iter(done.values())).keys()))
            w.writeheader()
            w.writerows(done.values())
    return len(todo)
