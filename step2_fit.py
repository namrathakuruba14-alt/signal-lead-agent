"""
V2 STEP 2 - FIT CHECK (any company config)
==========================================
Two parts, both plain code except the reading itself:

  python step2_fit.py prepare   Dedupes articles, drops ones older than the
                                oldest allowed signal age, writes numbered
                                batches for the reader (Claude in-session now,
                                the cheap API model later).
  python step2_fit.py check     Takes the reader's answers and enforces:
                                  - company_quote is word-for-word in the
                                    saved headline
                                  - the company name is INSIDE company_quote
                                  - signal_quote is word-for-word in the headline
                                  - signal is not older than its max age
                                No headline quote, no company. Then it dedupes
                                companies named in several articles and drops
                                the exclusion list (existing customers).
Output: <data>/step2_articles_numbered.csv, step2_batches/, step2_quote_check.csv,
        step2_companies.csv  (one row per company; all its articles merged)

Run:  $env:LEAD_CONFIG="configs/gather.yaml"; python step2_fit.py prepare
"""
import csv
import json
import re
import sys
from datetime import datetime, date
from pathlib import Path

from config import load_config

SUFFIX = re.compile(r"\b(inc|llc|ltd|corp|corporation|co|gmbh|plc)\b\.?", re.I)


ANSWER_KEYS = ["article_id", "company", "company_quote", "signal_id", "signal_quote", "fit", "unknown", "fit_reason"]


def squash(t):
    return " ".join(t.split())


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


GENERIC_TAIL = {"systems", "security", "software", "technologies", "technology", "labs", "ai", "networks", "group"}


def norm_company(n):
    """Key used to spot the same company under two names:
    "Mitek" = "Mitek Systems", "AIR" = "AIR Security", "MIND" = "Mind"."""
    words = re.sub(r"[^a-z0-9 ]+", " ", SUFFIX.sub("", n.lower())).split()
    while len(words) > 1 and words[-1] in GENERIC_TAIL:
        words.pop()
    return "".join(words)


def age_days(yyyymmdd):
    return (date.today() - datetime.strptime(yyyymmdd, "%Y%m%d").date()).days


def prepare(cfg, data):
    rows = list(csv.DictReader(open(data / "step1_articles.csv", encoding="utf-8")))
    default_age = cfg["scoring"]["signal_max_age_days"]
    max_age = max(s.get("max_age_days", default_age) for s in cfg["signals"])
    # keep only headlines that contain a word of some news signal (config headline_terms)
    terms = [t for s in cfg["signals"] if s["source_type"] == "news" for t in s.get("headline_terms", s["phrases"])]
    wanted = re.compile("|".join(r"(?<![a-z0-9])" + re.escape(t.lower()) + r"(?![a-z0-9])" for t in terms))
    seen, kept, no_signal = set(), [], 0
    for r in rows:
        key = norm_title(r["title"])
        if age_days(r["date"]) > max_age or key in seen:
            continue
        if not wanted.search(r["title"].lower()):
            no_signal += 1
            continue
        seen.add(key)
        kept.append(r)
    with open(data / "step2_articles_numbered.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["article_id"] + list(rows[0].keys()))
        w.writeheader()
        for i, r in enumerate(kept, 1):
            w.writerow({"article_id": i, **r})
    bdir = data / "step2_batches"
    bdir.mkdir(exist_ok=True)
    for n, start in enumerate(range(0, len(kept), 60), 1):
        lines = ["%d | %s | %s | %s" % (i, r["date"], r["domain"], r["title"])
                 for i, r in enumerate(kept[start:start + 60], start + 1)]
        (bdir / ("batch_%d.txt" % n)).write_text("\n".join(lines), encoding="utf-8")
    print("%d articles -> %d to read (%d had no signal word, rest duplicate or old); batches in %s"
          % (len(rows), len(kept), no_signal, bdir))


def check(cfg, data):
    arts = {int(r["article_id"]): r for r in csv.DictReader(open(data / "step2_articles_numbered.csv", encoding="utf-8"))}
    default_age = cfg["scoring"]["signal_max_age_days"]
    sig_age = {s["id"]: s.get("max_age_days", default_age) for s in cfg["signals"]}
    excluded = {norm_company(x) for x in cfg["exclude_companies"]}
    log, good = [], []
    for fpath in sorted((data / "step2_answers").glob("batch_*.json")):
        for a in json.loads(fpath.read_text(encoding="utf-8")):
            if isinstance(a, list):                      # compact form, see the instructions file
                a = dict(zip(ANSWER_KEYS, a))
            art = arts.get(int(a.get("article_id", -1)))
            sid = a.get("signal_id", "none")
            why = None
            if not art:
                why = "unknown article id"
            else:
                title = squash(art["title"])
                cq = squash(a.get("company_quote", ""))
                sq = squash(a.get("signal_quote", ""))
                if len(cq) < 4 or cq not in title:
                    why = "company_quote not in headline"
                elif a["company"].lower() not in cq.lower():
                    why = "company name not inside company_quote"
                elif sid != "none" and sid not in sig_age:
                    why = "unknown signal id"
                elif sid != "none" and (len(sq) < 4 or sq not in title):
                    why = "signal_quote not in headline"
            log.append({"article_id": a.get("article_id"), "company": a.get("company"), "result": why or "ok"})
            if why:
                continue
            if sid != "none" and age_days(art["date"]) > sig_age[sid]:
                log[-1]["result"] = "signal too old (%dd > %dd)" % (age_days(art["date"]), sig_age[sid])
                sid = "none"
            good.append({**a, "signal_id": sid, "date": art["date"], "url": art["url"],
                         "publisher": art["domain"], "publisher_site": art["publisher_site"],
                         "title": art["title"]})
    with open(data / "step2_quote_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["article_id", "company", "result"])
        w.writeheader()
        w.writerows(log)
    # dedupe: one row per company; keep every article as evidence
    rank = {"no": 0, "unclear": 1, "likely": 2}
    merged = {}
    for g in good:
        m = merged.setdefault(norm_company(g["company"]),
                              {"company": g["company"], "fit": None, "fit_reason": "", "unknown": "", "evidence": []})
        # best fit wins, EXCEPT one "no" (e.g. headline says Europe-based) outranks everything
        if m["fit"] is None or (m["fit"] != "no" and (g["fit"] == "no" or rank[g["fit"]] > rank[m["fit"]])):
            m["fit"], m["fit_reason"], m["unknown"] = g["fit"], g["fit_reason"], g.get("unknown", "")
        m["evidence"].append({k: g[k] for k in ("signal_id", "signal_quote", "company_quote", "date",
                                                 "url", "publisher", "publisher_site", "title")})
    out = []
    for k, m in merged.items():
        status = "excluded: existing customer" if k in excluded else m["fit"]
        out.append({"company": m["company"], "fit": status, "fit_reason": m["fit_reason"],
                    "unknown": m["unknown"], "articles": len(m["evidence"]),
                    "evidence_json": json.dumps(m["evidence"], ensure_ascii=False)})
    with open(data / "step2_companies.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()))
        w.writeheader()
        w.writerows(out)
    ok = sum(1 for l in log if l["result"] == "ok")
    print("answers: %d  kept: %d  rejected: %d  companies after dedupe: %d" % (len(log), ok, len(log) - ok, len(out)))


if __name__ == "__main__":
    cfg = load_config()
    data = Path(cfg["output"]["data_folder"])
    {"prepare": prepare, "check": check}[sys.argv[1]](cfg, data)
