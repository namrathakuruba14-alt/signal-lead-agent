"""
MORE PAGES FROM EACH LEAD'S OWN WEBSITE (free, polite)
======================================================
Starting from the saved homepage, follows links on the SAME site whose
address or label looks like one of the kinds below, and saves their text
(menus removed) so later steps can quote them.
    company   careers, jobs, team, leadership, company, about-us, our-story
    news      news, newsroom, press, blog, media, announcements
robots.txt is respected; one request at a time per site, 5 s apart; pages are
saved for 14 days (see net.py).
Output: <data>/step3_pages/<slug>_<kind>_<n>.txt and <data>/site_pages.csv
"""
import csv
import re
from pathlib import Path
from urllib.parse import urljoin, urlparse

import net
from pagetext import clean_page, page_file_text
from step3_websites import allowed, slug

KINDS = {
    "company": r"(career|jobs|join-us|team|leadership|company|about-us|our-story|who-we-are)",
    "news": r"(news|newsroom|press|blog|media|announcement)",
}
FIELDS = ["company", "kind", "url", "file"]


def same_site(a, b):
    return urlparse(a).netloc.lower().removeprefix("www.") == urlparse(b).netloc.lower().removeprefix("www.")


def links_of_kind(home_url, html, kind, limit):
    _, _, links = clean_page(html)
    out = []
    for label, href in links:
        full = urljoin(home_url, href).split("#")[0].split("?")[0].rstrip("/")
        path = urlparse(full).path.lower()
        if not same_site(full, home_url) or not path or path == "/":
            continue
        if path.count("/") > 2:                       # section pages only, not every article
            continue
        last = path.rstrip("/").split("/")[-1]
        if last.count("-") > 2:                      # a long slug is an article, not a section page
            continue
        if re.search(KINDS[kind], path) or re.fullmatch(KINDS[kind] + r"s?", label.lower().strip()):
            if full not in out:
                out.append(full)
    return out[:limit]


def collect(cfg, company, website, kind, limit=3):
    """Fetch up to `limit` pages of this kind. Returns [(url, file name)]."""
    data = Path(cfg["output"]["data_folder"])
    pages = data / "step3_pages"
    try:
        home = net.get(website, cfg)
    except Exception:
        return []
    if home.status_code != 200:
        return []
    saved = []
    for i, url in enumerate(links_of_kind(home.url, home.text, kind, limit), 1):
        try:
            if not allowed(url, cfg):
                continue
            r = net.get(url, cfg)
            if r.status_code != 200 or not same_site(r.url, home.url):
                continue
            head, body, _ = clean_page(r.text)
        except Exception:
            continue
        name = f"{slug(company)}_{kind}_{i}.txt"
        (pages / name).write_text(page_file_text(head, body), encoding="utf-8")
        saved.append((r.url, name))
    return saved


def run(cfg, companies, kind):
    """companies: [(name, website)]. Rewrites this kind's rows in site_pages.csv."""
    from concurrent.futures import ThreadPoolExecutor
    data = Path(cfg["output"]["data_folder"])
    path = data / "site_pages.csv"
    names = {c for c, _ in companies}
    rows = [r for r in csv.DictReader(open(path, encoding="utf-8"))
            if not (r["kind"] == kind and r["company"] in names)] if path.exists() else []
    with ThreadPoolExecutor(max_workers=cfg.get("run", {}).get("parallel_sites", 8)) as pool:
        for (name, _), found in zip(companies, pool.map(lambda c: collect(cfg, c[0], c[1], kind), companies)):
            rows += [{"company": name, "kind": kind, "url": u, "file": f} for u, f in found]
            print(name, kind, len(found), flush=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)
    return rows


def pages_for(cfg, company, kind):
    """[(text, url)] saved for this company and kind."""
    data = Path(cfg["output"]["data_folder"])
    path = data / "site_pages.csv"
    if not path.exists():
        return []
    return [((data / "step3_pages" / r["file"]).read_text(encoding="utf-8"), r["url"])
            for r in csv.DictReader(open(path, encoding="utf-8"))
            if r["company"] == company and r["kind"] == kind and (data / "step3_pages" / r["file"]).exists()]
