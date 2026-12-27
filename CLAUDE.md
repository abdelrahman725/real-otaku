# Important: General focus
The user cares a lot about architecutre and system design. The user always cares about the "why" behind design decisions
and the usage of main technologies and tools. Consider all of this in your conversation, design phase and impelmentation. Always double-check your decisions. The user discourages over-engineered solutions.


# Project overview
**Real Otaku** (name chosen by the user): a non-commercial, web-only quiz for true anime fans.
Flow: search box → instant candidate list → pick one entry → a 5-question quiz that tests real understanding of it.

| ID | Requirement | Status |
|---|---|---|
| G4 | **Per entry:** one season, part, movie or OVA, never a whole series. | ✅ |
| G5 | **Entry = a MyAnimeList entry.** The MAL ID is the only platform ID the project keeps: the catalog, `animes.md` and the KB all key entries by it. Experimental: may change if it causes problems. | ✅ |
| A2 | Tech stack: Python 3.12+ (runs 3.14), FastAPI, JSON files for data, rapidfuzz, uv / ruff / pytest. | ✅ |
| L1 | The site shows an ODbL notice (anime catalog) and a CC BY-SA notice (KB sources). | ✅ |

Status legend used in all docs: ✅ Agreed · 🟡 Proposed · ❓ Open · ⏸ Deferred · ❌ Rejected

**Components and current state**
- **Resolver** ("which entry does the user mean?"): search-as-you-type over a local anime database. v1 implemented.
- **Knowledge base (KB)** ("what happens in this entry?"): source-grounded story notes per entry, built by a fetch → extract → prepare → validate pipeline, plus a short summary per entry that players read before the quiz. Pipeline implemented; the Death Note KB is built and awaits the user's review.
- **Quiz** ("how well does the user really know this entry?"): LLM-generated questions grounded in the KB, approved by the user before they are served. Generation, publishing and serving implemented; the first Death Note draft awaits the user's review.
- **Web UI**: landing page, entry page and quiz page. Implemented; the quiz page serves the live (approved) questions.

**TODO**
- **Review all tests in `tests/` carefully.** Decide for each file whether it is needed at all, and whether it follows testing best practices. Good testing matters a lot in this project, so do this before adding more tests.


# Docs
Each doc is a snapshot of the current project, not a history.

| File | Holds | When to read |
|---|---|---|
| `docs/resolver.md` | Resolver requirements, local anime database, API, ranking algorithm, test queries | before Resolver work |
| `docs/knowledge_base.md` | KB spec, the source of truth for KB work | in full, before any KB work |
| `docs/quiz.md` | Quiz requirements and design | before quiz work |
| `docs/ui.md` | Web UI requirements and design | before UI work |
| `docs/deployment.md` | How changes reach production: CI, deployment | before CI or deployment work |
| `docs/animes.md` | Anime in scope, with MAL IDs, in watch order | always (imported below) |
| `docs/models_cutoff_dates.md` | Knowledge cutoff of each Claude model | always (imported below) |


# Animes
Animes the project works with (a subset of the catalog, chosen by the user) is listed in `docs/animes.md`, imported below. Treat it as the reference for which franchises and MAL IDs are in scope.

@docs/animes.md

# Knowledge base pipeline
- Spec: `docs/knowledge_base.md` for knowledge base (KB) work, is a required and important step to
fetch and record facts about each anime. Read it in full before any KB work. It is not imported here, so that sessions on other parts don't load it.
- Never use WebFetch/WebSearch output as KB data.


# Standing rules

1. **Keep the docs current.** Whenever a requirement or design decision is agreed, changed or removed, update the doc that owns it (see Docs) in the same turn: overwrite the outdated entry and set its status. No change log, no version notes. Mark anything not yet confirmed by the user as 🟡 Proposed, never as ✅ Agreed. This file holds only the project overview and project-wide items, in summary; each component's details go in its own doc, never here.
2. **Design phase:** write no implementation code in this repo until the user explicitly says so. Throwaway research probes go in the session scratchpad, never in the repo. Implementation authorised so far: Resolver v1 and its JSON anime database, the KB for Death Note, the web UI, and the quiz (generation, publishing, serving).
3. The user is a software engineer. Explain AI concepts clearly, and explain the *why* behind every decision.
4. Don't use paid LLMs; prefer top-tier free models. Exceptions: KB preparation and its verifier, and quiz generation, run as Claude in Claude Code on the user's plan. Quiz generation stays LLM-agnostic, so it can move to a free model's API later.
5. Ignore TODO.txt
6. **Python code** follows the `fastapi-python` skill (`.claude/skills/fastapi-python/SKILL.md`): load it before writing, editing or reviewing any Python in `src/` or `tests/`.


# Models knowledge cutoff
Always refer to `docs/models_cutoff_dates.md` for how up-to-date each Claude model's knowledge is.
@docs/models_cutoff_dates.md
