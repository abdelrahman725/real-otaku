"""Unit tests for the KB extraction parsers (docs/knowledge_base.md, Section 5). No network, no files."""

from collections import Counter

import pytest

from real_otaku.kb_pipeline.extract import PART_HEADING, SKIP_HEADING, Placement
from real_otaku.kb_pipeline.wikitext import (
    is_direction,
    link_targets,
    parse,
    parse_episode_list,
    parse_quote_items,
    parse_transcript,
    split_sections,
    template_params,
    to_text,
)


def test_to_text_keeps_words_and_drops_markup() -> None:
    dropped: Counter[str] = Counter()
    text = to_text(
        "[[File:L.png|thumb|L on screen]]'''[[Light Yagami|Light]]''' kills [[Lind L. Tailor]]"
        "<ref>Chapter 2</ref> on air.{{Clear}} [[Category:Anime]][[es:Confrontación]] "
        "{{Ill|Takahiro Kagami|ja|加々美高浩}} &amp; [[w:Interpol|Interpol]]",
        dropped,
    )
    assert text == "Light kills Lind L. Tailor on air. Takahiro Kagami & Interpol"
    assert dropped == Counter({"clear": 1})  # dropped templates are counted for the report


def test_to_text_lists_and_line_breaks() -> None:
    assert to_text("* first\n* second<br>line") == "- first\n- second\nline"


def test_split_sections_paths() -> None:
    code = parse("lead\n==Plot==\nintro\n===Part I===\n====The FBI====\nfbi\n==Trivia==\nx")
    paths = [(s.path, to_text(s.code)) for s in split_sections(code)]
    assert paths == [
        ((), "lead"),
        (("Plot",), "intro"),
        (("Plot", "Part I"), ""),
        (("Plot", "Part I", "The FBI"), "fbi"),
        (("Trivia",), "x"),
    ]


def test_split_sections_survives_unclosed_bold() -> None:
    # Wikiquote's Misa section has "'''cause" (an unclosed bold): later headings must still split.
    code = (
        "==== Misa ====\n* ''Be careful,<br>\n'''cause God is watching.''\n==== Mello ====\n* I win. (Ep. 27)"
    )
    assert [s.path for s in split_sections(code)] == [(), ("Misa",), ("Mello",)]


def test_infobox_and_links() -> None:
    code = parse("{{Episode\n|number = 2\n|debuts = {{Expand|[[L (character)|L]]|[[Watari]]}}\n}}")
    info = template_params(code, "episode")
    assert to_text(info["number"]) == "2"
    assert link_targets(info["debuts"]) == ["L (character)", "Watari"]
    # Some pages use another infobox name ({{EpisodeInfo}}); layout templates before it are skipped.
    other = parse("{{ParentTab|tab1 = Main Page}}{{EpisodeInfo\n|number = 8\n}}")
    assert to_text(template_params(other, "episode", needs="number")["number"]) == "8"


def test_transcript_rows() -> None:
    wikitext = (
        "{|class=\"wikitable\"\n|\n|''Opening chants''\n|-\n![[Light Yagami|Light]]\n|The human…\n"
        "|-\n!\n|''Light sits back down.''\n|-\n!Ryuk\n|[Outside] So boring.\n|}"
    )
    result = parse_transcript(wikitext)
    assert result.lines == [
        "[Scene] Opening chants",
        "Light: The human…",
        "[Scene] Light sits back down.",
        "Ryuk: [Outside] So boring.",
    ]
    assert result.unlabelled == []


@pytest.mark.parametrize(
    ("cell", "direction"),
    [
        ("''Light sits down.''", True),
        ("''Quiet gasps from the task force'']", True),  # stray bracket
        ("Yuri waves at Light.''", True),  # italics closed but never opened
        ("'''TO BE CONTINUED'''", True),
        ("[Cackles]", True),
        ("[[Zetsubō Billy|Outro]]", True),  # music cue
        ("From the beginning, he's been very upfront.", False),  # a spoken line without its speaker
        ("Ryuk", False),
    ],
)
def test_stage_directions(cell: str, direction: bool) -> None:
    assert is_direction(cell) is direction


