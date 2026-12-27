"""complete(): the only code that knows which LLM runs (docs/quiz.md Q17).

Every LLM step of the quiz (write, review, proofread) calls it with a system prompt (the instructions, from
prompts/), the user input (the data: KB notes, questions) and a JSON schema the answer must match.

Today it runs Claude Code in headless mode (`claude -p`), on the developer's Claude plan:
- `--system-prompt-file` replaces Claude Code's own system prompt with ours,
- `--tools ""` gives it no tools: it can't read files or browse, so it sees only what we send,
- it runs in an empty temporary folder, so it loads no project instructions (CLAUDE.md) or memory,
- `--json-schema` makes it answer in JSON that matches the schema.
So the model gets the same thing an API call would send it. To switch to another LLM called through its API,
replace the body of complete(); its callers don't change.
"""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

TIMEOUT_SECONDS = 30 * 60  # writing 10 questions from a ~40K-token KB can take several minutes


class LLMError(RuntimeError):
    """The LLM call failed or gave no usable answer."""


def complete(system_prompt: str, user_input: str, schema: dict, *, model: str, effort: str) -> dict:
    """The LLM's answer to `user_input`, following `system_prompt`, as JSON matching `schema`.
    It is checked against the schema here only loosely: the caller validates it with its own models."""
    with tempfile.TemporaryDirectory(prefix="real-otaku-llm-") as workdir:
        prompt_file = Path(workdir) / "system-prompt.md"
        prompt_file.write_text(system_prompt, encoding="utf-8")
        command = [
            "claude",
            "-p",
            "--model", model,
            "--effort", effort,
            "--tools", "",
            "--no-session-persistence",
            "--system-prompt-file", str(prompt_file),
            "--json-schema", json.dumps(schema),
            "--output-format", "json",
        ]  # fmt: skip

        try:
            done = subprocess.run(
                command,
                input=user_input,
                capture_output=True,
                text=True,
                cwd=workdir,
                timeout=TIMEOUT_SECONDS,
            )
        except FileNotFoundError:
            raise LLMError("Claude Code (`claude`) is not installed or not on PATH") from None
        except subprocess.TimeoutExpired:
            raise LLMError(f"no answer after {TIMEOUT_SECONDS // 60} minutes") from None

    try:
        result = json.loads(done.stdout)
    except json.JSONDecodeError:
        detail = (done.stderr or done.stdout).strip()[-500:]
        raise LLMError(f"Claude Code failed (exit {done.returncode}): {detail}") from None

    if done.returncode != 0 or result.get("is_error") or result.get("subtype") != "success":
        detail = str(result.get("result") or result.get("subtype") or done.stderr).strip()[-500:]
        raise LLMError(f"Claude Code failed (exit {done.returncode}): {detail}")

    answer = result.get("structured_output")
    if not isinstance(answer, dict):
        raise LLMError("Claude Code returned no JSON answer")
    return answer
