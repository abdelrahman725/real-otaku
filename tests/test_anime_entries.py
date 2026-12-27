"""Tests for the local anime database (docs/resolver.md D1-D3): import from a release, then load."""

import json
import sys
from pathlib import Path

import pytest

from real_otaku import anime_entries, config
from real_otaku.anime_entries import AnimeEntry, build_anime_entries, load_anime_entries


def release_item(mal_id: int, title: str, **extra) -> dict:
    return {
        "sources": [f"https://myanimelist.net/anime/{mal_id}", "https://anilist.co/anime/99"],
        "title": title,
        "type": "TV",
        "episodes": 12,
        "status": "FINISHED",
        "animeSeason": {"season": "FALL", "year": 2006},
        "picture": "https://example.org/p.jpg",
        "thumbnail": "https://example.org/t.jpg",
        "duration": {"value": 1380, "unit": "SECONDS"},
        "tags": ["mystery", "older man, younger woman"],
        "synonyms": ["Zeta", title, "", "Alpha"],
        **extra,
    }


def test_import_keeps_only_entries_in_scope_and_loads_them_back(tmp_path: Path) -> None:
    release = {"data": [release_item(1, "One"), release_item(2, "Two"), release_item(3, "Three")]}
    path = tmp_path / "anime_entries.json"

    stats = build_anime_entries(release, {1, 3}, path)

    assert stats == {"entries": 2, "synonyms": 4}
    assert list(json.loads(path.read_text(encoding="utf-8"))) == ["1", "3"]
    assert load_anime_entries(path)[1] == AnimeEntry(
        mal_id=1,
        title="One",
        type="TV",
        episodes=12,
        status="FINISHED",
        season="FALL",
        year=2006,
        picture="https://example.org/p.jpg",
        thumbnail="https://example.org/t.jpg",
        duration_seconds=1380,
        tags=["mystery", "older man, younger woman"],  # a tag with a comma survives
        synonyms=["Alpha", "Zeta"],  # sorted, without the title and empty names
    )


def test_import_fails_when_an_entry_in_scope_is_missing(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match=r"not found as a single entry in the release: \[2\]"):
        build_anime_entries({"data": [release_item(1, "One")]}, {1, 2}, tmp_path / "anime_entries.json")


def test_load_rejects_a_broken_file(tmp_path: Path) -> None:
    path = tmp_path / "anime_entries.json"
    build_anime_entries({"data": [release_item(1, "One")]}, {1}, path)
    data = json.loads(path.read_text(encoding="utf-8"))

    path.write_text(json.dumps({"2": data["1"]}), encoding="utf-8")
    with pytest.raises(ValueError, match="stored under another entry's MAL ID"):
        load_anime_entries(path)

    del data["1"]["episodes"]
    path.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError, match="not a valid anime database"):
        load_anime_entries(path)


def test_import_downloads_outside_the_project_and_cleans_up_even_when_it_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    downloaded: list[Path] = []

    def fake_download(url: str, dest: Path) -> None:
        downloaded.append(dest)
        dest.write_bytes(b"not a release")  # makes the import fail after the download

    monkeypatch.setattr(anime_entries, "download", fake_download)
    monkeypatch.setattr(sys, "argv", ["real-otaku-import"])

    with pytest.raises(Exception):  # noqa: B017 - which error the bad file raises does not matter here
        anime_entries.main()

    [dest] = downloaded
    assert config.PROJECT_ROOT.resolve() not in dest.resolve().parents  # never in kb/ or any project folder
    assert not dest.parent.exists()  # the temporary folder is gone
