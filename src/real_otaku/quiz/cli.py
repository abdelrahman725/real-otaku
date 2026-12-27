"""Command line for the quiz questions (docs/quiz.md):

uv run real-otaku-quiz generate <mal_id> [--count 10]   write, check, review new questions -> draft
uv run real-otaku-quiz publish <mal_id>                 proofread the "ok": true questions -> live
uv run real-otaku-quiz show-input <mal_id>              print the writer's input, calling no LLM
"""

from __future__ import annotations

import argparse
import sys

from real_otaku.quiz.generate import QUESTIONS_PER_CALL, GenerateError, generate, show_input
from real_otaku.quiz.llm import LLMError
from real_otaku.quiz.publish import publish
from real_otaku.quiz.questions import QuestionFileError, live_path


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="real-otaku-quiz", description="Generate and publish quiz questions."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    gen = commands.add_parser("generate", help="write, check and review new questions; add them to the draft")
    gen.add_argument("mal_id", type=int)
    gen.add_argument(
        "--count", type=int, default=QUESTIONS_PER_CALL, help="questions to ask for (default 10)"
    )
    pub = commands.add_parser(
        "publish", help='proofread the draft\'s "ok": true questions and make them live'
    )
    pub.add_argument("mal_id", type=int)
    show = commands.add_parser("show-input", help="print the writer's input (KB notes, existing questions)")
    show.add_argument("mal_id", type=int)
    args = parser.parse_args()

    try:
        if args.command == "generate":
            result = generate(args.mal_id, count=args.count)
            print(f"Added {result.added} of {args.count} questions to {result.draft}", end=" ")
            print(f"({result.draft_size} in the draft now).")
            if result.flagged:
                print(f'{result.flagged} have a reviewer\'s "note": check those first.')
            for reason in result.dropped:
                print(f"Dropped by the check: {reason}")
            for reason in result.rejected:
                print(f"Rejected by the reviewer: {reason}")
            print('Approve a question by setting "ok": true, then run publish.')
        elif args.command == "publish":
            result = publish(args.mal_id)
            if not result.published:
                print('Nothing to publish: no draft question is marked "ok": true.')
                return

            ids = ", ".join(map(str, result.published))
            print(f"Published {len(result.published)} questions (ids {ids}) to {live_path(args.mal_id)}.")
            print(f"Proofreading fixed {result.fixed} texts.")
            print(f"{result.remaining} questions stay in the draft.")
        else:
            print(show_input(args.mal_id))
    except (GenerateError, LLMError, QuestionFileError) as error:
        sys.exit(f"stopped: {error}")


if __name__ == "__main__":
    main()
