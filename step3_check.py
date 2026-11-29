"""
V2 STEP 3 (part 2) - CHECK EACH VERIFIED SITE
=============================================
The reader (Claude in-session) sees only the name quote, the sector quote and
the company's headline, and answers in <data>/step3_answers/batch_N.json:
    ["Company", same_company, page_fit, fit_why, "non-US quote" (optional)]
      same_company  "yes" | "no" | "unconfirmed"
      page_fit      "sector match" | "adjacent" | "no"
US location comes from code (usloc.py) on the saved pages. Every quote is
checked again word for word. A company is "confirmed" only if both code
quotes are on the saved pages AND the reader says "yes". Called by run.py.
Output: <data>/step3_verified.csv, step3_quote_check.csv
"""
import csv
import json
from collections import Counter
from pathlib import Path

from config import load_config
from usloc import find_us


def squash(t):
    return " ".join(t.split())


KEYS = ["company", "same_company", "page_fit", "fit_why", "non_us_quote"]


def run(cfg):
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    sites = list(csv.DictReader(open(data / "step3_websites.csv", encoding="utf-8")))
    answers = {}
    for p in sorted((data / "step3_answers").glob("batch_*.json")):
        for a in json.loads(p.read_text(encoding="utf-8")):
            a = dict(zip(KEYS, a)) if isinstance(a, list) else a
            answers[a["company"]] = a
    log, rows = [], []
    for s in sites:
        name = s["company"]
        row = {"company": name, "website": miss, "status": "failed", "name_quote": miss, "sector_quote": miss,
               "page_fit": miss, "fit_why": miss, "us_status": miss, "us_quote": miss,
               "about_url": s["about_url"] or miss, "note": s["reason"]}
        if s["status"] == "verified":
            files = [(data / "step3_pages" / s[k]).read_text(encoding="utf-8") for k in ("home_file", "about_file") if s[k]]
            text = squash(" ".join(files))

            def on_page(q, field):
                q = squash(q or "")
                if q in ("", miss):
                    return False
                if len(q) >= 4 and q in text:
                    return True
                log.append({"company": name, "field": field, "result": "quote not found on saved pages"})
                return False

            a = answers.get(name, {})
            if not (on_page(s["name_quote"], "name_quote") and on_page(s["sector_quote"], "sector_quote")):
                row.update(status="unconfirmed", note="code quotes not found again on saved pages")
            elif a.get("same_company") != "yes":
                row.update(status="wrong company" if a.get("same_company") == "no" else "unconfirmed",
                           note=a.get("fit_why") or "not checked by the reader")
            else:
                row.update(website=s["website"], status="confirmed", name_quote=s["name_quote"],
                           sector_quote=s["sector_quote"], page_fit=a["page_fit"], fit_why=a["fit_why"], note="")
                us = next((u for u in map(find_us, files) if u), None)
                if on_page(a.get("non_us_quote"), "non_us_quote"):
                    row.update(us_status="non-US", us_quote=a["non_us_quote"])
                elif us and on_page(us, "us_quote"):
                    row.update(us_status="US", us_quote=us)
        rows.append(row)
    with open(data / "step3_verified.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(data / "step3_quote_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["company", "field", "result"])
        w.writeheader()
        w.writerows(log)
    print(Counter(r["status"] for r in rows), "| bad quotes:", len(log))


if __name__ == "__main__":
    run(load_config())
