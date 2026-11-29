"""
V2 STEP 5 - FIT RULES (plain code, reads the config)
====================================================
Uses only quote-checked facts from step 3 and step 4. Rules, in order:
  0. no    size out of range (step5_size.py: ticker, or employees above max / below min)
  1. drop  page says the company is outside the config regions (non-US quote)
  2. drop  page_fit is "no" (page shows a different sector)
  3. drop  no buying signal that is stronger than "weak" (weak = tiebreak only)
  4. fit   sector match AND a quoted US location
     maybe everything else (US location not found, or adjacent sector)
Size comes only from step5_size.py (quoted, with link). "not found" never drops anyone.
Every verdict lists the rule that decided it.
Output: <data>/step5_fit.csv
"""
import csv
from pathlib import Path

from config import load_config

US_OK = {"US", "US office", "US presence"}


def main():
    cfg = load_config()
    data = Path(cfg["output"]["data_folder"])
    sig = list(csv.DictReader(open(data / "step4_signals.csv", encoding="utf-8")))
    path = data / "step5_size.csv"                     # not there yet while batches are running
    size = {r["company"]: r for r in csv.DictReader(open(path, encoding="utf-8"))} if path.exists() else {}
    rows = []
    for c in csv.DictReader(open(data / "step3_verified.csv", encoding="utf-8")):
        if c["status"] != "confirmed":
            continue
        strong = [s for s in sig if s["company"] == c["company"] and s["strength"] != "weak"]
        sz = size.get(c["company"], {})
        if sz.get("out_of_range") == "yes":
            v, rule = "no", f'rule 0: {sz["range_reason"]} ("{sz["size_quote"][:120]}" {sz["size_link"]})'
        elif c["us_status"] == "non-US":
            v, rule = "drop", f'rule 1: page says non-US ("{c["us_quote"]}")'
        elif c["page_fit"] == "no":
            v, rule = "drop", "rule 2: page shows another sector"
        elif not strong:
            v, rule = "drop", "rule 3: no strong or medium signal"
        elif c["page_fit"] == "sector match" and c["us_status"] in US_OK:
            v, rule = "fit", "rule 4: sector match + quoted US location"
        else:
            v, rule = "maybe", "rule 4: " + ("US location not found" if c["us_status"] not in US_OK else "adjacent sector")
        rows.append({**c, "verdict": v, "verdict_rule": rule, "size": sz.get("size", "not found"),
                     "size_source": sz.get("size_source", "not found"), "size_quote": sz.get("size_quote", "not found"),
                     "size_link": sz.get("size_link", "not found"),
                     "size_status": sz.get("size_status") or "unknown, confirm before outreach",
                     "size_clue": sz.get("size_clue", ""), "size_flag": sz.get("size_flag", "")})
    with open(data / "step5_fit.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    from collections import Counter
    print(Counter(r["verdict"] for r in rows))
    for r in rows:
        if r["verdict"] in ("drop", "no"):
            print("  " + r["verdict"], r["company"], "|", r["verdict_rule"])


if __name__ == "__main__":
    main()
