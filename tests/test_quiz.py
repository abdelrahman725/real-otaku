"""Tests for the quiz (docs/quiz.md): the question files, picking a quiz, generate, publish, the API, and the
LLM call. No test calls a real LLM: a stand-in returns fixed answers, chosen by the schema it is given."""

import json
import subprocess
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from real_otaku import api, config
from real_otaku.quiz import generate as gen
from real_otaku.quiz import llm
from real_otaku.quiz.publish import publish
from real_otaku.quiz.questions import (
    LiveQuestion,
    QuestionFileError,
    draft_path,
    live_path,
    load_draft,
    load_live,
    pick_quiz,
)


def question(text: str = "Why?", correct: tuple[int, ...] = (0,), **extra) -> dict:
    choices = [{"text": f"{text} choice {i}", "correct": i in correct} for i in range(4)]
    return {"text": text, "choices": choices, "explanation": f"{text} because.", **extra}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Question files and KB notes in a temporary folder."""
    monkeypatch.setattr(config, "QUESTIONS_DIR", tmp_path / "questions")
    monkeypatch.setattr(config, "DRAFTS_DIR", tmp_path / "questions" / "drafts")
    monkeypatch.setattr(config, "KB_DIR", tmp_path / "kb")
    notes = tmp_path / "kb" / "show" / "notes" / "1.md"
    notes.parent.mkdir(parents=True)
    notes.write_text(
        "# Show (MAL 1)\n\n## Episode 1 — Start\n- The hero finds a notebook.\n", encoding="utf-8"
    )
    monkeypatch.setattr(gen, "earlier_entries", lambda mal_id: [])
    monkeypatch.setattr(gen, "entry_label", lambda mal_id: f"Show (MAL {mal_id})")
    return tmp_path


class FakeLLM:
    """Stands in for llm.complete: answers by the schema's top-level field, and records every call."""

    def __init__(self, **answers):
        self.answers = answers  # questions=..., answers=..., texts=... (a value, or a function of the input)
        self.calls: list[dict] = []

    def __call__(self, system_prompt, user_input, schema, *, model, effort):
        self.calls.append({"prompt": system_prompt, "input": user_input, "model": model, "effort": effort})
        (key,) = schema["properties"]
        answer = self.answers[key]
        if isinstance(answer, Exception):
            raise answer
        return {key: answer(user_input) if callable(answer) else answer}


def echo_texts(user_input: str) -> list[dict]:
    return json.loads(user_input)


# --- question files ---


def test_check_rejects_bad_questions(dirs: Path) -> None:
    write_json(draft_path(1), {"questions": [question("Fine"), question("None right", correct=())]})
    with pytest.raises(QuestionFileError, match=r"question 2: .*no choice is marked correct"):
        load_draft(draft_path(1))

    same = question("Same")
    same["choices"][1]["text"] = same["choices"][0]["text"].upper()
    write_json(draft_path(1), {"questions": [same]})
    with pytest.raises(QuestionFileError, match="two choices have the same text"):
        load_draft(draft_path(1))

    three = question("Three")
    three["choices"].pop()
    write_json(draft_path(1), {"questions": [three]})
    with pytest.raises(QuestionFileError, match="needs 4 choices, has 3"):
        load_draft(draft_path(1))


def test_live_file_ids_are_checked(dirs: Path) -> None:
    write_json(live_path(1), {"next_id": 2, "questions": [question(id=0), question("B", id=0)]})
    with pytest.raises(QuestionFileError, match="id 0 is used twice"):
        load_live(live_path(1))

    write_json(live_path(1), {"next_id": 2, "questions": [question(id=5)]})
    with pytest.raises(QuestionFileError, match=r"id 5 is not below next_id \(2\)"):
        load_live(live_path(1))

    write_json(live_path(1), {"next_id": 1, "questions": [question(id=0, ok=True)]})
    with pytest.raises(QuestionFileError, match=r"question 1 \(id 0\): ok"):
        load_live(live_path(1))  # draft-only fields don't belong in a live file

    assert load_live(live_path(2)).questions == []  # no file yet: no questions


