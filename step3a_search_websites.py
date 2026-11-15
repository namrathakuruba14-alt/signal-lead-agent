"""
STEP 3a (part 2) - FIND WEBSITES BY SEARCH, THEN VERIFY
=======================================================
What it does:
    The guessing method in step3a_find_websites.py only works when a
    company's web address looks like its legal name. For the companies
    it missed, this script:
      1. Runs a web search for "company name + city + state".
         The search is done through Apify's official API. Apify's actor
         collects the Google results; this script never touches Google.
      2. Drops results from sites that are never a company's own website
         (the skip list in settings.yaml). These are never visited.
      3. Puts the remaining results through the SAME verification as the
         guessing method: the site must show the company's name AND its
         location (city + state, or zip code). The matching text is saved.
      4. If nothing passes, the website stays "not found".

Cost:
    Apify charges per search. The price is in the README. This script
    sets a spending cap on every run (settings.yaml) and reports what
    Apify actually charged.

The API token:
    Read from the .env file (APIFY_API_TOKEN=...). It is never printed,
    never written to any file, and .env is never uploaded.

Output:
    data/step3a_search_results.csv - kept separate from the guessing
    method's file, so nothing in later steps changes until we decide to
    merge the two.

How to run it:
    python step3a_search_websites.py
"""

import csv
import time
from pathlib import Path
from urllib.parse import urlparse

import requests
import yaml

# Reuse the guessing step's verification, unchanged.
from step3a_find_websites import check_site, guess_names

APIFY = "https://api.apify.com/v2"


