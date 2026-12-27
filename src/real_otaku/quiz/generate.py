"""Generate questions for one entry (docs/quiz.md Q8-Q12, Q14):

    KB notes + existing questions --write (LLM)--> questions --check (code)--> --review (LLM)--> draft file

- Write: the writer gets the entry's KB notes (plus earlier entries' notes, as background: Q1) and the
  existing questions, live and draft, so it doesn't repeat them (Q10). It uses nothing but the KB (Q9).
- Check: each question must have 4 different choices, at least 1 correct (Q11); others are dropped.
- Review: a fresh LLM call gets the KB and the new questions without their answers, and answers them (Q12).
  A question it answers differently, or with a content problem, is dropped; one with only a wording problem
  is kept with the reviewer's note. If the review fails, the questions are kept, noted as not reviewed.
- Replace: the writer is asked for as many new questions as are missing, told which were rejected and why, and
  they go through check and review too; up to MAX_ROUNDS rounds in all. The count is a target: a batch
  may end smaller rather than hold weak questions (Q33).
- The new questions are added to the end of the draft, after what is already there, unapproved ("ok": false).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from real_otaku import config
from real_otaku.anime_entries import load_anime_entries, read_franchises
from real_otaku.quiz import llm
from real_otaku.quiz.questions import (
    DraftQuestion,
    Question,
    draft_path,
    live_path,
    load_draft,
    load_live,
    save_draft,
)

PROMPTS_DIR = Path(__file__).with_name("prompts")
LETTERS = "ABCD"
QUESTIONS_PER_CALL = 10  # Q10: one big call gets repetitive
MAX_ROUNDS = 3  # the first batch, then up to 2 rounds of replacements (Q31)

Complete = Callable[..., dict]  # llm.complete, or a stand-in in tests

# Plain JSON Schema, no vendor extras, so any LLM that takes a schema can use it.
_CHOICE_SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}, "correct": {"type": "boolean"}},
    "required": ["text", "correct"],
    "additionalProperties": False,
}
WRITE_SCHEMA = {
    "type": "object",
    "properties": {
        "questions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "choices": {"type": "array", "items": _CHOICE_SCHEMA},
                    "explanation": {"type": "string"},
                },
                "required": ["text", "choices", "explanation"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["questions"],
    "additionalProperties": False,
}
REVIEW_SCHEMA = {
    "type": "object",
    "properties": {
        "answers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "question": {"type": "integer"},
                    "correct": {"type": "array", "items": {"type": "string", "enum": list(LETTERS)}},
                    "problems": {"type": "string"},
                    "problem_kind": {"type": "string", "enum": ["none", "wording", "content"]},
                },
                "required": ["question", "correct", "problems", "problem_kind"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["answers"],
    "additionalProperties": False,
}


class GenerateError(RuntimeError):
    """Generation can't start or the writer gave nothing usable."""


class ReviewAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: int
    correct: list[Literal["A", "B", "C", "D"]]
    problems: str
    problem_kind: Literal["none", "wording", "content"]


class ReviewOutput(BaseModel):
    answers: list[ReviewAnswer]


@dataclass
class Review:
    note: str | None = None  # the reviewer's doubts, kept in the draft
    rejected: bool = False  # dropped and replaced (Q12)


@dataclass
class GenerateResult:
    added: int
    dropped: list[str] = field(default_factory=list)  # why the check dropped each one
    rejected: list[str] = field(default_factory=list)  # why the reviewer rejected each one
    flagged: int = 0  # questions with a reviewer's note
    draft_size: int = 0
    draft: Path | None = None


# --- input ---


def kb_notes_path(mal_id: int) -> Path:
    """kb/<franchise>/notes/<mal_id>.md, the assembled KB notes of an entry."""
    found = sorted(config.KB_DIR.glob(f"*/notes/{mal_id}.md"))
    if not found:
        raise GenerateError(
            f"no KB notes for MAL {mal_id} (expected {config.KB_DIR}/<franchise>/notes/{mal_id}.md)"
        )
    if len(found) > 1:
        raise GenerateError(f"KB notes for MAL {mal_id} in more than one franchise: {found}")
    return found[0]


