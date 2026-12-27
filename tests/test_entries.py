"""Tests for what the landing and entry pages show: the franchise list."""

from pathlib import Path

import pytest

from real_otaku.anime_entries import read_franchises, read_scope


def test_franchises_keep_file_order(tmp_path: Path) -> None:
    animes = tmp_path / "animes.md"
    animes.write_text(
        "# Anime\n\n## Zeta\n\n| MAL ID | Title |\n|---|---|\n| 30 | Z2 |\n| 10 | Z1 |\n\n"
        "## Empty\n\n## Alpha\n\n| MAL ID | Title |\n|---|---|\n| 20 | A |\n",
        encoding="utf-8",
    )
    assert list(read_franchises(animes).items()) == [("Zeta", [30, 10]), ("Alpha", [20])]
    assert read_scope(animes) == {10, 20, 30}


def test_row_without_franchise_is_an_error(tmp_path: Path) -> None:
    animes = tmp_path / "animes.md"
    animes.write_text("| 10 | No heading |\n", encoding="utf-8")
    with pytest.raises(ValueError, match="not under a franchise heading"):
        read_franchises(animes)
