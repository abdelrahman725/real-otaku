"""Step 2, Extract (KB spec, Section 5): raw pages → cleaned sections tagged with entry and episode. No LLM.

    raw/<source>/*.json --extract--> clean/<mal_id>/ep<NN>.md         one episode's sections, all sources
                                     clean/<mal_id>/range-<NN>-<MM>.md  sections covering several episodes
                                     clean/<mal_id>/profiles.md         character info with no episode
                                     clean/sections.json, summary.json  metadata and counts for the report

The same raw files always give the same output: clean/ is rebuilt from scratch on every run.

Anything not shown to be anime is dropped and only counted in summary.json ("dropped"): character-page quote
lines that don't link an episode (manga chapters, films, novels, untagged), Wikiquote lines with no episode,
and every section of a character no Fandom episode page links to (e.g. Relight-only or manga-only characters).
Why: an episode page or an episode tag describes the anime, so it is the only proof we have.
"""

from __future__ import annotations

import json
import re
import shutil
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

from real_otaku import config
from real_otaku.anime_entries import load_anime_entries
from real_otaku.kb_pipeline.fetch import SITEINFO_FILE, load_scope, write_json
from real_otaku.kb_pipeline.mediawiki import cache_path
from real_otaku.kb_pipeline.wikitext import (
    Wikicode,
    link_targets,
    parse,
    parse_episode_list,
    parse_quote_items,
    parse_transcript,
    split_sections,
    template_params,
    to_text,
)

# Whole sections dropped by heading (spec skip list): production trivia, other media, reception, layout.
SKIP_HEADING = re.compile(
    r"production|staff|\bcast\b|voice|music|soundtrack|air ?dates?|broadcast|reception|merchandise|\bdubs?\b|"
    r"gallery|\bimages?\b|trivia|^references?$|external links?|manga|novels?|live.action|"
    r"\bfilms?\b|\bmovies?\b|drama|\bvideo ?games?\b|\bgames?\b|musical|\bstage\b|in other media|"
    r"conception|design|episode guide|"
    r"navigation|see also|^notes$|^videos?$|netflix|relight",
    re.IGNORECASE,
)
EPISODE_REDIRECT = re.compile(r"^Episode (\d+)$")
PART_HEADING = re.compile(r"^part\s+([ivx]+|\d+)\b", re.IGNORECASE)
ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6}

# Order of sections inside an episode file: the short summary first, the long transcript last.
RANK_SUMMARY, RANK_SYNOPSIS, RANK_OTHER, RANK_QUOTE, RANK_WIKIQUOTE, RANK_TRANSCRIPT = range(6)


def page_key(title: str) -> str:
    """Link target or page title -> one spelling: no anchor, spaces, first letter upper case (MediaWiki)."""
    title = title.split("#")[0].replace("_", " ").strip()
    return title[:1].upper() + title[1:]


class ExtractError(RuntimeError):
    """Something the spec doesn't settle (e.g. episode numbers that don't match the entry): ask the user."""


@dataclass(frozen=True)
class Placement:
    entry: int | None = None
    episode: int | None = None
    span: tuple[int, int] | None = None  # first and last episode of a range
    profile: bool = False

    def file(self) -> str | None:
        if self.entry is None:
            return None
        if self.episode is not None:
            return f"{self.entry}/ep{self.episode:02d}.md"
        if self.span is not None:
            return f"{self.entry}/range-{self.span[0]:02d}-{self.span[1]:02d}.md"
        return f"{self.entry}/profiles.md" if self.profile else None


@dataclass
class CleanSection:
    id: str
    url: str
    revid: int
    license: str
    placement: Placement
    text: str
    rank: int = RANK_OTHER
    note: str = ""  # extra header info, e.g. a character's anime debut


