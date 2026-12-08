"""
V2 STEP 7 - SCORE, RANK, FINAL CSV (plain code, reads the config)
=================================================================
Score (points from config):
  + points for each DIFFERENT strong / medium signal  (weak = 0)
  + recent_bonus for each of those whose newest date is under recent_days old
    (the EVENT date when the text states it, else the post date)
  + fit_bonus if the verdict is "fit"
  + contact_bonus if a buyer is named on a public page
Ties: known size first (if scoring.unknown_size_ranks_lower), then more weak signals first (tiebreaker only), then newest signal, then name.
Each lead shows ONE buying signal: the strongest, newest one.
"Why now" is built ONLY from that signal's quote, source and date.
Output:
  <data>/step7_final_leads.csv                real names (never uploaded)
  <sample_folder>/final_leads_sample.csv      same rows, no headline words or person names
"""
import csv
import json
from datetime import datetime
from pathlib import Path

from config import load_config
from step6_buyer import name_from_headline
from usloc import find_us

RANK = {"strong": 0, "medium": 1, "weak": 2}
REDACTED = "[name redacted]"
HIDDEN = "[headline words kept in the local file]"
US_OK = {"US", "US office", "US presence"}
EVENT = {"new_marketing_leader": "New CMO/VP Marketing announced", "funding_round": "Funding round announced",
         "new_category_launch": "Launch announced", "marketing_hire_open": "Marketing role posted",
         "sales_hiring_spree": "Sales hiring posted"}
def found_by(source):
    """Which kind of source found a signal: headline, site, jobs or LinkedIn."""
    return ("headline" if source.startswith("news") else "site" if source.startswith("company site")
            else "jobs" if source.startswith("jobs") else "LinkedIn" if source.startswith("LinkedIn") else source)


def why_now(top, miss):
    """Fixed parts only: signal type + date + publisher + the exact headline words."""
    d = top["date"]
    when = datetime.strptime(d, "%Y%m%d").strftime("%d %b %Y").lstrip("0") if d.isdigit() else "date not found"
    if d.isdigit() and top.get("date_type") == "post date":
        when += " (post date)"
    pub = top["source"].removeprefix("news: ").removeprefix("jobs: ").split(" (")[0]
    if "last updated" in top["source"]:                   # Comeet only says when the posting was updated
        return f'Role open on {pub.split(",")[0]}, posting last updated {when}: "{top["full_text"]}"'
    return f'{EVENT.get(top["signal_id"], top["label"])} {when} ({pub}): "{top["full_text"]}"'


