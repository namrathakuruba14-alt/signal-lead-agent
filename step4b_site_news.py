"""
V2 STEP 4b - SIGNALS FROM EACH LEAD'S OWN NEWS / BLOG / PRESS PAGES
===================================================================
For every lead (after ranking):
  1. find its news, newsroom, press or blog page on its OWN site (sitepages.py)
  2. follow links from that page to individual posts on the same site
  3. keep only posts whose publish date (from the page's own date tag:
     article:published_time, <time datetime>, or datePublished) is within
     site_news.max_age_days (config, default 30). No date found = not used.
  4. the reader (Claude in-session now) reads the kept posts and answers with
     the config's signal ids and an EXACT quote; this script checks every
     quote word for word against the saved post. No quote, no signal.
Polite: robots.txt respected, one request at a time per site, 5 s apart.

    python step4b_site_news.py collect   fetch pages, write data/<name>/step4b_posts.txt
    python step4b_site_news.py check     check step4b_answers.json, add signals
Answer format (one list per signal):
    ["Company", post_id, "signal_id", "exact quote from the post"]
"""
import csv
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

import net
import sitepages
from config import load_config
from pagetext import clean_page, page_file_text, squash
from step3_websites import allowed, slug

DATE_TAGS = [
    r'<meta[^>]+(?:property|name)=["\'](?:article:published_time|og:published_time|datePublished|publish-date|date)["\'][^>]+content=["\']([^"\']+)',
    r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:article:published_time|datePublished)["\']',
    r'"datePublished"\s*:\s*"([^"]+)"',
    r'<time[^>]+datetime=["\']([^"\']+)',
]
FIELDS = ["post_id", "company", "url", "published", "title", "file"]


def published(html):
    for rx in DATE_TAGS:
        m = re.search(rx, html, re.I)
        if m:
            try:
                return datetime.fromisoformat(m.group(1).strip()[:10]).date()
            except ValueError:
                continue
    return None


def post_links(index_url, html, limit):
    """Links on a news/blog page that go to single posts on the same site."""
    base = urlparse(index_url)
    _, _, links = clean_page(html)
    out = []
    for _, href in links:
        full = urljoin(index_url, href).split("#")[0].split("?")[0].rstrip("/")
        p = urlparse(full)
        if p.netloc.removeprefix("www.") != base.netloc.removeprefix("www.") or full.rstrip("/") == index_url.rstrip("/"):
            continue
        path = p.path.lower()
        if re.search(r"/(tag|tags|category|categories|author|page)/", path) or not re.search(r"[a-z0-9]-[a-z0-9]", path.split("/")[-1]):
            continue                                       # posts have a slug like /blog/our-new-thing
        if re.search(r"(news|press|blog|media|announcement|insight|resources|post|article)", path) and full not in out:
            out.append(full)
    return out[:limit]


def collect(cfg, leads):
    data = Path(cfg["output"]["data_folder"])
    opts = cfg.get("site_news", {})
    max_age, per_site = opts.get("max_age_days", 30), opts.get("posts_per_site", 8)
    sitepages.run(cfg, leads, "news")
    rows, out_text = [], []
    for name, website in leads:
        seen = set()
        for _, index_url in sitepages.pages_for(cfg, name, "news"):
            try:
                idx = net.get(index_url, cfg)
            except Exception:
                continue
            for url in post_links(idx.url, idx.text, per_site):
                if url in seen:
                    continue
                seen.add(url)
                try:
                    if not allowed(url, cfg):
                        continue
                    r = net.get(url, cfg)
                except Exception:
                    continue
                if r.status_code != 200:
                    continue
                when = published(r.text)
                if not when or (date.today() - when).days > max_age:
                    continue
                head, body, _ = clean_page(r.text)
                pid = len(rows) + 1
                file = f"{slug(name)}_post_{pid}.txt"
                (data / "step3_pages" / file).write_text(page_file_text(head, body), encoding="utf-8")
                rows.append({"post_id": pid, "company": name, "url": r.url, "published": when.isoformat(),
                             "title": head["title"], "file": file})
                out_text.append(f"### post {pid} | {name} | {when} | {r.url}\n{squash(body)[:2500]}")
        print(name, "| recent posts:", sum(1 for x in rows if x["company"] == name), flush=True)
    with open(data / "step4b_posts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    signals = ", ".join(s["id"] for s in cfg["signals"])
    (data / "step4b_posts.txt").write_text(
        f"Signal ids: {signals}\nAnswer: [\"Company\", post_id, \"signal_id\", \"exact quote\"]\n\n" + "\n\n".join(out_text),
        encoding="utf-8")
    print(f"{len(rows)} posts from the last {max_age} days -> {data / 'step4b_posts.txt'}")


def check(cfg):
    data = Path(cfg["output"]["data_folder"])
    posts = {int(r["post_id"]): r for r in csv.DictReader(open(data / "step4b_posts.csv", encoding="utf-8"))}
    sigs = {s["id"]: s for s in cfg["signals"]}
    answers = json.loads((data / "step4b_answers.json").read_text(encoding="utf-8"))
    rows, log = [], []
    for company, pid, sid, quote in answers:
        p = posts.get(int(pid))
        text = squash((data / "step3_pages" / p["file"]).read_text(encoding="utf-8")) if p else ""
        why = ("unknown post" if not p else "wrong company" if p["company"] != company else
               "unknown signal id" if sid not in sigs else
               "quote not found in the post" if len(squash(quote)) < 8 or squash(quote) not in text else "ok")
        log.append({"company": company, "post_id": pid, "signal_id": sid, "result": why})
        if why == "ok":
            s = sigs[sid]
            rows.append({"company": company, "signal_id": sid, "strength": s["strength"], "label": s["label"],
                         "quote": quote, "full_text": quote, "date": p["published"].replace("-", ""),
                         "link": p["url"], "source": f"company site: {urlparse(p['url']).netloc}"})
    path = data / "step4_signals.csv"
    old = [r for r in csv.DictReader(open(path, encoding="utf-8")) if not r["source"].startswith("company site")]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(old[0].keys()))
        w.writeheader()
        w.writerows(old + rows)
    with open(data / "step4b_quote_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["company", "post_id", "signal_id", "result"])
        w.writeheader()
        w.writerows(log)
    print(f"answers {len(log)} | kept {len(rows)} | rejected {len(log) - len(rows)}")


def leads(cfg):
    data = Path(cfg["output"]["data_folder"])
    return [(r["company"], r["website"]) for r in csv.DictReader(open(data / "step7_final_leads.csv", encoding="utf-8"))]


if __name__ == "__main__":
    c = load_config()
    collect(c, leads(c)) if sys.argv[1] == "collect" else check(c)
