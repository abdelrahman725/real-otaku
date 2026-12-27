# Resolver — Design Details

The Resolver ("which entry does the user mean?") and its local anime database: requirements, how it works, the reasons for each choice, and how it is tested. Same snapshot rule as every doc: overwrite outdated entries.

> Status: ✅ Agreed · 🟡 Proposed · ❓ Open · ⏸ Deferred · ❌ Rejected

## Requirements

| ID | Requirement | Status |
|---|---|---|
| R1 | Always show candidates, for vague ("Dragon Ball") and specific ("AoT season 4") queries alike. | ✅ |
| R4 | A query has no single right answer: the Resolver ranks a best guess, and the user picks. | ✅ |
| R14 | Unaired entries are greyed out and unclickable, with the tooltip "Not aired yet". | ✅ |
| R5 | Search a local database, never platforms live. Why: AniList allows 30 req/min and forbids mass collection, and platform search fails on typos. | ✅ |
| R6 | Catalog: anime-offline-database, fork `cedya77/anime-offline-database` (weekly releases, ODbL 1.0 + DbCL). Only the entries listed in `animes.md` are imported (R6a); the import fails if one is missing from the release. The site shows an ODbL notice. | ✅ |
| R6a | Scope: a subset of popular anime chosen by the user, listed in [`animes.md`](animes.md) in watch order (the quiz is cumulative, Q1 in [`quiz.md`](quiz.md)). | ✅ |
| R7 | The dataset's aggregated `score` is not used: it is a plain average across sites, not weighted by votes, and up to a week old. | ✅ |
| D5 | **⚠️ TODO, data freshness (importer design):** a newly airing entry stays "not aired" until the next weekly import; the server needs a restart to load new data; brand-new titles are missing. Options: a "Search MAL directly" button, or an importer that runs more often. | ⏸ |

## Local anime database

| ID | Decision | Status |
|---|---|---|
| D1 | Local anime database `anime_entries.json` in the project root, built from the weekly release by `uv run real-otaku-import`, with only the entries listed in [`animes.md`](animes.md). The release is downloaded into a temporary folder that is deleted when the import ends (a file given with `--file` is read where it is and never deleted). Rebuilt whole on each import, so it holds only imported data, never hand-written or reviewed text (that is U11 in [`ui.md`](ui.md)). | ✅ |
| D2 | One JSON object keyed by MAL ID; each entry holds title, type, episodes, status, season / year, pictures, episode duration, and its synonyms and tags as lists. Only the MAL ID is kept as a platform ID (G5): no AniList / Kitsu / LiveChart IDs and no franchise links. Why JSON, not a database: up to ~100 entries, written whole by the import, read whole at startup and never queried, and an entry with lists inside is a document, not table rows. Checked against a schema when loaded. Each import also saves the release's tag, date, license and file name to `anime-release.json`, for people to check; nothing reads it at runtime (the ODbL notice is static). Both files are tracked in git, unlike the downloaded release (never kept). Why: the server needs the database at startup, and importing on each deploy could give different data for the same commit. | ✅ |
| D3 | The file is loaded into memory once at startup; every search runs in memory. | ✅ |
| D4 | Search-as-you-type runs on the server; the client debounces, sets a minimum length, cancels stale requests and caches answers. Shipping the database to the browser was rejected (~2.5 MB, slow phones, duplicated logic). | ✅ |

## API

| ID | Decision | Status |
|---|---|---|
| API1 | `GET /api/search?q=&limit=10`: up to 10 light candidate rows (title, matched name, type, year, episodes, thumbnail, aired flag), with no "see all" page. | ✅ |
| API2 | `GET /api/entries/{mal_id}`: one entry's details (title, type, episodes, status, season / year, poster, and its summary from [`knowledge_base.md`](knowledge_base.md), Section 8). Called only when the page hasn't loaded API3 yet: an entry or quiz page opened directly (link or refresh). | ✅ |
| API3 | `GET /api/franchises`: all the landing page's entries by franchise, each with the same details as API2, so opening an entry (and its quiz) from the landing page needs no further request. No paging: revisit only at thousands of entries. Read from [`animes.md`](animes.md) at startup rather than stored in the anime database: the file already holds the grouping and the order, and D2 keeps franchise links out. An entry listed there but not imported yet is left out. | ✅ |

