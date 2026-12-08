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
| 4 | Adds hiring signals from the job board each lead links to on its own site | code |
| 5 | Checks size, then rules: out-of-range, non-US and signal-less companies are removed | code |
| + | **Four extra sources for the leads that remain** (see below) | code, AI, paid |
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

## Four extra sources (added 8 Dec 2026)

Run after `run.py` has ranked the leads. They use only the leads, not every
company found.

| Source | What it does | Cost |
|---|---|---|
| **1. Company size** | First the lead's own pages (careers, team, company). Then, for leads still unknown, the employee range on its **LinkedIn company page** (Apify `harvestapi/linkedin-company`), only if that page's website matches the lead's verified domain. The range is kept as LinkedIn shows it (for example 51-200). | $0.004 per company |
| **2. News, blog and press pages** | The lead's own news/blog pages: post dates are read from the list page and only posts from the last 30 days are opened. Signals need an exact quote. | free |
| **3. Job boards** | The board the lead links to from its own site: Greenhouse, Lever, Ashby, Workable, SmartRecruiters, Recruitee, BambooHR, Pinpoint or Comeet. A board found only by guessing its name counts only if a job page shows the lead's domain. | free |
| **4. LinkedIn company page posts** | Posts from the last 30 days on the lead's LinkedIn company page (Apify `harvestapi/linkedin-company-posts`), with reposts, reactions and comments off. Signals need the post link and an exact quote. | $0.002 per post |

**Company LinkedIn page data only, no personal profiles or founder posts.**
People's names that appear in posts stay in `data/` (not uploaded) and a quote
that contains a known person's name is rejected, so names never reach the leads
file, the sample output or GitHub.

Commands (with the config set in `LEAD_CONFIG`):
```
python step4b_site_news.py collect      # then the reader writes step4b_answers.json
python step4b_site_news.py check
python step4c_linkedin_posts.py write   # after the paid posts run; then step4c_answers.json
python step4c_linkedin_posts.py check
python run.py configs/<name>.yaml --rerank
```
The two paid LinkedIn runs are started from `sources/linkedin_company.py` and
`sources/linkedin_posts.py` (spending cap on every run, results reused for 14
days). They are not yet part of `run.py`.

**Scoring:** each different strong or medium signal adds points; one whose date
is under 30 days old adds 5 more. The date is the **event date** (funding,
launch, hire) when the text states it, otherwise the post date, labelled
"post date". Weak signals only break ties.

## Results: Gather with the four extra sources (8 Dec 2026)

| | Before (29 Nov) | After |
|---|---|---|
| Leads | 17 | 10 |
| Leads with known size | 1 | 9 |
| Signals from company sites | 0 | 6 |
| Signals from job boards | 2 | 3 |
| Signals from LinkedIn company pages | 0 | 3 |
| Apify cost | $0.05 (website searches) | $0.23 (LinkedIn company pages and posts) |

- Fewer leads because size is now known: 5 were too small (under 100) and 2 too
  big (over 1000, or a stock ticker in the company's own press release).
- Refreshing the four sources from saved pages takes about 30 seconds, plus about
  20 seconds for the two paid runs. **The time for a first run on a new company
  has not been measured.**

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
- **Company LinkedIn page data only, no personal profiles or founder posts.**
  LinkedIn search results and directories that build headcounts from people's
  profiles are blocked (`size_check.skip_sources`); that list covers the ones
  identified so far, not every possible one.
- **Size range (Gather): 100 to 1000 employees.** A LinkedIn range counts as too
  small only if all of it is under 100, and too big only if all of it is above
  1000 (so 1001-5000 is too big, 501-1000 stays). "30+" on a site is a minimum.
  A stock ticker right after the company's own name means "likely too big".
- **Polite:** robots.txt is respected on websites and job pages (if it cannot be
  read, the page is skipped), one request at a time per site, 5 seconds apart.
- **Cost:** nothing paid runs without approval; searches are saved and never paid
  for twice. API keys live only in `.env`.

## Limits

- **Google News RSS is for personal, non-commercial use** under Google's terms.
  Using these leads for a business needs a different news source. Results also
  change from day to day.
- **10 leads, not 20.** After size checks only 10 Gather leads remain.
- **First-run time not measured** for the four extra sources.
- **Size usually comes from LinkedIn ranges**, which are broad. Few companies
  publish a headcount on their own site.
- **The four extra sources are run as separate commands**, not yet from `run.py`.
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
- LinkedIn's terms restrict automated collection; this project uses company page
  data only, through a third-party Apify actor.
- Job boards find little, and Comeet dates show when a posting was last updated.

## What's in this repo

- `run.py` - runs the whole pipeline
- `step0_...` to `step7_...` - one file per step (v2 and the older v1 steps)
- `configs/` - one settings file per company; `food_v1.yaml` is the food example
- `prompts/` - the instructions the AI reader follows
- `sources/` - news, job-page and FDA sources
- `docs/food_v1.md` - the original food-manufacturer pipeline, explained
