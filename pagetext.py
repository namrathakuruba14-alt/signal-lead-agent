"""
PAGE TEXT (shared helper)
=========================
Turns a web page into clean text a person (or the reader) can quote from:
  - removes scripts, styles, menus (<nav>, role="navigation", elements whose
    class or id says menu / nav / dropdown), cookie banners and forms
  - KEEPS the footer: addresses and "© Company" lines usually live there
  - puts the page title, meta description, og:site_name and H1 on top,
    labelled, so they can be quoted too
  - drops lines repeated on the same page
"""
import re

from bs4 import BeautifulSoup

MENU = re.compile(r"(^|[-_ ])(nav|navbar|navigation|menu|megamenu|mega-menu|dropdown|submenu|cookie|consent|skip-link)([-_ ]|$)", re.I)


def squash(t):
    return " ".join(t.split())


def clean_page(html):
    """Returns (head, body, links). head = dict of title/description/site_name/h1."""
    soup = BeautifulSoup(html, "html.parser")
    links = [(squash(a.get_text()), a["href"]) for a in soup.find_all("a", href=True)]
    meta = lambda **kw: (soup.find("meta", attrs=kw) or {}).get("content", "") if soup.find("meta", attrs=kw) else ""
    head = {
        "title": squash(soup.title.get_text()) if soup.title else "",
        "description": squash(meta(name="description") or meta(property="og:description")),
        "site_name": squash(meta(property="og:site_name")),
        "h1": squash(soup.h1.get_text(" ")) if soup.h1 else "",
    }
    for t in soup(["script", "style", "noscript", "svg", "nav", "form", "iframe", "template"]):
        t.decompose()
    for t in soup.find_all(attrs={"role": "navigation"}):
        t.decompose()
    for t in soup.find_all(True):
        if getattr(t, "decomposed", False):
            continue
        attrs = getattr(t, "attrs", None) or {}
        label = " ".join(attrs.get("class", []) if isinstance(attrs.get("class"), list) else [str(attrs.get("class", ""))])
        label += " " + str(attrs.get("id", ""))
        if MENU.search(label) and t.name not in ("body", "html", "main"):
            t.decompose()
    lines, seen = [], set()
    for raw in soup.get_text("\n").split("\n"):
        line = squash(raw)
        if len(line) < 2 or line in seen:
            continue
        seen.add(line)
        lines.append(line)
    return head, "\n".join(lines), links


def page_file_text(head, body):
    """What gets saved: labelled head lines, then the body."""
    top = "\n".join(f"{k.upper()}: {v}" for k, v in head.items() if v)
    return top + "\n---\n" + body
