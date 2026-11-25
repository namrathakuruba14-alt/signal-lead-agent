"""
V2 STEP 5a - SIZE CHECK ("likely too big"), any config
======================================================
For every confirmed company, in this order, stopping at the first that works:
  1. TICKER   a saved page or a news headline shows a stock ticker
              ("NASDAQ: XXX", "NYSE: XXX") within 80 characters of the
              company name  -> "likely too big: public company"
  2. WIKIPEDIA  free Wikipedia API. The page counts only if its infobox
              website matches the company's verified website. The infobox
              "num_employees" line is the size quote.
  3. SEARCH   only if still not found: one Apify search
              "<company> number of employees". LinkedIn results and AI
              answers are skipped. A number counts only if the result's page
              is fetched and the page itself states "<number> employees".
              Labelled "size from search" (often a directory estimate).
  4. otherwise size = "not found". Never guessed.
Too big = a ticker, or an employee number above the config's employees_max
(for a range like "201-500", the LOWER number is used, so we only call it
too big when even the low end is over the limit).
Output: <data>/step5_size.csv
Run:  $env:LEAD_CONFIG="configs/gather.yaml"; python step5_size.py
"""
import csv
import json
import re
import time
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

from config import load_config
from pagetext import clean_page
from step3_websites import apify_search, credit_used, token, polite_get

TICKER = re.compile(r"\b(NASDAQ|Nasdaq|NYSE|TASE|LSE|TSX)\s*:\s*[A-Z]{1,5}\b")
EMP = re.compile(r"(\d[\d,]*)\s*\+?\s*(?:(?:-|–|to)\s*(\d[\d,]*)\s*)?(?:full[- ]time\s+)?employees", re.I)
WIKI = "https://en.wikipedia.org/w/api.php"


def num(s):
    return int(s.replace(",", ""))


def host(u):
    return urlparse(u).netloc.lower().removeprefix("www.")


def ticker_check(name, texts):
    """texts: list of (text, link). Ticker must be near the company name."""
    first = re.escape(name.split()[0])
    for text, link in texts:
        for m in TICKER.finditer(text):
            window = text[max(0, m.start() - 80): m.end() + 80]
            if re.search(first, window, re.I):
                return " ".join(window.split()), link
    return None


def wiki_api(params, cfg):
    """One polite Wikipedia API call: 5 s apart, backs off and retries if rate-limited."""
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
                return num(m.group(0)), "num_employees = " + " ".join(raw.split()), link
        return None, "Wikipedia page found, no employee count", link
    return None, None, None


def main():
    cfg = load_config()
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    emax = (cfg.get("icp") or {}).get("employees_max") or (cfg.get("market") or {}).get("employees_max")
    evidence = {r["company"]: json.loads(r["evidence_json"])
                for r in csv.DictReader(open(data / "step2_companies.csv", encoding="utf-8"))}
    sites = {r["company"]: r for r in csv.DictReader(open(data / "step3_websites.csv", encoding="utf-8"))}
    confirmed = [r for r in csv.DictReader(open(data / "step3_verified.csv", encoding="utf-8")) if r["status"] == "confirmed"]
    rows, need_search = [], []
    c_site = {c["company"]: c["website"] for c in confirmed}
    for c in confirmed:
        name, s = c["company"], sites[c["company"]]
        row = {"company": name, "size": miss, "size_number": "", "size_source": miss, "size_quote": miss,
               "size_link": miss, "too_big": "no", "too_big_reason": ""}
        texts = [((data / "step3_pages" / s[k]).read_text(encoding="utf-8"), s["website"] if k == "home_file" else s["about_url"])
                 for k in ("home_file", "about_file") if s[k]]
        texts += [(e["title"], e["url"]) for e in evidence.get(name, [])]
        t = ticker_check(name, texts)
        if t:
            row.update(size="public company", size_source="ticker", size_quote=t[0], size_link=t[1],
                       too_big="yes", too_big_reason="likely too big: public company")
        else:
            n, q, link = wiki_check(name, c["website"], cfg)
            if n is not None:
                row.update(size=f"{n} employees", size_number=n, size_source="Wikipedia", size_quote=q, size_link=link)
            else:
                need_search.append(name)
        rows.append(row)
        print(name, "|", row["size_source"], "|", row["size_quote"][:70], flush=True)

    if need_search:
        tok = token()
        before, _ = credit_used(tok)
        print(f"Apify credit used before: ${before:.4f}. Searching size for {len(need_search)} companies...")
        q = {n: f"{n} number of employees" for n in need_search}
        raw_path = data / "step5_size_search_raw.json"
        res = json.loads(raw_path.read_text(encoding="utf-8")) if raw_path.exists() else {}
        todo = [v for v in q.values() if v not in res]            # never pay twice for the same search
        cost = 0
        if todo:
            new, cost, _ = apify_search(todo, cfg["website_search"], tok, full=True)
            res.update(new)
            raw_path.write_text(json.dumps(res, indent=1), encoding="utf-8")
        for row in rows:
            if row["company"] not in q:
                continue
            for o in res.get(q[row["company"]], [])[:5]:
                url = o.get("url", "")
                if not url or "linkedin.com" in url or "google." in host(url):
                    continue
                if not EMP.search((o.get("description") or "") + " " + (o.get("title") or "")):
                    continue                            # result does not even mention a count
                try:
                    r = polite_get(url, cfg)
                except requests.RequestException:
                    continue
                if r is None or r.status_code != 200:
                    continue
                head, body, _ = clean_page(r.text)
                page = " ".join((" ".join(head.values()) + " " + body).split())
                # the result must be ABOUT this company: its URL contains the company name,
                # and the page names the company right before the number
                key = re.sub(r"[^a-z0-9]+", "-", row["company"].lower()).strip("-")
                segs = [x for x in re.split(r"[/?=&.]", urlparse(url).path.lower()) if x]
                if not any(x == key or x == key.replace("-", "") for x in segs):
                    continue
                if host(c_site[row["company"]]) not in r.text.lower():
                    continue                                # page never shows the verified website: maybe a namesake
                name_rx = re.compile(r"(?<![A-Za-z0-9-])" + re.escape(row["company"]) + r"(?![A-Za-z0-9-])", re.I)
                m = None
                for mm in EMP.finditer(page):
                    if name_rx.search(page[max(0, mm.start() - 90): mm.start()]):
                        m = mm
                        break
                if not m:
                    continue
                low = num(m.group(1))
                row.update(size=m.group(0), size_number=low, size_source=f"size from search ({host(url)})",
                           size_quote=page[max(0, m.start() - 60): m.end() + 20].strip(), size_link=url)
                break
            print(row["company"], "| search:", row["size_quote"][:80], flush=True)
        after, _ = credit_used(tok)
        print(f"Apify run cost: ${cost}. Credit used after: ${after:.4f} (this step: ${after - before:.4f})")

    for row in rows:
        if row["too_big"] == "no" and row["size_number"] != "" and emax and int(row["size_number"]) > emax:
            row.update(too_big="yes", too_big_reason=f"likely too big: {row['size_number']} employees > {emax} ({row['size_source']})")
    with open(data / "step5_size.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print("too big:", [(r["company"], r["too_big_reason"]) for r in rows if r["too_big"] == "yes"])


if __name__ == "__main__":
    main()
