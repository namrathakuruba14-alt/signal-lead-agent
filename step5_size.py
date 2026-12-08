"""
V2 STEP 5a - COMPANY SIZE (any config). A number only from something that states it.
===================================================================================
For every confirmed company, in this order, stopping at the first that works:
  0. USER      configs/<name>_added_sizes.yaml        "size added by user"
  1. OWN PAGES homepage, About, careers, team or company pages state the
               headcount ("we are 150 people", "a team of 80")  "size from page"
  2. TICKER    a page or headline shows a stock ticker next to the name
  3. WIKIPEDIA the article mentions the verified web address and has an
               employee count                          "size from page"
  4. SEARCH    at most ONE paid search "<company> number of employees"
               (run.py shows the estimate and asks first). LinkedIn results
               and AI answers are ignored. A number counts only if the result's
               page is fetched, is about this company (name in its address,
               verified web address on the page) and states
               "<number> employees" right after the name.   "size from page"
  5. LINKEDIN COMPANY PAGE (paid, run separately for leads still unknown): the
               employee RANGE LinkedIn shows, only if that page's website matches
               the verified domain          "LinkedIn company page, range"
  6. otherwise "not found". Never guessed.
Company LinkedIn page data only: no personal profiles. LinkedIn search results
and people-data directories that build headcounts from profiles
(size_check.skip_sources) are never read.

size_status:
  known (page link) / known (added by user)
  estimated from funding headline     no number; the headline's funding or
                                      valuation is quoted as a clue only
  unknown, confirm before outreach
A found number that clearly clashes with the funding clue (thresholds in the
config) is flagged, marked unknown and NOT used to drop the company.
Out of range = ticker, or a trusted number above employees_max / below
employees_min. "not found" is never dropped.
Output: <data>/step5_size.csv. Called by run.py.
"""
import csv
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlparse

import requests
import yaml

import net
import sitepages
from sources import linkedin_company
from pagetext import clean_page
from step3_websites import allowed, apify_search, credit_used, token

TICKER = re.compile(r"\b(NASDAQ|Nasdaq|NYSE|TASE|LSE|TSX)\s*:\s*[A-Z]{1,5}\b")
NUM = r"(\d[\d,]*)\s*\+?\s*(?:(?:-|–|to)\s*\d[\d,]*\s*)?"
EMP = re.compile(NUM + r"(?:full[- ]time\s+)?employees", re.I)
WIKI = "https://en.wikipedia.org/w/api.php"
MONEY = re.compile(r"(US\$|\$|USD\s?|€)\s?(\d+(?:\.\d+)?)\s?(billion|million|bn|[bBmM])(?![a-zA-Z])")
FIELDS = ["company", "size", "size_number", "size_source", "size_quote", "size_link", "size_status",
          "size_clue", "size_flag", "out_of_range", "range_reason"]
KNOWN_LINK, KNOWN_USER = "known (page link)", "known (added by user)"
ESTIMATE, UNKNOWN = "estimated from funding headline", "unknown, confirm before outreach"


def num(s):
    return int(str(s).replace(",", ""))


def host(u):
    return urlparse(u).netloc.lower().removeprefix("www.")


def own_page_size(name, text):
    """The company talking about its OWN headcount. Returns (number, exact words) or None."""
    n = re.escape(name)
    about_us = re.compile(
        r"(?i:\bwe(?:'|’)?re\b|\bwe are\b|\bwe employ\b|\bour team (?:of|includes|is)\b|"
        rf"\b{n} (?:has|employs|is a team of)\b|\b{n} by numbers\b)"
        r"[^.!?]{0,40}?\b" + NUM + r"(?i:employees|team members|people|professionals)\b")
    worldwide = re.compile(r"\b" + NUM + r"(?i:employees|team members) (?i:worldwide|around the world|across the globe)")
    team_of = re.compile(r"(?i:\b(?:a|our) (?:global |growing |diverse )?team of )" + NUM +
                         r"(?i:employees|team members|people|professionals|experts|engineers|innovators)?")
    stat_tile = re.compile(r"\b" + NUM + r"(?i:team members)\b")         # "30+ Team Members" counter
    for rx in (about_us, worldwide, team_of, stat_tile):
        m = rx.search(text)
        if m:
            return num(m.group(1)), m.group(0)
    return None


def ticker_check(name, texts):
    """texts: list of (text, link). The ticker must belong to THIS company: its name right before it,
    as in "Mitek Systems, Inc. (NASDAQ: MITK)". An investor's ticker nearby does not count."""
    own = re.compile(r"(?<![A-Za-z0-9])" + re.escape(name.split()[0]) + r"(?![A-Za-z0-9.])[\w ,.&'’-]{0,50}?\(\s*$", re.I)
    for text, link in texts:
        text = " ".join(text.split())
        for m in TICKER.finditer(text):
            if own.search(text[max(0, m.start() - 70): m.start()]):
                return text[max(0, m.start() - 80): m.end() + 40], link
    return None


