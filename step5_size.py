"""
V2 STEP 5a - SIZE CHECK (too big / too small), any config
======================================================
For every confirmed company, in this order, stopping at the first that works:
  1. TICKER   a saved page or a news headline shows a stock ticker
              ("NASDAQ: XXX", "NYSE: XXX") within 80 characters of the
              company name  -> "likely too big: public company"
  2. WIKIPEDIA  free Wikipedia API. The page counts only if its infobox
              website matches the company's verified website. The infobox
              "num_employees" line is the size quote.
  3. otherwise size = "not found". Never guessed. (No paid size search.)
Out of range = a ticker, or a known employee number above employees_max or
below employees_min in the config. "not found" is never dropped.
Output: <data>/step5_size.csv. Called by run.py.
"""
import csv
import json
import re
import time
from pathlib import Path
from urllib.parse import quote, urlparse

import requests

from config import load_config

TICKER = re.compile(r"\b(NASDAQ|Nasdaq|NYSE|TASE|LSE|TSX)\s*:\s*[A-Z]{1,5}\b")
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


FIELDS = ["company", "size", "size_number", "size_source", "size_quote", "size_link", "out_of_range", "range_reason"]


def size_problem(number, emin, emax):
    """Reason if a KNOWN employee number is outside the config range, else None."""
    if number in ("", None):
        return None
    if emax and int(number) > emax:
        return f"likely too big: {number} employees > {emax}"
    if emin and int(number) < emin:
        return f"likely too small: {number} employees < {emin}"
    return None


def run(cfg, names):
    """Size check for these confirmed companies; adds to step5_size.csv."""
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    icp = cfg.get("icp") or {}
    emin, emax = icp.get("employees_min"), icp.get("employees_max")
    evidence = {r["company"]: json.loads(r["evidence_json"])
                for r in csv.DictReader(open(data / "step2_companies.csv", encoding="utf-8"))}
    sites = {r["company"]: r for r in csv.DictReader(open(data / "step3_websites.csv", encoding="utf-8"))}
    confirmed = [r for r in csv.DictReader(open(data / "step3_verified.csv", encoding="utf-8"))
                 if r["status"] == "confirmed" and r["company"] in names]
    path = data / "step5_size.csv"
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8")) if r["company"] not in names] if path.exists() else []
    saved_path = data / "wikipedia_saved.json"
    saved = json.loads(saved_path.read_text(encoding="utf-8")) if saved_path.exists() else {}
    for c in confirmed:
        name, s = c["company"], sites[c["company"]]
        row = {"company": name, "size": miss, "size_number": "", "size_source": miss, "size_quote": miss,
               "size_link": miss, "out_of_range": "no", "range_reason": ""}
        texts = [((data / "step3_pages" / s[k]).read_text(encoding="utf-8"),
                  s["website"] if k == "home_file" else s["about_url"]) for k in ("home_file", "about_file") if s[k]]
        texts += [(e["title"], e["url"]) for e in evidence.get(name, [])]
        t = ticker_check(name, texts)
        if t:
            row.update(size="public company", size_source="ticker", size_quote=t[0], size_link=t[1],
                       out_of_range="yes", range_reason="likely too big: public company")
        else:
            key = f"{name}|{c['website']}"
            hit = saved.get(key)
            if hit and time.time() - hit[0] < cfg["politeness"].get("cache_days", 14) * 86400:
                n, q, link = hit[1:]
            else:
                n, q, link, answered = wiki_check(name, c["website"], cfg)
                if answered:
                    saved[key] = [time.time(), n, q, link]
                    saved_path.write_text(json.dumps(saved), encoding="utf-8")
            if n is not None:
                row.update(size=f"{n} employees", size_number=n, size_source="Wikipedia", size_quote=q, size_link=link)
        reason = size_problem(row["size_number"], emin, emax)
        if reason:
            row.update(out_of_range="yes", range_reason=f"{reason} ({row['size_source']})")
        rows.append(row)
        print(name, "| size:", row["size"], flush=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
