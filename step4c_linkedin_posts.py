"""
V2 STEP 4c - SIGNALS FROM LEADS' LINKEDIN COMPANY PAGE POSTS (last 30 days)
===========================================================================
Posts come from sources/linkedin_posts.py (company pages only, paid, saved in
data/). The reader (Claude in-session) writes <data>/step4c_answers.json:
    ["Company", post_number, "signal_id", "exact quote from the post"]
post_number counts from 1 in that company's saved list.
This script checks every quote WORD FOR WORD against the saved post text, and
rejects a quote that contains a name listed in the post's text as a person
(the reader must quote company wording only). Real names never reach the
leads file or GitHub.
    python step4c_linkedin_posts.py write   readable file of the saved posts
    python step4c_linkedin_posts.py check   check answers, add signals
"""
import csv
import json
import sys
from pathlib import Path

from config import load_config
from pagetext import squash
from sources import linkedin_posts


def write(cfg):
    data = Path(cfg["output"]["data_folder"])
    out = []
    for company, v in linkedin_posts.saved(cfg).items():
        for i, p in enumerate(v["posts"], 1):
            out.append(f"## {company} #{i} | {p['date']} | {p['url']}\n{squash(p['text'])[:1500]}")
    signals = ", ".join(s["id"] for s in cfg["signals"])
    (data / "step4c_posts.txt").write_text(f"Signal ids: {signals}\nAnswer: [\"Company\", post_number, \"signal_id\", "
                                           f"\"exact quote, no person's name\"]\n\n" + "\n\n".join(out), encoding="utf-8")
    print(f"{len(out)} posts -> {data / 'step4c_posts.txt'}")


def event_date(text, words):
    """The EVENT date (funding, launch, hire) if the reader quoted the words that state it:
    returns (yyyymmdd, "event date") when the words are in the text and hold a date, else None."""
    from step4b_site_news import text_date
    if not words or squash(words) not in squash(text):
        return None
    d = text_date(words)
    return (d.strftime("%Y%m%d"), "event date") if d else None


def check(cfg):
    data = Path(cfg["output"]["data_folder"])
    posts = linkedin_posts.saved(cfg)
    sigs = {s["id"]: s for s in cfg["signals"]}
    names_file = data / "person_names_seen.json"            # gitignored: real names never leave data/
    names = set(json.loads(names_file.read_text(encoding="utf-8"))) if names_file.exists() else set()
    answers = json.loads((data / "step4c_answers.json").read_text(encoding="utf-8"))
    rows, log = [], []
    for a in answers:
        company, n, sid, quote = a[:4]
        date_words = a[4] if len(a) > 4 else ""
        plist = (posts.get(company) or {}).get("posts", [])
        p = plist[int(n) - 1] if 0 < int(n) <= len(plist) else None
        q = squash(quote)
        why = ("unknown post" if not p else "unknown signal id" if sid not in sigs else
               "quote not found in the post" if len(q) < 8 or q not in squash(p["text"]) else
               "quote contains a person's name" if any(x in q for x in names) else "ok")
        log.append({"company": company, "post": n, "signal_id": sid, "result": why})
        if why == "ok":
            s = sigs[sid]
            when, kind = event_date(p["text"], date_words) or (p["date"].replace("-", ""), "post date")
            rows.append({"company": company, "signal_id": sid, "strength": s["strength"], "label": s["label"],
                         "quote": q, "full_text": q, "date": when, "date_type": kind, "link": p["url"],
                         "source": "LinkedIn company page"})
    path = data / "step4_signals.csv"
    old = [r for r in csv.DictReader(open(path, encoding="utf-8")) if r["source"] != "LinkedIn company page"]
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(old[0].keys()))
        w.writeheader()
        w.writerows(old + rows)
    with open(data / "step4c_quote_check.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["company", "post", "signal_id", "result"])
        w.writeheader()
        w.writerows(log)
    print(f"answers {len(log)} | kept {len(rows)} | rejected {len(log) - len(rows)}")


if __name__ == "__main__":
    c = load_config()
    write(c) if sys.argv[1] == "write" else check(c)
