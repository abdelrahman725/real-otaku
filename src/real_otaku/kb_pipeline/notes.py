"""Assemble an entry's KB notes from the Preparation batches (KB spec, Sections 6-7).

    notes/parts/<mal_id>-*.md  --assemble-->  notes/<mal_id>.md   (the KB file the quiz LLM reads)

Claude writes one part per batch (characters, then episode ranges, file names in story order). This joins
them, leaves out their "Possible gaps" sections, strips every citation, and counts episode headings, bullets
and gaps so the report can list missing episodes (Section 7, coverage). It also lists the bullets that cite no
episode source (a section in a clean/<mal_id>/ep*.md file): the verifier checks those first against the anime
check (Section 6), since only character-page text that says it is about the anime may stand without one.

Both stay in the parts only. Gaps are not established facts, and they are resolved in the parts, so the
quiz LLM must not write questions from them. Citations serve the verifier and the audit trail; for the quiz
LLM they carry no story content and are about a third of the file.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

GAPS_HEADING = "## Possible gaps"
SECTION_HEADING = re.compile(r"^## (.+)$", re.MULTILINE)
EPISODE = re.compile(r"Episode (\d+)\b")
# A range fact with no exact episode sits in "## Episodes 1-26 (exact episode could not be determined)"
# (written with an en dash; a hyphen is accepted too).
EPISODE_RANGE = re.compile(r"Episodes (\d+)[\u2013-](\d+)\b")
# Possible gaps are a numbered list ("1. Conflict: ..."); "1. none" means the batch has none.
GAP_ITEM = re.compile(r"^\d+\. (.+)$")
NO_GAPS = {"none", "none."}
# "<source>:<Page>#<Section>" in brackets, with the space before it, and the user's mark "[user]" (a statement
# the user wrote: trusted, with no source to cite). The markers [interp] and [opinion] and stage directions in
# quotes ("[V.O.]") have no "word:" prefix, so they stay.
USER_MARK = "[user]"
CITATION = re.compile(r"[ \t]*\[(?:[a-z]+:[^\]\n]+|user)\]")
CITED_ID = re.compile(r"\[([a-z]+:[^\]\n]+)\]")
# Each cleaned section starts with "### [<id>] · <url> · revid ...".
SECTION_ID = re.compile(r"^### \[([^\]\n]+)\]", re.MULTILINE)
CHARACTERS_HEADING = "## Characters introduced"


def strip_citations(text: str) -> str:
    return CITATION.sub("", text)


def episode_source_ids(clean_dir: Path) -> set[str]:
    return {
        m[1] for f in clean_dir.glob("ep*.md") for m in SECTION_ID.finditer(f.read_text(encoding="utf-8"))
    }


def unanchored_bullets(part: Path, episode_ids: set[str]) -> list[str]:
    """Lines ("<part>:<line>") outside "Characters introduced" that cite no episode source. The user's own
    statements ("[user]") are trusted, so they are not listed."""
    found, in_characters = [], False
    for number, line in enumerate(part.read_text(encoding="utf-8").splitlines(), start=1):
        if line.startswith(GAPS_HEADING):
            break

        if line.startswith("## "):
            in_characters = line.startswith(CHARACTERS_HEADING)
        elif (
            line.startswith(("- ", "> "))
            and not in_characters
            and USER_MARK not in line
            and not episode_ids.intersection(CITED_ID.findall(line))
        ):
            found.append(f"{part.name}:{number}")

    return found


def assemble_entry(franchise_dir: Path, entry: dict[str, Any]) -> dict[str, Any]:
    parts = sorted((franchise_dir / "notes" / "parts").glob(f"{entry['mal_id']}-*.md"))
    bodies, gaps, unanchored = [], [], []
    episode_ids = episode_source_ids(franchise_dir / "clean" / str(entry["mal_id"]))
    for part in parts:
        unanchored += unanchored_bullets(part, episode_ids)
        body, _, gap_text = part.read_text(encoding="utf-8").partition(GAPS_HEADING)
        bodies.append(body.strip())
        for line in gap_text.splitlines():
            item = GAP_ITEM.match(line)
            if item and item[1].strip().lower() not in NO_GAPS:
                gaps.append(line)

    text = strip_citations(f"# {entry['title']} (MAL {entry['mal_id']})\n\n" + "\n\n".join(bodies) + "\n")
    (franchise_dir / "notes" / f"{entry['mal_id']}.md").write_text(text, encoding="utf-8")

    episodes: list[int] = []
    per_episode: dict[int, int] = {}
    per_range: dict[str, int] = {}
    total = 0
    chunks = SECTION_HEADING.split(text)[1:]  # alternating: heading, its text
    for heading, chunk in zip(chunks[::2], chunks[1::2], strict=True):
        count = sum(1 for line in chunk.splitlines() if line.startswith(("- ", "> ")))
        total += count
        if episode := EPISODE.match(heading):
            episodes.append(int(episode[1]))
            per_episode[int(episode[1])] = count
        elif span := EPISODE_RANGE.match(heading):
            per_range[f"{span[1]}-{span[2]}"] = count

    return {
        "parts": [p.name for p in parts],
        "missing_episodes": sorted(set(range(1, entry["episodes"] + 1)) - set(episodes)),
        "repeated_episodes": sorted({e for e in episodes if episodes.count(e) > 1}),
        "bullets": total,  # every section: characters, episodes and ranges
        "bullets_per_episode": per_episode,
        "bullets_per_range": per_range,
        "gaps": len(gaps),
        "unanchored": unanchored,  # for the verifier's anime check
        "approx_tokens": len(text) // 4,
    }
