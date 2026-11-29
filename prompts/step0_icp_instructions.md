# Step 0 - ICP researcher: instructions

You get: (1) the company's own pages (data/<slug>/step0_pages.txt) and
(2) the owner's notes (notes/<slug>.md). Write ONE settings file in
configs/<slug>.yaml using configs/_template.yaml as the shape.

Rules
- The owner's notes beat the website. If they disagree, keep the owner's
  view and add a line under `open_questions` saying what differs.
- Never invent. Anything taken from the website gets a `source:` URL.
  Anything from the notes is labelled `from_notes`. Unknown = "not found".
- Signals: rank strong / medium / weak. Each signal needs 4-8 plain
  phrases (lower case) that would appear on a news item or job post, plus
  which source type can show it. WEAK signals never add points (tiebreak only).
- Each news signal also needs `headline_terms` (single words or short phrases;
  a headline must contain one to be read).
- Fill `website_search.sector_word`, `verification.sector_terms` and the news
  queries under `sources` for this company's buyers.
- Exclusions: customers named on the site or in the notes.
- Set `reviewed: false`. The owner flips it to true after editing.
- Keep it short. No marketing language.
