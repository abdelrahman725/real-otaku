"""Step 1, Fetch (KB spec, Sections 4 and 8): download every page listed in a franchise's scope.json.

    kb/<franchise>/scope.json --fetch--> kb/<franchise>/raw/<source>/<page>.json

Each cached file keeps the API URL, params, HTTP status, fetch time and the page's own response object
(wikitext + revid). Reruns only fetch what is missing, unless `--refresh` is given.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from real_otaku.kb_pipeline.mediawiki import BATCH_SIZE, FetchError, MediaWikiClient, cache_path

SITEINFO_FILE = "_siteinfo.json"  # the wiki's name, URL pattern and license


def load_scope(franchise_dir: Path) -> dict[str, Any]:
    return json.loads((franchise_dir / "scope.json").read_text(encoding="utf-8"))


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")


def fetch_franchise(franchise_dir: Path, refresh: bool = False) -> dict[str, Any]:
    """Fetch all scoped pages; returns counts for the report. Raises FetchBlocked to stop the run."""
    scope = load_scope(franchise_dir)
    client = MediaWikiClient()
    stats: dict[str, Any] = {"fetched": 0, "cached": 0, "missing": [], "failed": []}
    for source, config in scope["sources"].items():
        raw_dir = franchise_dir / "raw" / source
        siteinfo = raw_dir / SITEINFO_FILE
        if refresh or not siteinfo.exists():
            params = {"action": "query", "meta": "siteinfo", "siprop": "general|rightsinfo"}
            write_json(siteinfo, client.get(config["api"], params))
            rights = json.loads(siteinfo.read_text())["response"]["query"]["rightsinfo"]
            print(f"{source}: license {rights.get('text')}")

        titles = list(dict.fromkeys(t for group in config["pages"].values() for t in group))
        todo = [t for t in titles if refresh or not cache_path(raw_dir, t).exists()]
        stats["cached"] += len(titles) - len(todo)
        for start in range(0, len(todo), BATCH_SIZE):
            batch = todo[start : start + BATCH_SIZE]
            try:
                records = client.fetch_pages(config["api"], batch)
            except FetchError as error:
                print(f"{source}: batch of {len(batch)} failed: {error}")
                stats["failed"] += [f"{source}:{t}" for t in batch]
                continue

            for title, record in records.items():
                if record["page"].get("missing"):
                    stats["missing"].append(f"{source}:{title}")
                write_json(cache_path(raw_dir, title), record)
                stats["fetched"] += 1

            print(f"{source}: {min(start + BATCH_SIZE, len(todo))}/{len(todo)} pages fetched")

    return stats