def test_pick_quiz_is_always_full_and_never_repeats() -> None:
    pool = [LiveQuestion(id=i, **question(f"Q{i}")) for i in (0, 1, 2, 4, 5, 6, 7, 8, 9)]  # 3 was deleted

    def picked(start: int) -> tuple[list[int], str | None]:
        questions, reason = pick_quiz(pool, start)
        return [q.id for q in questions], reason

    assert picked(0) == ([0, 1, 2, 4, 5], None)
    assert picked(3) == ([4, 5, 6, 7, 8], None)  # a deleted id is skipped
    assert picked(6) == ([], "finished")  # 4 unseen left: they wait for more questions
    assert picked(10) == ([], "finished")  # past the end
    assert pick_quiz(pool[:4], 0) == ([], "not_available")  # fewer than 5 in all
    assert pick_quiz([], 0) == ([], "not_available")


# --- generate ---


def in_turn(*answers):
    """One answer per call, in order: for a FakeLLM asked the same thing several times."""
    remaining = iter(answers)
    return lambda user_input: next(remaining)


def reviewed(number: int, correct: list[str], problems: str = "", kind: str = "none") -> dict:
    return {"question": number, "correct": correct, "problems": problems, "problem_kind": kind}


def test_generate_replaces_rejected_questions_and_appends_to_the_draft(dirs: Path) -> None:
    write_json(draft_path(1), {"questions": [question("Old one", ok=True)]})
    write_json(live_path(1), {"next_id": 1, "questions": [question("Live one", id=0)]})
    first = [
        question("Agreed", correct=(0,)),
        question("Disputed", correct=(0, 2)),
        question("Wordy", correct=(1,)),
        question("Unfair", correct=(1,)),
        question("Broken", correct=()),
    ]
    second = [question("Replacement 1"), question("Replacement 2")]
    reviews = in_turn(
        [
            reviewed(1, ["A"]),
            reviewed(2, ["A"]),
            reviewed(3, ["B"], "The plural hints at several answers.", "wording"),
            reviewed(4, ["B"], "Choice C is partly true.", "content"),
        ],
        [reviewed(1, ["A"]), reviewed(2, ["A"])],
    )
    fake = FakeLLM(questions=in_turn(first, second), answers=reviews)

    result = gen.generate(1, count=4, complete=fake, log=lambda _: None)

    assert (result.added, result.flagged, result.draft_size) == (4, 1, 5)
    assert "no choice is marked correct" in result.dropped[0]
    assert [reason.split(":")[0] for reason in result.rejected] == ["'Disputed'", "'Unfair'"]
    draft = load_draft(draft_path(1)).questions
    texts = [q.text for q in draft]
    assert texts == ["Old one", "Agreed", "Wordy", "Replacement 1", "Replacement 2"]  # added at the end
    assert draft[0].ok and not any(q.ok for q in draft[1:])
    assert draft[1].note is None
    assert draft[2].note == "The plural hints at several answers."  # wording only: kept, with a note
    saved = json.loads(draft_path(1).read_text(encoding="utf-8"))["questions"]
    assert [q["number"] for q in saved] == [1, 2, 3, 4, 5]
    assert list(saved[0])[:2] == ["number", "ok"]  # first, for people reading the file

    write_1, review_1, write_2, review_2 = fake.calls
    assert "The hero finds a notebook." in write_1["input"]  # the KB notes
    assert "Live one" in write_1["input"] and "Old one" in write_1["input"]  # existing questions
    assert "<rejected_questions>" not in write_1["input"]
    assert write_1["model"] == config.QUIZ_WRITE_MODEL
    assert "The hero finds a notebook." in review_1["input"]
    assert "Disputed choice 2" in review_1["input"] and "correct" not in review_1["input"].lower()
    assert "Write up to 2 new questions" in write_2["input"]
    assert "Agreed" in write_2["input"]  # this batch's kept questions count as existing
    rejected_block = write_2["input"].split("<rejected_questions>")[1]
    assert "Disputed" in rejected_block and "The reviewer chose A; marked correct: A, C." in rejected_block
    assert "Choice C is partly true." in rejected_block and "Wordy" not in rejected_block
    assert "Replacement 1" in review_2["input"] and "Agreed" not in review_2["input"]  # only the new ones


