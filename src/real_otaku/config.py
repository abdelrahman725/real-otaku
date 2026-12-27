"""Paths and settings. Everything can be overridden with environment variables."""

import os
from pathlib import Path

# The project folder is two levels above this package. Not while Vercel builds: the package is then installed
# elsewhere, so use the folder the build runs in, which is the project's (docs/deployment.md P8).
_SOURCE_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = _SOURCE_ROOT if (_SOURCE_ROOT / "web").is_dir() else Path.cwd()

# Our local anime database and the release it came from: rebuilt by `real-otaku-import` (anime_entries.py).
ANIME_ENTRIES_FILE = PROJECT_ROOT / "anime_entries.json"
ANIME_RELEASE_FILE = PROJECT_ROOT / "anime-release.json"
WEB_DIR = PROJECT_ROOT / "web"
ANIMES_FILE = PROJECT_ROOT / "docs" / "animes.md"  # the anime in scope (R6a): only these are imported
# The knowledge base, and only it: kb/<franchise>/{scope.json, raw/, clean/, notes/, report.md}
KB_DIR = Path(os.environ.get("REAL_OTAKU_KB_DIR", PROJECT_ROOT / "kb"))

# What players are served (questions, entry summaries): hand-edited, so it is kept apart from the
# knowledge-base build output in kb/ (docs/quiz.md Q18). The drafts under questions/ are not served.
CONTENT_DIR = PROJECT_ROOT / "content"

# Quiz questions (docs/quiz.md Q18).
QUESTIONS_DIR = Path(os.environ.get("REAL_OTAKU_QUESTIONS_DIR", CONTENT_DIR / "questions"))  # live: served
DRAFTS_DIR = QUESTIONS_DIR / "drafts"  # generated or hand-written, waiting for approval ("ok": true)

# The LLM of each quiz step (docs/quiz.md Q17): a model name and an effort level (how hard it thinks).
QUIZ_WRITE_MODEL = os.environ.get("REAL_OTAKU_QUIZ_WRITE_MODEL", "claude-opus-5-6")
QUIZ_WRITE_EFFORT = os.environ.get("REAL_OTAKU_QUIZ_WRITE_EFFORT", "xhigh")
QUIZ_REVIEW_MODEL = os.environ.get("REAL_OTAKU_QUIZ_REVIEW_MODEL", "claude-opus-5-6")
QUIZ_REVIEW_EFFORT = os.environ.get("REAL_OTAKU_QUIZ_REVIEW_EFFORT", "xhigh")
QUIZ_PROOFREAD_MODEL = os.environ.get("REAL_OTAKU_QUIZ_PROOFREAD_MODEL", "claude-sonnet-5-5")
QUIZ_PROOFREAD_EFFORT = os.environ.get("REAL_OTAKU_QUIZ_PROOFREAD_EFFORT", "low")

# Entry summaries (docs/knowledge_base.md Section 8).
SUMMARIES_FILE = Path(os.environ.get("REAL_OTAKU_SUMMARIES_FILE", CONTENT_DIR / "summaries.json"))
SUMMARY_MODEL = os.environ.get("REAL_OTAKU_SUMMARY_MODEL", "claude-opus-5-6")
SUMMARY_EFFORT = os.environ.get("REAL_OTAKU_SUMMARY_EFFORT", "high")

# Source of the anime database (R6): community continuation of anime-offline-database, released weekly.
SOURCE_REPO = "cedya77/anime-offline-database"
RELEASE_FILE = "anime-offline-database-minified.json.zst"
RELEASE_URL = os.environ.get(
    "REAL_OTAKU_RELEASE_URL",
    f"https://github.com/{SOURCE_REPO}/releases/latest/download/{RELEASE_FILE}",
)

HOST = os.environ.get("REAL_OTAKU_HOST", "127.0.0.1")
PORT = int(os.environ.get("REAL_OTAKU_PORT", "8000"))
