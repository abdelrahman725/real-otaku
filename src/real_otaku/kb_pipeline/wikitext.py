"""Wikitext → plain text, plus the parsers for each page shape (KB spec, Section 5). No LLM involved.

Wording is never changed: markup is removed, words are kept. Image captions, footnotes (<ref>), category and
interlanguage links and layout templates are dropped. A few inline templates that carry real text keep their
first parameter ({{Ill|Takahiro Kagami|ja|…}} → "Takahiro Kagami"); every other dropped template is
counted, so the report shows if stripping loses real content (spec: then fall back to rendered HTML).
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

import mwparserfromhell
from mwparserfromhell.nodes import (
    Comment,
    ExternalLink,
    Heading,
    HTMLEntity,
    Node,
    Tag,
    Template,
    Text,
    Wikilink,
)
from mwparserfromhell.wikicode import Wikicode

TEXT_TEMPLATES = {"ill", "w", "nihongo", "lang", "nowrap", "small", "sic", "vanchor", "visible anchor"}
DROPPED_TAGS = {"ref", "references", "gallery", "imagemap", "math", "timeline", "templatestyles"}
DROPPED_LINKS = ("file:", "image:", "category:", "media:")
INTERLANGUAGE = re.compile(r"^:?[a-z]{2,3}(-[a-z]+)?:", re.IGNORECASE)  # [[es:Foo]]; w: is 1 letter, kept
INTERWIKI_PREFIX = re.compile(r"^:?(w|wikipedia|wikt):", re.IGNORECASE)


def parse(wikitext: str) -> Wikicode:
    return mwparserfromhell.parse(wikitext)


def to_text(code: Wikicode | str, dropped: Counter[str] | None = None) -> str:
    """Plain text of wikicode, tidied: one space between words, one line per paragraph or list item."""
    if isinstance(code, str):
        code = parse(code)
    raw = "".join(_node_text(node, dropped) for node in code.nodes)
    lines = [re.sub(r"[ \t\u00a0]+", " ", line).strip() for line in raw.split("\n")]
    text = "\n".join(line for line in lines if line not in ("-", ""))
    return re.sub(r" +([,.;:!?])", r"\1", text).strip()


def _node_text(node: Node, dropped: Counter[str] | None) -> str:
    if isinstance(node, Text):
        return str(node)
    if isinstance(node, HTMLEntity):
        return node.normalize()
    if isinstance(node, Comment | Heading):
        return ""

    if isinstance(node, Wikilink):
        title = str(node.title).strip()
        if title.lower().lstrip(":").startswith(DROPPED_LINKS):
            return ""
        if INTERLANGUAGE.match(title) and not INTERWIKI_PREFIX.match(title):
            return ""
        if node.text is not None:
            return "".join(_node_text(n, dropped) for n in node.text.nodes)
        return INTERWIKI_PREFIX.sub("", title).split("#")[0]

    if isinstance(node, ExternalLink):
        return "".join(_node_text(n, dropped) for n in node.title.nodes) if node.title else ""

    if isinstance(node, Tag):
        tag = str(node.tag).strip().lower()
        if tag in DROPPED_TAGS:
            return ""
        if tag == "br":
            return "\n"
        if node.wiki_markup == "*" or tag == "li":
            return "- " if node.self_closing else "\n- " + _children(node, dropped)
        if node.wiki_markup in (":", ";", "#"):
            return ""
        if tag in ("td", "th"):
            return _children(node, dropped) + " | "
        if tag == "tr":
            return "\n" + _children(node, dropped)
        return "" if node.self_closing or node.contents is None else _children(node, dropped)

    if isinstance(node, Template):
        name = str(node.name).strip().lower()
        if name in TEXT_TEMPLATES and node.params:
            return "".join(_node_text(n, dropped) for n in node.params[0].value.nodes)

        if dropped is not None:
            dropped[name] += 1
        return ""

    return ""  # arguments ({{{1}}}) and anything unknown


def _children(node: Tag, dropped: Counter[str] | None) -> str:
    return "".join(_node_text(n, dropped) for n in node.contents.nodes)


# --- sections ---


@dataclass
class Section:
    path: tuple[str, ...]  # headings from the top level down; () is the lead (text before the first heading)
    code: Wikicode  # this section's own content, without its subsections


HEADING_LINE = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$")


def split_sections(wikitext: Wikicode | str) -> list[Section]:
    """Split a page at its heading lines, as MediaWiki does: a line `== Title ==` is a heading whatever came
    before it. (Splitting the parsed tree instead fails on broken markup: an unclosed ''' would swallow all
    later headings.) Each section is parsed on its own, so broken markup stays inside its section."""
    sections: list[Section] = []
    path: list[tuple[int, str]] = []
    current: list[str] = []

    def flush() -> None:
        sections.append(Section(tuple(title for _, title in path), parse("\n".join(current))))

    for line in str(wikitext).split("\n"):
        if heading := HEADING_LINE.match(line):
            flush()
            current = []
            level = len(heading[1])
            while path and path[-1][0] >= level:
                path.pop()
            path.append((level, to_text(heading[2])))
        else:
            current.append(line)

    flush()
    return sections


def template_params(code: Wikicode, prefix: str, needs: str = "") -> dict[str, Wikicode] | None:
    """Parameters of the first template whose name starts with `prefix` (case-insensitive) and that has the
    parameter `needs`, e.g. an episode infobox: {{Episode|number=2}} or {{EpisodeInfo|number=8}}."""
    for template in code.filter_templates(recursive=False):
        if str(template.name).strip().lower().startswith(prefix.lower()):
            params = {str(p.name).strip(): p.value for p in template.params}
            if not needs or needs in params:
                return params

    return None


def link_targets(code: Wikicode) -> list[str]:
    """Titles of the pages a piece of wikicode links to, in order ([[Rebirth|Episode One]] -> 'Rebirth')."""
    return [str(link.title).strip().split("#")[0] for link in code.filter_wikilinks()]


# --- transcripts ---


@dataclass
class Transcript:
    lines: list[str] = field(default_factory=list)  # "Speaker: line" or "[Scene] stage direction"
    unlabelled: list[str] = field(default_factory=list)  # spoken lines with no speaker (dropped, counted)


def is_direction(cell: str) -> bool:
    """A speaker-less row the page itself marks as not spoken: italic or bold at either end (typos happen),
    fully [bracketed] like "[Cackles]", or only a link (a music cue). Anything else is an unlabelled line."""
    text = cell.strip()
    if not text.startswith("["):
        text = text.rstrip("]").strip()  # "''Quiet gasps'']": a stray closing bracket
    if text.startswith("''") or text.endswith("''"):
        return True
    return bool(re.fullmatch(r"\[[^\[\]]+\]", text) or re.fullmatch(r"\[\[[^\]]+\]\]", text))


def parse_transcript(wikitext: str) -> Transcript:
    """Read a Fandom transcript table: rows of `!Speaker` + `|line`, or no speaker + `|''direction''`."""
    result = Transcript()
    for table in re.findall(r"\{\|(.*?)\n\|\}", wikitext, flags=re.DOTALL):
        for row in re.split(r"\n\|-[^\n]*", table.split("\n", 1)[1] if "\n" in table else ""):
            cells: list[str] = []
            for line in row.split("\n"):
                if line.startswith("!"):
                    cells += line[1:].split("!!")
                elif line.startswith("|") and not line.startswith(("|}", "|+")):
                    cells += line[1:].split("||")
                elif cells and line.strip():
                    cells[-1] += "\n" + line  # a cell that continues on the next line

            if not cells:
                continue

            speaker, said = (cells[0], " ".join(cells[1:])) if len(cells) > 1 else ("", cells[0])
            speaker_text, said_text = to_text(speaker), to_text(said).replace("\n", " ")
            if not said_text:
                continue

            if speaker_text:
                result.lines.append(f"{speaker_text}: {said_text}")
            elif is_direction(said):
                result.lines.append(f"[Scene] {said_text}")
            else:
                result.unlabelled.append(said_text)

    return result


# --- Wikiquote ---

EPISODE_TAG = re.compile(r"\(\s*Ep(?:isode)?s?\.?\s*(\d+)[^)]*\)\s*$", re.IGNORECASE)  # "... (Ep. 2)"
# "'''Episode 1:'''", a header whose quotes follow on "*:" lines
EPISODE_HEADER = re.compile(r"^'''\s*Episode\s+(\d+)\s*:?\s*'''\s*:?\s*$", re.IGNORECASE)


def parse_quote_items(wikitext: str) -> list[tuple[int | None, str]]:
    """Wikiquote bullets as (episode or None, text). `*:` lines continue the item above them."""
    items: list[list] = []
    for line in wikitext.split("\n"):
        if line.startswith(("*:", "**")):
            if items:
                items[-1][1] += "\n" + line.lstrip("*:").strip()
        elif line.startswith("*"):
            raw = line[1:].strip()
            if header := EPISODE_HEADER.match(raw):
                items.append([int(header[1]), ""])
                continue

            tag = EPISODE_TAG.search(raw)
            items.append([int(tag[1]) if tag else None, raw[: tag.start()] if tag else raw])

    return [(episode, text) for episode, raw in items if (text := to_text(raw))]


# --- Wikipedia ---


def parse_episode_list(code: Wikicode) -> list[tuple[int, str]]:
    """(episode number, ShortSummary text) of every {{Episode list}} template in the code."""
    episodes = []
    for template in code.filter_templates():
        if not str(template.name).strip().lower().startswith("episode list"):
            continue

        params = {str(p.name).strip(): p.value for p in template.params}
        number = re.match(r"\s*(\d+)", str(params.get("EpisodeNumber", "")))
        summary = to_text(params["ShortSummary"]) if "ShortSummary" in params else ""
        if number and summary:
            episodes.append((int(number[1]), summary))

    return episodes
