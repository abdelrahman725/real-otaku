# Anime Knowledge Base — Spec

Read this whole file: it is the source of truth for building the anime knowledge base (KB). If an instruction in chat conflicts with it, ask.

## 1. Goal

Build, one franchise at a time, a source-grounded KB of **story facts** for popular anime: events, decisions, plans, deceptions, causes, consequences, motives, reveals, relationship changes, character development, world rules and notable dialogue. A later, separate step (out of scope here) generates multiple-choice quizzes from it that test a fan's *understanding*, not just memory.

**Non-negotiable quality bar:** every fact belongs to a specific entry (MAL ID). Fewer correct facts beat many shaky ones.

**Pipeline** (Section 9): Fetch (script) → Extract (script, no LLM) → Prepare (Claude) → Validate (verifier) → Summary (LLM) → Report. The KB itself is one **notes file per entry** (Section 6), which the quiz LLM reads, plus a short **entry summary** that players read before the quiz (Section 8).

## 2. Rules

1. **Data only from approved sources (Section 3), fetched by scripts in this repo** that save raw responses to disk. Never use WebFetch or WebSearch output as KB data: WebFetch returns a model's answer *about* a page, not the page. Use them only to explore (e.g. to find a wiki's name), then fetch the real data through the scripts.
2. **No facts from memory.** If you believe something is true but it is not in a cleaned source file (Section 5), leave it out; list it under "Possible gaps" if it matters (Section 6). The only facts without a source are the user's own statements (`[user]`, Section 6). The entry summary's reason for being on the platform is invented, but it is not a story fact (Section 8).
3. **Anime only.** Fetch and keep only the anime entries (TV, movies, OVAs). Exclude manga-only content, light novels, live-action films and dramas, stage musicals, games, and fan theories presented as fact. When a source says the anime differs from the manga, keep the anime version. Each fact must also belong to its entry, not to another season, film, OVA or remake of the same story.
4. **Ask only when needed.** The workflow runs end to end without approvals; stop and ask only in the cases listed in Section 9. Never resolve those silently.
5. **Be polite to servers:** one request at a time, a descriptive User-Agent, caching and backoff (Section 4).

## 3. Sources

### Core (always used)

| Source | Role | Access | License |
|---|---|---|---|
| The franchise's **Fandom wiki** | Primary depth: episode synopses, character pages (personality, history, relationships, plot by arc), arc pages, world-rule pages, quote sections, transcripts | MediaWiki Action API at `https://<wiki>.fandom.com/api.php` **only** (`rest.php` is blocked by bot protection) | Usually CC BY-SA 3.0. Verify per wiki with `action=query&meta=siteinfo&siprop=general\|rightsinfo` |
| **English Wikipedia** | Skeleton and cross-check: per-episode short summaries in the episode-table templates (`{{Episode list}}` and variants, `ShortSummary` param), series article | `https://en.wikipedia.org/w/api.php` | CC BY-SA 4.0 |
| **Wikiquote** | Verbatim dialogue with speaker and episode, if a page exists | `https://en.wikiquote.org/w/api.php` | CC BY-SA |

**License of the KB:** these sources are CC BY-SA, so the notes (and likely the quiz questions) are adaptations under the same license (L1 in [`CLAUDE.md`](../CLAUDE.md)).

**Extra sources:** if a franchise has its own well-known platform (e.g. a dedicated Naruto site), ask the user before using it, giving its details. Every rule in this file still applies to it. None for Death Note.

**Implementation:** all three run MediaWiki, so one client serves them all. Parse wikitext with `mwparserfromhell`, not regexes: it understands templates and links. If stripping wikitext loses real content (e.g. text inside templates), fall back to the rendered HTML.

### Transcripts (conditional)

Look for episode transcripts only inside the core sources. Accept a page only if it is clearly the right anime entry, not the manga or a dub-only rewrite. Keep only lines with an explicit speaker label: drop each spoken line that has none (counted in the report), not the whole page. Never infer a speaker yourself. Why drop the line and not the page: one unlabelled line says nothing about the others, and rejecting whole pages lost three Death Note transcripts over one or two lines each.

- **Storage:** word for word, one cleaned section per episode, one `Speaker: line` per line (Section 5). Why: a transcript's only value is its exact wording and who said each line; a summary loses both, and episode synopses already summarise the plot.
- **Use:** Claude reads them during Preparation to copy notable dialogue verbatim and attribute claims correctly. Never give them whole to the quiz LLM (thousands of tokens per episode).