def funding_clue(evidence):
    """Biggest raise / valuation quoted in this company's headlines (in the stated currency)."""
    raised = valuation = 0
    quote_, link = "", ""
    for e in evidence:
        title = e["title"]
        for m in MONEY.finditer(title):
            amount = float(m.group(2)) * (1e9 if m.group(3).lower().startswith("b") else 1e6)
            before, after = title[max(0, m.start() - 25): m.start()].lower(), title[m.end(): m.end() + 14].lower()
            if "valuation" in after or "valued at" in before or "valuation of" in before:
                if amount > valuation:
                    valuation, quote_, link = amount, title, e["url"]
            elif re.search(r"rais|secur|land|series|fund", title, re.I) and amount > raised:
                raised = amount
                if not valuation:
                    quote_, link = title, e["url"]
    return {"raised": raised, "valuation": valuation, "quote": quote_, "link": link}


def clue_problem(number, clue, rules):
    """Does a found headcount clearly clash with the money in the headline?"""
    if number in ("", None) or not clue["quote"]:
        return ""
    n = int(number)
    if clue["valuation"] >= rules["big_valuation"] and n < rules["min_employees_at_big_valuation"]:
        return f"{n} employees looks too small for a {clue['valuation'] / 1e9:g} billion valuation"
    if 0 < clue["raised"] < rules["small_raise"] and not clue["valuation"] and n > rules["max_employees_at_small_raise"]:
        return f"{n} employees looks too big for a {clue['raised'] / 1e6:g} million raise"
    return ""


def valuation_clash(bounds, clue, rules):
    """A whole LinkedIn range far below what a big valuation suggests."""
    lo, hi = bounds
    if hi is not None and clue["valuation"] >= rules["big_valuation"] and hi < rules["min_employees_at_big_valuation"]:
        return f"LinkedIn range {lo}-{hi} looks too small for a {clue['valuation'] / 1e9:g} billion valuation"
    return ""


def size_problem(number, emin, emax, words=""):
    """Reason if a KNOWN employee number is outside the config range, else None."""
    if number in ("", None):
        return None
    if emax and int(number) > emax:
        return f"likely too big: {number} employees > {emax}"
    if emin and int(number) < emin:
        plus = re.search(r"\b(\d[\d,]*)\+", words or "")
        if plus:                                    # "30+" is a minimum, not an exact count
            return f"likely too small (site says {plus.group(1)}+, a minimum)"
        return f"likely too small: {number} employees < {emin}"
    return None


def wiki_api(params, cfg):
    """One polite Wikipedia API call: one at a time, 5 s apart, backs off and retries if rate-limited."""
    for wait in (5, 30, 90):
        time.sleep(wait)
        try:
            r = requests.get(WIKI, params=params, timeout=30, headers={"User-Agent": cfg["politeness"]["user_agent"]})
            d = r.json()
        except (ValueError, requests.RequestException):
            continue
        if "error" not in d:
            return d
    return {}


def wiki_check(name, website, cfg):
    """ONE request per company: search + page text together."""
    d = wiki_api({"action": "query", "generator": "search", "gsrsearch": f"{name} company", "gsrlimit": 3,
                  "prop": "revisions", "rvprop": "content", "rvslots": "main", "format": "json",
                  "formatversion": 2}, cfg)
    answered = "batchcomplete" in d
    pages = sorted(d.get("query", {}).get("pages", []), key=lambda p: p.get("index", 9))
    for pg in pages:
        wt = (pg.get("revisions") or [{}])[0].get("slots", {}).get("main", {}).get("content", "")
        if host(website) not in wt.lower():
            continue                                    # page never mentions the verified domain: not the same company
        link = "https://en.wikipedia.org/wiki/" + quote(pg["title"].replace(" ", "_"))
        line = re.search(r"\|\s*num_employees\s*=\s*([^\n]+)", wt)
        if line:
            raw = re.sub(r"<ref.*?(</ref>|/>)|\{\{.*?\}\}|\[\[|\]\]", " ", line.group(1))
            m = re.search(r"\d[\d,]*", raw)
            if m:
                return num(m.group(0)), "num_employees = " + " ".join(raw.split()), link, True
        return None, "Wikipedia page found, no employee count", link, True
    return None, None, None, answered


def query_for(name):
    return f"{name} number of employees"


