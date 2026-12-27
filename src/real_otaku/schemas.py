"""The API's data shapes (Pydantic models): what each endpoint in api.py receives and returns.

FastAPI validates and serialises responses with these models, so they define exactly what leaves the
server.
"""

from typing import Literal

from pydantic import BaseModel

from real_otaku.quiz.questions import NoQuiz

# --- search ---


class Interpretation(BaseModel):
    """How the Resolver read the query: the title part and the qualifiers it pulled out."""

    title: str
    season: int | None
    part: int | None
    movie: bool
    year: int | None


class Ranking(BaseModel):
    """Why a candidate is where it is (shown by the page's "Show ranking details" toggle)."""

    match: Literal["exact", "starts with", "word starts with", "close spelling"]
    matched_query: Literal["as typed", "title only"]
    qualifiers_met: int
    tag_count: int


class CandidateRow(BaseModel):
    mal_id: int
    title: str  # main title (usually Japanese romaji)
    matched_name: str | None  # the name the query matched, when it differs from the title
    type: str
    episodes: int
    season: str | None
    year: int | None
    status: str
    aired: bool  # False: shown greyed out and unclickable
    thumbnail: str | None
    ranking: Ranking


class SearchResponse(BaseModel):
    query: str
    interpreted: Interpretation
    total_matches: int
    took_ms: float
    candidates: list[CandidateRow]


# --- entries and the landing page ---


class EntryDetails(BaseModel):
    """Everything the landing page's card and the entry page show. The same shape in both endpoints, so
    the page can open an entry it got from the landing page without asking the server again."""

    mal_id: int
    title: str
    type: str
    episodes: int
    status: str
    aired: bool  # False: shown greyed out and unclickable
    season: str | None
    year: int | None
    picture: str | None
    # Read right before the quiz (docs/knowledge_base.md Section 8); None until one is written.
    # Plain text, paragraphs split by blank lines.
    summary: str | None


class Franchise(BaseModel):
    name: str
    entries: list[EntryDetails]  # in watch order


# --- quiz ---


class QuizQuestion(BaseModel):
    """A question as the player first sees it: no answers."""

    id: int
    text: str
    choices: list[str]  # in file order; the page shuffles them (Q21)


class Quiz(BaseModel):
    questions: list[QuizQuestion]  # 5, or none
    # Why there are none: the entry has fewer than 5 questions, or the player has fewer than 5 unseen left.
    reason: NoQuiz | None = None


class QuestionAnswers(BaseModel):
    """A question's answers, fetched once the player has submitted; the page scores (Q26)."""

    id: int
    correct: list[int]  # the correct choice indexes, in file order
    explanation: str