def earlier_entries(mal_id: int) -> list[int]:
    """The entries before this one in its franchise, in watch order (docs/animes.md)."""
    for mal_ids in read_franchises().values():
        if mal_id in mal_ids:
            return mal_ids[: mal_ids.index(mal_id)]
    raise GenerateError(f"MAL {mal_id} is not listed in {config.ANIMES_FILE.name}")


def entry_label(mal_id: int) -> str:
    """ "Death Note (MAL 1535): TV, 37 episodes", from the local anime database."""
    entry = load_anime_entries().get(mal_id)
    if entry is None:
        return f"MAL {mal_id}"
    episodes = f", {entry.episodes} episodes" if entry.episodes else ""
    return f"{entry.title} (MAL {mal_id}): {entry.type}{episodes}"


def _kb_notes(mal_id: int) -> str:
    notes = kb_notes_path(mal_id).read_text(encoding="utf-8").strip()
    return f'<kb_notes entry="{entry_label(mal_id)}">\n{notes}\n</kb_notes>'


def kb_input(mal_id: int) -> str:
    """The KB part of the writer's and reviewer's input: earlier entries first (background), then this one."""
    earlier = "\n\n".join(_kb_notes(i) for i in earlier_entries(mal_id))
    if not earlier:
        return _kb_notes(mal_id)
    background = "Background only: players watched these before this entry."
    return f"<earlier_entries>\n{background}\n\n{earlier}\n</earlier_entries>\n\n{_kb_notes(mal_id)}"


def _existing(questions: list[Question]) -> str:
    if not questions:
        return "<existing_questions>\nNone yet.\n</existing_questions>"

    lines = []
    for question in questions:
        correct = " | ".join(question.choices[i].text for i in question.correct)
        lines.append(f"- {question.text}\n  Correct: {correct}")

    return "<existing_questions>\n" + "\n".join(lines) + "\n</existing_questions>"


def _rejected(rejected: list[tuple[Question, str]]) -> str:
    if not rejected:
        return ""

    blocks = []
    for question, reason in rejected:
        choices = "\n".join(
            f"   {LETTERS[i]}. [{'x' if choice.correct else ' '}] {choice.text}"
            for i, choice in enumerate(question.choices)
        )
        blocks.append(f"- {question.text}\n{choices}\n   Rejected: {reason}")

    intro = (
        "A reviewer rejected these questions for the reasons given. Don't reuse their ideas, and make sure"
        " your new questions have none of these problems."
    )
    return f"<rejected_questions>\n{intro}\n\n" + "\n\n".join(blocks) + "\n</rejected_questions>\n\n"


def _numbered(questions: list[Question]) -> str:
    blocks = []
    for number, question in enumerate(questions, start=1):
        choices = "\n".join(f"   {LETTERS[i]}. {choice.text}" for i, choice in enumerate(question.choices))
        blocks.append(f"{number}. {question.text}\n{choices}")
    return "<questions>\n" + "\n\n".join(blocks) + "\n</questions>"


def _prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.md").read_text(encoding="utf-8")


# --- steps ---


def writer_input(
    kb: str,
    label: str,
    existing: list[Question],
    count: int,
    rejected: list[tuple[Question, str]] | None = None,
) -> str:
    return (
        f"{kb}\n\n{_existing(existing)}\n\n{_rejected(rejected or [])}"
        f"Write up to {count} new questions about {label}."
    )


def write(
    kb: str,
    label: str,
    existing: list[Question],
    count: int,
    complete: Complete,
    rejected: list[tuple[Question, str]] | None = None,
) -> list[dict]:
    """The writer's questions, as returned (not yet checked)."""
    user_input = writer_input(kb, label, existing, count, rejected)
    answer = complete(
        _prompt("write"),
        user_input,
        WRITE_SCHEMA,
        model=config.QUIZ_WRITE_MODEL,
        effort=config.QUIZ_WRITE_EFFORT,
    )

    questions = answer.get("questions")
    if not isinstance(questions, list):
        raise GenerateError("the writer returned no questions")
    return questions


def check(raw: list[dict]) -> tuple[list[Question], list[str]]:
    """Q11: keep the questions that pass; say why each other one was dropped."""
    kept, dropped = [], []
    for item in raw:
        try:
            kept.append(Question.model_validate(item))
        except ValidationError as error:
            text = item.get("text", "?") if isinstance(item, dict) else "?"
            reason = "; ".join(e["msg"].removeprefix("Value error, ") for e in error.errors())
            dropped.append(f"{text!r}: {reason}")

    return kept, dropped


