"""Resolver test queries: 86 queries, grouped by the kind of query they test.

Each row is (query, expected MAL ids, rank limit): every expected
entry must appear within the top N candidates.
Pass rule (docs/resolver.md T2): top 3 when the user almost certainly means
that entry, top 8 when several entries are plausible.

The Resolver should never be tuned to make these pass (docs/resolver.md T3):
a failure is reported as it is.

Only anime listed in docs/animes.md are in the database (R6a), so expected entries outside it are left out
of the check, and a query with no expected entry in scope is skipped. A query starts running by itself
once its anime is added to docs/animes.md and imported.
"""

import pytest

from real_otaku import config
from real_otaku.anime_entries import read_scope
from real_otaku.resolver import Resolver

SCOPE = read_scope()


@pytest.fixture(scope="module")
def resolver() -> Resolver:
    if not config.ANIME_ENTRIES_FILE.exists():
        pytest.skip("local anime database missing: run `uv run real-otaku-import` first")
    return Resolver.from_file(config.ANIME_ENTRIES_FILE)


def assert_ranked(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    """Every expected entry in scope must be among the first `within` candidates for `query`."""
    expected = [mal_id for mal_id in expected if mal_id in SCOPE]
    if not expected:
        pytest.skip("no expected entry is listed in docs/animes.md")

    for mal_id in expected:
        assert mal_id in resolver.entries, (
            f"expected entry {mal_id} is in docs/animes.md but not in the local anime database:"
            " run `uv run real-otaku-import`"
        )

    result = resolver.search(query)
    ranked = [candidate.entry.mal_id for candidate in result.candidates]
    misses = [
        f"{resolver.entries[mal_id].title} [{mal_id}] is "
        + (f"#{ranked.index(mal_id) + 1}" if mal_id in ranked else f"not in the top {len(ranked)}")
        for mal_id in expected
        if mal_id not in ranked[:within]
    ]
    shown = "\n".join(
        f"  {i}. {c.entry.title} [{c.entry.mal_id}] ({c.match.tier.label}, matched {c.match.name!r})"
        for i, c in enumerate(result.candidates, 1)
    )
    assert not misses, f"needed within the top {within}: {'; '.join(misses)}\nGot:\n{shown}"


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("death note", [1535], 3),  # Death Note
        ("jujutsu kaisen", [40748], 3),  # Jujutsu Kaisen (franchise with many seasons)
        ("haibane renmei", [387], 3),  # Haibane Renmei (less popular)
        ("odd taxi", [46102], 3),  # Odd Taxi (less popular)
        ("one piece", [21], 3),  # One Piece (franchise with ~90 entries)
        ("akame ga kill", [22199], 3),  # Akame ga Kill! (title written without the "!")
        ("gankutsuou", [239], 3),  # Gankutsuou (exact romaji)
        ("serial experiments lain", [339], 3),  # Serial Experiments Lain
        ("ergo proxy", [790], 3),  # Ergo Proxy
        ("planetes", [329], 3),  # Planetes
    ],
)
def test_exact_title(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("kaiba", [3701], 3),  # Kaiba (short title that is also a famous Yu-Gi-Oh! character)
        ("kaiji", [3002], 3),  # Gyakkyou Burai Kaiji: Ultimate Survivor (short name, a synonym)
        # Trap: a 2023 special is named exactly "Bokurano", but the TV series is spelled "Bokura no".
        ("bokurano", [1690], 3),  # Bokura no
    ],
)
def test_short_or_tricky_names(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("naruto", [20, 1735], 3),  # Naruto + Naruto: Shippuuden
        ("hunter x hunter", [136, 11061], 3),  # Hunter x Hunter (1999) + Hunter x Hunter (2011)
        ("fullmetal alchemist", [121, 5114], 8),  # Fullmetal Alchemist + Brotherhood
        ("spice and wolf", [2966, 51122], 8),  # Ookami to Koushinryou (2008) + Merchant Meets... (2024)
        ("mononoke", [2246, 164], 8),  # Mononoke (TV) + Mononoke Hime (movie): two different works
        ("kino's journey", [486, 35079], 8),  # Kino no Tabi (2003) + Kino no Tabi: The Animated Series (2017)
        ("dragon ball", [223, 813], 8),  # Dragon Ball + Dragon Ball Z (franchise name)
        ("mugen train", [40456, 49926], 8),  # Mugen Ressha-hen: movie 2020 + TV 2021 (words from the middle)
    ],
)
def test_several_entries_expected(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("deth note", [1535], 3),  # Death Note
        ("naruto shipuden", [1735], 3),  # Naruto: Shippuuden
        ("one peice", [21], 3),  # One Piece (swapped letters)
        ("chainsawman", [44511], 3),  # Chainsaw Man (missing space)
        ("spy family", [50265], 3),  # Spy x Family (missing "x")
        ("cowboy bepop", [1], 3),  # Cowboy Bebop
        ("texnolyze", [26], 3),  # Texhnolyze
    ],
)
def test_typos(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("rakugo shinjuu", [28735], 3),  # Shouwa Genroku Rakugo Shinjuu (words from the middle)
        ("naruto shipu", [1735], 3),  # Naruto: Shippuuden (half typed, with a typo)
        ("frier", [52991], 3),  # Sousou no Frieren (half typed)
        ("boku no hero", [31964], 3),  # Boku no Hero Academia (romaji, half typed)
        ("akame ga kil", [22199], 3),  # Akame ga Kill! (half typed)
        ("rainbow nisha", [6114], 3),  # Rainbow: Nisha Rokubou no Shichinin ("Rainbow" alone is too vague)
        ("lain", [339], 3),  # Serial Experiments Lain (single word from the end of the title)
        ("ping pong", [22135], 3),  # Ping Pong the Animation (common words, half of the title)
    ],
)
def test_partial_titles(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("demon slayer", [38000], 3),  # Kimetsu no Yaiba
        ("your name", [32281], 3),  # Kimi no Na wa. (movie)
        ("spirited away", [199], 3),  # Sen to Chihiro no Kamikakushi (movie)
        ("bleach thousand year blood war", [41467], 3),  # Bleach: Sennen Kessen-hen
        ("neon genesis evangelion", [30], 3),  # Shinseiki Evangelion
        ("count of monte cristo", [239], 3),  # Gankutsuou (English name is a synonym)
        ("jojo's bizarre adventure", [14719], 3),  # JoJo no Kimyou na Bouken (TV, 2012)
        ("the tatami galaxy", [7785], 3),  # Yojouhan Shinwa Taikei
        ("paranoia agent", [323], 3),  # Mousou Dairinin
        ("space brothers", [12431], 3),  # Uchuu Kyoudai
        ("the heike story", [49738], 3),  # Heike Monogatari
        ("run with the wind", [37965], 3),  # Kaze ga Tsuyoku Fuiteiru
    ],
)
def test_english_titles(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("jjk", [40748], 3),  # Jujutsu Kaisen
        ("aot", [16498], 3),  # Shingeki no Kyojin
        ("jjk s2", [51009], 3),  # Jujutsu Kaisen 2nd Season (abbreviation + short qualifier)
        ("aot final season", [40028], 3),  # Shingeki no Kyojin: The Final Season (+ season's name)
        ("sao alicization", [36474], 3),  # Sword Art Online: Alicization (abbreviation + subtitle)
    ],
)
def test_abbreviations(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("jujutsu kaisen season 2", [51009], 3),  # Jujutsu Kaisen 2nd Season
        ("attack on titan season 4", [40028], 3),  # Shingeki no Kyojin: The Final Season (own name)
        ("demon slayer season 3", [51019], 3),  # Kimetsu no Yaiba: Katanakaji no Sato-hen (own name)
        ("kaguya sama season 3", [43608], 3),  # Kaguya-sama wa Kokurasetai: Ultra Romantic (own name)
        ("my hero academia season 2", [33486], 3),  # Boku no Hero Academia 2nd Season
        ("vinland saga season 2", [49387], 3),  # Vinland Saga Season 2
        ("tokyo ghoul season 2", [27899], 3),  # Tokyo Ghoul √A (season has its own name)
        ("code geass r2", [2904], 3),  # Code Geass: Hangyaku no Lelouch R2 (sequel marked "R2")
        ("one punch man 2nd season", [34134], 3),  # One Punch Man 2nd Season (ordinal qualifier)
        ("haikyuu season 4", [38883], 3),  # Haikyuu!! To the Top (MAL splits the season in two)
        ("solo leveling season 2", [58567], 3),  # Ore dake Level Up na Ken Season 2: Arise from the Shadow
        ("mushishi season 2", [24701], 3),  # Mushishi Zoku Shou 2nd Season (season has its own name)
        ("natsume's book of friends season 3", [10379], 3),  # Natsume Yuujinchou San (season named "San")
    ],
)
def test_season_qualifier(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("one piece film red", [50410], 3),  # One Piece Film: Red (movie inside a huge franchise)
        ("chainsaw man movie", [57555], 3),  # Chainsaw Man Movie: Reze-hen (`movie` qualifier)
        ("spy x family part 2", [50602], 3),  # Spy x Family Part 2 (`part` qualifier)
        ("jojo stone ocean", [48661], 3),  # JoJo Part 6: Stone Ocean (short name + part name)
        ("jojo part 5", [37991], 3),  # JoJo Part 5: Ougon no Kaze ("part" is a story arc, not a split season)
        ("jojo diamond is unbreakable", [31933], 3),  # JoJo Part 4: Diamond wa Kudakenai (English part name)
    ],
)
def test_part_and_movie_qualifier(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("frieren 2023", [52991], 3),  # Sousou no Frieren
        ("boogiepop 2019", [37451], 3),  # Boogiepop wa Warawanai (2019) (the year picks the remake)
    ],
)
def test_year_qualifier(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("進撃の巨人", [16498], 3),  # Shingeki no Kyojin
        ("進撃", [16498], 3),  # Shingeki no Kyojin (half typed)
        ("呪術廻戦 第2期", [51009], 3),  # Jujutsu Kaisen 2nd Season (Japanese title + season qualifier)
        ("鬼滅の刃", [38000], 3),  # Kimetsu no Yaiba
        ("蟲師", [457], 3),  # Mushishi
    ],
)
def test_japanese(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        ("mob psycho 100", [32182], 3),  # Mob Psycho 100 (number is part of the title, not a qualifier)
        ("86", [41457], 3),  # 86 (the whole title is a number)
        ("steins gate 0", [30484], 3),  # Steins;Gate 0 (number in the title; ";" dropped)
    ],
)
def test_numbers_in_titles(resolver: Resolver, query: str, expected: list[int], within: int) -> None:
    assert_ranked(resolver, query, expected, within)


@pytest.mark.parametrize(
    "query, expected, within",
    [
        # Accented spelling ("ō"); the database spells it "Rokubou".
        ("rainbow: nisha rokubō no shichinin", [6114], 3),  # Rainbow: Nisha Rokubou no Shichinin
        ("mushi-shi", [457], 3),  # Mushishi (alternative spelling)
        ("fate/strange fake", [55830], 3),  # Fate/strange Fake (slash in the title)
        ("fate strange fake whispers of dawn", [53127], 3),  # Fate/strange Fake: Whispers of Dawn (special)
    ],
)
def test_punctuation_and_spelling_variants(
    resolver: Resolver, query: str, expected: list[int], within: int
) -> None:
    assert_ranked(resolver, query, expected, within)
