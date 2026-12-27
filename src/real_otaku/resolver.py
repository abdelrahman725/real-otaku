"""Resolver v1: works out which anime entry the user means, while they type.

Everything runs in memory, against the local anime database loaded once at startup.
The rules, and the reasons for them, are in docs/resolver.md ("Resolver v1").

    "Demon Slayer Season 3"
      1. normalise            -> "demon slayer season 3"
      2. pull out qualifiers  -> title "demon slayer" + {season: 3}
      3. match every name     -> both "demon slayer season 3" (as typed) and "demon slayer" (title only),
                                 in 4 tiers: exact > starts with > a word starts with > close spelling
      4. rank                 -> real matches before typos > qualifier met > tier > popularity > type > date
      5. return up to 10 candidates; the user picks one

The Resolver is generic: no rule mentions a specific anime or query, and none is tuned to make a test pass.
"""

from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path

from rapidfuzz import fuzz, process

from real_otaku import config
from real_otaku.anime_entries import AnimeEntry, load_anime_entries

MAX_CANDIDATES = 10
TYPO_MIN_SIMILARITY = 85  # rapidfuzz ratio, 0-100: 2 x shared characters / total length x 100
SHORT_EPISODE_SECONDS = 5 * 60  # below this, a non-TV, non-movie entry is likely a promo video or CM


# --- normalise ---

# Combining accents (ō -> o). Japanese voiced marks (が = か + ゛) are outside this range, so they stay.
_ACCENTS = re.compile(r"[\u0300-\u036f]+")
_APOSTROPHES = re.compile(r"['\u2019`]")  # "kino's" -> "kinos", so it matches with or without the apostrophe
_NOT_LETTERS_OR_DIGITS = re.compile(r"[\W_]+")  # punctuation and symbols become spaces


def normalise(text: str) -> str:
    """Make a name or query comparable: lowercase, no accents, no punctuation, half-width characters.

    The same function is applied to the query and to every name, so they always meet in the same form.
    """
    # NFKC turns full-width letters and digits (as typed with a Japanese keyboard) into normal ones.
    text = unicodedata.normalize("NFKC", text).casefold()
    text = unicodedata.normalize("NFC", _ACCENTS.sub("", unicodedata.normalize("NFD", text)))
    text = _APOSTROPHES.sub("", text)
    return _NOT_LETTERS_OR_DIGITS.sub(" ", text).strip()


# --- qualifiers ---
# A qualifier is the part of a query that doesn't name the anime but picks which entry of it is meant.
# The same patterns read the query and the entries' own names, so "jjk s2" meets "Jujutsu Kaisen 2nd Season".
# A bare number is never a qualifier ("86", "Mob Psycho 100"), and qualifiers only re-rank, never remove.

_SEASON = re.compile(
    r"\bseason ?(\d{1,2})\b"  # season 2
    r"|\b(\d{1,2})(?:st|nd|rd|th) season\b"  # 2nd season
    r"|\bs(\d{1,2})\b"  # s2
    r"|(?<!\d)(?:第 ?)?(\d{1,2}) ?期"  # 第2期, 2期
)
_PART = re.compile(r"\bpart ?(\d{1,2})\b")  # part 2
_MOVIE = re.compile(r"\bmovie\b")
_YEAR = re.compile(r"\b(19\d\d|20\d\d)\b")


@dataclass(frozen=True, slots=True)
class Qualifiers:
    season: int | None = None
    part: int | None = None
    movie: bool = False
    year: int | None = None


def _number(match: re.Match[str]) -> int:
    return int(next(group for group in match.groups() if group is not None))


def split_qualifiers(query: str) -> tuple[str, Qualifiers]:
    """Split a normalised query into the title part and its qualifiers.

    "demon slayer season 3" -> ("demon slayer", season=3). The first occurrence of each kind is used.
    """
    rest, found = query, {}
    for kind, pattern in (("season", _SEASON), ("part", _PART), ("movie", _MOVIE), ("year", _YEAR)):
        if match := pattern.search(rest):
            found[kind] = True if kind == "movie" else _number(match)
            rest = f"{rest[: match.start()]} {rest[match.end() :]}"

    return " ".join(rest.split()), Qualifiers(**found)