**Dub vs subtitles** (transcripts and Wikiquote): prefer English-subtitle wording when an approved source has it, else accept English-dub wording. Keep one wording per line: one source may fill a line the other lacks, but never keep two wordings of the same line. Why: subtitles translate the Japanese more directly, while the dub is rewritten to fit lip movements, and two wordings of one line would read as two statements. The stakes are low (quotes are a small part of the notes, and the quiz tests understanding), and English fan wikis usually transcribe the dub.

## 4. Fetching rules

- One shared HTTP client (httpx) with `User-Agent: RealOtakuKB/0.1 (contact: <email>)`. The email comes from the env var `REAL_OTAKU_CONTACT` and is never committed.
- Strictly sequential requests, at least ~1 second apart per MediaWiki host. Honor `429`/`503` and `Retry-After` with exponential backoff; give up after 5 tries and log it.
- Batch where the API allows (e.g. up to 50 titles per `action=query`). Add `maxlag=5` for Wikipedia.
- Entry metadata (type, episode count, status, related entries) comes from the local anime database (`anime_entries.json`). Per-episode lists (number, title, air date) come from Wikipedia's episode-table templates.
- Cache every raw response at `kb/<franchise>/raw/<source>/<safe_name>.json`, with its URL, params, HTTP status and `fetched_at`. Reruns read the cache unless `--refresh` is given.
- Record each page's `revid` and the wiki's license.

## 5. Extraction (script, no LLM): raw → cleaned sections

A deterministic script turns each raw response into plain text split by page section, and tags each section with where it belongs in the story. No LLM, so the same input always gives the same output. Wording stays exactly as in the source, which keeps "Light tells the task force that…" phrasing intact.

1. **Clean:** strip markup, keep the text. Drop whole sections whose heading is on the **skip list**: production, staff, cast and voice actors, music, air dates, reception, merchandise, dub/sub differences, gallery, trivia, references, external links, and manga-only, novel, live-action, game or musical sections. Skip-list content left inside kept sections is dropped in Preparation (Section 6).
2. **Tag:** every section gets an id (`<source>:<Page>#<Section>`, e.g. `fandom:Rebirth#Plot`), its `revid` and license, plus:
   - `entry` (MAL ID) and `episode`, mapped from Wikipedia's episode tables plus the local database's episode counts. Fandom episode pages are matched by their infobox episode number. Sections covering an arc get an episode range (from the arc pages).
   - **Character profile sections** (personality, appearance, background with no stated reveal point) go to the entry of the character's **anime debut** (infobox, else the first episode page linking to the character), with no episode.
   - **Character quote lines** go to the episode their tag links to (`([[Rebirth|Episode 1]])`).
   - Anything not shown to be anime is dropped and only counted in `clean/summary.json`: quote lines tagged with a manga chapter or other media, or untagged; Wikiquote lines with no episode; every section of a character no episode page links to (e.g. Relight-only characters). Why: an episode page or episode tag is the only proof that text is about the anime.
3. **Write** per entry: `kb/<franchise>/clean/<mal_id>/ep<NN>.md` (one episode; movies and one-episode entries use `ep01`), `range-<NN>-<MM>.md` (arc sections) and `profiles.md`. Each section starts with a header line giving its id, source URL and revid.

**Same format for every anime:** the file layout and the notes format (Section 6) are identical across franchises, so the verifier and the quiz generator work unchanged. Only the scope (Section 9, step 0) varies: which pages are fetched (e.g. world-rule or arc pages).

## 6. Preparation (Claude): cleaned sections → KB notes

**Why:** the cleaned text is too long for the quiz LLM, repeats itself across sources (Fandom and Wikipedia tell the same events), and leaves the four kinds of statement (below) implicit. Preparation turns it into short, de-duplicated, chronological notes where each statement's kind is visible. The quiz prompt will explain the kinds and their markers to the quiz LLM.

**Who:** Claude **Opus 5.6** in a Claude Code session. Why: the task is careful reading plus fine judgement calls under strict rules (is this a claim or something the show depicts? did the wiki state it or interpret it?), and Opus 5.6 is the strongest everyday model for that.

**Per batch** (one arc, or ~5–10 consecutive episodes; each batch may run in a fresh subagent to keep context small):
1. Read only that batch's cleaned files (`ep*.md`, overlapping `range-*.md`, and `profiles.md` for the first batch), plus the already verified notes of earlier episodes, for continuity.
2. Write the batch's part to `kb/<franchise>/notes/parts/<mal_id>-<NN>-<MM>.md`, following the format and rules below. "Characters introduced" goes in `<mal_id>-00-characters.md`. File names sort in story order. Count the details the anime check dropped, for the report.
3. Have it verified (Section 7) before the next batch starts. Why: otherwise the verifier's deletions go unnoticed, and the next batch skips the fact as "already noted".