def load_settings():
    """Read settings.yaml and return it as a Python dictionary."""
    with open("settings.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def load_token():
    """Read the Apify token from the .env file. Returns None if missing."""
    env_file = Path(".env")
    if not env_file.exists():
        return None
    for line in env_file.read_text(encoding="utf-8").splitlines():
        name, _, value = line.strip().partition("=")
        if name.strip() == "APIFY_API_TOKEN" and value.strip():
            return value.strip().strip('"').strip("'")
    return None


def run_search(queries, settings, token):
    """Send all the searches to Apify in ONE run. Returns (results, run details)."""
    search = settings["find_website"]["search"]
    headers = {"Authorization": f"Bearer {token}"}  # token goes in a header, never in the web address

    actor_input = {
        "queries": "\n".join(queries),
        "maxPagesPerQuery": 1,          # one page = about 10 results = one charge
        "countryCode": "us",
        "languageCode": "en",
        "mobileResults": False,
        "includeUnfilteredResults": False,
        "saveHtml": False,
        "saveHtmlToKeyValueStore": False,
        # Every paid add-on stays off.
        "focusOnPaidAds": False,
        "maximumLeadsEnrichmentRecords": 0,
    }
    response = requests.post(
        f"{APIFY}/acts/{search['actor']}/runs",
        headers=headers,
        params={"maxTotalChargeUsd": search["max_charge_usd_per_run"]},  # spending cap
        json=actor_input,
        timeout=60,
    )
    if response.status_code >= 400:
        # Show Apify's own explanation (it never contains the token).
        raise SystemExit(f"Apify refused the request (code {response.status_code}): "
                         f"{response.text[:500]}\nNothing was run and nothing was charged.")
    run = response.json()["data"]
    print(f"  Apify run started, waiting for it to finish...")

    # Check every 5 seconds until the run is finished (10 minutes at most).
    for _ in range(120):
        if run["status"] in ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT"):
            break
        time.sleep(5)
        run = requests.get(f"{APIFY}/actor-runs/{run['id']}", headers=headers, timeout=60).json()["data"]
    if run["status"] != "SUCCEEDED":
        raise SystemExit(f"The Apify run did not succeed (status: {run['status']}). Nothing was saved.")

    items = requests.get(
        f"{APIFY}/datasets/{run['defaultDatasetId']}/items",
        headers=headers, params={"format": "json", "clean": "true"}, timeout=120,
    ).json()

    # One item per search. Keep the web addresses of the normal results.
    results = {}
    for item in items:
        term = item.get("searchQuery", {}).get("term", "")
        results[term] = [r.get("url", "") for r in item.get("organicResults", [])]
    return results, run


def candidate_sites(urls, settings):
    """Turn search results into a short list of sites worth verifying."""
    search = settings["find_website"]["search"]
    unwanted = search["skip_sites"] + settings["politeness"]["blocked_sites"]
    sites, skipped = [], []
    for url in urls:
        site = urlparse(url).netloc.lower().removeprefix("www.")
        if not site or site in sites or site in skipped:
            continue
        # "m.facebook.com" and "facebook.com" both count as facebook.com.
        if any(site == s or site.endswith("." + s) for s in unwanted):
            skipped.append(site)
            continue
        sites.append(site)
    return sites[: search["results_to_check_per_company"]], skipped


def main():
    settings = load_settings()
    missing = settings["missing_value_text"]
    folder = Path(settings["output"]["data_folder"])
    search = settings["find_website"]["search"]

    token = load_token()
    if not token:
        raise SystemExit("No APIFY_API_TOKEN found in the .env file. Nothing was run.")

    # Companies the guessing method missed, newest recall first.
    with open(folder / "step3a_websites.csv", encoding="utf-8-sig") as f:
        missed = [c for c in csv.DictReader(f) if c["website"] == missing]

    # Skip companies already searched in an earlier run.
    out_path = folder / "step3a_search_results.csv"
    done = []
    if out_path.exists():
        with open(out_path, encoding="utf-8-sig") as f:
            done = list(csv.DictReader(f))
    done_keys = {(r["company_name"], r["state"]) for r in done}
    todo = [c for c in missed if (c["company_name"], c["state"]) not in done_keys][: search["companies_per_run"]]
    if not todo:
        raise SystemExit("No companies left to search.")

    print(f"Step 3a part 2: {len(missed)} companies have no website; searching {len(todo)} of them")
    queries = {f"{c['company_name']} {c['city']} {c['state']}": c for c in todo}
    results, run = run_search(list(queries), settings, token)

    found = 0
    for number, (query, company) in enumerate(queries.items(), start=1):
        sites, skipped = candidate_sites(results.get(query, []), settings)
        names = guess_names(company["company_name"], settings)
        outcome = {"website": missing, "note": ""}
        notes = []
        for site in sites:
            # The same check as the guessing method: name + location on the site.
            for name in names:
                outcome = check_site(site, name, company, settings)
                if outcome["website"] != missing or "company name not on the site" not in outcome["note"]:
                    break  # verified, or failed for a reason another spelling won't fix
            if outcome["website"] != missing:
                break
            notes.append(outcome["note"])
        if not sites:
            notes.append("no usable search results" if not skipped else "all results were on the skip list")

        company["search_query"] = query
        company["search_sites_checked"] = "; ".join(sites) or missing
        company["search_sites_skipped"] = "; ".join(skipped)
        company["website"] = outcome["website"]
        company["website_match"] = outcome.get("website_match", missing)
        company["website_evidence"] = outcome.get("website_evidence", missing)
        company["website_evidence_page"] = outcome.get("website_evidence_page", missing)
        company["website_note"] = "; ".join(notes) or missing
        company["found_by"] = "search (Apify)"
        done.append(company)
        if company["website"] != missing:
            found += 1
        print(f"  {number}/{len(queries)} {company['company_name']}: {company['website']}"
              f"  {company['website_note'] if company['website'] == missing else ''}", flush=True)

        # Save after every company, so nothing is lost if interrupted.
        with open(out_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(done[0].keys()), extrasaction="ignore")
            writer.writeheader()
            writer.writerows(done)

    print(f"\nVerified a website for {found} of {len(queries)} companies ({found / len(queries):.0%}).")
    print(f"Apify charged events: {run.get('chargedEventCounts')}")
    print(f"Apify cost of this run: ${run.get('usageTotalUsd')}")
    print(f"Saved to {out_path}")


if __name__ == "__main__":
    main()
