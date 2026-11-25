"""
STEP 0 - ICP RESEARCHER (any company)
=====================================
What it does:
    1. Fetches the company's homepage + a few key pages (slowly, politely).
    2. Packs them with YOUR notes into one brief file.
    3. Drafts configs/<slug>.yaml:
         - API key in .env  -> the cheap model writes the draft (~$0.002)
         - no key           -> prints what to ask Claude Code to do in-session
    The draft says `reviewed: false`. Later steps refuse to run until you
    read it, edit it and set `reviewed: true`.

Run:
    python step0_icp.py https://www.gatherhq.com/ notes/gather.md gather
"""
import sys
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

import llm

WANTED = ["about", "customer", "case", "product", "platform", "solution",
          "pricing", "career", "how-it-works", "research"]
MAX_PAGES, MAX_CHARS, WAIT = 6, 6000, 6
UA = {"User-Agent": "lead-pipeline-research-bot (polite, low volume)"}


def get(url):
    r = requests.get(url, headers=UA, timeout=20)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def page_text(soup):
    for t in soup(["script", "style", "nav", "footer", "noscript"]):
        t.decompose()
    return " ".join(soup.get_text(" ").split())[:MAX_CHARS]


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    url, notes_path, slug = sys.argv[1:]
    home = get(url)
    host = urlparse(url).netloc
    links = []
    for a in home.find_all("a", href=True):
        full = urljoin(url, a["href"]).split("#")[0].rstrip("/")
        if urlparse(full).netloc == host and full != url.rstrip("/") \
                and any(w in full.lower() for w in WANTED) and full not in links:
            links.append(full)
    pages = [(url, page_text(home))]
    for link in links[:MAX_PAGES - 1]:
        time.sleep(WAIT)
        try:
            pages.append((link, page_text(get(link))))
        except Exception as e:
            print("skipped", link, e)
    out = Path("data") / slug
    out.mkdir(parents=True, exist_ok=True)
    brief = out / "step0_pages.txt"
    brief.write_text("\n\n".join(f"### {u}\n{t}" for u, t in pages), encoding="utf-8")
    print(f"Saved {len(pages)} pages -> {brief}")
    instr = Path("prompts/step0_icp_instructions.md").read_text(encoding="utf-8")
    prompt = (f"{instr}\n\nTarget file: configs/{slug}.yaml\n\n## NOTES\n"
              f"{Path(notes_path).read_text(encoding='utf-8')}\n\n## TEMPLATE\n"
              f"{Path('configs/_template.yaml').read_text(encoding='utf-8')}\n\n## PAGES\n"
              f"{brief.read_text(encoding='utf-8')}")
    try:
        draft = llm.ask(prompt, max_out=2500)
        Path(f"configs/{slug}.yaml").write_text(draft, encoding="utf-8")
        print(f"Draft written by API -> configs/{slug}.yaml (reviewed: false)")
    except llm.NeedsSession:
        print(f"No API key. In Claude Code say: follow prompts/step0_icp_instructions.md "
              f"for {slug} (pages: {brief}, notes: {notes_path}).")


if __name__ == "__main__":
    main()