def saved_size_searches(cfg):
    p = Path(cfg["output"]["data_folder"]) / "step5_size_search_raw.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


def searches_needed(cfg, names):
    saved = saved_size_searches(cfg)
    return [n for n in names if query_for(n) not in saved]


def search(cfg, names):
    """Pay for one saved search per company. Returns how many were run."""
    todo = [query_for(n) for n in searches_needed(cfg, names)]
    if not todo:
        return 0
    tok = token()
    before, limit = credit_used(tok)
    print(f"Apify credit used before: ${before:.4f} of ${limit}. Size searches: {len(todo)}")
    new, cost, _ = apify_search(todo, cfg["website_search"], tok, full=True)
    saved = saved_size_searches(cfg)
    saved.update(new)
    (Path(cfg["output"]["data_folder"]) / "step5_size_search_raw.json").write_text(json.dumps(saved, indent=1), encoding="utf-8")
    print(f"Apify run cost: ${cost}. Credit used after: ${credit_used(tok)[0]:.4f}")
    return len(todo)


def page_states_size(name, website, url, raw_html):
    """(number, words) if this fetched page is about this company and states its headcount."""
    key = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    segments = [x for x in re.split(r"[/?=&.]", urlparse(url).path.lower()) if x]
    if not any(x == key or x == key.replace("-", "") for x in segments):
        return None
    if host(website) not in raw_html.lower():
        return None                                     # never shows the verified website: maybe a namesake
    head, body, _ = clean_page(raw_html)
    page = " ".join((" ".join(head.values()) + " " + body).split())
    name_rx = re.compile(r"(?<![A-Za-z0-9-])" + re.escape(name) + r"(?![A-Za-z0-9-])", re.I)
    for m in EMP.finditer(page):
        if "linkedin" in page[max(0, m.start() - 300): m.end() + 300].lower():
            continue                                    # a number credited to or sitting beside LinkedIn data
        if name_rx.search(page[max(0, m.start() - 90): m.start()]):
            return num(m.group(1)), page[max(0, m.start() - 90): m.end() + 20].strip()
    return None


def from_search(name, website, results, cfg):
    for o in results[:5]:                               # organic results only; AI answers are never read
        url = o.get("url", "")
        site = host(url)
        blocked = ["linkedin.com"] + cfg["size_check"].get("skip_sources", [])
        if not url or "google." in site or any(site == s or site.endswith("." + s) for s in blocked):
            continue
        if not EMP.search((o.get("description") or "") + " " + (o.get("title") or "")):
            continue
        try:
            if not allowed(url, cfg):
                continue
            r = net.get(url, cfg)
            if r.status_code != 200:
                continue
            found = page_states_size(name, website, url, r.text)
        except Exception:                               # one broken page must not stop the run
            continue
        if found:
            return found[0], found[1], url
    return None


def user_sizes(cfg):
    p = Path(cfg["output"].get("added_sizes", ""))
    if not p.is_file():
        return {}
    return (yaml.safe_load(p.read_text(encoding="utf-8")) or {}).get("added") or {}


