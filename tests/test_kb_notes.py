"""Unit test for joining Preparation batches into one notes file (docs/knowledge_base.md, Sections 6-7)."""

from pathlib import Path

from real_otaku.kb_pipeline.notes import assemble_entry

CHARACTERS = """## Characters introduced
- L: a detective. [fandom:L_(character)#Intro]

## Possible gaps
1. none
"""

EPISODES = """## Episode 1 — Rebirth
- Light finds a notebook. [fandom:Rebirth#Synopsis]
- Light is bored. [user]

## Episode 2 — Confrontation
- L appears. [wikipedia:Death_Note_(2006_TV_series)#Episode 2]
> L: "[V.O.] I am L." [wikiquote:Death_Note#L (Ep. 2)]

## Episodes 1\u20132 (exact episode could not be determined)
- [interp] Light plans ahead. [fandom:Light_Yagami#Plot] [fandom:L_(character)#Plot]

## Possible gaps
1. Conflict: x [fandom:Rebirth#Synopsis] vs y [fandom:Ryuk#Plot].
"""


# Episode sources: the sections of clean/<mal_id>/ep*.md (character pages are never there).
EP01 = "### [fandom:Rebirth#Synopsis] · https://deathnote.fandom.com/wiki/Rebirth · revid 1\n\ntext\n"
EP02 = """### [wikipedia:Death_Note_(2006_TV_series)#Episode 2] · https://en.wikipedia.org/wiki/x · revid 2

text

### [wikiquote:Death_Note#L (Ep. 2)] · https://en.wikiquote.org/wiki/Death_Note · revid 3
"""


def test_assemble_joins_parts_in_order_without_gaps_or_citations(tmp_path: Path) -> None:
    parts = tmp_path / "notes" / "parts"
    parts.mkdir(parents=True)
    (parts / "1535-00-characters.md").write_text(CHARACTERS)
    (parts / "1535-01-02.md").write_text(EPISODES)
    clean = tmp_path / "clean" / "1535"
    clean.mkdir(parents=True)
    (clean / "ep01.md").write_text(EP01)
    (clean / "ep02.md").write_text(EP02)
    result = assemble_entry(tmp_path, {"mal_id": 1535, "title": "Death Note", "episodes": 3})

    text = (tmp_path / "notes" / "1535.md").read_text()
    assert text.index("Characters introduced") < text.index("Episode 1") < text.index("Episode 2")
    # Gaps stay in the parts: counted for the report, not written to the notes file.
    assert "Possible gaps" not in text and "Conflict" not in text and "none" not in text
    assert text.endswith("- [interp] Light plans ahead.\n")
    # Citations are stripped (they stay in the parts); markers and stage directions in quotes are kept.
    assert not any(f"[{source}:" in text for source in ("fandom", "wikipedia", "wikiquote"))
    assert "- L: a detective.\n" in text and "- Light finds a notebook.\n" in text
    assert '> L: "[V.O.] I am L."\n' in text and "- [interp] Light plans ahead.\n" in text
    # The user's mark is stripped like a citation; the statement stays.
    assert "- Light is bored.\n" in text and "[user]" not in text
    # The range section's bullet is counted on its own, not added to episode 2.
    assert result["bullets_per_episode"] == {1: 2, 2: 2}
    assert result["bullets_per_range"] == {"1-2": 1}
    assert result["bullets"] == 6  # 1 character + 4 episode + 1 range
    assert result["gaps"] == 1  # "1. none" is not a gap
    assert result["missing_episodes"] == [3]
    assert result["repeated_episodes"] == []
    # Anime check: only the range bullet cites no episode source (character pages only). Characters
    # introduced, the user's statements and the gaps' citations are not checked.
    assert result["unanchored"] == ["1535-01-02.md:10"]