def main():
    cfg = load_config()
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    pts = cfg["scoring"]["points"]
    sig = list(csv.DictReader(open(data / "step4_signals.csv", encoding="utf-8")))
    buyers = {r["company"]: r for r in csv.DictReader(open(data / "step6_buyers.csv", encoding="utf-8"))}
    evidence = {r["company"]: json.loads(r["evidence_json"])
                for r in csv.DictReader(open(data / "step2_companies.csv", encoding="utf-8"))}
    leads = []
    for c in csv.DictReader(open(data / "step5_fit.csv", encoding="utf-8")):
        if c["verdict"] in ("drop", "no"):
            continue
        mine = [s for s in sig if s["company"] == c["company"]]
        strong = [s for s in mine if s["strength"] != "weak"]
        weak = [s for s in mine if s["strength"] == "weak"]
        ids = {s["signal_id"]: s["strength"] for s in strong}
        b = dict(buyers[c["company"]])
        if b["buyer_name"] == miss:                      # headline form "X appointed CMO at Company"
            for s in mine:
                found = name_from_headline(s["full_text"]) if s["signal_id"] == "new_marketing_leader" else None
                if found:
                    b.update(buyer_name=found[0], buyer_quote=found[2], buyer_source=s["link"])
                    break
        # location: the company's own pages first; otherwise exact words from a news headline about it
        location, verdict, rule = c["us_quote"], c["verdict"], c["verdict_rule"]
        if c["us_status"] not in US_OK:
            for e in evidence.get(c["company"], []):
                words = find_us(e["title"])
                if words:
                    location = f'location from news: "{words}" ({e["url"]})'
                    if c["page_fit"] == "sector match":
                        verdict, rule = "fit", "rule 4: sector match + US location from news"
                    break
        c = {**c, "verdict": verdict, "verdict_rule": rule}
        score, why = 0, []
        recent_days, bonus = cfg["scoring"].get("recent_days", 30), cfg["scoring"].get("recent_bonus", 0)
        for sid, st in ids.items():
            score += pts[st]; why.append(f"+{pts[st]} {sid}")
            newest = max((int(s["date"]) for s in strong if s["signal_id"] == sid and s["date"].isdigit()), default=0)
            if newest and (datetime.now() - datetime.strptime(str(newest), "%Y%m%d")).days <= recent_days:
                score += bonus; why.append(f"+{bonus} {sid} under {recent_days} days")
        if c["verdict"] == "fit":
            score += cfg["scoring"]["fit_bonus"]; why.append(f'+{cfg["scoring"]["fit_bonus"]} fit')
        if b["buyer_name"] != miss:
            score += cfg["scoring"]["contact_bonus"]; why.append(f'+{cfg["scoring"]["contact_bonus"]} named buyer')
        top = sorted(strong, key=lambda s: (RANK[s["strength"]], -int(s["date"] if s["date"].isdigit() else 0)))[0]
        d = top["date"]
        d_txt = f"{d[:4]}-{d[4:6]}-{d[6:]}" if d.isdigit() else miss
        leads.append({
            "score": score, "company": c["company"], "website": c["website"], "verdict": c["verdict"],
            "why_they_fit": f'{c["fit_why"]} Page: "{c["sector_quote"]}"',
            "signal": top["label"], "signal_quote": top["quote"], "signal_date": d_txt,
            "signal_link": top["link"], "signal_source": top["source"],
            "buyer_role": b["buyer_role"], "buyer_name": b["buyer_name"],
            "buyer_quote": b["buyer_quote"], "buyer_source": b["buyer_source"],
            "why_now": why_now(top, miss),
            "us_location": location,
            "size": c["size"] if c["size"] == miss else f'{c["size"]} ({c["size_source"]}: "{c["size_quote"][:100]}"'
                    + (f' {c["size_link"]})' if c["size_link"].startswith("http") else ")"),
            "size_status": c["size_status"], "size_flag": c["size_flag"], "size_clue": c["size_clue"],
            "signal_date_type": top.get("date_type", "post date"),
            "all_signals": " || ".join(
                f'{s["label"]} | {s["date"] if s["date"].isdigit() else miss} ({s.get("date_type", "post date")}) | '
                f'{found_by(s["source"])} | {s["link"]}' for s in sorted(mine, key=lambda s: s["date"], reverse=True)),
            "weak_signals_tiebreak": len(weak), "other_signals": len(mine) - 1,
            "score_reasons": "; ".join(why), "fit_rule": c["verdict_rule"],
        })
    newest = lambda l: -int(l["signal_date"].replace("-", "")) if l["signal_date"] != miss else 0
    # optional: at equal score, companies with a known size come before unknown ones
    lower = cfg["scoring"].get("unknown_size_ranks_lower", False)
    unknown = lambda l: lower and not l["size_status"].startswith("known")
    leads.sort(key=lambda l: (-l["score"], unknown(l), -l["weak_signals_tiebreak"], newest(l), l["company"]))
    for i, l in enumerate(leads, 1):
        l["rank"] = i
    cols = ["rank"] + [k for k in leads[0] if k != "rank"]
    with open(data / "step7_final_leads.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader(); w.writerows(leads)
    sample = Path(cfg["output"]["sample_folder"]); sample.mkdir(parents=True, exist_ok=True)
    with open(sample / "final_leads_sample.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols); w.writeheader()
        for l in leads:
            r = dict(l)
            # Headlines can name ANY person, so the public sample carries no headline words at all.
            r["why_now"] = l["why_now"].split(': "')[0] + f": {HIDDEN}"
            for k in ("signal_quote", "size_clue", "buyer_quote"):
                if r[k] not in ("", miss):
                    r[k] = HIDDEN
            r["all_signals"] = " || ".join(" | ".join(part.split(" | ")[:3]) for part in l["all_signals"].split(" || "))
            if r["us_location"].startswith("location from news"):
                r["us_location"] = f"location from news: {HIDDEN}"
            if r["buyer_name"] != miss:
                r["why_they_fit"] = r["why_they_fit"].replace(r["buyer_name"], REDACTED)
                r["buyer_name"] = REDACTED
            w.writerow(r)
    print(f"{len(leads)} final leads -> {data/'step7_final_leads.csv'} (sample: {sample/'final_leads_sample.csv'})")


if __name__ == "__main__":
    main()
