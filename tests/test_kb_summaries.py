"""Tests for the entry summaries (docs/knowledge_base.md Section 8): summaries.json, writing a summary, and
the two endpoints that serve it. No test calls a real LLM: a stand-in returns a fixed answer."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from real_otaku import api, config
from real_otaku.anime_entries import AnimeEntry
from real_otaku.kb_pipeline import summaries as sm
from real_otaku.kb_pipeline.summaries import EntrySummary, SummaryError, load_summaries, write_summary


@pytest.fixture
def files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """summaries.json and a two-franchise animes.md in a temporary folder; KB input stubbed."""
    monkeypatch.setattr(config, "SUMMARIES_FILE", tmp_path / "summaries.json")
    animes = tmp_path / "animes.md"
    animes.write_text(
        "## Show\n\n| MAL ID | Title |\n|---|---|\n| 1 | S1 |\n| 2 | S2 |\n\n"
        "## Other\n\n| MAL ID | Title |\n|---|---|\n| 3 | O |\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(config, "ANIMES_FILE", animes)
    monkeypatch.setattr(sm, "kb_input", lambda mal_id: f"<kb_notes>notes of {mal_id}</kb_notes>")
    monkeypatch.setattr(sm, "entry_label", lambda mal_id: f"Entry {mal_id}")
    return tmp_path


def save(path: Path, items: list) -> None:
    path.write_text(json.dumps(items), encoding="utf-8")


class FakeLLM:
    """Stands in for llm.complete: returns `summary`, and records every call."""

    def __init__(self, summary: str) -> None:
        self.summary = summary
        self.calls: list[dict] = []

    def __call__(self, system_prompt, user_input, schema, *, model, effort) -> dict:
        self.calls.append({"prompt": system_prompt, "input": user_input, "model": model, "effort": effort})
        return {"summary": self.summary}


# --- the file ---


def test_file_is_checked_and_names_the_bad_object(files: Path) -> None:
    path = config.SUMMARIES_FILE
    assert load_summaries(path) == []  # no file yet: no summaries

    save(path, [{"mal_id": 1, "summary": "Fine."}, {"mal_id": 2, "summary": "  "}])
    with pytest.raises(SummaryError, match="object 2: summary is empty"):
        load_summaries(path)

    save(path, [{"mal_id": 1, "summary": "A."}, {"mal_id": 1, "summary": "B."}])
    with pytest.raises(SummaryError, match="object 2: MAL 1 has two summaries"):
        load_summaries(path)

    save(path, [{"mal_id": 1, "text": "A."}])
    with pytest.raises(SummaryError, match="object 1:"):
        load_summaries(path)

    save(path, {"mal_id": 1, "summary": "A."})
    with pytest.raises(SummaryError, match="must be a list"):
        load_summaries(path)


# --- writing ---


def test_write_appends_the_summary(files: Path) -> None:
    save(config.SUMMARIES_FILE, [{"mal_id": 3, "summary": "Other franchise."}])
    fake = FakeLLM("  You think you know this story.\n\nProve it.  ")

    written = write_summary(1, complete=fake, log=lambda _: None)

    assert written == EntrySummary(mal_id=1, summary="You think you know this story.\n\nProve it.")
    assert load_summaries(config.SUMMARIES_FILE) == [
        EntrySummary(mal_id=3, summary="Other franchise."),
        written,
    ]
    (call,) = fake.calls
    assert call["model"] == config.SUMMARY_MODEL and call["effort"] == config.SUMMARY_EFFORT
    assert call["prompt"] == sm.PROMPT_FILE.read_text(encoding="utf-8")
    assert "notes of 1" in call["input"]
    assert "None yet: this is the franchise's first summary." in call["input"]
    assert "Other franchise." not in call["input"]  # another franchise's summary is not shown


def test_writer_sees_the_franchise_summaries(files: Path) -> None:
    save(config.SUMMARIES_FILE, [{"mal_id": 1, "summary": "Season one's reason."}])
    fake = FakeLLM("Season two.")

    write_summary(2, complete=fake, log=lambda _: None)

    assert '<summary entry="Entry 1">\nSeason one\'s reason.\n</summary>' in fake.calls[0]["input"]


def test_existing_summary_is_kept_unless_replaced(files: Path) -> None:
    save(config.SUMMARIES_FILE, [{"mal_id": 1, "summary": "Hand-edited."}, {"mal_id": 3, "summary": "O."}])
    fake = FakeLLM("New text.")

    with pytest.raises(SummaryError, match="already has a summary"):
        write_summary(1, complete=fake, log=lambda _: None)
    assert fake.calls == []  # stopped before the LLM call

    write_summary(1, replace=True, complete=fake, log=lambda _: None)
    assert [s.summary for s in load_summaries(config.SUMMARIES_FILE)] == ["New text.", "O."]  # same place


def test_bad_answer_saves_nothing(files: Path) -> None:
    with pytest.raises(SummaryError, match=f"more than {sm.MAX_WORDS}"):
        write_summary(1, complete=FakeLLM("word " * (sm.MAX_WORDS + 1)), log=lambda _: None)
    with pytest.raises(SummaryError, match="empty"):
        write_summary(1, complete=FakeLLM(" "), log=lambda _: None)
    assert not config.SUMMARIES_FILE.exists()


def test_entry_outside_animes_md_is_an_error(files: Path) -> None:
    with pytest.raises(SummaryError, match="not listed"):
        write_summary(99, complete=FakeLLM("Text."), log=lambda _: None)


# --- API ---


def anime(mal_id: int) -> AnimeEntry:
    return AnimeEntry(
        mal_id=mal_id,
        title=f"Anime {mal_id}",
        type="TV",
        episodes=12,
        status="FINISHED",
        season="FALL",
        year=2006,
        picture=None,
        thumbnail=None,
        duration_seconds=1400,
    )


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    entries = {1: anime(1), 2: anime(2)}
    summaries = {1: "Prove it."}
    monkeypatch.setattr(api, "read_franchises", lambda: {"Show": [1, 2]})
    app = FastAPI()
    app.include_router(api.router)
    app.state.resolver = SimpleNamespace(entries=entries)
    app.state.summaries = summaries
    app.state.franchises = api._load_franchises(entries, summaries)
    return TestClient(app)


def test_entry_details_include_the_summary(client: TestClient) -> None:
    (franchise,) = client.get("/api/franchises").json()
    assert [(e["mal_id"], e["summary"]) for e in franchise["entries"]] == [(1, "Prove it."), (2, None)]

    assert client.get("/api/entries/1").json()["summary"] == "Prove it."
    assert client.get("/api/entries/2").json()["summary"] is None
    assert client.get("/api/entries/9").status_code == 404
