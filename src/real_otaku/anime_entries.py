"""Local anime database: our own copy of the anime entries in scope, built from anime-offline-database.

    weekly release (.json.zst) --download--> temporary folder --import--> anime_entries.json --load--> memory

* Only the entries listed in docs/animes.md are imported (R6a), each by its MyAnimeList ID (G5).
  The import fails if one of them is missing from the release, so a mistyped ID is never silently dropped.
* Only facts are stored (titles, type, episodes, status, season/year, pictures, duration, tags).
  How those facts are interpreted for search belongs to the Resolver, so changing search logic never needs
  a re-import.
* Which release it was built from (tag, date, license, file) is saved next to it in
  anime-release.json, for people to check; no code reads it.
* One JSON object keyed by MAL ID (docs/resolver.md D2): up to ~100 entries, written whole here, read whole
  at startup and never queried, so a database would add nothing. It is checked against AnimeEntry when loaded.
* The release is downloaded into a temporary folder that is deleted when the import ends, failed or not: it is
  only needed for this import, and a retry downloads it again (a few MB). A file given with --file is read
  where it is and never deleted.
* The new file is written to a temporary file and then renamed over the old one, so a failed import never
  leaves a half-written file behind.

Run: `uv run real-otaku-import` (downloads the latest release) or `... --file path/to/release.json[.zst]`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
import time
import urllib.request
from compression import zstd
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from real_otaku import config

MAL_URL = re.compile(r"^https://myanimelist\.net/anime/(\d+)$")
# A table row of docs/animes.md whose first cell is a MAL ID: "| 1535 | Death Note | TV | ..."
ANIMES_ROW = re.compile(r"^\|\s*(\d+)\s*\|")


@dataclass(slots=True)
class AnimeEntry:
    mal_id: int
    title: str  # main title (romanised Japanese for most entries)
    type: str  # TV, MOVIE, OVA, ONA, SPECIAL, UNKNOWN
    episodes: int  # 0 when unknown
    status: str  # FINISHED, ONGOING, UPCOMING (= not aired, R14)
    season: str | None  # WINTER, SPRING, SUMMER, FALL, UNDEFINED
    year: int | None
    picture: str | None  # poster URL
    thumbnail: str | None  # small poster URL (candidate list)
    duration_seconds: int | None  # per episode; very short = promo videos, CMs
    tags: list[str] = field(default_factory=list)  # genre/theme tags; their count is a popularity stand-in
    synonyms: list[str] = field(default_factory=list)  # English, Japanese, abbreviations, other languages

    @property
    def aired(self) -> bool:
        return self.status != "UPCOMING"


# --- import ---


def read_franchises(path: Path = config.ANIMES_FILE) -> dict[str, list[int]]:
    """The anime in scope, in file order: franchise ("## " heading) -> MAL IDs in its table (first column)."""
    franchises: dict[str, list[int]] = {}
    mal_ids: list[int] | None = None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            mal_ids = franchises.setdefault(line.removeprefix("## ").strip(), [])
        elif row := ANIMES_ROW.match(line):
            if mal_ids is None:
                raise ValueError(f"{path}: MAL ID {row[1]} is not under a franchise heading")
            mal_ids.append(int(row[1]))

    franchises = {name: ids for name, ids in franchises.items() if ids}
    if not franchises:
        raise ValueError(f"{path} lists no MAL IDs")
    return franchises


def read_scope(path: Path = config.ANIMES_FILE) -> set[int]:
    """The MAL IDs of every anime in scope."""
    return {mal_id for mal_ids in read_franchises(path).values() for mal_id in mal_ids}


def download(url: str, dest: Path) -> None:
    """Download a release file to `dest` (written to a .part file first, then renamed)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "real-otaku/0.1 (anime database import)"})
    partial = dest.with_name(dest.name + ".part")
    with urllib.request.urlopen(request, timeout=120) as response, open(partial, "wb") as out:
        shutil.copyfileobj(response, out)

    os.replace(partial, dest)


def read_release(path: Path) -> dict:
    raw = path.read_bytes()
    if path.suffix == ".zst":
        raw = zstd.decompress(raw)
    release = json.loads(raw)
    if not isinstance(release, dict) or not isinstance(release.get("data"), list):
        raise ValueError(f"{path} does not look like an anime-offline-database release")
    return release


def release_tag(release: dict) -> str:
    """The release tag is embedded in the schema URL: .../refs/tags/2026-45/schemas/..."""
    match = re.search(r"/refs/tags/([^/]+)/", release.get("$schema", ""))
    return match.group(1) if match else "unknown"


