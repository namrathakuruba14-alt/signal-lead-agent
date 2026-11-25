"""
V2 STEP 3 (part 2) - QUOTE CHECK ON COMPANY PAGES
=================================================
Two kinds of quotes, all checked WORD FOR WORD against the saved homepage
and About text (spaces tidied only):

  From code (step3_websites.py)
      name_quote     shows the page names the company
      sector_quote   shows the page matches a config sector term
  From the reader (Claude in-session now, cheap model later),
  in <data>/step3_answers.json:
      page_fit       "sector match" | "adjacent" | "no"
      fit_why        one sentence; it is shown next to sector_quote
      us_status      "US" | "non-US" | "not found"
      us_quote       page words that show the location, or "not found"
      size_quote     page words that show size (employees, offices...), or "not found"

A quote that is not on the saved pages is deleted and logged.
A company is "confirmed" only if the website is verified AND both code
quotes are found again in the saved text.
Output: <data>/step3_verified.csv, step3_quote_check.csv
Run:  $env:LEAD_CONFIG="configs/gather.yaml"; python step3_check.py
"""
import csv
import json
from collections import Counter
from pathlib import Path

from config import load_config


def squash(t):
    return " ".join(t.split())


def main():
    cfg = load_config()
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    sites = list(csv.DictReader(open(data / "step3_websites.csv", encoding="utf-8")))
    ans_path = data / "step3_answers.json"
    answers = {a["company"]: a for a in json.loads(ans_path.read_text(encoding="utf-8"))} if ans_path.exists() else {}
    log, rows = [], []
    for s in sites:
        name = s["company"]
        row = {"company": name, "website": miss, "status": "failed", "name_quote": miss, "sector_quote": miss,
               "page_fit": miss, "fit_why": miss, "us_status": miss, "us_quote": miss, "size_quote": miss,
               "about_url": s["about_url"] or miss, "note": s["reason"]}
        if s["status"] == "verified":
            text = squash(" ".join((data / "step3_pages" / s[k]).read_text(encoding="utf-8")
                                   for k in ("home_file", "about_file") if s[k]))

            def on_page(q, field):
                q = squash(q or "")
                if q == miss:
                    return False
                if len(q) >= 4 and q in text:
                    return True
                log.append({"company": name, "field": field, "result": "quote not found on saved pages"})
                return False

            if on_page(s["name_quote"], "name_quote") and on_page(s["sector_quote"], "sector_quote"):
                row.update(website=s["website"], status="confirmed", name_quote=s["name_quote"],
                           sector_quote=s["sector_quote"], note="")
                a = answers.get(name, {})
                if a.get("page_fit"):
                    row.update(page_fit=a["page_fit"], fit_why=a.get("fit_why", miss))
                if on_page(a.get("us_quote", miss), "us_quote"):
                    row.update(us_status=a.get("us_status", miss), us_quote=a["us_quote"])
                if on_page(a.get("size_quote", miss), "size_quote"):
                    row["size_quote"] = a["size_quote"]
                if a.get("same_company") == "unconfirmed":
                    row.update(status="unconfirmed", note="site found, but nothing ties it to the headline company")
            else:
                row["note"] = "code quotes not found again on saved pages"
        rows.append(row)
    with open(data / "step3_verified.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    with open(data / "step3_quote_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["company", "field", "result"])
        w.writeheader()
        w.writerows(log)
    conf = [r for r in rows if r["status"] == "confirmed"]
    print(Counter(r["status"] for r in rows), "| bad quotes:", len(log))
    print(f"confirmed with quoted US location: {sum(r['us_quote'] != miss for r in conf)} of {len(conf)}")
    print(f"confirmed with quoted size clue:   {sum(r['size_quote'] != miss for r in conf)} of {len(conf)}")
    for l in log:
        print("  ", l)


if __name__ == "__main__":
    main()
