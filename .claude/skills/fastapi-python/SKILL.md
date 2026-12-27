---
name: fastapi-python
description: Python and FastAPI conventions for the Real Otaku codebase (Python 3.14, FastAPI, Pydantic v2, uv, ruff, pytest). Use whenever writing, editing, refactoring or reviewing any Python in src/ or tests/ - API endpoints and their Pydantic models, the Resolver, the KB and quiz pipelines, CLIs and tests - including code layout such as blank lines between steps.
paths:
  - "src/**/*.py"
  - "tests/**/*.py"
---

# Python and FastAPI in Real Otaku

How Python is written in this repo. The design, and the reason behind each choice, lives in `docs/`; this file is about the code. Where common FastAPI advice and a project decision differ, the project wins, and the reason is given.

## Stack and tooling

- **Python 3.14**: modern syntax only: `X | None`, `list[int]`, PEP 695 generics (`def f[Q: Question](...)`).
- **Libraries**: FastAPI, Pydantic v2, httpx (KB fetch), rapidfuzz (Resolver), mwparserfromhell (wikitext). Add a dependency (`uv add <pkg>`) only when the standard library and these can't do the job.
- **Storage**: JSON files, no database engine. The anime database (`anime_entries.json`) is read into memory once at startup (`docs/resolver.md` D2-D3); quiz questions (`docs/quiz.md` Q18) are hand-edited JSON files. So no SQLite, ORM, async database drivers or Redis.
- **Commands**: run the first three before calling a change done.

  ```bash
  uv run ruff format src tests
  uv run ruff check src tests          # rules in pyproject.toml, FastAPI's FAST rules included
  uv run pytest
  uv run real-otaku-serve --reload    # dev server: main() in api.py runs uvicorn
  ```

  The server starts through `real-otaku-serve` (`[project.scripts]`, README), not the `fastapi dev` CLI.

## Writing Python

### Principles

- Simple and explicit over clever. No abstraction for a single use; reuse what exists first: one module owns each job (`quiz/questions.py` the question files, `quiz/llm.py` the LLM call, `kb_pipeline/mediawiki.py` HTTP, `anime_entries.py` the anime database).
- Plain functions by default. A class only when it holds state across calls (`Resolver`, `MediaWikiClient`, `Extractor`).
- **Pydantic at the boundaries, dataclasses inside.** Pydantic models for what must be validated: API requests and responses, files people edit by hand, LLM answers. Dataclasses for internal values. Raw dicts only for JSON passed through as is (cached MediaWiki records, JSON Schemas, `summary.json`).
- Type hints on every function signature in `src/`, parameters and return.
- Names say what a value is; booleans read as yes/no (`aired`, `has_id`, `is_direction`). Modules and functions in `snake_case`; module-private helpers start with `_`. Never rename a field that is a contract: API JSON keys, question-file keys such as `ok`.
- Comments and docstrings explain *why*, citing the decision ID they implement (`# never reused (docs/quiz.md Q15)`); the code itself says *what*.

### Control flow and errors

- **Guard clauses first**: handle edge cases and bad input at the top with an early `return`, `raise` or `continue`, and put the happy path last, unindented. No `else` after a branch that returns or raises.
- Raise a specific exception class (`QuestionFileError`, `LLMError`, `GenerateError`, `FetchBlocked`, `ExtractError`) whose message names what is wrong and where: the file, the question, the host. Use `raise ... from None` when the original traceback adds nothing for the reader.
- A CLI catches those exceptions once, in `main()`, and ends with `sys.exit(f"stopped: {error}")`.
- Read and check every input before a slow or irreversible step (an LLM call, a write), so a broken file stops the run before it costs anything. Write files atomically: to a temporary file, then `os.replace`.

### Vertical spacing: blank lines separate steps

Read a function as paragraphs: each paragraph is one step (load, check, compute, save, return), and a blank line marks where the next step starts. PEP 8: "use blank lines in functions, sparingly, to indicate logical sections". `ruff format` only removes extra blank lines and never adds one, so this is on us.

1. **A block closes a step.** After a `for`, `while`, `if`, `with`, `try` or `match` block holding more than one statement, leave one blank line before the next statement at the same level, a final `return` included. Never before what continues the block (`elif`, `else`, `except`, `finally`).
2. **Guards are a step.** After the guard clauses that open a function or loop body, leave one blank line before the main work.
3. **A new job starts a paragraph** in straight-line code too: build the input / call the LLM / check its answer.

Not everywhere: blank lines that split one step make code harder to read, not easier.

4. **A short body is one step**: a function or block body of five lines or fewer has no blank lines.
5. **Keep together** consecutive guards (plus the `return` that follows them as the default answer), the lines that set up a block (the accumulator it fills, the value it tests), and a one-statement block with the lines doing the same job, such as an `if` that adjusts a value the next line uses.
6. Never two blank lines in a row inside a function, and none right after a `def` line or a block header.

Before, one jammed loop that does two things, with its `return` stuck to it:

