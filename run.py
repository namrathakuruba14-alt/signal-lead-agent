"""
RUN THE WHOLE PIPELINE (v2) WITH ONE COMMAND
============================================
    python run.py configs/gather.yaml --new                 start a fresh run
    python run.py configs/gather.yaml                       continue after a pause
    python run.py configs/gather.yaml --approve-searches 40 allow paid searches
    python run.py configs/gather.yaml --target 30           process more companies
    python run.py configs/gather.yaml --finish              rank now, search nothing more

It stops (and says why) in only two situations:
  1. READING: Claude Code reads a short file and writes the answers
     (headline fit check, then a name + sector check of each found site).
  2. APPROVAL: before any search that is not already saved, it shows the
     Apify estimate and waits for --approve-searches N.
Companies are processed in batches, strongest and newest signals first, until
there are `target_leads` fit + maybe leads. The ones not processed are listed
in <data>/not_processed.csv. Real time per step is saved in run_state.json.
"""
import argparse
import contextlib
import csv
import json
import os
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

RUN_FILES = ["step1_articles.csv", "step2_answers", "step2_articles_numbered.csv", "step2_batches",
             "step2_companies.csv", "step2_quote_check.csv", "step3_websites.csv", "step3_verified.csv",
             "step3_answers", "step3_to_check", "step3_quote_check.csv", "step4_signals.csv", "step5_size.csv",
             "step5_fit.csv", "step6_buyers.csv", "step7_final_leads.csv", "not_processed.csv",
             "run_state.json", "run_log.txt"]
RANK = {"strong": 0, "medium": 1, "weak": 2}


def read_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


