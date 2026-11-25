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
Cost control: max_searches per run (config), Apify's own spending cap per
run, and the credit used is printed before and after.

Run (PowerShell):
    $env:LEAD_CONFIG="configs/gather.yaml"
    python step3_websites.py failed     # only companies that failed before
    python step3_websites.py all        # everyone not searched yet
Output: <data>/step3_websites.csv, step3_search_raw.json, step3_pages/
"""
import csv
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib import robotparser
from urllib.parse import urljoin, urlparse

import requests

import llm
from config import load_config
from pagetext import clean_page, page_file_text, squash

APIFY = "https://api.apify.com/v2"
GENERIC_TAIL = {"systems", "security", "software", "technologies", "technology", "labs", "ai", "networks", "group"}
last_fetch = [0.0]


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


def polite_get(url, cfg):
    gap = time.time() - last_fetch[0]
    wait = cfg["politeness"]["seconds_between_requests"]
    if gap < wait:
        time.sleep(wait - gap)
    try:
        return requests.get(url, timeout=cfg["politeness"]["timeout_seconds"],
                            headers={"User-Agent": cfg["politeness"]["user_agent"]})
    finally:
        last_fetch[0] = time.time()


def allowed(url, cfg):
    p = urlparse(url)
    rp = robotparser.RobotFileParser()
    try:
        r = polite_get(f"{p.scheme}://{p.netloc}/robots.txt", cfg)
        if r.status_code >= 400:
            return True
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


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    cfg = load_config()
    ws, ver = cfg["website_search"], cfg["verification"]
    data = Path(cfg["output"]["data_folder"])
    pages = data / "step3_pages"
    pages.mkdir(parents=True, exist_ok=True)
    miss = cfg["missing_value_text"]

    companies = [r for r in csv.DictReader(open(data / "step2_companies.csv", encoding="utf-8"))
                 if r["fit"] in ("likely", "unclear")]
    if mode == "failed":
        names = set(cfg.get("website_search", {}).get("retry_first", []))
        companies = [c for c in companies if c["company"] in names]

    raw_path = data / "step3_search_raw.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8")) if raw_path.exists() else {}
    query = {c["company"]: f'"{c["company"]}" {ws["sector_word"]}' for c in companies}
    todo = [q for n, q in query.items() if q not in raw][: ws["max_searches"]]

    tok = token()
    before, limit = credit_used(tok)
    print(f"Apify credit used before: ${before:.4f} of ${limit} this month")
    if todo:
        print(f"Searching {len(todo)} companies (cap {ws['max_searches']})...")
        res, cost, events = apify_search(todo, ws, tok)
        raw.update(res)
        raw_path.write_text(json.dumps(raw, indent=1), encoding="utf-8")
        print(f"Apify run cost: ${cost}  events: {events}")

    news = {urlparse(r["publisher_site"]).netloc.lower().removeprefix("www.")
            for r in csv.DictReader(open(data / "step1_articles.csv", encoding="utf-8")) if r.get("publisher_site")}
    skip = set(ws["skip_sites"]) | news

    added_path = Path(cfg["output"].get("added_websites", ""))
    added = {}
    if added_path.is_file():
        import yaml
        added = (yaml.safe_load(added_path.read_text(encoding="utf-8")) or {}).get("added") or {}

    out_path = data / "step3_websites.csv"
    done = {r["company"]: r for r in csv.DictReader(open(out_path, encoding="utf-8"))} if out_path.exists() else {}
    for c in companies:
        name = c["company"]
        if name in done and done[name].get("query") == query[name] and done[name]["status"] == "verified"                 and done[name].get("found_by") == ("added by user" if name in added else "search"):
            continue                                   # already verified from this search
        urls = raw.get(query[name], [])
        sites, skipped, netloc = [], [], {}
        for u in urls:
            host = urlparse(u).netloc.lower().removeprefix("www.")
            if not host or host in sites or host in skipped:
                continue
            if any(host == s or host.endswith("." + s) for s in skip):
                skipped.append(host)
            else:
                sites.append(host)
                netloc[host] = urlparse(u).netloc.lower()   # fetch exactly as found (keeps "www.")
        found_by = "search"
        if name in added:                                    # the user's site replaces the search results
            host = urlparse(added[name]).netloc.lower().removeprefix("www.")
            sites, netloc, found_by = [host], {host: urlparse(added[name]).netloc.lower()}, "added by user"
        row = {"company": name, "fit": c["fit"], "query": query[name], "sites_checked": "", "sites_skipped": " ".join(skipped),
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
                    reasons.append(f"{host}: blocked by robots.txt"); continue
                r = polite_get(url, cfg)
                if r.status_code != 200:
                    reasons.append(f"{host}: HTTP {r.status_code}"); continue
                head, body, links = clean_page(r.text)
                ok, why, nq, sq, term = verify(name, head, body, ver)
                if not ok:
                    reasons.append(f"{host}: {why}"); continue
                s = slug(name)
                (pages / f"{s}_home.txt").write_text(page_file_text(head, body), encoding="utf-8")
                row.update(website=r.url.split("?")[0], status="verified", name_quote=nq, sector_quote=sq,
                           sector_term=term, home_file=f"{s}_home.txt")
                au = about_url(r.url, links)
                if au and allowed(au, cfg):
                    ar = polite_get(au, cfg)
                    if ar.status_code == 200:
                        ah, ab, _ = clean_page(ar.text)
                        (pages / f"{s}_about.txt").write_text(page_file_text(ah, ab), encoding="utf-8")
                        row.update(about_file=f"{s}_about.txt", about_url=au)
                break
            except requests.RequestException as e:
                reasons.append(f"{host}: {type(e).__name__}")
        if row["status"] != "verified":
            row["reason"] = "; ".join(reasons)
        done[name] = row
        print(row["status"], name, "|", row["website"], "|", row["reason"][:90], flush=True)
        with open(out_path, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=list(row.keys()))
            w.writeheader()
            w.writerows(done.values())

    after, _ = credit_used(tok)
    ok = sum(1 for r in done.values() if r["status"] == "verified")
    print(f"verified {ok} of {len(done)}")
    print(f"Apify credit used after: ${after:.4f} (this run: ${after - before:.4f})")


if __name__ == "__main__":
    main()