def review(kb: str, questions: list[Question], complete: Complete) -> list[Review]:
    """The reviewer's verdict on each question.
    Never raises: a failed review keeps every question, with a note saying so."""
    user_input = f"{kb}\n\n{_numbered(questions)}\n\nAnswer each of the {len(questions)} questions."
    try:
        answer = complete(
            _prompt("review"),
            user_input,
            REVIEW_SCHEMA,
            model=config.QUIZ_REVIEW_MODEL,
            effort=config.QUIZ_REVIEW_EFFORT,
        )
        answers = {a.question: a for a in ReviewOutput.model_validate(answer).answers}
    except (llm.LLMError, ValidationError) as error:
        reason = str(error).splitlines()[0]
        return [Review(note=f"Not reviewed: the review failed ({reason}).") for _ in questions]

    return [verdict(q, answers.get(number)) for number, q in enumerate(questions, start=1)]


def verdict(question: Question, answer: ReviewAnswer | None) -> Review:
    """Rejected if the reviewer answers differently or reports a content problem (Q12); a wording problem
    only leaves a note."""
    if answer is None:
        return Review(note="Not reviewed: the reviewer gave no answer for this question.")

    parts = []
    marked = [LETTERS[i] for i in question.correct]
    chosen = sorted(set(answer.correct))
    disagrees = chosen != marked
    if disagrees:
        parts.append(
            f"The reviewer chose {', '.join(chosen) or 'nothing'}; marked correct: {', '.join(marked)}."
        )
    if answer.problems.strip():
        parts.append(answer.problems.strip())

    return Review(note=" ".join(parts) or None, rejected=disagrees or answer.problem_kind == "content")


# --- run ---


def generate(
    mal_id: int,
    count: int = QUESTIONS_PER_CALL,
    complete: Complete = llm.complete,
    log: Callable[[str], None] = print,
) -> GenerateResult:
    """Write, check and review `count` new questions for an entry, and add them to the end of its draft."""
    # Read everything first, so a broken file stops the run before any LLM call.
    draft_file = draft_path(mal_id)
    draft = load_draft(draft_file)
    live = load_live(live_path(mal_id))
    kb = kb_input(mal_id)
    label = entry_label(mal_id)

    existing = [*live.questions, *draft.questions]
    new: list[DraftQuestion] = []
    dropped: list[str] = []
    rejected: list[tuple[Question, str]] = []
    for round_number in range(MAX_ROUNDS):
        wanted = count - len(new)
        if wanted <= 0:
            break

        what = f"{wanted} questions" if round_number == 0 else f"{wanted} replacements"
        log(f"Writing {what} for {label} with {config.QUIZ_WRITE_MODEL} (can take several minutes)…")
        raw = write(kb, label, [*existing, *new], wanted, complete, rejected)
        questions, failed = check(raw)
        dropped.extend(failed)
        if not questions:
            continue

        log(f"Reviewing {len(questions)} questions with {config.QUIZ_REVIEW_MODEL}…")
        for question, outcome in zip(questions, review(kb, questions, complete), strict=True):
            if outcome.rejected:
                rejected.append((question, outcome.note or "rejected"))
            else:
                new.append(DraftQuestion(**question.model_dump(), ok=False, note=outcome.note))

    new = new[:count]  # a writer may return more than asked
    if new:
        draft.questions.extend(new)
        save_draft(draft_file, draft)

    return GenerateResult(
        added=len(new),
        dropped=dropped,
        rejected=[f"{question.text!r}: {reason}" for question, reason in rejected],
        flagged=sum(1 for q in new if q.note),
        draft_size=len(draft.questions),
        draft=draft_file,
    )


def show_input(mal_id: int, count: int = QUESTIONS_PER_CALL) -> str:
    """The writer's whole input, to read what the LLM gets (`real-otaku-quiz show-input`)."""
    existing = [*load_live(live_path(mal_id)).questions, *load_draft(draft_path(mal_id)).questions]
    return writer_input(kb_input(mal_id), entry_label(mal_id), existing, count)
