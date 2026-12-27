"""
    GET /api/search?q=...&limit=10   Up to 10 anime candidates for the search box, called as the user types.

    GET /api/franchises              All the anime in scope by franchise, each entry with its full details
                                     (its summary included), for the landing page: opening an entry from
                                     there needs no request.

    GET /api/entries/{mal_id}        One entry's details, only when the page hasn't loaded /franchises yet:
                                     an entry or quiz page opened directly (link or refresh).

    GET /api/entries/{mal_id}/quiz?start=0   The 5 questions of the quiz that starts at question id `start`,
                                             without their answers (docs/quiz.md Q23-Q25).

    GET /api/entries/{mal_id}/quiz/answers?ids=3&ids=4...
                                             Those questions' correct choices and explanations, called once
                                             the player submits; the page scores (Q22, Q26).

    GET /                            The web page (web/)

The request and response models are in schemas.py.

Run: `uv run real-otaku-serve` (add --reload while developing), then open http://127.0.0.1:8000
"""

import argparse
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request
from fastapi.staticfiles import StaticFiles

from real_otaku import config
from real_otaku.anime_entries import AnimeEntry, read_franchises
from real_otaku.kb_pipeline.summaries import summary_texts
from real_otaku.quiz.questions import QUESTIONS_PER_QUIZ, LiveQuestion, load_all_live, pick_quiz
from real_otaku.resolver import MAX_CANDIDATES, Candidate, Resolver
from real_otaku.schemas import (
    CandidateRow,
    EntryDetails,
    Franchise,
    Interpretation,
    QuestionAnswers,
    Quiz,
    QuizQuestion,
    Ranking,
    SearchResponse,
)

# --- app ---


# lifespan runs once in a server lifetime:
# before yield = startup,
# after yield = shutdown
@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    # Load the local anime database into memory once (a few seconds),
    # so every search then runs in memory.
    app.state.resolver = Resolver.from_file(config.ANIME_ENTRIES_FILE)
    # The entry summaries (docs/knowledge_base.md Section 8), checked here like the quiz questions below.
    app.state.summaries = summary_texts(config.SUMMARIES_FILE)
    app.state.franchises = _load_franchises(app.state.resolver.entries, app.state.summaries)
    # The live quiz questions, checked here so a hand-editing mistake stops the server with a clear message.
    app.state.quiz_pools = load_all_live(config.QUESTIONS_DIR)
    yield


def _load_franchises(entries: dict[int, AnimeEntry], summaries: dict[int, str]) -> list[Franchise]:
    """The franchises of docs/animes.md, in file order. Entries listed there but not imported yet are
    left out, so the page never links to an entry the server can't show."""
    franchises = [
        Franchise(
            name=name,
            entries=[_entry_details(entries[i], summaries.get(i)) for i in ids if i in entries],
        )
        for name, ids in read_franchises().items()
    ]
    return [franchise for franchise in franchises if franchise.entries]


def get_resolver(request: Request) -> Resolver:
    return request.app.state.resolver


def get_franchises(request: Request) -> list[Franchise]:
    return request.app.state.franchises


def get_quiz_pools(request: Request) -> dict[int, list[LiveQuestion]]:
    return request.app.state.quiz_pools


def get_summaries(request: Request) -> dict[int, str]:
    return request.app.state.summaries


ResolverDep = Annotated[Resolver, Depends(get_resolver)]
FranchisesDep = Annotated[list[Franchise], Depends(get_franchises)]
QuizPoolsDep = Annotated[dict[int, list[LiveQuestion]], Depends(get_quiz_pools)]
SummariesDep = Annotated[dict[int, str], Depends(get_summaries)]
MalId = Annotated[int, Path(ge=1, description="MyAnimeList id")]

router = APIRouter(prefix="/api")


def _candidate_row(candidate: Candidate) -> CandidateRow:
    entry, match = candidate.entry, candidate.match
    return CandidateRow(
        mal_id=entry.mal_id,
        title=entry.title,
        matched_name=candidate.matched_name,
        type=entry.type,
        episodes=entry.episodes,
        season=entry.season,
        year=entry.year,
        status=entry.status,
        aired=entry.aired,
        thumbnail=entry.thumbnail,
        ranking=Ranking(
            match=match.tier.label,
            matched_query=match.query,
            qualifiers_met=candidate.qualifiers_met,
            tag_count=len(entry.tags),
        ),
    )


