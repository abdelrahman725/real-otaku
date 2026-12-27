"""One MediaWiki Action API client, shared by Fandom, Wikipedia and Wikiquote (KB spec, Sections 3-4).

Polite by design: one request at a time, at least ~1 s between requests to the same host, a User-Agent with a
contact, `maxlag=5` on Wikipedia, and exponential backoff on 429/503/maxlag (honouring `Retry-After`),
giving up after 5 tries. Every raw response is cached on disk by the caller, so reruns don't hit the servers.
"""

from __future__ import annotations

import os
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

USER_AGENT_NAME = "RealOtakuKB/0.1"
MIN_INTERVAL_S = 1.1  # spec: "at least about 1 second" between requests to the same host
MAX_TRIES = 5
BATCH_SIZE = 50  # MediaWiki's limit of titles per action=query for normal clients


class FetchError(RuntimeError):
    """A request failed after all retries; the run logs it and goes on with the next batch."""


class FetchBlocked(RuntimeError):
    """The server refused us (e.g. 403 for the User-Agent); the whole run stops."""


def user_agent() -> str:
    contact = os.environ.get("REAL_OTAKU_CONTACT", "").strip()
    if not contact:
        raise FetchBlocked("Set REAL_OTAKU_CONTACT: the contact sent in the User-Agent (KB spec, Section 4).")
    return f"{USER_AGENT_NAME} (contact: {contact})"


def safe_name(title: str) -> str:
    """File name for a page title: 'Rebirth/Transcript' -> 'Rebirth_Transcript'."""
    return re.sub(r"[^\w.-]+", "_", title).strip("_")


class MediaWikiClient:
    def __init__(self) -> None:
        self.http = httpx.Client(headers={"User-Agent": user_agent()}, timeout=60, follow_redirects=True)
        self._last_request: dict[str, float] = {}  # host -> time.monotonic() of the last request

    def _wait_turn(self, host: str) -> None:
        """Sleep until at least MIN_INTERVAL_S has passed since the last request to this host."""
        waited = time.monotonic() - self._last_request.get(host, float("-inf"))
        if waited < MIN_INTERVAL_S:
            time.sleep(MIN_INTERVAL_S - waited)
        self._last_request[host] = time.monotonic()

    def get(self, api_url: str, params: dict[str, str]) -> dict[str, Any]:
        """One API call. Returns the raw record that gets cached: URL, params, status, time, response."""
        params = {**params, "format": "json", "formatversion": "2"}
        if "wikipedia.org" in api_url:
            params["maxlag"] = "5"

        host = httpx.URL(api_url).host
        problem = ""
        for attempt in range(1, MAX_TRIES + 1):
            self._wait_turn(host)
            retry_after = None
            try:
                response = self.http.get(api_url, params=params)
            except httpx.TransportError as error:
                problem = f"network error: {error}"
            else:
                if response.status_code == 403:
                    raise FetchBlocked(f"{host} answered 403 Forbidden (User-Agent or bot protection?)")

                data = response.json() if response.status_code == 200 else None
                maxlag = bool(data and data.get("error", {}).get("code") == "maxlag")
                if response.status_code in (429, 503) or maxlag:
                    problem = "maxlag" if maxlag else f"HTTP {response.status_code}"
                    retry_after = response.headers.get("Retry-After")
                elif response.status_code != 200:
                    raise FetchError(f"{host}: HTTP {response.status_code}")
                elif "error" in data:
                    raise FetchError(f"{host}: API error {data['error']}")
                else:
                    return {
                        "url": api_url,
                        "params": params,
                        "status": response.status_code,
                        "fetched_at": datetime.now(UTC).isoformat(timespec="seconds"),
                        "response": data,
                    }

            delay = float(retry_after) if retry_after and retry_after.isdigit() else 2.0**attempt
            print(f"  {host}: {problem}; retry {attempt}/{MAX_TRIES} in {delay:.0f}s")
            time.sleep(delay)

        raise FetchError(f"{host}: gave up after {MAX_TRIES} tries ({problem})")

    def fetch_pages(self, api_url: str, titles: list[str]) -> dict[str, dict[str, Any]]:
        """Current wikitext and revid of up to 50 pages in one batched call (following `continue`).

        Returns requested title -> raw record, with that page's own object from the response under "page".
        Redirects are followed; a page that doesn't exist comes back with "missing": true.
        """
        params = {
            "action": "query",
            "prop": "revisions",
            "rvprop": "content|ids",
            "rvslots": "main",
            "redirects": "1",
            "titles": "|".join(titles),
        }
        pages: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}  # final title -> (page, record)
        renamed: dict[str, str] = {}  # requested/normalised title -> title it resolves to
        extra: dict[str, str] = {}
        while True:
            record = self.get(api_url, {**params, **extra})
            data = record["response"]
            query = data.get("query", {})
            for item in query.get("normalized", []) + query.get("redirects", []):
                renamed[item["from"]] = item["to"]
            for page in query.get("pages", []):
                # Under continuation a page can come back without content; keep the copy that has it.
                if page["title"] not in pages or "revisions" in page:
                    pages[page["title"]] = (page, record)

            if "continue" not in data:
                break

            extra = {key: str(value) for key, value in data["continue"].items()}

        result = {}
        for title in titles:
            final = title
            for _ in range(5):  # normalised -> redirect chains are short
                final = renamed.get(final, final)
            page, record = pages.get(final, ({"title": final, "missing": True}, record))
            result[title] = {
                "url": record["url"],
                "params": record["params"],
                "status": record["status"],
                "fetched_at": record["fetched_at"],
                "requested_title": title,
                "page": page,
            }

        return result


def cache_path(raw_dir: Path, title: str) -> Path:
    return raw_dir / f"{safe_name(title)}.json"
