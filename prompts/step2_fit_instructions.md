# Step 2 (v2) - fit check: instructions

Reader = Claude in a Claude Code session today; the same file can be sent to
the cheap API model later (llm.py) with no other change.

You get numbered headlines (id | date | publisher | headline) and the
company config (ICP, signals, exclusions). For EACH headline that is about a
company that could be a lead, write one answer. Skip headlines that are not
(opinion pieces, people-only news, big public giants out of the size range).

## Answer fields (one JSON object per company-headline)
- `article_id`: the id shown.
- `company`: the company's name as written in the headline.
- `company_quote`: the EXACT headline words that name the company. Copy them
  word for word from the headline. The company name must be inside it.
- `signal_id`: one id from the config signals, or "none".
- `signal_quote`: the EXACT headline words that show the signal
  (e.g. "Raises $50 Million Series B"). Can overlap company_quote.
- `fit`: "likely" | "unclear" | "no" against the config's fit_check question.
  Headlines rarely show employee count or country: do NOT guess them.
  Use "likely" only if the sector clearly matches. Write what is unknown
  in `unknown` (e.g. "headcount, HQ country").
- `fit_reason`: one short sentence from the headline only.

## Rules
1. No exact headline quote, no company. A script deletes the answer if
   either quote is not found word for word in the saved headline, or if the
   company name is not inside company_quote.
2. Use only the headline. Nothing you know from elsewhere.
3. If the company is on the exclusion list, still answer with fit "no" and
   fit_reason "existing customer".
4. If a headline names several companies, write one answer per company.
5. Write answers as a JSON list into data/<slug>/step2_answers/batch_N.json.
   To save time each answer may be a short array in this order:
   [article_id, company, company_quote, signal_id, signal_quote, fit, unknown, fit_reason]
