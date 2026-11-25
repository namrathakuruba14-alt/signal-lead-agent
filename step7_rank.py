"""
V2 STEP 7 - SCORE, RANK, FINAL CSV (plain code, reads the config)
=================================================================
Score (points from config):
  + points for each DIFFERENT strong / medium signal  (weak = 0)
  + fit_bonus if the verdict is "fit"
  + contact_bonus if a buyer is named on a public page
Ties: more weak signals first (tiebreaker only), then newest signal, then name.
Each lead shows ONE buying signal: the strongest, newest one.
"Why now" is built ONLY from that signal's quote, source and date.
Output:
  <data>/step7_final_leads.csv                real names (never uploaded)
  <sample_folder>/final_leads_sample.csv      same rows, person names redacted
"""
import csv
from pathlib import Path

from config import load_config

RANK = {"strong": 0, "medium": 1, "weak": 2}
REDACTED = "[name redacted]"


def main():
    cfg = load_config()
    data = Path(cfg["output"]["data_folder"])
    miss = cfg["missing_value_text"]
    pts = cfg["scoring"]["points"]
    sig = list(csv.DictReader(open(data / "step4_signals.csv", encoding="utf-8")))
    buyers = {r["company"]: r for r in csv.DictReader(open(data / "step6_buyers.csv", encoding="utf-8"))}
    leads = []
    for c in csv.DictReader(open(data / "step5_fit.csv", encoding="utf-8")):
        if c["verdict"] == "drop":
            continue
        mine = [s for s in sig if s["company"] == c["company"]]
        strong = [s for s in mine if s["strength"] != "weak"]
        weak = [s for s in mine if s["strength"] == "weak"]
        ids = {s["signal_id"]: s["strength"] for s in strong}
        b = buyers[c["company"]]
        score, why = 0, []
        for sid, st in ids.items():
            score += pts[st]; why.append(f"+{pts[st]} {sid}")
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
            "why_now": f'"{top["quote"]}" ({top["source"].split(" (")[0]}, {d_txt})',
            "us_location": c["us_quote"], "size": miss,
            "weak_signals_tiebreak": len(weak), "other_signals": len(mine) - 1,
            "score_reasons": "; ".join(why), "fit_rule": c["verdict_rule"],
        })
    newest = lambda l: -int(l["signal_date"].replace("-", "")) if l["signal_date"] != miss else 0
    leads.sort(key=lambda l: (-l["score"], -l["weak_signals_tiebreak"], newest(l), l["company"]))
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
            if r["buyer_name"] != miss:
                for k in ("buyer_quote", "why_now", "signal_quote", "why_they_fit"):
                    r[k] = r[k].replace(r["buyer_name"], REDACTED)
                r["buyer_name"] = REDACTED
            w.writerow(r)
    print(f"{len(leads)} final leads -> {data/'step7_final_leads.csv'} (sample: {sample/'final_leads_sample.csv'})")


if __name__ == "__main__":
    main()
