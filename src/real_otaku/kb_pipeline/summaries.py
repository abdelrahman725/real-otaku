"""Entry summaries (docs/knowledge_base.md Section 8): the short text a player reads before the quiz.

    KB notes + the franchise's other summaries --write (LLM)--> summary --check (code)--> summaries.json

summaries.json is a list of {"mal_id": 1535, "summary": "..."} objects, one per entry, in the order they were
written. It is edited by hand, so loading names the object that is wrong. The server loads it at startup and
adds each entry's summary to its details.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from real_otaku import config
from real_otaku.anime_entries import read_franchises
from real_otaku.quiz import llm
from real_otaku.quiz.generate import entry_label, kb_input

PROMPT_FILE = Path(__file__).with_name("prompts") / "summary.md"
MAX_WORDS = 130  # Section 8: the prompt asks for 100-120; this leaves room for a small overrun

Complete = Callable[..., dict]  # llm.complete, or a stand-in in tests

# Plain JSON Schema, no vendor extras, so any LLM that takes a schema can use it.
SCHEMA = {
    "type": "object",
    "properties": {"summary": {"type": "string"}},
    "required": ["summary"],
    "additionalProperties": False,
}


class SummaryError(ValueError):
    """summaries.json can't be read, or no usable summary was written."""


class EntrySummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mal_id: int = Field(ge=1)
    summary: str  # plain text, paragraphs split by blank lines

    @field_validator("summary")
    @classmethod
    def _not_empty(cls, text: str) -> str:
        if not text.strip():
            raise ValueError("is empty")
        return text.strip()


# --- the file ---


def load_summaries(path: Path) -> list[EntrySummary]:
    """Every summary in the file, checked; no file yet means no summaries."""
    if not path.exists():
        return []

    try:
        items = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SummaryError(f"{path.name} is not valid JSON: {error}") from None
    if not isinstance(items, list):
        raise SummaryError(f"{path.name} must be a list of {{mal_id, summary}} objects")

    summaries, seen = [], set()
    for number, item in enumerate(items, start=1):
        try:
            summary = EntrySummary.model_validate(item)
        except ValidationError as error:
            reason = "; ".join(
                f"{'.'.join(map(str, e['loc']))} {e['msg'].removeprefix('Value error, ')}"
                for e in error.errors()
            )
            raise SummaryError(f"{path.name}, object {number}: {reason}") from None
        if summary.mal_id in seen:
            raise SummaryError(f"{path.name}, object {number}: MAL {summary.mal_id} has two summaries")
        seen.add(summary.mal_id)
        summaries.append(summary)

    return summaries


def summary_texts(path: Path) -> dict[int, str]:
    """MAL ID -> summary, for the server."""
    return {s.mal_id: s.summary for s in load_summaries(path)}


def save_summaries(path: Path, summaries: list[EntrySummary]) -> None:
    """Write, then rename: a crash never leaves a half-written file."""
    temporary = path.with_suffix(".json.tmp")
    data = [s.model_dump() for s in summaries]
    temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temporary, path)


# --- input ---


def franchise_mates(mal_id: int) -> list[int]:
    """The other entries of this entry's franchise, in watch order (docs/animes.md)."""
    for mal_ids in read_franchises(config.ANIMES_FILE).values():
        if mal_id in mal_ids:
            return [i for i in mal_ids if i != mal_id]
    raise SummaryError(f"MAL {mal_id} is not listed in {config.ANIMES_FILE.name}")


def _franchise_summaries(mal_id: int, summaries: list[EntrySummary]) -> str:
    """The franchise's summaries so far: the writer keeps their reason for being on the platform."""
    by_id = {s.mal_id: s.summary for s in summaries}
    written = [
        f'<summary entry="{entry_label(i)}">\n{by_id[i]}\n</summary>'
        for i in franchise_mates(mal_id)
        if i in by_id
    ]
    if not written:
        return (
            "<franchise_summaries>\nNone yet: this is the franchise's first summary.\n</franchise_summaries>"
        )
    return "<franchise_summaries>\n" + "\n\n".join(written) + "\n</franchise_summaries>"


def writer_input(mal_id: int, summaries: list[EntrySummary]) -> str:
    return (
        f"{kb_input(mal_id)}\n\n{_franchise_summaries(mal_id, summaries)}\n\n"
        f"Write the summary for {entry_label(mal_id)}."
    )


def show_input(mal_id: int) -> str:
    """The writer's whole input, to read what the LLM gets (`real-otaku-kb summary --show-input`)."""
    return writer_input(mal_id, load_summaries(config.SUMMARIES_FILE))


# --- run ---


def write_summary(
    mal_id: int,
    *,
    replace: bool = False,
    complete: Complete = llm.complete,
    log: Callable[[str], None] = print,
) -> EntrySummary:
    """Write an entry's summary and add it to summaries.json (in its old place, with `replace`)."""
    # Read and check everything first, so a broken file stops the run before the LLM call.
    path = config.SUMMARIES_FILE
    summaries = load_summaries(path)
    existing = [i for i, s in enumerate(summaries) if s.mal_id == mal_id]
    if existing and not replace:
        raise SummaryError(f"MAL {mal_id} already has a summary in {path.name}; pass --replace to rewrite it")
    user_input = writer_input(mal_id, summaries)

    log(f"Writing the summary of {entry_label(mal_id)} with {config.SUMMARY_MODEL}…")
    answer = complete(
        PROMPT_FILE.read_text(encoding="utf-8"),
        user_input,
        SCHEMA,
        model=config.SUMMARY_MODEL,
        effort=config.SUMMARY_EFFORT,
    )

    try:
        summary = EntrySummary(mal_id=mal_id, summary=answer.get("summary", ""))
    except ValidationError:
        raise SummaryError("the LLM returned an empty summary") from None
    words = len(summary.summary.split())
    if words > MAX_WORDS:
        raise SummaryError(f"the summary has {words} words, more than {MAX_WORDS}; nothing was saved")

    if existing:
        summaries[existing[0]] = summary
    else:
        summaries.append(summary)
    save_summaries(path, summaries)
    return summary