def test_replacement_rounds_are_capped(dirs: Path) -> None:
    unfair = [reviewed(1, ["B"])]  # always disagrees
    fake = FakeLLM(questions=[question("Again")], answers=lambda user_input: unfair)

    result = gen.generate(1, count=1, complete=fake, log=lambda _: None)

    assert result.added == 0 and len(result.rejected) == gen.MAX_ROUNDS
    assert len(fake.calls) == 2 * gen.MAX_ROUNDS
    assert not draft_path(1).exists()  # nothing to add, so the draft is left alone


def test_a_failed_review_keeps_the_questions(dirs: Path) -> None:
    fake = FakeLLM(questions=[question("Kept")], answers=llm.LLMError("timed out"))
    gen.generate(1, count=1, complete=fake, log=lambda _: None)
    (kept,) = load_draft(draft_path(1)).questions
    assert kept.note == "Not reviewed: the review failed (timed out)."


def test_generate_stops_before_any_llm_call_on_a_broken_draft(dirs: Path) -> None:
    draft_path(1).parent.mkdir(parents=True)
    draft_path(1).write_text("{ not json", encoding="utf-8")
    fake = FakeLLM()
    with pytest.raises(QuestionFileError, match="not valid JSON"):
        gen.generate(1, complete=fake, log=lambda _: None)
    assert fake.calls == []


# --- publish ---


def test_publish_moves_only_ok_questions_with_new_ids(dirs: Path) -> None:
    write_json(live_path(1), {"next_id": 5, "questions": [question("Live", id=3)]})  # id 4 was deleted
    draft = [question("A", ok=True, note="x"), question("Waiting", number=7), question("B", ok=True)]
    write_json(draft_path(1), {"questions": draft})
    result = publish(1, complete=FakeLLM(texts=echo_texts))

    assert result.published == [5, 6]  # from next_id: deleted id 4 is never reused
    live = load_live(live_path(1))
    assert live.next_id == 7
    assert [(q.id, q.text) for q in live.questions] == [(3, "Live"), (5, "A"), (6, "B")]
    assert [q.text for q in load_draft(draft_path(1)).questions] == ["Waiting"]
    saved_draft = json.loads(draft_path(1).read_text(encoding="utf-8"))
    assert saved_draft["questions"][0]["number"] == 1  # renumbered from its position
    saved = json.loads(live_path(1).read_text(encoding="utf-8"))
    assert list(saved["questions"][1]) == ["id", "text", "choices", "explanation"]  # no ok / note


def test_proofreading_applies_fixes_but_never_empties_a_text(dirs: Path) -> None:
    write_json(draft_path(1), {"questions": [question("Why does Light hide teh notebook?", ok=True)]})

    def proofread(user_input: str) -> list[dict]:
        texts = json.loads(user_input)
        for item in texts:
            if item["id"] == "0.text":
                item["text"] = item["text"].replace("teh", "the")
            if item["id"] == "0.explanation":
                item["text"] = "  "

        return texts

    fake = FakeLLM(texts=proofread)
    result = publish(1, complete=fake)

    (live,) = load_live(live_path(1)).questions
    assert live.text == "Why does Light hide the notebook?"
    assert live.explanation == "Why does Light hide teh notebook? because."  # an empty fix is ignored
    assert result.fixed == 1
    assert [c.correct for c in live.choices] == [True, False, False, False]
    assert fake.calls[0]["model"] == config.QUIZ_PROOFREAD_MODEL
    assert "correct" not in fake.calls[0]["input"]  # the proofreader never sees the answers


