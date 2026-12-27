"""Publish an entry's approved questions (docs/quiz.md Q13-Q15):

    draft questions marked "ok": true --proofread (LLM)--> live file, each with a new id
    (the other draft questions stay in the draft)

- Proofread: one light LLM call fixes spelling, grammar and punctuation in every text a player will see, and
  nothing else (Q13). It gets and returns only the texts, so it can't change which choices are correct. Its
  prompt is what keeps it to typo fixes: code only keeps the original if a text comes back empty, or if the
  fixes would break the check.
- Ids come from the live file's `next_id` counter, which only goes up, so an id is never reused (Q15).
- If the LLM call fails, nothing is published.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from real_otaku import config
from real_otaku.quiz import llm
from real_otaku.quiz.questions import (
    DraftFile,
    LiveQuestion,
    Question,
    draft_path,
    live_path,
    load_draft,
    load_live,
    save_draft,
    save_live,
)

PROMPT_FILE = Path(__file__).with_name("prompts") / "proofread.md"

Complete = Callable[..., dict]  # llm.complete, or a stand-in in tests

PROOFREAD_SCHEMA = {
    "type": "object",
    "properties": {
        "texts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
                "required": ["id", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["texts"],
    "additionalProperties": False,
}


def content(question: Question) -> Question:
    """Just the question itself, without a draft's or a live file's extra fields; checked again."""
    return Question.model_validate(question.model_dump(include={"text", "choices", "explanation"}))


@dataclass
class ProofreadResult:
    questions: list[Question]
    fixed: int = 0  # texts changed


@dataclass
class PublishResult:
    published: list[int]  # the new ids
    remaining: int  # questions left in the draft
    fixed: int = 0


def proofread(questions: list[Question], complete: Complete) -> ProofreadResult:
    """The questions with typo, grammar and punctuation fixes applied. Raises llm.LLMError on failure."""
    texts: dict[str, str] = {}
    for n, question in enumerate(questions):
        texts[f"{n}.text"] = question.text
        for c, choice in enumerate(question.choices):
            texts[f"{n}.choice.{c}"] = choice.text
        texts[f"{n}.explanation"] = question.explanation

    items = [{"id": key, "text": text} for key, text in texts.items()]
    user_input = json.dumps(items, ensure_ascii=False, indent=1)
    answer = complete(
        PROMPT_FILE.read_text(encoding="utf-8"),
        user_input,
        PROOFREAD_SCHEMA,
        model=config.QUIZ_PROOFREAD_MODEL,
        effort=config.QUIZ_PROOFREAD_EFFORT,
    )

    returned = answer.get("texts")
    if not isinstance(returned, list):
        raise llm.LLMError("the proofreader returned no texts")

    corrected = {
        item["id"]: item["text"]
        for item in returned
        if isinstance(item, dict) and isinstance(item.get("id"), str) and isinstance(item.get("text"), str)
    }

    result = ProofreadResult(questions=[])
    final: dict[str, str] = {}
    for key, original in texts.items():
        new = corrected.get(key) or original
        if not new.strip():
            new = original
        result.fixed += new != original
        final[key] = new

    for n, question in enumerate(questions):
        fixed = question.model_copy(deep=True)
        fixed.text = final[f"{n}.text"]
        for c, choice in enumerate(fixed.choices):
            choice.text = final[f"{n}.choice.{c}"]
        fixed.explanation = final[f"{n}.explanation"]

        try:  # a fix must not break the check (e.g. make two choices the same)
            result.questions.append(content(fixed))
        except ValidationError:
            result.questions.append(question)

    return result


def publish(mal_id: int, complete: Complete = llm.complete) -> PublishResult:
    """Proofread the draft's approved questions and move them to the end of the live file, with new ids."""
    draft_file, live_file = draft_path(mal_id), live_path(mal_id)
    draft = load_draft(draft_file)
    live = load_live(live_file)  # read before the LLM call, so a broken live file stops the run first
    approved = [q for q in draft.questions if q.ok]
    rest = [q for q in draft.questions if not q.ok]
    if not approved:
        return PublishResult(published=[], remaining=len(rest))

    checked = proofread([content(q) for q in approved], complete)

    published = []
    for question in checked.questions:
        live.questions.append(LiveQuestion(id=live.next_id, **question.model_dump()))
        published.append(live.next_id)
        live.next_id += 1

    # Live first: if the second write never happens, the questions are in both files, not in neither.
    save_live(live_file, live)
    save_draft(draft_file, DraftFile(questions=rest))
    return PublishResult(published=published, remaining=len(rest), fixed=checked.fixed)
