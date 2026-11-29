"""
V2 STEP 1 - FIND SIGNAL ARTICLES (any company config)
=====================================================
Runs every news-type source listed in the config and saves the articles.
Refuses to run until the config says reviewed: true.
Run:  $env:LEAD_CONFIG="configs/gather.yaml"; python step1_find_articles.py
Google News returns different results from one day to the next, so every
run's results are saved under <data_folder>/news/ and MERGED with all earlier
runs: one row per headline, and only headlines young enough to still count.
Output: <data_folder>/step1_articles.csv (the merged list)
"""
import csv
import re
from datetime import date, datetime
from pathlib import Path
from config import load_config
from sources import gdelt_news, google_news_rss

NEWS_SOURCES = {"gdelt_news": gdelt_news.fetch, "google_news_rss": google_news_rss.fetch}


def main():
    cfg = load_config()
    if not cfg.get("reviewed"):
        raise SystemExit("Config not reviewed. Edit it and set reviewed: true.")
    rows, seen = [], set()
    for src in cfg["sources"]:
        fn = NEWS_SOURCES.get(src["type"])
        if not fn or src.get("enabled") is False:
            continue
        for r in fn(cfg, src):
            if r["url"] not in seen:
                seen.add(r["url"]); rows.append(r)
    out = Path(cfg["output"]["data_folder"])
    history = out / "news"
    history.mkdir(parents=True, exist_ok=True)
    save(history / f"{datetime.now():%Y%m%d_%H%M%S}.csv", rows)
    merged = merge(history, oldest_allowed_days(cfg))
    save(out / "step1_articles.csv", merged)
    print(f"{len(rows)} articles today; {len(merged)} after merging {len(list(history.glob('*.csv')))} saved runs "
          f"-> {out/'step1_articles.csv'}")


FIELDS = ["title", "url", "domain", "date", "query", "publisher_site"]


def save(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def oldest_allowed_days(cfg):
    default = cfg["scoring"]["signal_max_age_days"]
    return max(s.get("max_age_days", default) for s in cfg["signals"])


def merge(history, max_age):
    """All saved runs, newest run first, one row per headline, old ones dropped."""
    merged, seen = [], set()
    for path in sorted(history.glob("*.csv"), reverse=True):
        with open(path, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                key = re.sub(r"[^a-z0-9]+", " ", r["title"].lower()).strip()
                age = (date.today() - datetime.strptime(r["date"], "%Y%m%d").date()).days
                if key not in seen and age <= max_age:
                    seen.add(key)
                    merged.append(r)
    return sorted(merged, key=lambda r: r["date"], reverse=True)


if __name__ == "__main__":
    main()
