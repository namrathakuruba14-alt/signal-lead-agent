"""
SOURCE: the job board a lead links to from its OWN website (free, no key)
========================================================================
1. Looks for a job-board link on the lead's saved homepage and company pages
   (careers, jobs, team...): Greenhouse, Lever, Ashby, Workable, SmartRecruiters,
   Recruitee, BambooHR, Pinpoint, Comeet.
2. Reads that board's public job list. Only title, job link and posting date
   are kept (no recruiter or hiring-manager names).
Using the link from the company's own site avoids guessing board names, which
missed boards like "miteksystems-2" and picked up namesakes.
One request at a time per site, 5 s apart; job lists are saved for a day.
"""
import re
from datetime import datetime, timezone

import requests

import net
import sitepages
from sources import comeet_jobs

BOARD = re.compile(
    r"(?P<greenhouse>(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board\?for=)?(?P<gh>[\w-]+))"
    r"|(?P<lever>jobs\.lever\.co/(?P<lv>[\w-]+))"
    r"|(?P<ashby>jobs\.ashbyhq\.com/(?P<ab>[\w.-]+))"
    r"|(?P<workable>apply\.workable\.com/(?P<wk>[\w-]+))"
    r"|(?P<recruitee>(?P<rc>[\w-]+)\.recruitee\.com)"
    r"|(?P<smartrecruiters>(?:careers|jobs)\.smartrecruiters\.com/(?P<sr>[\w-]+))"
    r"|(?P<bamboohr>(?P<bb>[\w-]+)\.bamboohr\.com)"
    r"|(?P<pinpoint>(?P<pp>[\w-]+)\.pinpointhq\.com)", re.I)
SLUG = {"greenhouse": "gh", "lever": "lv", "ashby": "ab", "workable": "wk", "recruitee": "rc",
        "smartrecruiters": "sr", "bamboohr": "bb", "pinpoint": "pp"}
SKIP = {"embed", "www", "api", "jobs", "careers", "app"}


def ymd(value):
    if not value:
        return ""
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / 1000, timezone.utc).strftime("%Y%m%d")
    return str(value)[:10].replace("-", "")


def detect(cfg, company, website):
    """[(board, slug)] linked from the lead's own pages, in the order found."""
    urls = [website] + [u for _, u in sitepages.pages_for(cfg, company, "company")]
    found = []
    for u in urls:
        try:
            html = net.get(u, cfg).text
        except requests.RequestException:
            continue
        if comeet_jobs.BOARD.search(html):
            found.append(("comeet", comeet_jobs.BOARD.search(html).group(0)))
        for m in BOARD.finditer(html):
            board = next(k for k in SLUG if m.group(k))
            slug = m.group(SLUG[board]).lower()
            if slug not in SKIP and (board, slug) not in found:
                found.append((board, slug))
    return list(dict.fromkeys(found))


def read(cfg, board, slug):
    """[(title, url, yyyymmdd or '')] from one public board."""
    def get(url):
        r = net.get(url, cfg, cache_days=1)
        return r.json() if r.status_code == 200 else None
    try:
        if board == "greenhouse":
            d = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs") or {}
            return [(j["title"], j.get("absolute_url", ""), ymd(j.get("first_published") or j.get("updated_at"))) for j in d.get("jobs", [])]
        if board == "lever":
            d = get(f"https://api.lever.co/v0/postings/{slug}?mode=json") or []
            return [(j["text"], j.get("hostedUrl", ""), ymd(j.get("createdAt"))) for j in d]
        if board == "ashby":
            d = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}") or {}
            return [(j["title"], j.get("jobUrl", ""), ymd(j.get("publishedAt"))) for j in d.get("jobs", [])]
        if board == "workable":
            d = get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}") or {}
            return [(j["title"], j.get("url", ""), ymd(j.get("published_on") or j.get("created_at"))) for j in d.get("jobs", [])]
        if board == "smartrecruiters":
            d = get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings") or {}
            return [(j["name"], f"https://jobs.smartrecruiters.com/{slug}/{j['id']}", ymd(j.get("releasedDate"))) for j in d.get("content", [])]
        if board == "recruitee":
            d = get(f"https://{slug}.recruitee.com/api/offers/") or {}
            return [(j["title"], j.get("careers_url", ""), ymd(j.get("published_at"))) for j in d.get("offers", [])]
        if board == "bamboohr":
            d = get(f"https://{slug}.bamboohr.com/careers/list") or {}
            return [(j["jobOpeningName"], f"https://{slug}.bamboohr.com/careers/{j['id']}", "") for j in d.get("result", [])]
        if board == "pinpoint":
            d = get(f"https://{slug}.pinpointhq.com/postings.json") or {}
            return [(j["title"], j.get("url", ""), ymd(j.get("updated_at") or j.get("created_at"))) for j in d.get("data", [])]
        if board == "comeet":
            page = comeet_jobs.fetch(slug if slug.startswith("http") else "https://www." + slug, cfg)
            return comeet_jobs.parse(page.text) if page is not None else []
    except (requests.RequestException, ValueError, KeyError, TypeError):
        return []
    return []


def jobs(cfg, company, website):
    """(jobs, 'board/slug', date note) from the first linked board that lists jobs."""
    for board, slug in detect(cfg, company, website):
        found = read(cfg, board, slug)
        if found:
            note = ", date = last updated" if board in ("comeet", "pinpoint") else ""
            name = slug.split("/jobs/")[-1] if board == "comeet" else slug
            return found, f"{board}/{name}", note
    return [], "", ""
