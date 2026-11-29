"""
V2 STEP 6 - LIKELY BUYER (plain code, reads the config)
=======================================================
Role: the first decision role in the config (e.g. CMO / VP Marketing).
Name: ONLY if a public page names a person in that role:
  a. a news headline signal of type "new marketing leader" that names them
     (e.g. "X Names Jane Doe Chief Marketing Officer"), or
  b. the company's saved About page shows a name line right above a line
     that is a decision role.
The exact words are kept as buyer_quote, with the link.
No LinkedIn. Real names stay in the data folder (never uploaded).
Output: <data>/step6_buyers.csv
"""
import csv
import re
from pathlib import Path

from config import load_config

HEAD = re.compile(r"(?:Names|Appoints|Welcomes Back|Hires|names|appoints|appointed)\s+"
                  r"((?:Former\s+[\w.&-]+\s+(?:CMO\s+)?)?)?([A-Z][a-zA-Z'’.-]+(?:\s+[A-Z][a-zA-Z'’.-]+){1,2})\s+(?:as\s+)?"
                  r"(?:Its\s+First\s+)?(Chief Marketing Officer|CMO|Vice President of Marketing|VP of Marketing)")
# second headline form: "Jane Doe appointed CMO at Company"
HEAD2 = re.compile(r"([A-Z][a-zA-Z'’.-]+(?:\s+[A-Z][a-zA-Z'’.-]+){1,2})\s+(?:appointed|named|joins as)\s+"
                   r"(Chief Marketing Officer|CMO|Vice President of Marketing|VP of Marketing)\s+(?:at|of)\s+")


def name_from_headline(text):
    """Returns (name, title, exact headline words) or None."""
    m = HEAD.search(text)
    if m:
        return m.group(2), m.group(3), m.group(0)
    m = HEAD2.search(text)
    if m:
        return m.group(1), m.group(2), m.group(0).rstrip()
    return None


NAME_LINE = re.compile(r"^[A-Z][a-zA-Z'’.-]+(?:\s+[A-Z][a-zA-Z'’.-]+){1,2}$")


def main():
    cfg = load_config()
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    roles = cfg["buyers"]["decision_roles"]
    role_label = " / ".join(roles[:3]) + " (from config)"
    sig = list(csv.DictReader(open(data / "step4_signals.csv", encoding="utf-8")))
    sites = {r["company"]: r for r in csv.DictReader(open(data / "step3_websites.csv", encoding="utf-8"))}
    rows = []
    for c in csv.DictReader(open(data / "step5_fit.csv", encoding="utf-8")):
        if c["verdict"] in ("drop", "no"):
            continue
        name = c["company"]
        out = {"company": name, "buyer_role": role_label, "buyer_name": miss, "buyer_title": miss,
               "buyer_quote": miss, "buyer_source": miss}
        for s in sig:
            if s["company"] == name and s["signal_id"] == "new_marketing_leader":
                found = name_from_headline(s["full_text"])
                if found:
                    out.update(buyer_name=found[0], buyer_title=found[1], buyer_quote=found[2],
                               buyer_source=s["link"])
                    break
        if out["buyer_name"] == miss and sites.get(name, {}).get("about_file"):
            lines = (data / "step3_pages" / sites[name]["about_file"]).read_text(encoding="utf-8").split("\n")
            for prev, line in zip(lines, lines[1:]):
                if any(line.lower().strip() == r or line.lower().startswith(r + ",") for r in roles) and NAME_LINE.match(prev):
                    out.update(buyer_name=prev, buyer_title=line, buyer_quote=f"{prev} {line}",
                               buyer_source=sites[name]["about_url"])
                    break
        rows.append(out)
    with open(data / "step6_buyers.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    print(f"buyer named on a public page for {sum(r['buyer_name'] != miss for r in rows)} of {len(rows)}")


if __name__ == "__main__":
    main()
