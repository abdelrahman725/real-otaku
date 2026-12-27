"""The question files (docs/quiz.md Q14, Q15, Q18): their format, the check every question passes, loading and
saving them, and picking the questions of one quiz.

    content/questions/<mal_id>.json          live, served: {"next_id": 8, "questions": [{"id": 7, ...}]}
    content/questions/drafts/<mal_id>.json   draft, awaiting approval:
                                             {"questions": [{"number": 1, "ok": false, ...}]}

Both are edited by hand, so loading names the question that is wrong rather than failing on the whole file.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from real_otaku import config

CHOICES = 4
QUESTIONS_PER_QUIZ = 5


class QuestionFileError(ValueError):
    """A question file that can't be read, named with the question at fault."""


class Choice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    correct: bool


def check_choices(choices: list[Choice]) -> None:
    """The check (Q11): 4 different choices, at least 1 correct."""
    if len(choices) != CHOICES:
        raise ValueError(f"needs {CHOICES} choices, has {len(choices)}")
    if len({choice.text.strip().casefold() for choice in choices}) != CHOICES:
        raise ValueError("two choices have the same text")
    if not any(choice.correct for choice in choices):
        raise ValueError("no choice is marked correct")


class Question(BaseModel):
    """What every question has: what the writer LLM returns, and what a person writes by hand."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1)
    choices: list[Choice]
    explanation: str = Field(min_length=1)  # shown to the player after submitting (Q3)

    @model_validator(mode="after")
    def _check(self) -> Self:
        check_choices(self.choices)
        return self

    @property
    def correct(self) -> list[int]:
        """Indexes of the correct choices."""
        return [i for i, choice in enumerate(self.choices) if choice.correct]


class LiveQuestion(Question):
    id: int = Field(ge=0)  # given once at publish, never changed or reused (Q15)

    def to_json(self) -> dict:
        return {"id": self.id, **self.model_dump(exclude={"id"})}  # id first, for people reading the file


class DraftQuestion(Question):
    # Its position in the draft, from 1, so the developer can refer to it (Q14). Not an id: every save
    # rewrites it from the question's position, so a missing or hand-edited number is ignored.
    number: int | None = None
    ok: bool = False  # set to true by the developer to approve it (Q14)
    note: str | None = None  # the reviewer's doubts, if any (Q12)

    def to_json(self, number: int) -> dict:
        note = {"note": self.note} if self.note else {}
        fields = self.model_dump(exclude={"number", "ok", "note"})
        return {"number": number, "ok": self.ok, **fields, **note}


class LiveFile(BaseModel):
    next_id: int = 0  # the id the next published question gets; never goes down, so ids are never reused
    questions: list[LiveQuestion] = []


class DraftFile(BaseModel):
    questions: list[DraftQuestion] = []


def live_path(mal_id: int) -> Path:
    return config.QUESTIONS_DIR / f"{mal_id}.json"


def draft_path(mal_id: int) -> Path:
    return config.DRAFTS_DIR / f"{mal_id}.json"


# --- reading ---


def _read_json(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise QuestionFileError(f"{path}: not valid JSON ({error})") from None

    if not isinstance(raw, dict) or not isinstance(raw.get("questions", []), list):
        raise QuestionFileError(f'{path}: expected {{"questions": [...]}}')
    return raw


def _parse_questions[Q: Question](path: Path, raw: dict, model: type[Q]) -> list[Q]:
    questions = []
    for number, item in enumerate(raw.get("questions", []), start=1):
        has_id = isinstance(item, dict) and "id" in item
        label = f"question {number}" + (f" (id {item['id']})" if has_id else "")
        try:
            questions.append(model.model_validate(item))
        except ValidationError as error:
            problems = "; ".join(
                f"{'.'.join(map(str, e['loc'])) or 'question'}: {e['msg'].removeprefix('Value error, ')}"
                for e in error.errors()
            )
            raise QuestionFileError(f"{path}: {label}: {problems}") from None

    return questions


def load_live(path: Path) -> LiveFile:
    """A live file; a missing file is an empty one."""
    if not path.exists():
        return LiveFile()

    raw = _read_json(path)
    next_id = raw.get("next_id")
    if not isinstance(next_id, int) or next_id < 0:
        raise QuestionFileError(f"{path}: next_id must be a whole number, 0 or more")

    questions = _parse_questions(path, raw, LiveQuestion)
    seen: set[int] = set()
    for question in questions:
        if question.id in seen:
            raise QuestionFileError(f"{path}: id {question.id} is used twice")
        if question.id >= next_id:
            raise QuestionFileError(f"{path}: id {question.id} is not below next_id ({next_id})")
        seen.add(question.id)

    return LiveFile(next_id=next_id, questions=questions)


def load_draft(path: Path) -> DraftFile:
    """A draft file; a missing file is an empty one."""
    if not path.exists():
        return DraftFile()
    return DraftFile(questions=_parse_questions(path, _read_json(path), DraftQuestion))


def load_all_live(directory: Path) -> dict[int, list[LiveQuestion]]:
    """Every entry's live questions, by MAL ID, in id order (for the server)."""
    pools = {}
    for path in sorted(directory.glob("*.json")):
        if not path.stem.isdigit():
            raise QuestionFileError(f"{path}: a live file is named <MAL ID>.json")
        pools[int(path.stem)] = sorted(load_live(path).questions, key=lambda q: q.id)

    return pools


# --- writing ---


def _write_json(path: Path, data: dict) -> None:
    """Write, then rename: a crash never leaves a half-written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def save_live(path: Path, live: LiveFile) -> None:
    _write_json(path, {"next_id": live.next_id, "questions": [q.to_json() for q in live.questions]})


def save_draft(path: Path, draft: DraftFile) -> None:
    questions = [q.to_json(number) for number, q in enumerate(draft.questions, start=1)]
    _write_json(path, {"questions": questions})


# --- serving ---


NoQuiz = Literal["not_available", "finished"]


def pick_quiz(
    pool: list[LiveQuestion], start: int, size: int = QUESTIONS_PER_QUIZ
) -> tuple[list[LiveQuestion], NoQuiz | None]:
    """The quiz that starts at id `start` (Q23-Q25): the first `size` questions with an id at or above it.
    A deleted id is simply not there. A quiz is always full and never repeats a question, so there is none
    when the entry has fewer than `size` questions ("not_available"), or the player has fewer than `size`
    unseen ones left ("finished"; those wait for the next publish, whose questions get higher ids)."""
    if len(pool) < size:
        return [], "not_available"
    unseen = sorted((q for q in pool if q.id >= start), key=lambda q: q.id)
    if len(unseen) < size:
        return [], "finished"
    return unseen[:size], None
