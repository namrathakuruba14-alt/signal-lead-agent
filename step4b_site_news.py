"""
V2 STEP 4b - SIGNALS FROM EACH LEAD'S OWN NEWS / BLOG / PRESS PAGES
===================================================================
For every lead (after ranking):
  1. find its news, newsroom, press or blog page on its OWN site (sitepages.py)
  2. read the post dates shown on that list page; open only posts from the
     last N days (or with no date on the list). Leads run in parallel.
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
    ["Company", post_id, "signal_id", "exact quote from the post", "exact words stating the
     EVENT date" (optional; without it the post date is used and labelled "post date")]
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
        if re.search(r"author|/(tag|tags|category|categories|page|team|people)/", path) or not re.search(r"[a-z0-9]-[a-z0-9]", path.split("/")[-1]):
            continue                                       # posts have a slug like /blog/our-new-thing
        if re.search(r"(news|press|blog|media|announcement|insight|resources|post|article)", path) and full not in out:
            out.append(full)
    return out[:limit]


TEXT_DATE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*\.? (\d{1,2}),? (\d{4})\b"
                       r"|\b(\d{1,2}) (Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]* (\d{4})\b"
                       r"|\b(\d{4})-(\d{2})-(\d{2})(?!\d)")


def text_date(text):
    m = TEXT_DATE.search(text or "")
    if not m:
        return None
    g = m.groups()
    try:
        if g[0]:
            return datetime.strptime(f"{g[0][:3]} {g[1]} {g[2]}", "%b %d %Y").date()
        if g[3]:
            return datetime.strptime(f"{g[4][:3]} {g[3]} {g[5]}", "%b %d %Y").date()
        return date(int(g[6]), int(g[7]), int(g[8]))
    except ValueError:
        return None


def list_dates(index_url, html):
    """Dates the LIST page shows next to each post link: {url: date}."""
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(html, "html.parser")
    found = {}
    for a in soup.find_all("a", href=True):
        url = urljoin(index_url, a["href"]).split("#")[0].split("?")[0].rstrip("/")
        node = a
        for _ in range(4):                              # look in the link's card, up to 4 levels up
            t = node.find("time") if hasattr(node, "find") else None
            when = None
            if t is not None:
                when = text_date(t.get("datetime", "")) or text_date(t.get_text(" "))
            when = when or text_date(node.get_text(" ", strip=True)[:400])
            if when:
                found.setdefault(url, when)
                break
            node = node.parent
            if node is None:
                break
    return found


def posts_for(cfg, name, max_age, per_site):
    """Recent posts of one lead: [(url, date, html)]. Runs in parallel with other leads."""
    out, seen = [], set()
    indexes = {u.rstrip("/") for _, u in sitepages.pages_for(cfg, name, "news")}
    for _, index_url in sitepages.pages_for(cfg, name, "news"):
        try:
            idx = net.get(index_url, cfg)
        except Exception:
            continue
        dates = list_dates(idx.url, idx.text)
        for url in post_links(idx.url, idx.text, per_site):
            if url in seen or url in indexes:
                continue                                # a list page is not a post
            seen.add(url)
            listed = dates.get(url)
            if listed and (date.today() - listed).days > max_age:
                continue                                # list page says it is old: never opened
            try:
                if not allowed(url, cfg):
                    continue
                r = net.get(url, cfg)
            except Exception:
                continue
            if r.status_code != 200:
                continue
            when = published(r.text) or listed           # the post's own date tag wins
            if when and (date.today() - when).days <= max_age:
                out.append((r.url, when, r.text))
    return out


def collect(cfg, leads):
    from concurrent.futures import ThreadPoolExecutor
    data = Path(cfg["output"]["data_folder"])
    opts = cfg.get("site_news", {})
    max_age, per_site = opts.get("max_age_days", 30), opts.get("posts_per_site", 8)
    sitepages.run(cfg, leads, "news")
    # keep earlier post numbers, so earlier answers still point at the right post
    path = data / "step4b_posts.csv"
    hist = data / "step4b_posts_history.csv"
    ids = {r["url"]: int(r["post_id"]) for r in csv.DictReader(open(hist if hist.exists() else path, encoding="utf-8"))}         if (hist.exists() or path.exists()) else {}
    with ThreadPoolExecutor(max_workers=cfg.get("run", {}).get("parallel_sites", 8)) as pool:
        found = list(pool.map(lambda lead: posts_for(cfg, lead[0], max_age, per_site), leads))
    rows, out_text = [], []
    for (name, _), posts in zip(leads, found):
        for url, when, html in posts:
            pid = ids.get(url) or max(list(ids.values()) + [0]) + 1
            ids[url] = pid
            head, body, _ = clean_page(html)
            file = f"{slug(name)}_post_{pid}.txt"
            (data / "step3_pages" / file).write_text(page_file_text(head, body), encoding="utf-8")
            rows.append({"post_id": pid, "company": name, "url": url, "published": when.isoformat(),
                         "title": head["title"], "file": file})
            out_text.append(f"### post {pid} | {name} | {when} | {url}\n{squash(body)[:2500]}")
        print(name, "| recent posts:", len(posts), flush=True)
    # posts found by an earlier run stay while they are recent (a list page may drop or break a link)
    history = data / "step4b_posts_history.csv"            # every post ever found, one row per address
    seen_before = list(csv.DictReader(open(history, encoding="utf-8"))) if history.exists() else []
    if seen_before:
        have = {r["url"] for r in rows}
        for r in seen_before:
            f = data / "step3_pages" / r["file"]
            age = (date.today() - date.fromisoformat(r["published"])).days
            if r["url"] not in have and f.exists() and age <= max_age:      # any company, so checks
                                                                         # like the ticker rule keep their evidence
                rows.append(r)
                out_text.append(f"### post {r['post_id']} | {r['company']} | {r['published']} | {r['url']}\n"
                                f"{squash(f.read_text(encoding='utf-8'))[:2500]}")
    rows.sort(key=lambda r: int(r["post_id"]))
    known = {r["url"] for r in seen_before}
    with open(history, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(seen_before + [r for r in rows if r["url"] not in known])
    with open(data / "step4b_posts.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    signals = ", ".join(s["id"] for s in cfg["signals"])
    (data / "step4b_posts.txt").write_text(
        f"Signal ids: {signals}\nAnswer: [\"Company\", post_id, \"signal_id\", \"exact quote\"]\n\n" + "\n\n".join(out_text),
        encoding="utf-8")
    print(f"{len(rows)} posts from the last {max_age} days -> {data / 'step4b_posts.txt'}")


def event_date(text, words):
    """The EVENT date (funding, launch, hire) if the reader quoted the words that state it:
    returns (yyyymmdd, "event date") when the words are in the text and hold a date, else None."""
    from step4b_site_news import text_date
    if not words or squash(words) not in squash(text):
        return None
    d = text_date(words)
    return (d.strftime("%Y%m%d"), "event date") if d else None


def check(cfg):
    data = Path(cfg["output"]["data_folder"])
    posts = {int(r["post_id"]): r for r in csv.DictReader(open(data / "step4b_posts.csv", encoding="utf-8"))}
    sigs = {s["id"]: s for s in cfg["signals"]}
    answers = json.loads((data / "step4b_answers.json").read_text(encoding="utf-8"))
    rows, log = [], []
    for a in answers:
        company, pid, sid, quote = a[:4]
        date_words = a[4] if len(a) > 4 else ""
        p = posts.get(int(pid))
        text = squash((data / "step3_pages" / p["file"]).read_text(encoding="utf-8")) if p else ""
        why = ("unknown post" if not p else "wrong company" if p["company"] != company else
               "unknown signal id" if sid not in sigs else
               "quote not found in the post" if len(squash(quote)) < 8 or squash(quote) not in text else "ok")
        log.append({"company": company, "post_id": pid, "signal_id": sid, "result": why})
        if why == "ok":
            s = sigs[sid]
            when, kind = event_date(text, date_words) or (p["published"].replace("-", ""), "post date")
            if date_words and kind == "post date":
                log[-1]["result"] = "ok (event date words not found: post date used)"
            rows.append({"company": company, "signal_id": sid, "strength": s["strength"], "label": s["label"],
                         "quote": quote, "full_text": quote, "date": when, "date_type": kind,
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
