"""Command line for the KB scripts:

uv run real-otaku-kb fetch|extract|assemble <franchise>
uv run real-otaku-kb summary <mal_id> [--replace] [--show-input]

<franchise> is the folder name under kb/ that holds the franchise's scope.json (e.g. death-note).
Fetch needs REAL_OTAKU_CONTACT (the contact sent in the User-Agent).
"""

from __future__ import annotations

import argparse
import sys

from real_otaku import config
from real_otaku.kb_pipeline.extract import ExtractError, extract_franchise
from real_otaku.kb_pipeline.fetch import fetch_franchise, load_scope
from real_otaku.kb_pipeline.mediawiki import FetchBlocked
from real_otaku.kb_pipeline.notes import assemble_entry
from real_otaku.kb_pipeline.summaries import SummaryError, show_input, write_summary
from real_otaku.quiz.generate import GenerateError
from real_otaku.quiz.llm import LLMError


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="real-otaku-kb", description="Knowledge base scripts (fetch, extract, assemble, summary)."
    )
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="download the pages listed in scope.json into raw/")
    fetch.add_argument("franchise")
    fetch.add_argument("--refresh", action="store_true", help="re-download pages that are already cached")
    extract = commands.add_parser("extract", help="turn raw/ into cleaned, tagged sections in clean/")
    extract.add_argument("franchise")
    assemble = commands.add_parser("assemble", help="join notes/parts/ into notes/<mal_id>.md")
    assemble.add_argument("franchise")
    summarize = commands.add_parser("summary", help="write an entry's summary into summaries.json")
    summarize.add_argument("mal_id", type=int)
    summarize.add_argument("--replace", action="store_true", help="rewrite a summary the entry already has")
    summarize.add_argument("--show-input", action="store_true", help="print the LLM's input, calling no LLM")
    args = parser.parse_args()

    try:
        if args.command == "summary":
            if args.show_input:
                print(show_input(args.mal_id))
                return

            written = write_summary(args.mal_id, replace=args.replace)
            words = len(written.summary.split())
            print(f"Saved the summary ({words} words) to {config.SUMMARIES_FILE}:\n\n{written.summary}")
            print("\nRead it and edit it in place if needed; restart the server to serve it.")
            return

        franchise_dir = config.KB_DIR / args.franchise
        if args.command == "fetch":
            stats = fetch_franchise(franchise_dir, refresh=args.refresh)
            print(f"fetched {stats['fetched']}, already cached {stats['cached']}")
            for key in ("missing", "failed"):
                if stats[key]:
                    print(f"{key} ({len(stats[key])}): {', '.join(stats[key])}")
        elif args.command == "assemble":
            for entry in load_scope(franchise_dir)["entries"]:
                result = assemble_entry(franchise_dir, entry)
                bullets, gaps, tokens = result["bullets"], result["gaps"], result["approx_tokens"]
                print(f"MAL {entry['mal_id']}: {bullets} bullets, {gaps} gaps, ~{tokens:,} tokens")
                missing, repeated = result["missing_episodes"], result["repeated_episodes"]
                print(f"  missing episodes {missing}, repeated episodes {repeated}")
                if unanchored := result["unanchored"]:
                    print(f"  no episode source ({len(unanchored)}): {', '.join(unanchored)}")
        else:
            summary = extract_franchise(franchise_dir)
            print(
                f"sections used {summary['sections_used']}, "
                f"~{summary['approx_tokens_used']:,} tokens of cleaned text"
            )
            for why, dropped in summary["dropped"].items():
                print(f"dropped, not shown to be anime: {dropped['count']} {why}")

            accepted = sum(t["accepted"] for t in summary["transcripts"])
            unlabelled = sum(len(t["unlabelled_dropped"]) for t in summary["transcripts"])
            print(
                f"transcripts accepted {accepted}/{len(summary['transcripts'])}, "
                f"{unlabelled} unlabelled lines dropped"
            )

            if summary["episodes_without_text"]:
                print(f"episodes without text: {summary['episodes_without_text']}")
            print(f"details: {franchise_dir / 'clean' / 'summary.json'}")
    except (FetchBlocked, ExtractError, SummaryError, GenerateError, LLMError) as error:
        sys.exit(f"stopped: {error}")


if __name__ == "__main__":
    main()