```python
for n, question in enumerate(questions):
    fixed = question.model_copy(deep=True)
    fixed.text = final[f"{n}.text"]
    for c, choice in enumerate(fixed.choices):
        choice.text = final[f"{n}.choice.{c}"]
    fixed.explanation = final[f"{n}.explanation"]
    try:  # a fix must not break the check (e.g. make two choices the same)
        result.questions.append(content(fixed))
    except ValidationError:
        result.questions.append(question)
return result
```

After: apply the fixes, then keep them only if they pass the check; then the result. The inner one-statement loop stays inside its step (rule 5):

```python
for n, question in enumerate(questions):
    fixed = question.model_copy(deep=True)
    fixed.text = final[f"{n}.text"]
    for c, choice in enumerate(fixed.choices):
        choice.text = final[f"{n}.choice.{c}"]
    fixed.explanation = final[f"{n}.explanation"]

    try:  # a fix must not break the check (e.g. make two choices the same)
        result.questions.append(content(fixed))
    except ValidationError:
        result.questions.append(question)

return result
```

### Line layout

Lines are at most 110 characters (`pyproject.toml`), and `ruff format` decides where they break. When it breaks a statement awkwardly, change the code, not the formatter: move a trailing comment to its own line above, or split the statement. `# fmt: skip` only where a hand layout is clearly clearer (the flag / value pairs of the `claude` command in `quiz/llm.py`).

## FastAPI

### Layout

- Every endpoint is in `api.py`, on one `APIRouter(prefix="/api")`; their request and response models are in `schemas.py`. Router settings (prefix, tags) go on `APIRouter(...)`, not on `include_router()`.
- One function per HTTP operation: no `@app.api_route(methods=[...])` that branches on the method.
- The static site (`web/`) is mounted last, so the `/api` routes take precedence.

### Startup state, not per-request work

Everything the server serves is loaded once, in the `lifespan` context manager (not the deprecated `@app.on_event`), into `app.state`: the Resolver's index, franchises, live quiz questions. Loading checks the data, so a mistake in a hand-edited file stops the server with a clear message (`docs/quiz.md` Q19). A request never reads the database or a file.

Endpoints receive that state through a small getter dependency with an `Annotated` alias. That is also what makes the API testable: a test builds a bare `FastAPI()`, includes the router and sets `app.state` itself (`tests/test_quiz.py`).

```python
def get_quiz_pools(request: Request) -> dict[int, list[LiveQuestion]]:
    return request.app.state.quiz_pools


QuizPoolsDep = Annotated[dict[int, list[LiveQuestion]], Depends(get_quiz_pools)]
MalId = Annotated[int, Path(ge=1, description="MyAnimeList id")]


@router.get("/entries/{mal_id}/quiz", tags=["quiz"])
def quiz(pools: QuizPoolsDep, mal_id: MalId, start: Annotated[int, Query(ge=0)] = 0) -> Quiz: ...
```

A dependency is a plain function that returns the object; never a class used as its own dependency (`Annotated[Paginator, Depends()]`).

### Parameters: `Annotated`, no Ellipsis

Declare every parameter and dependency with `Annotated`, and give a reused one a type alias (`MalId`, `ResolverDep`). The signature then keeps its real types and works outside FastAPI too. Required values need no `...`:

```python
q: Annotated[str, Query(min_length=1, max_length=100)]   # do this
q: str = Query(..., min_length=1, max_length=100)         # not this
price: float = Field(gt=0)                                # not Field(..., gt=0)
```

### Responses

- Every endpoint declares its return type. FastAPI validates, filters and serialises the response through it (Pydantic, in Rust), so it defines exactly what leaves the server. Build response models explicitly from internal objects, so nothing private leaks: the quiz endpoint returns `QuizQuestion`, which has no `correct` field, and the answers are fetched only after the player submits (`docs/quiz.md` Q22).
- Use `response_model=` on the decorator only when the function returns something other than the declared shape.
- No `ORJSONResponse` or `UJSONResponse`: they are deprecated, and the declared return type is already the fast path.
- No Pydantic `RootModel`: annotate the type directly, e.g. `ids: Annotated[list[int], Query(min_length=1, max_length=5)]`.
- Expected errors: `raise HTTPException(status_code=404, detail=...)`, with a detail that names what was not found.

### `def` or `async def`

- Path operations and dependencies are plain `def` by default. FastAPI runs them in a thread pool, so blocking work never stalls the event loop. This project's endpoints are CPU-bound (in-memory search): as `async def` they would run on the event loop itself and hold up every other request (`docs/resolver.md` V14).
- `async def` only when everything slow inside it is awaited (an async client), with no blocking call anywhere inside.
- The offline pipelines (anime import, KB fetch and extract, quiz generate and publish) are synchronous scripts on purpose: KB requests must be strictly sequential to be polite to servers (`docs/knowledge_base.md` Section 4), and the LLM runs as a subprocess. Don't convert them to async.

## Tests

- No test calls a real LLM or the network: use stand-ins (`FakeLLM` in `tests/test_quiz.py`) and point `config` paths at `tmp_path` with `monkeypatch`.
- API tests use `TestClient` on a bare app with hand-set `app.state` (see Startup state).