def test_transcript_unlabelled_spoken_line_is_reported() -> None:
    result = parse_transcript('{|class="wikitable"\n!\n|Who said this?\n|}')
    assert result.unlabelled == ["Who said this?"]


def test_wikiquote_items_with_episodes() -> None:
    wikitext = (
        "* Greetings to all of you at the ICPO, I am L. (Ep. 2)\n"
        "* '''Ryuk:''' Why even bother? <br>'''Light:''' Because I've been bored too, Ryuk. (Ep. 1)\n"
        "* However gifted you are, you alone can't change the world. (L: Change the World)\n"
        "* '''Episode 3:'''\n*:This note shall become the property of the human world.\n"
    )
    assert parse_quote_items(wikitext) == [
        (2, "Greetings to all of you at the ICPO, I am L."),
        (1, "Ryuk: Why even bother?\nLight: Because I've been bored too, Ryuk."),
        (None, "However gifted you are, you alone can't change the world. (L: Change the World)"),
        (3, "This note shall become the property of the human world."),
    ]


def test_wikipedia_episode_list() -> None:
    code = parse(
        "{{Episode list\n| EpisodeNumber = 1\n| Title = Rebirth\n"
        "| ShortSummary = [[Light Yagami]] discovers a notebook.\n}}"
        "{{Episode list\n| EpisodeNumber = 2\n| Title = No summary\n}}"
    )
    assert parse_episode_list(code) == [(1, "Light Yagami discovers a notebook.")]


def test_skip_and_part_headings() -> None:
    for heading in (
        "Trivia",
        "In other media",
        "Manga",
        "Gallery",
        "Production",
        "Voice actors",
        "References",
    ):
        assert SKIP_HEADING.search(heading), heading

    for heading in (
        "Synopsis",
        "Plot",
        "Part I",
        "Character",
        "History",
        "Death Note Rules Revealed",
        "Light and L",
    ):
        assert not SKIP_HEADING.search(heading), heading

    assert PART_HEADING.match("Part II")[1] == "II"


def test_placement_files() -> None:
    assert Placement(entry=1535, episode=2).file() == "1535/ep02.md"
    assert Placement(entry=1535, span=(1, 25)).file() == "1535/range-01-25.md"
    assert Placement(entry=1535, profile=True).file() == "1535/profiles.md"
    assert Placement().file() is None


def test_character_quotes_keep_only_lines_linking_an_episode() -> None:
    """Spec Section 5: a quote line goes to the episode its tag links to; the rest is not anime."""
    from collections import defaultdict

    from real_otaku.kb_pipeline.extract import Extractor
    from real_otaku.kb_pipeline.wikitext import parse

    extractor = Extractor.__new__(Extractor)  # no scope files: set only what the quote routing reads
    extractor.scope = {"entries": [{"mal_id": 1535, "episodes": 37}]}
    extractor.episode_of_page = {"Rebirth": Placement(entry=1535, episode=1)}
    extractor.sections, extractor.dropped, extractor.used_ids = [], defaultdict(list), Counter()
    extractor.dropped_templates = Counter()
    extractor.sites = {"fandom": {"article_url": "https://x.fandom.com/wiki/$1", "license": "CC BY-SA"}}
    record = {"page": {"title": "Light Yagami", "revisions": [{"revid": 1}]}}
    code = parse(
        "*“''I will become the God of this new world.''” ([[Rebirth|Episode 1]])\n"
        "*“''Delete.''” ([[Episode 19]])\n"
        "*“''A manga line.''” ([[Boredom (chapter)|Chapter 1]])\n"
        "*“''A chapter linked by title.''” ([[Bomb]])\n"
        "*“''No tag at all.''”\n"
        "[[Category:Humans]]"
    )
    extractor._character_quotes(record, "Quotes", code, note="anime debut: episode 1")

    placed = {s.id: (s.placement.episode, s.text) for s in extractor.sections}
    assert placed["fandom:Light_Yagami#Quotes (Ep. 1)"][0] == 1
    assert "God of this new world" in placed["fandom:Light_Yagami#Quotes (Ep. 1)"][1]
    assert placed["fandom:Light_Yagami#Quotes (Ep. 19)"] == (19, "- “Delete.” (Episode 19)")
    assert sum(len(ids) for ids in extractor.dropped.values()) == 3  # chapter, chapter title, untagged