**Assembly:** `real-otaku-kb assemble <franchise>` joins the parts into `notes/<mal_id>.md`, leaving out every "Possible gaps" section and stripping every citation and `[user]` mark. It also counts episodes, bullets and gaps, and lists bullets with no episode-source citation, other than `[user]` ones (Section 7). Why: gaps are not established facts, so the quiz LLM must not see them; citations serve only the verifier and the audit trail (both work on the parts) and would be about a third of the quiz LLM's file. Each run rebuilds `<mal_id>.md`, so **all edits go in the parts**; an edit made directly in `<mal_id>.md` is lost on the next run. Why parts at all: small per-batch files keep each Claude step and verifier pass small, while the quiz LLM still reads one file per entry.

**Format of a part** (illustrative, hand-written, not KB data):

```markdown
# Death Note (MAL 1535)

## Characters introduced
- Light Yagami: top student who is bored by a world he sees as rotten. [fandom:Light_Yagami#Personality]

## Episode 1 — Rebirth
- Light finds a black notebook, the Death Note, on his school grounds. [fandom:Rebirth#Plot]
- Ryuk tells Light he dropped the notebook because he was bored. [fandom:Rebirth#Plot]

## Episode 2 — Confrontation
- Lind L. Tailor, introduced on TV as L, declares that Kira is evil. [fandom:Confrontation#Plot]
- Light kills Tailor on air. [wikipedia:List_of_Death_Note_episodes#2]
- L reveals Tailor was a death-row convict used as a decoy, and that the broadcast aired only in the Kanto region. [fandom:Confrontation#Plot]
- As a result, L concludes that Kira is in the Kanto region. [fandom:Confrontation#Plot]
- [interp] Light kills Tailor because he can't bear being called evil. [fandom:Light_Yagami#Plot]
> Light: "…verbatim line…" [wikiquote:Death_Note#Confrontation]

## Possible gaps
1. …
```

**Rules:**
- **One statement per bullet**, short plain English, ending with at least one citation (a section id from the cleaned files), or with `[user]` (below).
- **The four kinds:**
  1. *Depicted* (it happened, per the source): no marker.
  2. *Character claim* (what a character says, believes or pretends; may be false): always name who claims it ("X tells Y that…", "X believes…", "X pretends…"); never state its content as fact. If the source says it's false, add the truth as its own depicted bullet.
  3. *Source interpretation* (the source's own explanation of a motive or meaning the show doesn't state outright): `[interp]`.
  4. *Opinion* (analysis, themes, fan readings): `[opinion]`, saying whose ("critics", "the wiki's analysis").

  Why markers only for 3 and 4: they read exactly like plain facts, while a claim is already marked by naming who claims it.
- **Content to capture:** turning points and reveals (who is who, what was hidden, when it comes out); decisions with their stated reasons; motives, causes and consequences, linked explicitly ("because", "so that", "as a result"); relationship changes and character development; world rules, at the episode where they're first shown; notable dialogue.
- **Dialogue:** `>` lines only, copied verbatim with the speaker from Wikiquote, an accepted transcript or an episode-tagged character quote. Never paraphrase inside a quote. Use one name per character even where sources label them several ways; skip lines whose speaker is doubtful.
- **Timeline:** entries in watch order (`docs/animes.md`), episodes in order, bullets in on-screen order within an episode. A flashback goes where it is shown, and its bullet says it happened earlier ("Earlier, …").
- **Range facts** (from a section covering several episodes): put it on the episode the source names; else on the episode whose synopsis describes the same event (cite both); else, if it passes the anime check, in a section `## Episodes NN–MM (exact episode could not be determined)`, bullets in source order, placed right after episode MM in the part that contains MM. Never earlier: only after MM has the viewer seen the whole range. Why: filing it under one episode would claim a precision the sources don't give. The quiz prompt will say these bullets have no exact position, so they can't support before/after reasoning.
- **Characters introduced:** profile info from `profiles.md` for characters who debut in this entry.
- **Anime check** (rule 3): every bullet outside "Characters introduced", `[interp]` included, must be certain to be about this anime entry: not the manga or another medium, and not another season, film or remake. One of two things makes it certain:
  1. an *episode source* (a section in an `ep*.md` file) shows the same detail, not just the same event; a detail found only on a character page fails, even next to an episode citation;
  2. character-page text says it is about the anime ("In the anime…", "(2007 in anime)", or a named episode).

  A fact made certain this way may lack an exact episode; it then goes in a range section (Range facts). Drop text marked as manga, guidebook or databook statements, and anything neither 1 nor 2 makes certain. In profiles, only events need this check. Why: Fandom character pages mix manga material with anime-only facts and mark only some of the differences, so a missing "manga" marker proves nothing, while an episode source is anime by construction.
