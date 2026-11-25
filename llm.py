"""
LLM HELPER (the one place that talks to a paid AI model)
========================================================
Two modes, chosen by whether ANTHROPIC_API_KEY is set in .env:

  NO KEY  (default)  ask() raises NeedsSession. The step then writes its
                     prompt to a file and Claude Code reads it in-session
                     (free for the API, uses your Claude plan).
  KEY SET            ask() calls the cheap model below, tracks spend, and
                     STOPS when the monthly cap in the config is reached.

To switch to the API later:
  1. pip install anthropic
  2. put ANTHROPIC_API_KEY=... in .env  (never in code)
  3. set a spend limit in the Anthropic Console too (backstop)
Nothing else changes.
"""
import json
import os
from datetime import date
from pathlib import Path

CHEAP_MODEL = "claude-haiku-5-5"
PRICE_IN, PRICE_OUT = 0.10, 0.50          # USD per million tokens (Haiku 5.5)
SPEND_LOG = Path("data/llm_spend.json")


class NeedsSession(Exception):
    """No API key: do this step in a Claude Code session instead."""


class SpendCapReached(Exception):
    pass


def load_env():
    env = Path(".env")
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.strip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def api_enabled():
    load_env()
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def _month_spend():
    try:
        d = json.loads(SPEND_LOG.read_text())
        return d.get(date.today().strftime("%Y-%m"), 0.0)
    except Exception:
        return 0.0


def ask(prompt, max_out=1500, monthly_cap_usd=2.0, model=CHEAP_MODEL):
    if not api_enabled():
        raise NeedsSession("No ANTHROPIC_API_KEY in .env")
    if _month_spend() >= monthly_cap_usd:
        raise SpendCapReached(f"Monthly cap ${monthly_cap_usd} reached")
    import anthropic                       # imported late: only needed with a key
    r = anthropic.Anthropic().messages.create(
        model=model, max_tokens=max_out,
        messages=[{"role": "user", "content": prompt}])
    cost = (r.usage.input_tokens * PRICE_IN + r.usage.output_tokens * PRICE_OUT) / 1e6
    SPEND_LOG.parent.mkdir(exist_ok=True)
    d = json.loads(SPEND_LOG.read_text()) if SPEND_LOG.exists() else {}
    key = date.today().strftime("%Y-%m")
    d[key] = round(d.get(key, 0.0) + cost, 6)
    SPEND_LOG.write_text(json.dumps(d))
    return "".join(b.text for b in r.content if b.type == "text")