class Extractor:
    def __init__(self, franchise_dir: Path) -> None:
        self.dir = franchise_dir
        self.scope = load_scope(franchise_dir)
        self.sections: list[CleanSection] = []
        self.dropped_headings: Counter[str] = Counter()
        self.dropped_templates: Counter[str] = Counter()
        self.notes: list[str] = []  # routine findings for the report
        self.used_ids: Counter[str] = Counter()
        self.episode_of_page: dict[str, Placement] = {}  # Fandom episode page title -> its episode
        self.debut_from_episodes: dict[str, Placement] = {}  # character page title -> episode it debuts in
        self.linked_from_episodes: dict[str, Placement] = {}  # page title -> first episode page linking it
        self.dropped: dict[str, list[str]] = defaultdict(list)  # reason -> section ids (or titles)
        # part -> episodes seen, as (entry, ep)
        self.parts: dict[int, list[tuple[int, int]]] = defaultdict(list)
        self.sites = {source: self._site(source) for source in self.scope["sources"]}

    # --- helpers ---

    def _site(self, source: str) -> dict[str, str]:
        path = self.dir / "raw" / source / SITEINFO_FILE
        query = json.loads(path.read_text(encoding="utf-8"))["response"]["query"]
        general = query["general"]
        server = general["server"]  # Wikimedia gives "//en.wikipedia.org" (protocol-relative)
        return {
            "article_url": ("https:" if server.startswith("//") else "") + server + general["articlepath"],
            "license": query["rightsinfo"]["text"],
        }

    def pages(self, source: str, group: str) -> list[tuple[str, dict[str, Any]]]:
        """Cached raw records of a scope page group, as (title, record); missing or failed pages are noted."""
        result = []
        for title in self.scope["sources"][source]["pages"].get(group, []):
            path = cache_path(self.dir / "raw" / source, title)
            if not path.exists():
                self.notes.append(f"not fetched: {source}:{title}")
                continue

            record = json.loads(path.read_text(encoding="utf-8"))
            if record["page"].get("missing") or "revisions" not in record["page"]:
                self.notes.append(f"page missing on the wiki: {source}:{title}")
                continue

            result.append((title, record))

        return result

    def locate(self, number: int) -> Placement | None:
        """Episode number as the sources count it -> (entry, episode within the entry)."""
        for entry in self.scope["entries"]:
            first = entry.get("first_number", 1)
            if first <= number < first + entry["episodes"]:
                return Placement(entry=entry["mal_id"], episode=number - first + 1)
        return None

    def episode_link(self, target: str) -> Placement | None:
        """A link to an episode: its page (`[[Rebirth|Episode 1]]`) or the redirect `[[Episode 19]]`."""
        if numbered := EPISODE_REDIRECT.match(page_key(target)):
            return self.locate(int(numbered[1]))
        return self.episode_of_page.get(page_key(target))

    def first_episode(self, placements: list[Placement]) -> Placement:
        order = {entry["mal_id"]: i for i, entry in enumerate(self.scope["entries"])}
        return min(placements, key=lambda p: (order[p.entry], p.episode))

    def add(
        self,
        source: str,
        record: dict,
        heading: str,
        text: str,
        placement: Placement | None,
        why: str = "no episode or entry",
        rank: int = RANK_OTHER,
        note: str = "",
    ) -> None:
        if not text:
            return

        page = record["page"]["title"]
        base_id = f"{source}:{page.replace(' ', '_')}#{heading}"
        if placement is None:
            self.dropped[why].append(base_id)
            return

        self.used_ids[base_id] += 1
        section_id = base_id if self.used_ids[base_id] == 1 else f"{base_id} ({self.used_ids[base_id]})"
        url = self.sites[source]["article_url"].replace("$1", quote(page.replace(" ", "_"), safe="/():,'"))
        self.sections.append(
            CleanSection(
                id=section_id,
                url=url,
                revid=record["page"]["revisions"][0]["revid"],
                license=self.sites[source]["license"],
                placement=placement,
                text=text,
                rank=rank,
                note=note,
            )
        )

    def text(self, code: Wikicode | str) -> str:
        return to_text(code, self.dropped_templates)

    def skipped(self, path: tuple[str, ...], count: bool = True) -> bool:
        if any(SKIP_HEADING.search(heading) for heading in path):
            if count:
                self.dropped_headings[path[-1]] += 1
            return True
        return False

    # --- sources ---

    def fandom_episodes(self) -> None:
        for title, record in self.pages("fandom", "episodes"):
            code = parse(record["page"]["revisions"][0]["slots"]["main"]["content"])
            info = template_params(code, "episode", needs="number") or {}
            number = re.match(r"\d+", self.text(info.get("number", "")))
            placement = self.locate(int(number[0])) if number else None
            if placement is None:
                self.notes.append(f"episode page without a usable number: {title}")
                continue

            # Under the title in scope.json and the page's own title, which differs after a redirect.
            for name in (title, record["page"]["title"]):
                self.episode_of_page[page_key(name)] = placement
            part = re.match(r"\d+", self.text(info.get("part", "")))
            if part:
                self.parts[int(part[0])].append((placement.entry, placement.episode))
            for character in link_targets(info["debuts"]) if "debuts" in info else []:
                self.debut_from_episodes.setdefault(character, placement)

            for section in split_sections(code):
                if not section.path or not self.skipped(section.path, count=False):
                    for target in link_targets(section.code):
                        known = self.linked_from_episodes.get(page_key(target))
                        if known is None or self.first_episode([known, placement]) == placement:
                            self.linked_from_episodes[page_key(target)] = placement

                if not section.path:  # the lead: keep only its {{Quote|text|speaker}} lines
                    for template in section.code.filter_templates(recursive=False):
                        if str(template.name).strip().lower() == "quote" and len(template.params) >= 2:
                            said, speaker = (self.text(p.value) for p in template.params[:2])
                            self.add(
                                "fandom", record, "Quote", f"{speaker}: {said}", placement, rank=RANK_QUOTE
                            )
                elif not self.skipped(section.path):
                    rank = (
                        RANK_SYNOPSIS
                        if section.path[0].lower() in ("synopsis", "plot", "summary")
                        else RANK_OTHER
                    )
                    self.add(
                        "fandom", record, section.path[-1], self.text(section.code), placement, rank=rank
                    )

        for entry in self.scope["entries"]:
            found = sorted(
                p.episode for p in set(self.episode_of_page.values()) if p.entry == entry["mal_id"]
            )
            if found != list(range(1, entry["episodes"] + 1)):
                raise ExtractError(
                    f"MAL {entry['mal_id']}: Fandom episode numbers {found} != 1..{entry['episodes']}"
                )

    def fandom_transcripts(self) -> list[dict[str, Any]]:
        """Only speaker-labelled lines are kept. A spoken line with no speaker is dropped (and counted), not
        the whole page. Why: one unlabelled line says nothing about the others; rejecting whole pages lost
        three Death Note transcripts over one or two lines each."""
        checked = []
        for title, record in self.pages("fandom", "transcripts"):
            placement = self.episode_of_page.get(page_key(title.rsplit("/", 1)[0]))
            transcript = parse_transcript(record["page"]["revisions"][0]["slots"]["main"]["content"])
            accepted = placement is not None and bool(transcript.lines)
            checked.append(
                {
                    "page": title,
                    "accepted": accepted,
                    "lines": len(transcript.lines),
                    "unlabelled_dropped": [line[:120] for line in transcript.unlabelled],
                }
            )
            if accepted:
                self.add(
                    "fandom",
                    record,
                    "Transcript",
                    "\n".join(transcript.lines),
                    placement,
                    rank=RANK_TRANSCRIPT,
                )

        return checked

    def fandom_characters(self) -> None:
        single_entry = self.scope["entries"][0] if len(self.scope["entries"]) == 1 else None
        for title, record in self.pages("fandom", "characters"):
            code = parse(record["page"]["revisions"][0]["slots"]["main"]["content"])
            debut = (
                self._anime_debut(code)
                or self.debut_from_episodes.get(title)
                or self.linked_from_episodes.get(page_key(title))
            )
            if debut is None:  # no episode page shows this character: not shown to be in the anime
                self.dropped["character not linked from any episode page"].append(f"fandom:{title}")
                continue

            note = f"anime debut: episode {debut.episode}"
            for section in split_sections(code):
                if section.path and self.skipped(section.path):
                    continue

                heading = section.path[-1] if section.path else "Intro"
                top = section.path[0].lower() if section.path else ""
                if top in ("quotes", "quote"):
                    self._character_quotes(record, heading, section.code, note)
                    continue

                if top == "plot":
                    placement = self._part_span(section.path) or (
                        Placement(entry=single_entry["mal_id"], span=(1, single_entry["episodes"]))
                        if single_entry
                        else None
                    )
                else:
                    placement = Placement(entry=debut.entry, profile=True)

                self.add("fandom", record, heading, self.text(section.code), placement, note=note)

    def _character_quotes(self, record: dict, heading: str, code: Wikicode, note: str) -> None:
        """One `*` line per quote, tagged with a link to its source: `([[Rebirth|Episode 1]])` or a chapter.
        Lines linking an episode page go to that episode; the rest are not shown to be anime."""
        by_episode: dict[Placement, list[str]] = defaultdict(list)
        page = record["page"]["title"].replace(" ", "_")
        for line in str(code).splitlines():
            if not line.startswith("*"):
                continue

            episodes = [p for t in link_targets(parse(line)) if (p := self.episode_link(t))]
            if episodes:
                by_episode[episodes[-1]].append("- " + self.text(line[1:]).strip())
            else:
                self.dropped["quote line without an episode (manga chapter, other media, untagged)"].append(
                    f"fandom:{page}#{heading}"
                )

        for placement, lines in by_episode.items():
            self.add(
                "fandom",
                record,
                f"{heading} (Ep. {placement.episode})",
                "\n".join(lines),
                placement,
                rank=RANK_QUOTE,
                note=note,
            )

    def _anime_debut(self, code: Wikicode) -> Placement | None:
        """Episode a character first appears in, from the infobox field `anime = [[Rebirth|Episode One]]`."""
        for template in code.filter_templates(recursive=False):
            for param in template.params:
                if str(param.name).strip().lower() == "anime":
                    targets = link_targets(param.value)
                    return self.episode_of_page.get(page_key(targets[0])) if targets else None

        return None

    def _part_span(self, path: tuple[str, ...]) -> Placement | None:
        """'Part I' heading -> the episodes whose infobox says part 1, if they all belong to one entry."""
        for heading in path:
            if match := PART_HEADING.match(heading):
                key = match[1].lower()
                part = ROMAN.get(key) or (int(key) if key.isdigit() else None)
                episodes = self.parts.get(part or -1, [])
                entries = {entry for entry, _ in episodes}
                if len(entries) == 1:
                    numbers = [episode for _, episode in episodes]
                    return Placement(entry=entries.pop(), span=(min(numbers), max(numbers)))

        return None

    def wikipedia(self) -> None:
        wanted = self.scope["sources"]["wikipedia"]["episodes_section"]
        for _, record in self.pages("wikipedia", "series"):
            code = parse(record["page"]["revisions"][0]["slots"]["main"]["content"])
            for section in split_sections(code):
                if not section.path or section.path[0] != wanted:
                    self.dropped_headings[section.path[-1] if section.path else "(lead)"] += 1
                    continue

                for number, summary in parse_episode_list(section.code):
                    self.add(
                        "wikipedia",
                        record,
                        f"Episode {number}",
                        summary,
                        self.locate(number),
                        why="Wikipedia episode outside the scope's entries",
                        rank=RANK_SUMMARY,
                    )

    def wikiquote(self) -> None:
        wanted = self.scope["sources"]["wikiquote"]["anime_section"]
        for _, record in self.pages("wikiquote", "quotes"):
            code = parse(record["page"]["revisions"][0]["slots"]["main"]["content"])
            for section in split_sections(code):
                if not section.path or section.path[0] != wanted:
                    self.dropped_headings[section.path[-1] if section.path else "(lead)"] += 1
                    continue
                if self.skipped(section.path[1:] or ("",)):
                    continue

                by_episode: dict[int | None, list[str]] = defaultdict(list)
                for episode, text in parse_quote_items(str(section.code)):
                    by_episode[episode].append("- " + text.replace("\n", "\n  "))

                leaf = section.path[-1]
                for episode, items in by_episode.items():
                    heading = f"{leaf} (Ep. {episode})" if episode else f"{leaf} (no episode)"
                    placement = self.locate(episode) if episode else None
                    self.add(
                        "wikiquote",
                        record,
                        heading,
                        "\n".join(items),
                        placement,
                        why="Wikiquote lines with no episode",
                        rank=RANK_WIKIQUOTE,
                    )

    # --- output ---

    def check_episode_counts(self) -> None:
        """Entry metadata comes from the local anime database (spec, Section 4): episode counts must agree."""
        if not config.ANIME_ENTRIES_FILE.exists():
            self.notes.append("local anime database not found: episode counts not checked")
            return

        anime_entries = load_anime_entries()
        for entry in self.scope["entries"]:
            found = anime_entries.get(entry["mal_id"])
            if found is None or found.episodes != entry["episodes"]:
                episodes = found.episodes if found else "no entry"
                mal_id, expected = entry["mal_id"], entry["episodes"]
                raise ExtractError(f"MAL {mal_id}: scope says {expected} episodes, anime database {episodes}")

    def write(self, transcripts: list[dict[str, Any]]) -> dict[str, Any]:
        clean = self.dir / "clean"
        if clean.exists():
            shutil.rmtree(clean)

        by_file: dict[str, list[CleanSection]] = defaultdict(list)
        for section in self.sections:
            by_file[section.placement.file()].append(section)  # type: ignore[index]

        titles = {entry["mal_id"]: entry["title"] for entry in self.scope["entries"]}
        for name, sections in sorted(by_file.items()):
            sections.sort(key=lambda s: s.rank)  # stable: keeps source order within a rank
            first = sections[0].placement
            if first.episode is not None:
                title = f"{titles[first.entry]} (MAL {first.entry}), episode {first.episode}"
            elif first.span is not None:
                title = f"{titles[first.entry]} (MAL {first.entry}), episodes {first.span[0]}-{first.span[1]}"
            else:
                title = f"{titles[first.entry]} (MAL {first.entry}), character profiles"

            blocks = [f"# {title}: cleaned source text\n"]
            for s in sections:
                note = f" · {s.note}" if s.note else ""
                blocks.append(f"### [{s.id}] · {s.url} · revid {s.revid}{note}\n\n{s.text}\n")

            path = clean / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("\n".join(blocks), encoding="utf-8")

        metadata = [
            {
                "id": s.id,
                "file": s.placement.file(),
                "url": s.url,
                "revid": s.revid,
                "license": s.license,
                "chars": len(s.text),
            }
            for s in self.sections
        ]
        write_json(clean / "sections.json", metadata)

        mapped_chars = sum(len(s.text) for s in self.sections)
        episodes_with_text = {s.placement.episode for s in self.sections if s.placement.episode is not None}
        summary = {
            "sections_used": len(self.sections),
            "dropped": {why: {"count": len(ids), "items": ids} for why, ids in self.dropped.items()},
            "files": {name: sum(len(s.text) for s in secs) for name, secs in sorted(by_file.items())},
            "approx_tokens_used": mapped_chars // 4,
            "episodes_without_text": [
                ep
                for entry in self.scope["entries"]
                for ep in range(1, entry["episodes"] + 1)
                if ep not in episodes_with_text
            ],
            "transcripts": transcripts,
            "licenses": {source: site["license"] for source, site in self.sites.items()},
            "dropped_headings": dict(self.dropped_headings.most_common()),
            "dropped_templates": dict(self.dropped_templates.most_common(40)),
            "notes": self.notes,
        }
        write_json(clean / "summary.json", summary)
        return summary


def extract_franchise(franchise_dir: Path) -> dict[str, Any]:
    extractor = Extractor(franchise_dir)
    extractor.check_episode_counts()
    extractor.fandom_episodes()  # first: it maps episode pages to episodes, used by everything else
    transcripts = extractor.fandom_transcripts()
    extractor.fandom_characters()  # after the episode pages: debuts and quote tags point to them
    extractor.wikipedia()
    extractor.wikiquote()
    return extractor.write(transcripts)