def run(cfg, names):
    """Size for these confirmed companies (no paid calls); rewrites their rows in step5_size.csv."""
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    icp = cfg.get("icp") or {}
    rules = cfg["size_check"]
    evidence = {r["company"]: json.loads(r["evidence_json"])
                for r in csv.DictReader(open(data / "step2_companies.csv", encoding="utf-8"))}
    sites = {r["company"]: r for r in csv.DictReader(open(data / "step3_websites.csv", encoding="utf-8"))}
    confirmed = [r for r in csv.DictReader(open(data / "step3_verified.csv", encoding="utf-8"))
                 if r["status"] == "confirmed" and r["company"] in names]
    path = data / "step5_size.csv"
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8")) if r["company"] not in names] if path.exists() else []
    wiki_path = data / "wikipedia_saved.json"
    wiki_saved = json.loads(wiki_path.read_text(encoding="utf-8")) if wiki_path.exists() else {}
    searches, added = saved_size_searches(cfg), user_sizes(cfg)

    def one(c):
        name, s = c["company"], sites[c["company"]]
        row = dict.fromkeys(FIELDS, "")
        row.update(company=name, size=miss, size_source=miss, size_quote=miss, size_link=miss, out_of_range="no")

        def found(number, source, words, link):
            row.update(size=f"{number} employees", size_number=number, size_source=source, size_quote=words, size_link=link)

        pages = [((data / "step3_pages" / s[k]).read_text(encoding="utf-8"),
                  s["website"] if k == "home_file" else s["about_url"]) for k in ("home_file", "about_file") if s[k]]
        pages += sitepages.pages_for(cfg, name, "company")          # careers, team, company pages
        posts = []                                                    # its own recent news/press posts (step 4b)
        posts_csv = data / "step4b_posts.csv"
        if posts_csv.exists():
            posts = [((data / "step3_pages" / p["file"]).read_text(encoding="utf-8"), p["url"])
                     for p in csv.DictReader(open(posts_csv, encoding="utf-8"))
                     if p["company"] == name and (data / "step3_pages" / p["file"]).exists()]
        ticker = ticker_check(name, pages + posts + [(e["title"], e["url"]) for e in evidence.get(name, [])])
        own = next(((o, link) for o, link in ((own_page_size(name, " ".join(t.split())), l) for t, l in pages) if o), None)
        if name in added:
            a = added[name]
            found(num(a["employees"]), "size added by user", str(a["source"]), str(a["source"]))
        elif own:
            found(own[0][0], "size from page (company site)", own[0][1], own[1])
        elif ticker:
            row.update(size="public company", size_source="ticker", size_quote=ticker[0], size_link=ticker[1],
                       out_of_range="yes", range_reason="likely too big: public company")
        else:
            key = f"{name}|{c['website']}"
            hit = wiki_saved.get(key)
            if not (hit and time.time() - hit[0] < cfg["politeness"].get("cache_days", 14) * 86400):
                n, q, link, answered = wiki_check(name, c["website"], cfg)       # one at a time
                hit = [time.time(), n, q, link]
                if answered:
                    wiki_saved[key] = hit
                    wiki_path.write_text(json.dumps(wiki_saved), encoding="utf-8")
            if hit[1] is not None:
                found(hit[1], "size from page (Wikipedia)", hit[2], hit[3])
        return c, row

    def finish(item):
        c, row = item
        name = c["company"]
        if row["size"] == miss and query_for(name) in searches:
            hit = from_search(name, c["website"], searches[query_for(name)], cfg)
            if hit:
                row.update(size=f"{hit[0]} employees", size_number=hit[0], size_source=f"size from page ({host(hit[2])})",
                           size_quote=hit[1], size_link=hit[2])
        bounds = None
        if row["size"] == miss:                     # LinkedIn COMPANY page: kept as the range it shows
            li = linkedin_company.size_for(cfg, name, c["website"])
            if li[0]:
                rng, bounds, words, link = li
                row.update(size=f"{rng} employees", size_source=linkedin_company.LABEL, size_quote=words, size_link=link)
            elif li[1] != "no LinkedIn result":
                row["size_flag"] = li[1]
        clue = funding_clue(evidence.get(name, []))
        if clue["quote"]:
            row["size_clue"] = f'"{clue["quote"]}" {clue["link"]}'
        by_user = row["size_source"] == "size added by user"
        if not by_user and row["size_number"] != "":
            row["size_flag"] = clue_problem(row["size_number"], clue, rules)
        if bounds:                                   # a range: compare its ends with the config, no single number
            lo, hi = bounds
            if hi is not None and icp.get("employees_min") and hi < icp["employees_min"]:
                row.update(out_of_range="yes", range_reason=f"likely too small: LinkedIn range {lo}-{hi} < {icp['employees_min']}")
            elif icp.get("employees_max") and lo > icp["employees_max"]:
                row.update(out_of_range="yes", range_reason=f"likely too big: LinkedIn range from {lo} > {icp['employees_max']}")
            elif valuation_clash(bounds, clue, rules):
                row["size_flag"] = valuation_clash(bounds, clue, rules)
        if row["size_flag"] and row["size"] != miss:
            row["size_status"] = UNKNOWN
        elif row["size"] != miss:
            row["size_status"] = KNOWN_USER if by_user and not str(row["size_link"]).startswith("http") else KNOWN_LINK
        else:
            row["size_status"] = ESTIMATE if clue["quote"] else UNKNOWN
            if clue["valuation"] >= rules["big_valuation"]:
                row["size_flag"] = f"valuation of {clue['valuation'] / 1e9:g} billion in headline: check the size"
        if row["range_reason"] == "" and not (row["size_status"] == UNKNOWN):
            reason = size_problem(row["size_number"], icp.get("employees_min"), icp.get("employees_max"), row["size_quote"])
            if reason:
                row.update(out_of_range="yes", range_reason=f"{reason} ({row['size_source']})")
        print(name, "| size:", row["size"], "|", row["size_status"], flush=True)
        return row

    first = [one(c) for c in confirmed]                                  # Wikipedia: one at a time
    with ThreadPoolExecutor(max_workers=8) as pool:                      # search result pages: different sites
        rows += list(pool.map(finish, first))
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