- **Sources disagree:** when an episode source and plain character-page text disagree, the anime check already keeps the episode source's version. When two episode sources disagree, or an episode source and character-page text that says it is about the anime, keep neither version as a fact and record the conflict under "Possible gaps".
- **Possible gaps:** only what is worth resolving: conflicts between episode sources, and suspected missing facts that matter to understanding the story (a reveal, motive, cause or outcome), such as an important character-page passage that fails the anime check. Not every dropped detail: those are only counted. A numbered list (`1.`, `2.`, …) restarting in each part, one gap per item; `1. none` if there are none. Why so narrow: each gap is a question for the user, and listing every dropped detail made about 70% of Death Note's gaps noise.
- **Gaps resolved by the user:** the user may answer gaps in a part, in any form (e.g. a section after "Possible gaps"). Claude turns each answer that settles a gap into self-contained bullets under the right episode (or range section), following the four kinds and ending with `[user]` in place of a citation, then deletes the gap and the user's answer. `[user]` bullets are a trusted source of truth: the anime check and the verifier skip them, later Preparation keeps them word for word and never contradicts them, and the marker lets the user find and change them. An answer that settles nothing ("I don't know") is deleted too, and its gap stays.

## 7. Validation and audit

1. **Verifier:** a fresh-context Claude **Sonnet 5.5** subagent checks **every** bullet except `[user]` ones, one batch at a time (Section 6), against the cleaned sections it cites, starting with bullets that have no episode-source citation. Each bullet gets one label:
   - *supported*: kept;
   - *unsupported*: removed. This includes a missing or dangling citation, and a `>` quote that doesn't match its source word for word;
   - *not anime* (fails the anime check): removed;
   - *wrong kind* / *wrong episode*: fixed.

   Fixes and removals are made in the parts. Everything is read from local files, with no re-fetching. Why a different model with a fresh context: it doesn't share the writer's reasoning or blind spots, and checking statements against cited text is narrower than writing them, so the cheaper model is enough.
2. **Audit trail** (comes free from the formats): bullet in `notes/parts/` → citation → cleaned section (URL, `revid`, license) → raw file (Section 4).

## 8. Entry summary

**What:** a short text on each entry's page that the player reads right before the quiz. It motivates and prepares them: what is special and intriguing about this anime, what makes it challenging, why it is on the platform, and what the questions test (understanding, not trivia). It reads as one flowing text that weaves these in, never point by point, and leaves the player feeling challenged.

**Spoilers:** it never gives away a question's correct answer. Players are expected to have watched the entry, but the text stays a typical synopsis: the premise, the central conflict and what is at stake, never what happens (events, reveals, twists, outcomes).

**Why it is on the platform:** no source states this, so the LLM is creative here, but entries of one franchise give very similar reasons. How: the generator also gets the summaries already written for the franchise's other entries, and keeps their reason.

**Design:**
- **Its own step and prompt:** one LLM call through the quiz's `complete()` ([`quiz.md`](quiz.md), Q17), with its own prompt file (`src/real_otaku/kb_pipeline/prompts/summary.md`), Claude Opus 5.6 at `high` effort. Why: a prompt file makes the text repeatable and reviewable, and `complete()` keeps the step LLM-agnostic like the quiz.
- **Input:** the entry's assembled notes (plus earlier entries' notes as background, as for the quiz) and the franchise's other summaries; apart from the platform reason, nothing from the model's memory (Rule 2). The prompt itself says what the quiz tests. It never sees the questions. Why: the question pool keeps growing, so a text written against today's questions would need rewriting at every publish; and a text that names no events can't give an answer away.
- **One live file:** `content/summaries.json`, a list of `{"mal_id", "summary"}` objects, one per entry; the step appends the new entry's object. Plain text inside, paragraphs split by blank lines. The developer reads and edits it in place. Why one file: the texts are short, and one file is easy to read and edit as a whole. Why outside `kb/`: like the questions, it is hand-edited, and `kb/` holds only the knowledge base itself, so both live in `content/`.
- **Length and style:** about 100–120 words, in simple language.
- **Reruns:** only when asked: an entry that already has a summary is regenerated only with `--replace`. Why: an overview rarely goes stale, and regenerating would throw away a hand-edited text.
- **Serving:** the entry details the API returns include the summary ([`resolver.md`](resolver.md), API2; [`ui.md`](ui.md), U14).

## 9. Workflow

Runs **once, end to end**, with no approval steps.

