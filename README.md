# Signal Lead Agent

Give it **a company URL and your research notes**. It returns target accounts
that company could sell to **right now**: each with a website, why they fit
(quoted from their own page), a buying signal with source link and date, a likely
buyer role (a name only if a public page names them), and a "why now" line.

Nothing is invented. Missing facts say "not found".

## What v2 does

| Step | What happens | Who does it |
|---|---|---|
| 0 | Reads the company's site and your notes, drafts a settings file (ICP, ranked signals, exclusions). You review it. | AI in a Claude Code session |
| 1 | Searches Google News RSS for signal headlines; merges them with earlier runs | code |
| 2 | Keeps headlines with a signal word, then judges which companies could fit. Every company needs the exact headline words that name it. | code, then AI |
| 3 | Searches for each website and checks that the page names the company and matches your sector (both quoted). A short check catches wrong companies. | code, then AI |
| 4 | Adds hiring signals from Greenhouse, Lever, Ashby and Comeet job pages | code |
| 5 | Checks size, then rules: out-of-range, non-US and signal-less companies are removed | code |
| 6 | Buyer role from your settings; a name only if a headline or About page states it | code |
| 7 | Scores and ranks. Weak signals only break ties. "Why now" is built from fixed parts: signal type, date, publisher, headline words | code |

## Run it on a new company

1. **Set up once:**
   ```
   pip install -r requirements.txt
   ```
   Copy `.env.example` to `.env` and add your Apify token (free monthly credit;
   searches are paid from it).
2. **Write your notes** in `notes/<name>.md`: what they sell, who buys, who to
   exclude, signals from strongest to weakest.
3. **Fetch the company's pages:**
   ```
   python step0_icp.py https://company.example notes/<name>.md <name>
   ```
4. **Draft the settings:** in Claude Code, say *"follow
   prompts/step0_icp_instructions.md for <name>"*. This writes
   `configs/<name>.yaml`.
5. **Review it.** Check the ICP, size range, exclusions, signals,
   `headline_terms`, news queries, `website_search.sector_word` and
   `verification.sector_terms`. Replace `<slug>` with your name, then set
   `reviewed: true`.
6. **Start a run:**
   ```
   python run.py configs/<name>.yaml --new
   ```
7. **Follow the pauses**, then run the same command without `--new`:
   - *Reading:* ask Claude Code to write the answer file the message names
     (headline fit check, later a name + sector check of the found sites).
   - *Approval:* it shows the search estimate. Add `--approve-searches N` or,
     for sizes, `--approve-size-searches N` / `--skip-size-search`.
8. **Open the results:** `data/<name>/step7_final_leads.csv` (real names, never
   uploaded). A public copy without headline words or buyer
   names goes to `sample_output/<name>/`; check it before pushing.

Other options: `--target 30` (process more companies), `--finish` (stop adding
companies), `--rerank` (after editing the hand-added files). Companies not
processed are listed in `data/<name>/not_processed.csv`.

**Hand-fix files** (optional, name them in the config's `output` section):
`configs/<name>_added_websites.yaml` for a website the search missed (it still
has to pass the checks), and `configs/<name>_added_sizes.yaml` for a headcount
you found yourself.

## Results: Gather test run (29 Nov 2026)

- **17 leads** (target 20) from 49 companies, all processed.
- **About 9 minutes of working time**, plus about 11 minutes waiting for search
  approval. Many headlines and searches had been saved by earlier runs, so a
  first run on a new market will take longer.
- 13 new searches, about $0.05 of Apify credit.
- Comeet job pages, the newer size rules and one hand-added size were applied
  afterwards by re-ranking the saved data; the count stayed 17.
- Size is known for 1 of the 17 (added by hand).
- Example output (headline words and names left out):
  [sample_output/gather/final_leads_sample.csv](sample_output/gather/final_leads_sample.csv)

## Checks

- **Quotes:** company, signal, website and location claims carry exact words,
  which code looks up in the saved headline or page. Not found means deleted.
- **Namesakes:** a website must name the company and match the sector, then gets
  a short review. This has caught wrong sites with the same name; unclear ones
  are marked "unconfirmed" and left out. It can still miss one.
- **Size only from stated sources:** a headcount you added, the company's own
  pages, a stock ticker, Wikipedia (the article must mention the verified
  website), or one search result whose fetched page is about that company.
  Funding amounts are shown as clues and never turned into a number.
  `size_status` says: known, estimated from funding headline (no number), or
  unknown, confirm before outreach.
- **No LinkedIn data:** LinkedIn is never visited or read, and directories that
  build headcounts from profiles are blocked (`size_check.skip_sources`). The
  list covers the ones identified so far, not every possible one.
- **Polite:** robots.txt is respected on websites and job pages (if it cannot be
  read, the page is skipped), one request at a time per site, 5 seconds apart.
- **Cost:** nothing paid runs without approval; searches are saved and never paid
  for twice. API keys live only in `.env`.

## Limits

- **Google News RSS is for personal, non-commercial use** under Google's terms.
  Using these leads for a business needs a different news source. Results also
  change from day to day.
- **Size is often unknown.** Few companies publish headcount.
- **PR Newswire: rejected.** Its free RSS feeds hold only the latest 20 items
  each (about 14 hours on the main feed) with no keyword search, and its
  [terms](https://www.prnewswire.com/terms-of-use/) allow personal,
  noncommercial use only and bar database storage without written permission.
- **Business Wire: rejected.** It answers automated requests with HTTP 403,
  including robots.txt, so its terms could not be read in full. Ask Business Wire
  before using its feeds.
- **GDELT** is available but switched off: it blocked this computer (HTTP 429).
- **Reading is done in a Claude Code session.** `llm.py` is prepared for a cheap
  API model with a spending cap, but it is not wired into `run.py`.
- **US only:** the location rules recognise US wording, and miss some of it.
- **Tested on one company (Gather).** A second test company has not been run.
- Job boards find little, and Comeet dates show when a posting was last updated.

## What's in this repo

- `run.py` - runs the whole pipeline
- `step0_...` to `step7_...` - one file per step (v2 and the older v1 steps)
- `configs/` - one settings file per company; `food_v1.yaml` is the food example
- `prompts/` - the instructions the AI reader follows
- `sources/` - news, job-page and FDA sources
- `docs/food_v1.md` - the original food-manufacturer pipeline, explained
