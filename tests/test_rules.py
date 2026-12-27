"""Unit tests for the Resolver's text rules: normalisation and qualifiers. No database needed."""

import pytest

from real_otaku.resolver import Qualifiers, normalise, split_qualifiers


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # lowercase, punctuation
        ("Shingeki no Kyojin: The Final Season", "shingeki no kyojin the final season"),
        ("Rainbow: Nisha Rokubō no Shichinin", "rainbow nisha rokubo no shichinin"),  # accents removed
        ("\uff21\uff22\uff23\u3000\uff11\uff12", "abc 12"),  # full-width "ABC 12" -> half-width
        ("Kino's Journey", "kinos journey"),  # apostrophe dropped, words kept together
        ("Fate/strange Fake", "fate strange fake"),
        ("Steins;Gate 0", "steins gate 0"),
        ("進撃の巨人", "進撃の巨人"),  # Japanese unchanged
        ("ガンダム", "ガンダム"),  # Japanese voiced marks are not "accents"
        ("  Haikyuu!!  ", "haikyuu"),
    ],
)
def test_normalise(text: str, expected: str) -> None:
    assert normalise(text) == expected


@pytest.mark.parametrize(
    ("query", "title", "qualifiers"),
    [
        ("demon slayer season 3", "demon slayer", Qualifiers(season=3)),
        ("one punch man 2nd season", "one punch man", Qualifiers(season=2)),
        ("jjk s2", "jjk", Qualifiers(season=2)),
        ("呪術廻戦 第2期", "呪術廻戦", Qualifiers(season=2)),
        ("呪術廻戦 2期", "呪術廻戦", Qualifiers(season=2)),
        ("spy x family part 2", "spy x family", Qualifiers(part=2)),
        ("chainsaw man movie", "chainsaw man", Qualifiers(movie=True)),
        ("frieren 2023", "frieren", Qualifiers(year=2023)),
        ("attack on titan season 3 part 2", "attack on titan", Qualifiers(season=3, part=2)),
        # A bare number is never a qualifier: it is often part of the title.
        ("86", "86", Qualifiers()),
        ("mob psycho 100", "mob psycho 100", Qualifiers()),
        ("steins gate 0", "steins gate 0", Qualifiers()),
        ("one punch man 3", "one punch man 3", Qualifiers()),
    ],
)
def test_split_qualifiers(query: str, title: str, qualifiers: Qualifiers) -> None:
    assert split_qualifiers(normalise(query)) == (title, qualifiers)