## Resolver v1

| ID | Decision | Status |
|---|---|---|
| V1 | Startup index of every entry's title and synonyms, normalised (lowercase, no accents or punctuation, full-width → half-width), with duplicates within an entry dropped. | ✅ |
| V2 | Per query: normalise, extract qualifiers, then match twice (as typed, and without the qualifiers). | ✅ |
| V3 | Match tiers: exact > starts with > a word starts with > close spelling (rapidfuzz ≥ 85). Each entry keeps its best, then shortest, name, shown as "matched: …". | ✅ |
| V4 | Rank by: (1) text match before typo match → (2) qualifier match → (3) tier → (4) tag count (popularity stand-in) → (5) type: TV / movie, then OVA / ONA / special, then unknown or under ~5 min per episode → (6) air date. *The title finds the franchise, the qualifier picks the entry, popularity breaks ties.* (Ranking by tier first puts season 1 above season 3; ranking by qualifier first lets a typo match jump ahead.) | ✅ |
| V6 | Measured with the test queries (T1) before and after every change. Latency goal: under ~50 ms per keystroke; v1 misses it (V8). | ✅ |
| V7 | Later, only if the eval shows a need: romaji spelling variants, MAL popularity, LLM help. | ✅ |
| V8 | v1 algorithm: a plain loop over all names on every keystroke (the typo tier runs in rapidfuzz's C code), chosen for simplicity. With the `animes.md` scope: well under 1 ms per query (it was ~60–200 ms over the full ~31K-entry catalog). | ✅ |
| V9 | ⚡ Speed-up, not adopted (only relevant if the catalog grows to thousands of entries; numbers measured on the full ~31K catalog): binary search over a sorted list of word starts (~1.04M items), plus running the typo tier only when the text tiers find fewer than 10 entries, and only among names of similar length. ~5× faster with the same results. Costs: ~4 s more startup, more memory (~270 MB peak), more code, and a correct typo match can be hidden behind 10+ text matches. Adopt when latency matters. | 🟡 |
| V14 | ⚡ Concurrency, not adopted (measured on the full ~31K catalog): endpoints are plain `def` (run in a thread pool), but the GIL makes simultaneous searches share one CPU core (4 at once took 0.7–1.0 s each). For real traffic: `uvicorn --workers N` (memory grows ~N×) and/or V9. | 🟡 |
| V10 | Qualifiers: season (`season N`, `Nth season`, `sN`, `第N期`, `N期`) and part (`part N`), matched against the entry's own names; `movie` → type MOVIE; a year (19xx / 20xx) → the entry's year. A bare number is never a qualifier ("86", "Mob Psycho 100"). Qualifiers only re-rank, never remove. Not in v1: roman numerals, word numbers, `ova` / `special` / `film`. | ✅ |
| V11 | Calculating season numbers (e.g. counting sequels): rejected, because it is ambiguous and mislabelled Dragon Ball, FMA and HxH in the old prototype. | ❌ |
| V12 | Display: the main title (usually romaji) plus "matched: …". English display titles deferred. | ✅ (English ⏸) |
| V13 | Expected behaviour: the dataset's names are used as they are, odd synonyms included; Japanese queries match from the start of a name or after a space. | ✅ |

**Known v1 gaps:** no popularity signal beyond tag count; abbreviation collisions ("jjk"); main titles are romaji.

## Test queries (the eval)

| ID | Decision | Status |
|---|---|---|
| T1 | [`tests/test_resolver_queries.py`](../tests/test_resolver_queries.py) is the only copy: 86 queries across query kinds (typos, partial titles, English / romaji, abbreviations, qualifiers, Japanese, numbers in titles) for popular and less popular anime. Approved by the user. Expected entries not in `animes.md` are left out of the check, and a query with none in scope is skipped; it runs by itself once its anime is added and imported. | ✅ |
| T3 | The Resolver is never tuned just to make these queries pass; a failure is reported as it is. | ✅ |
| T2 | Pass rule: top 3 when one entry is by far the most likely; otherwise every plausible entry in the top 8. | ✅ |
| T4 | English and Japanese queries only. | ✅ |
| T5 | No hidden test set; instead the user tries ~15 fresh queries as the check that the Resolver generalises. | ✅ |