def _stated(pattern: re.Pattern[str], names: list[str]) -> frozenset[int]:
    """Season (or part) numbers that an entry's own names state, e.g. "Attack on Titan Season 4" -> {4}."""
    return frozenset(_number(match) for name in names for match in pattern.finditer(name))


# --- matching ---


class Tier(IntEnum):
    """How a name matched the query. Lower is better."""

    EXACT = 1  # the name is the query
    STARTS_WITH = 2  # the name starts with the query
    WORD_STARTS_WITH = 3  # a later word of the name starts with the query
    CLOSE_SPELLING = 4  # a typo: similarity >= TYPO_MIN_SIMILARITY

    @property
    def label(self) -> str:
        return self.name.lower().replace("_", " ")


@dataclass(slots=True)
class Match:
    """An entry's best matching name."""

    mal_id: int
    tier: Tier
    name: str  # the name as written in the dataset, shown as "matched: ..."
    key: str  # the same name, normalised
    query: str  # which form of the query matched: "as typed" or "title only"


@dataclass(slots=True)
class Candidate:
    entry: AnimeEntry
    match: Match
    qualifiers_met: int  # how many of the query's qualifiers this entry satisfies
    matched_name: str | None  # the matched name, when it differs from the entry's main title


@dataclass(slots=True)
class SearchResult:
    query: str  # normalised, as typed
    title: str  # the query without its qualifiers
    qualifiers: Qualifiers
    candidates: list[Candidate]
    total_matches: int  # entries that matched before cutting to the top N
    took_ms: float


_SEASON_ORDER = {"WINTER": 0, "SPRING": 1, "SUMMER": 2, "FALL": 3}


def type_group(entry: AnimeEntry) -> int:
    """0: TV and movies; 1: OVA, ONA, specials; 2: unknown type or very short episodes (promos, CMs)."""
    if entry.type in ("TV", "MOVIE"):
        return 0
    if entry.type == "UNKNOWN":
        return 2
    if entry.duration_seconds is not None and entry.duration_seconds < SHORT_EPISODE_SECONDS:
        return 2
    return 1


def _name_preference(name: str) -> tuple[bool, bool]:
    """Among names that normalise the same ("Demon Slayer", "DEMON SLAYER"), show the mixed-case one."""
    return name.isupper(), name.islower()