def _entry_details(entry: AnimeEntry, summary: str | None) -> EntryDetails:
    return EntryDetails(
        mal_id=entry.mal_id,
        title=entry.title,
        type=entry.type,
        episodes=entry.episodes,
        status=entry.status,
        aired=entry.aired,
        season=entry.season,
        year=entry.year,
        picture=entry.picture,
        summary=summary,
    )


# Plain `def` (not `async def`): FastAPI runs these in a worker thread, so the event loop that accepts
# requests is never blocked by a search. But Python's GIL lets only one thread run Python code at a time:
# simultaneous searches take turns on one CPU core (each gets slower), they don't run in parallel.
# Measured: 4 searches at once took 0.7-1.0 s each instead of ~0.25 s. See docs/resolver.md V14.


@router.get("/search", tags=["resolver"])
def search(
    resolver: ResolverDep,
    q: Annotated[str, Query(min_length=1, max_length=100, description="anime query entered by client")],
    limit: Annotated[int, Query(ge=1, le=MAX_CANDIDATES)] = MAX_CANDIDATES,
) -> SearchResponse:
    result = resolver.search(q, limit=limit)
    return SearchResponse(
        query=q,
        interpreted=Interpretation(
            title=result.title,
            season=result.qualifiers.season,
            part=result.qualifiers.part,
            movie=result.qualifiers.movie,
            year=result.qualifiers.year,
        ),
        total_matches=result.total_matches,
        took_ms=round(result.took_ms, 1),
        candidates=[_candidate_row(c) for c in result.candidates],
    )


@router.get("/franchises", tags=["resolver"])
def franchises(franchises: FranchisesDep) -> list[Franchise]:
    # All of them in one response: even hundreds of entries are a small JSON, and the posters, the heavy
    # part, load only as they scroll into view.
    return franchises


@router.get("/entries/{mal_id}", tags=["resolver"])
def entry(resolver: ResolverDep, summaries: SummariesDep, mal_id: MalId) -> EntryDetails:
    found = resolver.entries.get(mal_id)
    if found is None:
        raise HTTPException(status_code=404, detail=f"No anime entry with MAL id {mal_id}")
    return _entry_details(found, summaries.get(mal_id))


@router.get("/entries/{mal_id}/quiz", tags=["quiz"])
def quiz(
    pools: QuizPoolsDep,
    mal_id: MalId,
    start: Annotated[int, Query(ge=0, description="the question id the quiz starts from")] = 0,
) -> Quiz:
    questions, reason = pick_quiz(pools.get(mal_id, []), start)
    return Quiz(
        questions=[
            QuizQuestion(id=q.id, text=q.text, choices=[c.text for c in q.choices]) for q in questions
        ],
        reason=reason,
    )


@router.get("/entries/{mal_id}/quiz/answers", tags=["quiz"])
def fetch_answers(
    pools: QuizPoolsDep,
    mal_id: MalId,
    ids: Annotated[list[int], Query(min_length=1, max_length=QUESTIONS_PER_QUIZ, description="question ids")],
) -> list[QuestionAnswers]:
    by_id = {q.id: q for q in pools.get(mal_id, [])}
    missing = [i for i in ids if i not in by_id]
    if missing:
        raise HTTPException(status_code=404, detail=f"No question {missing[0]} for MAL id {mal_id}")
    return [QuestionAnswers(id=i, correct=by_id[i].correct, explanation=by_id[i].explanation) for i in ids]


app = FastAPI(title="Real Otaku", version="0.1.0", lifespan=lifespan)
app.include_router(router)
# Mounted last, so the /api routes above take precedence over static files.
app.mount("/", StaticFiles(directory=config.WEB_DIR, html=True), name="web")


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser(description="Run the Real Otaku web app locally.")
    parser.add_argument("--host", default=config.HOST)
    parser.add_argument("--port", type=int, default=config.PORT)
    parser.add_argument("--reload", action="store_true", help="restart on code changes (development)")
    args = parser.parse_args()
    uvicorn.run("real_otaku.api:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()
