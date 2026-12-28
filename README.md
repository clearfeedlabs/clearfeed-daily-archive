# Clearfeed Labs — Daily Snapshot Archive

Day 1 snapshot archive for the public repository clearfeedlabs/clearfeed-daily-archive. Daily collection is not scheduled from this repository unless a workflow is added later. Python 3 standard library only.

## Run locally

Run from /workspace/clearfeed-archive:

    python3 collectors/run_daily.py

The date defaults to America/Chicago. Use --date YYYY-MM-DD to specify a date. The runner collects SEC Form D, then CO/CT/NY formations, ATS postings, and local weather references, plus Pennsylvania and Alabama WARN notices on Mondays, then rebuilds the crosswalk and posting-duration index. It skips sources already collected on the same date and never overwrites an existing daily snapshot.

Individual collectors:
- collectors/collect_ats.py
- collectors/collect_form_d.py
- collectors/collect_formations.py
- collectors/collect_weather_ref.py
- collectors/collect_warn.py — weekly PA and AL WARN notices; TX is disabled (hold_pending_twc).
- collectors/robots_audit.py — per-run robots.txt checks and audit metadata.
- collectors/discover_ats.py
- collectors/build_crosswalk.py
- collectors/compute_posting_duration.py
- collectors/restore_state.py — rebuilds current state from dated snapshots.

Offline tests:

    python3 -B tests/test_archive.py

## Archive format

snapshots/YYYY-MM-DD/ contains one gzipped JSONL file per source, manifest.json, and request_log.json. Each record contains source, entity_id, fetched_at, content_hash, change_type, normalized_fields, and limitations.

Day 1 stores a full baseline. Later days store only added, modified, and removed records. ATS removals are recorded only for boards fetched successfully. Form D, formation, WARN, and weather records accumulate because they are historical events; leaving a query window does not remove them.

Every HTTP request, including redirects, retries, robots.txt checks, and discovery probes, is logged. Requests use User-Agent ClearfeedLabs/1.0 (hello@clearfeedlabs.com). SEC requests are spaced at least 0.30 seconds apart; other sources are spaced at least one second apart, with larger robots.txt crawl delays respected.

## Sources

- ATS: public feeds from Greenhouse, Lever, Ashby, Recruitee, Personio, Teamtailor, Pinpoint, and Polymer.
- SEC EDGAR: official daily form indexes and filing XML. Only company-level issuer and offering fields are stored.
- Formations: CO data.colorado.gov 4ykn-tg5h, CT data.ct.gov n7gp-d28j, NY data.ny.gov n9v6-gdp6.
- WARN: Pennsylvania Department of Labor & Industry and Alabama Department of Workforce official public data, collected weekly by the daily runner on Mondays (America/Chicago). Only company-level fields are stored, with source attribution. Texas is explicitly disabled with status hold_pending_twc until the Texas Workforce Commission confirms commercial reuse.
- Weather: reads existing local files listed in weather_sources.json, automatically scanning both /workspace/storm-watch/YYYY-MM-DD/ and /workspace/exposure-20261205/press/poststorm-*/, including nested clean CSVs and summaries. It makes no network requests. Earlier dated folders are included because the 5:30 AM archive runs before the 7:00 AM storm watch; unchanged files already archived are skipped. Contacts, drafts, and raw exports are excluded. Summaries and permit files are referenced by path and checksum only. The existing 7:00 AM storm routine was not changed.

Each SEC Form D and state formation run fetches robots.txt for sec.gov (and www.sec.gov), data.colorado.gov, data.ct.gov, and data.ny.gov, caches the rules for that run, and records the requests in request_log.json. Disallowed paths are blocked, and crawl delays and request rates are respected. Decisions are also recorded in the source metadata in manifest.json. SEC EDGAR's documented public access rules require a declared User-Agent and no more than 10 requests per second (https://www.sec.gov/os/accessing-edgar-data); this archive also follows SEC robots.txt.

## Growing the ATS seed list to 2,000 boards

Day 1 verified 32 live boards across all eight supported ATS vendors. A further 30 companies drawn from Form D and state formations were probed on Greenhouse, Ashby, and Lever; none of those 90 probes found a board.

    python3 collectors/discover_ats.py --max-companies 200
    python3 collectors/discover_ats.py --max-companies 100 --vendors greenhouse,lever,ashby,recruitee,personio,teamtailor,pinpoint,polymer
    python3 collectors/discover_ats.py --max-companies 0 --import-csv /path/to/public-boards.csv

The discovery script remembers previous probes, verifies new boards, and adds successful boards to seeds/ats_boards_seed.csv. seeds/discovery_candidates.csv lists companies from Form D and CO/CT/NY formations.

A later discovery pass on Dec 27, 2026 expanded the list to 238 verified boards with active postings (ashby: 122, greenhouse: 90, lever: 20, personio: 1, pinpoint: 1, polymer: 2, recruitee: 1, teamtailor: 1). To reach 2,000 verified boards, 1,762 more are needed. Run daily batches of about 200–300 companies and import permitted public lists of employer career-board URLs, such as links published on companies' own websites. Prefer explicit career-board links over guessed slugs because guessed names have a low hit rate. At one request per second per host, 2,000 daily board requests take roughly 10–35 minutes depending on how requests are distributed across hosts and pagination; schedule the daily run accordingly. Recheck storage weekly as the list grows.

## Crosswalk

crosswalk/crosswalk_v0.csv contains merged entities and unmatched single-source entities. Only matches with confidence of at least 0.80 are merged. Ambiguous matches and matches from 0.50 to 0.79 go to crosswalk/review_queue.csv. Both tables are also stored in crosswalk/crosswalk.sqlite.

## Posting duration

indexes/posting_duration.csv tracks first_seen, last_seen, closed_date, and days_open. indexes/posting_duration_index.json suppresses median figures for groups with fewer than 30 closed postings.

## Limitations

Coverage is limited to the collected public sources and observation dates. Not all companies file Form D. State formation data covers only CO, CT, and NY. A job posting open longer is not proof of hiring difficulty; disappearance of a posting does not prove a hire; labeled as posting duration. Registered business names can themselves contain an individual's name; the archive excludes related-person, agent, and residential-address fields but does not rename registered businesses.