def build_anime_entries(release: dict, scope: set[int], path: Path) -> dict[str, int]:
    """Write a fresh anime database at `path` with the release's entries whose MAL ID is in `scope`."""
    found: dict[int, dict] = {}
    for item in release["data"]:
        mal_ids = {int(m.group(1)) for url in item["sources"] if (m := MAL_URL.match(url))}
        # An item that merges several MAL entries has no single anchor (G5), so it never counts as found.
        if len(mal_ids) != 1 or (mal_id := mal_ids.pop()) not in scope:
            continue
        if mal_id in found:
            raise ValueError(f"MAL ID {mal_id} appears in more than one release item")

        found[mal_id] = item

    if missing := sorted(scope - found.keys()):
        raise ValueError(
            f"MAL IDs listed in {config.ANIMES_FILE.name} but not found as a single entry in the release: "
            f"{missing}"
        )

    entries: dict[int, AnimeEntry] = {}
    for mal_id, item in sorted(found.items()):
        season = item.get("animeSeason") or {}
        duration = item.get("duration") or {}
        entries[mal_id] = AnimeEntry(
            mal_id=mal_id,
            title=item["title"],
            type=item["type"],
            episodes=int(item.get("episodes") or 0),
            status=item["status"],
            season=season.get("season"),
            year=season.get("year"),
            picture=item.get("picture"),
            thumbnail=item.get("thumbnail"),
            duration_seconds=duration.get("value") if duration.get("unit") == "SECONDS" else None,
            tags=item.get("tags") or [],
            synonyms=sorted({s for s in item.get("synonyms") or [] if s and s != item["title"]}),
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    data = {str(mal_id): asdict(entry) for mal_id, entry in entries.items()}
    tmp_path.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)
    return {"entries": len(entries), "synonyms": sum(len(e.synonyms) for e in entries.values())}


def write_release_info(release: dict, source: Path, path: Path) -> None:
    """Record which release the database was just built from (written after the database, so it never
    describes a database that failed to build)."""
    license_info = release.get("license") or {}
    info = {
        "repository": release.get("repository", ""),
        "release": release_tag(release),
        "last_update": release.get("lastUpdate", ""),
        "license": license_info.get("name", ""),
        "license_url": license_info.get("url", ""),
        "source_file": source.name,
        "imported_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    path.write_text(json.dumps(info, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


# --- load ---

_ANIME_ENTRIES = TypeAdapter(dict[int, AnimeEntry])  # pydantic checks the stdlib dataclass, no second model


def load_anime_entries(path: Path = config.ANIME_ENTRIES_FILE) -> dict[int, AnimeEntry]:
    """Read the whole anime database into memory, by MAL ID, checking every entry's fields and types."""
    if not path.exists():
        raise FileNotFoundError(
            f"Anime database not found at {path}. Build it with: uv run real-otaku-import"
        )

    try:
        entries = _ANIME_ENTRIES.validate_json(path.read_bytes())
    except ValidationError as error:
        raise ValueError(f"{path} is not a valid anime database: {error}") from None

    if wrong := [key for key, entry in entries.items() if key != entry.mal_id]:
        raise ValueError(f"{path}: entries {wrong} are stored under another entry's MAL ID")
    return entries


# --- cli ---


def import_release(source: Path, scope: dict, started: float) -> None:
    """Read a release file, build the anime database from it, and record which release it was."""
    release = read_release(source)
    print(f"Release {release_tag(release)} (data as of {release.get('lastUpdate')})")
    stats = build_anime_entries(release, scope, config.ANIME_ENTRIES_FILE)
    write_release_info(release, source, config.ANIME_RELEASE_FILE)
    print(f"Anime database written to {config.ANIME_ENTRIES_FILE} in {time.perf_counter() - started:.1f}s")
    for key, value in stats.items():
        print(f"  {key:10} {value:,}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build the local anime database from anime-offline-database (entries in docs/animes.md)."
    )
    parser.add_argument("--file", type=Path, help="import a local release file instead of downloading")
    parser.add_argument("--url", default=config.RELEASE_URL, help="release file URL to download")
    args = parser.parse_args()

    started = time.perf_counter()
    scope = read_scope()
    if args.file:
        import_release(args.file, scope, started)
        return

    with tempfile.TemporaryDirectory(prefix="real-otaku-") as folder:  # deleted afterwards, even on failure
        source = Path(folder) / config.RELEASE_FILE
        print(f"Downloading {args.url} ...")
        download(args.url, source)
        import_release(source, scope, started)


if __name__ == "__main__":
    main()