def test_publish_changes_nothing_if_proofreading_fails(dirs: Path) -> None:
    write_json(draft_path(1), {"questions": [question("A", ok=True)]})
    with pytest.raises(llm.LLMError):
        publish(1, complete=FakeLLM(texts=llm.LLMError("no answer")))
    assert not live_path(1).exists()
    assert load_draft(draft_path(1)).questions[0].ok


def test_publish_with_nothing_approved_calls_no_llm(dirs: Path) -> None:
    write_json(draft_path(1), {"questions": [question("Waiting")]})
    fake = FakeLLM()
    assert publish(1, complete=fake).published == []
    assert fake.calls == []


# --- API ---


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(api.router)
    app.state.quiz_pools = {1: [LiveQuestion(id=i, **question(f"Q{i}", correct=(0, 2))) for i in range(7)]}
    return TestClient(app)


def test_quiz_has_no_answers(client: TestClient) -> None:
    response = client.get("/api/entries/1/quiz", params={"start": 1})
    assert response.status_code == 200
    questions = response.json()["questions"]
    assert [q["id"] for q in questions] == [1, 2, 3, 4, 5]
    assert questions[0] == {"id": 1, "text": "Q1", "choices": [f"Q1 choice {i}" for i in range(4)]}
    assert response.json()["reason"] is None
    assert client.get("/api/entries/1/quiz", params={"start": 5}).json() == {
        "questions": [],
        "reason": "finished",
    }
    assert client.get("/api/entries/99/quiz").json() == {"questions": [], "reason": "not_available"}


def test_answers_are_fetched_in_the_order_asked(client: TestClient) -> None:
    response = client.get("/api/entries/1/quiz/answers", params={"ids": [3, 1]})
    assert response.status_code == 200
    assert response.json() == [
        {"id": 3, "correct": [0, 2], "explanation": "Q3 because."},
        {"id": 1, "correct": [0, 2], "explanation": "Q1 because."},
    ]
    assert client.get("/api/entries/1/quiz/answers", params={"ids": [1, 99]}).status_code == 404
    assert client.get("/api/entries/1/quiz/answers").status_code == 422
    assert client.get("/api/entries/1/quiz/answers", params={"ids": list(range(6))}).status_code == 422


# --- LLM ---


def test_complete_runs_claude_code_with_our_prompt_and_no_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    seen = {}

    def run(command, *, input, cwd, **kwargs):
        seen.update(
            command=command, input=input, prompt=Path(command[command.index("--system-prompt-file") + 1])
        )
        seen["prompt_text"] = seen["prompt"].read_text(encoding="utf-8")
        seen["cwd"] = cwd
        output = {"type": "result", "subtype": "success", "is_error": False, "structured_output": {"x": 1}}
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(output), stderr="")

    monkeypatch.setattr(subprocess, "run", run)
    answer = llm.complete("Be strict.", "the data", {"type": "object"}, model="some-model", effort="low")

    assert answer == {"x": 1}
    command = seen["command"]
    assert command[:2] == ["claude", "-p"]
    assert command[command.index("--tools") + 1] == ""  # no tools: it sees only what we send
    assert command[command.index("--model") + 1] == "some-model"
    assert seen["prompt_text"] == "Be strict." and seen["input"] == "the data"
    assert not Path(seen["cwd"]).is_relative_to(config.PROJECT_ROOT)  # loads no project instructions


def test_complete_reports_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    def fails(command, **kwargs):
        output = {
            "type": "result",
            "subtype": "error_during_execution",
            "is_error": True,
            "result": "overloaded",
        }
        return subprocess.CompletedProcess(command, 1, stdout=json.dumps(output), stderr="")

    monkeypatch.setattr(subprocess, "run", fails)
    with pytest.raises(llm.LLMError, match="overloaded"):
        llm.complete("p", "i", {}, model="m", effort="low")