class Resolver:
    """Holds the searchable names in memory and answers search queries."""

    def __init__(self, entries: dict[int, AnimeEntry]) -> None:
        self.entries = entries  # by MAL ID
        # The searchable names: three parallel lists, one item per (entry, distinct normalised name).
        self._keys: list[str] = []  # normalised name, what the query is compared with
        self._names: list[str] = []  # original name, for display
        self._owners: list[int] = []  # MAL id of the entry the name belongs to
        self._title_keys: dict[int, str] = {}
        self._seasons: dict[int, frozenset[int]] = {}
        self._parts: dict[int, frozenset[int]] = {}
        for mal_id, entry in self.entries.items():
            names: dict[str, str] = {}
            for name in (entry.title, *entry.synonyms):
                key = normalise(name)
                if key and (key not in names or _name_preference(name) < _name_preference(names[key])):
                    names[key] = name

            for key, name in names.items():
                self._keys.append(key)
                self._names.append(name)
                self._owners.append(mal_id)

            self._title_keys[mal_id] = normalise(entry.title)
            self._seasons[mal_id] = _stated(_SEASON, list(names))
            self._parts[mal_id] = _stated(_PART, list(names))

    @classmethod
    def from_file(cls, path: Path = config.ANIME_ENTRIES_FILE) -> Resolver:
        return cls(load_anime_entries(path))

    # --- search ---

    def search(self, query: str, limit: int = MAX_CANDIDATES) -> SearchResult:
        started = time.perf_counter()
        typed = normalise(query)
        title, qualifiers = split_qualifiers(typed)
        forms = {typed: "as typed"}
        if title and title != typed:
            forms[title] = "title only"

        best: dict[int, Match] = {}
        if typed:
            for form, label in forms.items():
                self._match_text(form, label, best)
                self._match_typos(form, label, best)

        ranked = sorted(best.values(), key=lambda match: self._rank_key(match, qualifiers))
        candidates = [
            Candidate(
                entry=self.entries[match.mal_id],
                match=match,
                qualifiers_met=self._qualifiers_met(self.entries[match.mal_id], qualifiers),
                matched_name=None if match.key == self._title_keys[match.mal_id] else match.name,
            )
            for match in ranked[:limit]
        ]
        return SearchResult(
            query=typed,
            title=title,
            qualifiers=qualifiers,
            candidates=candidates,
            total_matches=len(best),
            took_ms=(time.perf_counter() - started) * 1000,
        )

    def _match_text(self, form: str, label: str, best: dict[int, Match]) -> None:
        """Tiers 1-3: check every name, one by one (the plain loop agreed for v1)."""
        word_start = f" {form}"
        for i, key in enumerate(self._keys):
            at = key.find(form)
            if at < 0:
                continue

            if at == 0:
                tier = Tier.EXACT if len(key) == len(form) else Tier.STARTS_WITH
            elif word_start in key:
                tier = Tier.WORD_STARTS_WITH
            else:
                continue  # found inside a word ("ping" in "shipping"): not a match

            self._keep(best, i, tier, label)

    def _match_typos(self, form: str, label: str, best: dict[int, Match]) -> None:
        """Tier 4: close spelling, compared against every name (rapidfuzz runs this loop in C)."""
        for _name, _score, i in process.extract(
            form, self._keys, scorer=fuzz.ratio, score_cutoff=TYPO_MIN_SIMILARITY, limit=None
        ):
            self._keep(best, i, Tier.CLOSE_SPELLING, label)

    def _keep(self, best: dict[int, Match], i: int, tier: Tier, label: str) -> None:
        """An entry keeps its best name: the best tier, then the shortest name within that tier."""
        mal_id, name = self._owners[i], self._names[i]
        current = best.get(mal_id)
        if current is None or (tier, len(name)) < (current.tier, len(current.name)):
            best[mal_id] = Match(mal_id=mal_id, tier=tier, name=name, key=self._keys[i], query=label)

    # --- ranking ---

    def _qualifiers_met(self, entry: AnimeEntry, qualifiers: Qualifiers) -> int:
        return sum(
            (
                qualifiers.season is not None and qualifiers.season in self._seasons[entry.mal_id],
                qualifiers.part is not None and qualifiers.part in self._parts[entry.mal_id],
                qualifiers.movie and entry.type == "MOVIE",
                qualifiers.year is not None and qualifiers.year == entry.year,
            )
        )

    def _rank_key(self, match: Match, qualifiers: Qualifiers) -> tuple:
        """The ranking order: the title finds the franchise, the qualifier picks the entry,
        popularity breaks ties."""
        entry = self.entries[match.mal_id]
        return (
            match.tier == Tier.CLOSE_SPELLING,  # 1. real text matches before typo guesses
            -self._qualifiers_met(entry, qualifiers),  # 2. entries that satisfy the qualifiers first
            match.tier,  # 3. exact > starts with > a word starts with > close spelling
            -len(entry.tags),  # 4. popularity stand-in: more tags = more popular
            type_group(entry),  # 5. TV/movie > OVA/ONA/special > unknown or promo
            entry.year or 9999,  # 6. air date, earliest first (unknown last)
            _SEASON_ORDER.get(entry.season or "", 4),
            entry.mal_id,  # finally a fixed order, so results never shuffle
        )