class Run:
    def __init__(self, cfg):
        self.cfg = cfg
        self.data = Path(cfg["output"]["data_folder"])
        self.data.mkdir(parents=True, exist_ok=True)
        self.state_path = self.data / "run_state.json"
        self.opts = cfg.get("run", {})

    def load(self):
        self.s = json.loads(self.state_path.read_text(encoding="utf-8"))

    def save(self):
        self.state_path.write_text(json.dumps(self.s, indent=1), encoding="utf-8")

    def new(self):
        old = [self.data / n for n in RUN_FILES if (self.data / n).exists()]
        if old:
            dest = self.data / "runs" / datetime.now().strftime("%Y%m%d_%H%M%S")
            dest.mkdir(parents=True)
            for p in old:
                shutil.move(str(p), str(dest / p.name))
        self.s = {"stage": "news", "batch": 0, "processed": [], "approved": 0, "searched": 0,
                  "target": self.opts.get("target_leads", 20), "timings": [], "waiting": None}
        self.save()

    @contextlib.contextmanager
    def timed(self, step):
        """Time a step; its detailed output goes to run_log.txt."""
        start = time.time()
        with open(self.data / "run_log.txt", "a", encoding="utf-8") as log:
            log.write(f"\n===== {step} =====\n")
            with contextlib.redirect_stdout(log):
                yield
        self.s["timings"].append([step, round(time.time() - start, 1)])
        self.save()
        print(f"  {step}: {time.time() - start:.0f}s", flush=True)

    def pause(self, kind, label):
        self.s["waiting"] = {"label": label, "since": time.time(), "kind": kind}
        self.save()

    def resumed(self):
        w = self.s.get("waiting")
        if w:
            self.s["timings"].append([w["label"], round(time.time() - w["since"], 1), w["kind"]])
            self.s["waiting"] = None
            self.save()

    # ---------- stages ----------
    def news(self):
        import step1_find_articles
        import step2_fit
        with self.timed("1 news search"):
            step1_find_articles.main()
        with self.timed("2 headline filter"):
            step2_fit.prepare(self.cfg, self.data)
        self.s["stage"] = "read_headlines"
        self.pause("reading", "2 reading headlines")
        batches = sorted((self.data / "step2_batches").glob("batch_*.txt"))
        (self.data / "step2_answers").mkdir(exist_ok=True)
        lines = sum(len(b.read_text(encoding="utf-8").split("\n")) for b in batches)
        print(f"PAUSE (reading): {lines} headlines in {len(batches)} files under {self.data / 'step2_batches'}.\n"
              f"Follow prompts/step2_fit_instructions.md, write step2_answers/batch_N.json, then run again.")
        return False

    def read_headlines(self):
        batches = list((self.data / "step2_batches").glob("batch_*.txt"))
        missing = [b.stem for b in batches if not (self.data / "step2_answers" / f"{b.stem}.json").exists()]
        if missing:
            print("Still waiting for answers:", ", ".join(sorted(missing)))
            return False
        self.resumed()
        import step2_fit
        with self.timed("2 quote check + dedupe"):
            step2_fit.check(self.cfg, self.data)
        self.s["stage"] = "batch"
        self.save()
        return True

    def candidates(self):
        """Likely/unclear companies, strongest then newest signal first."""
        strength = {s["id"]: s["strength"] for s in self.cfg["signals"]}
        rows = []
        for r in read_csv(self.data / "step2_companies.csv"):
            if r["fit"] not in ("likely", "unclear"):
                continue
            ev = json.loads(r["evidence_json"])
            best = min(ev, key=lambda e: (RANK.get(strength.get(e["signal_id"]), 3), -int(e["date"])))
            r["best_signal"], r["headline"], r["date"] = best["signal_id"], best["title"], best["date"]
            r["order"] = (RANK.get(strength.get(best["signal_id"]), 3), r["fit"] != "likely", -int(best["date"]))
            rows.append(r)
        return sorted(rows, key=lambda r: r["order"])

    def leads_so_far(self):
        path = self.data / "step5_fit.csv"
        return sum(r["verdict"] in ("fit", "maybe") for r in read_csv(path)) if path.exists() else 0

    def within_cap(self, web, todo, size, cap_left):
        """The next companies, in order, that fit inside the remaining search cap."""
        chunk = []
        for c in todo:
            if len(web.searches_needed(self.cfg, chunk + [c])) <= cap_left and len(chunk) < size:
                chunk.append(c)
        return chunk

    def batch(self):
        import step3_websites as web
        todo = [c for c in self.candidates() if c["company"] not in self.s["processed"]]
        leads = self.leads_so_far()
        if leads >= self.s["target"] or not todo:
            return self.finish("target reached" if leads >= self.s["target"] else "no companies left")
        size = self.opts.get("first_batch", 30) if not self.s["processed"] else self.opts.get("next_batch", 10)
        chunk = todo[:size]
        need = len(web.searches_needed(self.cfg, chunk))
        ws = self.cfg["website_search"]
        left = self.s["approved"] - self.s["searched"]
        if need > ws["max_searches"] - self.s["searched"] or need > left:
            cap_left = ws["max_searches"] - self.s["searched"]
            if need > cap_left:
                chunk = self.within_cap(web, todo, size, cap_left)
                if not chunk:
                    return self.finish(f"search cap of {ws['max_searches']} per run reached")
                need = len(web.searches_needed(self.cfg, chunk))
            if need <= left:
                return self.start_batch(web, chunk, left)
            all_need = min(len(web.searches_needed(self.cfg, todo)), cap_left)
            price = ws["usd_per_search"]
            self.pause("approval", "waiting for approval")
            print(f"PAUSE (approval): this batch needs {need} new searches (about ${need * price:.2f}).\n"
                  f"All {len(todo)} remaining companies would need at most {all_need} (about ${all_need * price:.2f}).\n"
                  f"Cap per run: {ws['max_searches']}. To allow N in total this run: "
                  f"--approve-searches N (at least {self.s['searched'] + need}), or --finish to stop here.")
            return False
        return self.start_batch(web, chunk, left)

    def start_batch(self, web, chunk, left):
        self.resumed()                      # records the time spent waiting for approval
        self.s["batch"] += 1
        n = self.s["batch"]
        self.s["current"] = [c["company"] for c in chunk]
        with self.timed(f"3 search + websites (batch {n}, {len(chunk)} companies)"):
            self.s["searched"] += web.run(self.cfg, chunk, left)
        self.write_check_file(n, chunk)
        return True

    def write_check_file(self, n, chunk):
        from usloc import find_us
        sites = {r["company"]: r for r in read_csv(self.data / "step3_websites.csv")}
        out = []
        for c in chunk:
            s = sites[c["company"]]
            if s["status"] != "verified":
                continue
            texts = [(self.data / "step3_pages" / s[k]).read_text(encoding="utf-8")
                     for k in ("home_file", "about_file") if s[k]]
            us = next((u for u in map(find_us, texts) if u), "not found")
            hq = ""
            if us == "not found":
                import re
                m = re.search(r"(?i)(headquarter\w*|founded [^.]{0,40}?\bin [A-Z]).{0,60}", " ".join(" ".join(texts).split()))
                hq = f"\n  location line: {m.group(0)}" if m else ""
            out.append(f"## {c['company']} | {s['website']}\n  headline: {c['headline']}\n"
                       f"  name: {s['name_quote'][:110]}\n  sector: {s['sector_quote'][:140]}\n  US (code): {us}{hq}")
        folder = self.data / "step3_to_check"
        folder.mkdir(exist_ok=True)
        (self.data / "step3_answers").mkdir(exist_ok=True)
        if out:
            (folder / f"batch_{n}.txt").write_text("\n".join(out), encoding="utf-8")
            self.s["stage"] = "check_sites"
            self.pause("reading", f"3 checking sites (batch {n})")
            print(f"PAUSE (reading): check {len(out)} sites in {folder / f'batch_{n}.txt'}.\n"
                  f"Write {self.data / 'step3_answers' / f'batch_{n}.json'} as "
                  f'["Company","yes|no|unconfirmed","sector match|adjacent|no","why","non-US quote or omit"], then run again.')
        else:
            self.s["stage"] = "check_sites"
            (self.data / "step3_answers" / f"batch_{n}.json").write_text("[]", encoding="utf-8")
        self.save()

    def check_sites(self):
        n = self.s["batch"]
        if not (self.data / "step3_answers" / f"batch_{n}.json").exists():
            print(f"Still waiting for step3_answers/batch_{n}.json")
            return False
        self.resumed()
        import step3_check
        import step4_signals
        import step5_fit
        import step5_size
        names = set(self.s["current"])
        with self.timed(f"3 quote check (batch {n})"):
            step3_check.run(self.cfg)
        with self.timed(f"4 job boards + 5 size, together (batch {n})"):
            with ThreadPoolExecutor(max_workers=2) as pool:
                jobs = [pool.submit(step4_signals.run, self.cfg, names), pool.submit(step5_size.run, self.cfg, names)]
                for j in jobs:
                    j.result()
        with self.timed(f"5 fit rules (batch {n})"):
            step5_fit.main()
        self.s["processed"] += self.s.pop("current")
        self.s["stage"] = "batch"
        self.save()
        print(f"  leads so far: {self.leads_so_far()} of {self.s['target']} "
              f"({len(self.s['processed'])} companies processed)")
        return True

    def finish(self, reason):
        import step6_buyer
        import step7_rank
        with self.timed("6 buyer + 7 ranking"):
            step6_buyer.main()
            step7_rank.main()
        rest = [c for c in self.candidates() if c["company"] not in self.s["processed"]]
        with open(self.data / "not_processed.csv", "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=["company", "fit", "best_signal", "date", "headline"], extrasaction="ignore")
            w.writeheader()
            w.writerows(rest)
        self.s["stage"] = "done"
        self.save()
        self.report(reason, rest)
        return False

    def report(self, reason, rest):
        print(f"\nDONE ({reason}): {self.leads_so_far()} leads -> {self.data / 'step7_final_leads.csv'}")
        print(f"Searches paid this run: {self.s['searched']}")
        print(f"Not processed ({len(rest)}): " + (", ".join(c["company"] for c in rest) or "none"))
        print("\nTime per step:")
        total = approval = 0
        for t in self.s["timings"]:
            kind = t[2] if len(t) > 2 else "code"
            print(f"  {t[1] / 60:6.1f} min  {t[0]}" + ("" if kind == "code" else f"  [{kind}]"))
            if kind == "approval":
                approval += t[1]
            else:
                total += t[1]
        print(f"  {total / 60:6.1f} min  TOTAL without waiting for approval ({approval / 60:.1f} min waiting)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("config")
    ap.add_argument("--new", action="store_true")
    ap.add_argument("--approve-searches", type=int)
    ap.add_argument("--target", type=int)
    ap.add_argument("--finish", action="store_true", help="rank what is processed now; search nothing more")
    a = ap.parse_args()
    os.environ["LEAD_CONFIG"] = a.config
    from config import load_config
    cfg = load_config()
    if not cfg.get("reviewed"):
        raise SystemExit("Config not reviewed. Edit it and set reviewed: true.")
    run = Run(cfg)
    if a.new or not run.state_path.exists():
        run.new()
    run.load()
    if a.approve_searches is not None:
        run.s["approved"] = min(a.approve_searches, cfg["website_search"]["max_searches"])
    if a.target:
        run.s["target"] = a.target
        if run.s["stage"] == "done":
            run.s["stage"] = "batch"
    run.save()
    if a.new:
        ws = cfg["website_search"]
        print(f"Cost estimate: at most {ws['max_searches']} new searches this run "
              f"(about ${ws['max_searches'] * ws['usd_per_search']:.2f}). Nothing is paid until you approve.")
    if run.s["stage"] == "done":
        print("This run is finished. Use --new for a fresh one, or --target N to process more companies.")
        return
    if a.finish and run.s["stage"] == "batch":
        run.resumed()
        run.finish("stopped by --finish")
        return
    while getattr(run, run.s["stage"])():
        pass


if __name__ == "__main__":
    main()