| Step | Who | Output |
|---|---|---|
| 0. Scope | Claude | `scope.json` (read by the scripts): entries and watch order (from `docs/animes.md`), Fandom wiki name and verified licenses, Wikipedia/Wikiquote pages, pages to fetch (episodes, characters, arcs, world rules), checked to be the right MAL entry by more than episode counts (e.g. air dates, titles), transcripts found, each quote source's version (dub/sub) |
| 1. Fetch | script | `raw/` |
| 2. Extract | script | `clean/` |
| 3–4. Prepare + Validate | Claude (Opus 5.6), then verifier (Sonnet 5.5), alternating batch by batch | verified `notes/parts/`, assembled into `notes/<mal_id>.md` |
| 5. Summary | LLM | the entry's summary appended to `content/summaries.json` (Section 8) |
| 6. Report | Claude | `report.md`; then add lessons to Section 10 |

**Reruns:** each step reads only the previous step's output, so when an output changes, every later step reruns: new `raw/` or a changed extract script → Extract, Prepare + Validate and Report again (`[user]` bullets are kept, Section 6). The one exception is the Summary, rerun only when asked (Section 8). Extract is deterministic, so rebuilding `clean/` from the same `raw/` with the same script changes nothing and needs no rerun.

**Production and backup:** the KB is an offline build step, and all of `kb/` stays off the production server, which reads only the questions and summaries in `content/`. Why: the server then holds only what it uses, so it is smaller and simpler to deploy. `kb/` is its own private git repo (`real-otaku-kb`), ignored by the public one: commit and push it after each KB change. Why: `raw/` can't be downloaded again exactly as it was, the notes are costly to rebuild, and `raw/` holds full transcripts that shouldn't be republished.

**Stop and ask the user only for something unexpected that needs their decision:**
- something conflicts with this spec;
- a choice the spec doesn't settle: several candidate wikis, an entry whose episodes can't be mapped, unclear scope;
- a license other than CC BY-SA, or a core source that is missing or blocked;
- an extra source worth adding (Section 3).

Ask once, with the options and a recommendation, then continue. Routine issues (a page that failed after retries, a few dropped sections) go in the report instead.

**Report** (`kb/<franchise>/report.md`): about one screen, numbers and exceptions only, no restating of the spec:
- counts: pages fetched / failed, dropped sections, unlabelled transcript lines dropped, details dropped by the anime check, bullets and approximate tokens per entry;
- validation: bullets checked / removed / fixed, and missing episodes (from `assemble`'s episode counts, 1…N per entry);
- each quote source's version (dub/sub);
- possible gaps and source conflicts, one line each;
- decisions the user made during the run.

## 10. Lessons learned

After each franchise, append short, durable lessons (wiki quirks, mapping pitfalls).

**Death Note (first run)**
- One wiki can use several infobox names (`{{Episode}}`, `{{EpisodeInfo}}`): find the infobox by name prefix plus a required field (`number`).
- Split sections on heading lines, not on the parsed tree: one unclosed `'''` (Wikiquote) made later headings nest under the wrong character.
- Wikipedia's episode table may sit in the series article, with no "List of … episodes" page.
- A wiki may have no arc pages. Character Plot sections split by Part then become ranges (Death Note: Part I = episodes 1–26), which Preparation must match to episodes.
- Transcripts mark stage directions many ways (italic, bold, `[brackets]`, link-only music cues, stray brackets), and a good page can still have an unlabelled spoken line or two (4 lines across 3 of 12 pages here).
- Transcripts label a character by the name used in the scene (L becomes "Ryuzaki" after he asks the team to call him that; Naomi is "Shoko" while she uses that fake name), and a few labels are plain mistakes (a Ryuk line credited to Soichiro, episode 4).
- Wikiquote's anime section was the Adult Swim English dub, and the transcripts matched it, so `>` quotes are dub wording, not the Japanese script or the subtitles.
- Character pages mark anime differences inline, e.g. "April 22, 2004 (2007 in anime)", and only the big ones, such as the ending. Unmarked passages can be manga-only (Misa's tapes three and four match no episode). Profiles quote the manga guidebook *Death Note 13: How to Read*.
- In every episode-source vs character-page conflict the user checked, the episode source was right; the character page told the manga (e.g. "financial reports" on Raye Penber's page).
- Most gaps came from episodes with no transcript, where only a short synopsis backs up details.
- Character quote tags link an episode page (`[[Rebirth|Episode 1]]`) or a redirect (`[[Episode 19]]`); manga tags can be a bare chapter-title link (`[[Bomb]]`). Match episode links; treat everything else as not anime.
