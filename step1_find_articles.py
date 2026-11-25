"""
V2 STEP 1 - FIND SIGNAL ARTICLES (any company config)
=====================================================
Runs every news-type source listed in the config and saves the articles.
Refuses to run until the config says reviewed: true.
Run:  $env:LEAD_CONFIG="configs/gather.yaml"; python step1_find_articles.py
Output: <data_folder>/step1_articles.csv
"""
import csv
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
    out = Path(cfg["output"]["data_folder"]); out.mkdir(parents=True, exist_ok=True)
    with open(out / "step1_articles.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["title", "url", "domain", "date", "query", "publisher_site"])
        w.writeheader(); w.writerows(rows)
    print(f"{len(rows)} unique articles -> {out/'step1_articles.csv'}")


if __name__ == "__main__":
    main()
