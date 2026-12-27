/*
 * The page: which view the URL asks for (home, entry, quiz or our story), the landing page, the search box and the
 * entry page. The quiz itself is in quiz.js.
 *
 * The search box is a live search ("autocomplete combobox"), following the WAI-ARIA combobox pattern and
 * common practice:
 *  - suggestions appear as you type, after a short pause (debounce), from 2 characters (1 for Japanese)
 *  - only the latest request matters: older in-flight requests are aborted and late answers ignored
 *  - answers are cached in the browser, so backspacing is instant
 *  - keyboard: ↑/↓ move, Enter opens the highlighted entry, Esc closes, Tab leaves
 *  - Japanese IME: nothing is searched while a word is still being composed
 *  - unaired entries are greyed out and cannot be chosen; a tooltip says why
 */

import { $, createElement, fetchJson, focusHeading } from "./dom.js";
import { initQuiz, loadQuiz, otakuName, quizView } from "./quiz.js";

const CONFIG = {
  debounceMs: 120,
  minChars: 2,
  minCharsCjk: 1,
  limit: 10,
  cacheSize: 200,
};
const CJK = /[぀-ヿ㐀-䶿一-鿿豈-﫿]/;
const NOT_AIRED_REASON = "Not aired yet";
const TYPE_NAMES = { TV: "TV", MOVIE: "Movie", OVA: "OVA", ONA: "ONA", SPECIAL: "Special", UNKNOWN: "Unknown type" };
const STATUS_NAMES = { FINISHED: "Finished", ONGOING: "Airing", UPCOMING: "Not aired yet", UNKNOWN: "Unknown status" };

const els = {
  input: $("#search-input"),
  listbox: $("#search-listbox"),
  spinner: $("#search-spinner"),
  status: $("#search-status"),
  debug: $("#debug-toggle"),
  franchiseList: $("#franchise-list"),
  entryDetails: $("#entry-details"),
  quizIntro: $("#quiz-intro"),
  quizView: $("#quiz-view"),
};

const state = {
  items: [], // what the listbox shows: {data, node}
  active: -1,
  composing: false,
  controller: null,
  seq: 0,
};

/* --- helpers --- */

function debounce(fn, ms) {
  let timer;
  const debounced = (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), ms);
  };
  debounced.cancel = () => clearTimeout(timer);
  return debounced;
}

/** A poster or thumbnail; a missing or broken picture leaves a plain grey box, not a broken-image icon. */
function image(src, props) {
  const img = createElement("img", { alt: "", referrerPolicy: "no-referrer", ...props, src });
  img.addEventListener("error", () => {
    // A broken large poster falls back to the normal one; a broken normal one leaves the grey box.
    if (img.srcset) img.removeAttribute("srcset");
    else img.removeAttribute("src");
  });
  return img;
}

// MyAnimeList serves every poster 225px wide, and 400px wide under the same name with an "l" before ".jpg".
const MAL_POSTER = /^(https:\/\/cdn\.myanimelist\.net\/images\/anime\/\d+\/\d+)\.jpg$/;

/**
 * A poster, offered in both sizes: the browser picks the 225px one for ordinary screens and the 400px one for
 * high-density ("retina") screens, where 225px would look blurry. `sizes`: posters are shown at most 180px wide.
 */
function poster(src, props) {
  const large = src?.match(MAL_POSTER);
  const srcset = large ? `${src} 225w, ${large[1]}l.jpg 400w` : undefined;
  return image(src, { className: "poster", sizes: "180px", srcset, ...props });
}

const minCharsFor = (q) => (CJK.test(q) ? CONFIG.minCharsCjk : CONFIG.minChars);

/** Split `text` into plain strings and a <mark> around the first part that matches the query. */
function highlight(text, query) {
  const lower = text.toLowerCase();
  const needles = [query.toLowerCase().trim(), ...query.toLowerCase().split(/\s+/)]
    .filter((n, i) => n && (i === 0 || n.length >= 2));
  for (const needle of needles) {
    const at = lower.indexOf(needle);
    if (at >= 0 && lower.length === text.length) {
      return [text.slice(0, at), createElement("mark", { textContent: text.slice(at, at + needle.length) }), text.slice(at + needle.length)];
    }
  }
  return [text];
}

function airedText(season, year) {
  if (!year) return null;
  return season && season !== "UNDEFINED" ? `${season[0]}${season.slice(1).toLowerCase()} ${year}` : String(year);
}

function metaText(r, { episodes = true } = {}) {
  const parts = [TYPE_NAMES[r.type] || r.type];
  const aired = airedText(r.season, r.year);
  if (aired) parts.push(aired);
  if (episodes && r.episodes) parts.push(`${r.episodes} ep${r.episodes === 1 ? "" : "s"}`);
  if (r.status === "ONGOING") parts.push("Airing");
  return parts.join(" · ");
}

/* --- data --- */

const cache = new Map();

async function fetchSearch(query) {
  const key = query.toLowerCase();
  if (cache.has(key)) {
    const value = cache.get(key);
    cache.delete(key); // refresh its position (least-recently-used eviction)
    cache.set(key, value);
    return value;
  }
  state.controller?.abort();
  const controller = new AbortController();
  state.controller = controller;
  const params = new URLSearchParams({ q: query, limit: CONFIG.limit });
  const data = await fetchJson(`/api/search?${params}`, { signal: controller.signal });
  cache.set(key, data);
  if (cache.size > CONFIG.cacheSize) cache.delete(cache.keys().next().value);
  return data;
}

/* --- suggestion list --- */

function setBusy(busy) {
  els.spinner.hidden = !busy;
  els.input.setAttribute("aria-busy", String(busy));
}

function openList() {
  els.listbox.hidden = false;
  els.input.setAttribute("aria-expanded", "true");
}

function closeList() {
  els.listbox.hidden = true;
  els.input.setAttribute("aria-expanded", "false");
  els.input.removeAttribute("aria-activedescendant");
  state.active = -1;
}

function announce(message) {
  els.status.textContent = message;
}

function rankingText(r) {
  const k = r.ranking;
  return `${k.match} match (${k.matched_query}) · qualifiers met: ${k.qualifiers_met} · ${k.tag_count} tags`;
}

function buildOption(r, query, id) {
  const li = createElement("li", { id, role: "option", className: "option", "aria-selected": "false" });
  const body = createElement("div", { className: "option-body" });
  body.append(createElement("div", { className: "option-title" }, highlight(r.title, query)));
  if (r.matched_name) {
    body.append(createElement("div", { className: "option-aka" }, ["matched: ", ...highlight(r.matched_name, query)]));
  }
  const meta = createElement("div", { className: "option-meta" }, [metaText(r)]);
  if (!r.aired) {
    meta.append(createElement("span", { className: "badge", textContent: "Not aired" }));
    meta.append(createElement("span", { className: "visually-hidden", textContent: NOT_AIRED_REASON }));
    li.classList.add("is-disabled");
    li.setAttribute("aria-disabled", "true");
    li.dataset.tooltip = NOT_AIRED_REASON;
  }
  body.append(meta);
  if (els.debug.checked) body.append(createElement("div", { className: "option-debug", textContent: rankingText(r) }));
  li.append(image(r.thumbnail, { className: "thumb", loading: "lazy", width: 40, height: 56 }), body);
  return li;
}

function interpretedText(data) {
  const i = data.interpreted;
  const parts = [`title “${i.title}”`];
  if (i.season !== null) parts.push(`season ${i.season}`);
  if (i.part !== null) parts.push(`part ${i.part}`);
  if (i.movie) parts.push("movie");
  if (i.year !== null) parts.push(`year ${i.year}`);
  return `Read as ${parts.join(" + ")} · ${data.total_matches} matching entries · ${data.took_ms} ms`;
}

function renderSuggestions(data) {
  els.listbox.replaceChildren();
  state.items = [];
  state.active = -1;
  if (els.debug.checked) {
    els.listbox.append(createElement("li", { role: "presentation", className: "option-note", textContent: interpretedText(data) }));
  }
  if (!data.candidates.length) {
    els.listbox.append(createElement("li", { role: "presentation", className: "option-empty", textContent: `No anime found for “${data.query}”.` }));
    openList();
    announce("No results");
    return;
  }
  data.candidates.forEach((r, i) => {
    const node = buildOption(r, data.query, `opt-${i}`);
    els.listbox.append(node);
    state.items.push({ data: r, node });
  });
  openList();
  announce(`${data.candidates.length} suggestions. Use the up and down arrows to review.`);
}

function setActive(index) {
  state.items.forEach((item, i) => item.node.setAttribute("aria-selected", String(i === index)));
  state.active = index;
  if (index >= 0) {
    const node = state.items[index].node;
    els.input.setAttribute("aria-activedescendant", node.id);
    node.scrollIntoView({ block: "nearest" });
  } else {
    els.input.removeAttribute("aria-activedescendant");
  }
}

function move(delta) {
  if (!state.items.length) return;
  const n = state.items.length;
  setActive(state.active < 0 ? (delta > 0 ? 0 : n - 1) : (state.active + delta + n) % n);
}

function choose(index) {
  const item = state.items[index];
  if (!item) return;
  if (!item.data.aired) {
    announce(NOT_AIRED_REASON);
    return;
  }
  els.input.blur();
  navigate(`?entry=${item.data.mal_id}`);
}

/** Close the list and drop any search still waiting or running. */
function stopSearch() {
  scheduleSuggest.cancel();
  state.seq++;
  state.controller?.abort();
  setBusy(false);
  closeList();
}

async function runSuggest() {
  const query = els.input.value.trim();
  if (query.length < minCharsFor(query)) {
    stopSearch();
    return;
  }
  const seq = ++state.seq;
  setBusy(true);
  try {
    const data = await fetchSearch(query);
    if (seq !== state.seq) return; // a newer keystroke has taken over
    renderSuggestions(data);
  } catch (error) {
    if (error.name === "AbortError") return;
    if (seq === state.seq) {
      els.listbox.replaceChildren(createElement("li", { role: "presentation", className: "option-empty", textContent: "Search is unavailable. Is the server running?" }));
      openList();
    }
  } finally {
    if (seq === state.seq) setBusy(false);
  }
}

const scheduleSuggest = debounce(runSuggest, CONFIG.debounceMs);

/* --- landing page --- */

function franchiseEntry(entry) {
  const content = [
    poster(entry.picture, { loading: "lazy" }),
    createElement("span", { className: "card-title", textContent: entry.title }),
    createElement("span", { className: "card-meta", textContent: metaText(entry, { episodes: false }) }),
  ];
  if (entry.aired) return createElement("a", { className: "card", href: `?entry=${entry.mal_id}`, "data-route": "" }, content);
  return createElement("div", { className: "card is-disabled", "data-tooltip": NOT_AIRED_REASON }, content);
}

function renderHome(franchises) {
  els.franchiseList.replaceChildren(
    ...franchises.map((franchise) =>
      createElement("section", { className: "franchise" }, [
        createElement("h2", { textContent: franchise.name }),
        createElement("ul", { className: "cards" }, franchise.entries.map((entry) => createElement("li", {}, [franchiseEntry(entry)]))),
      ]),
    ),
  );
}

/* --- entry page --- */

function fact(label, value) {
  const pair = [createElement("dt", { textContent: label }), createElement("dd", {}, [value])];
  return value ? [createElement("div", {}, pair)] : []; // a <div> may group a <dt> and its <dd>
}

// The entry's summary (docs/knowledge_base.md Section 8): plain text, paragraphs split by blank lines.
function entrySummary(summary) {
  if (!summary) return [];
  const paragraphs = summary.split(/\n\s*\n/).map((text) => createElement("p", { textContent: text.trim() }));
  return [createElement("div", { className: "entry-summary" }, paragraphs)];
}

function renderEntry(entry) {
  const malLink = createElement("a", { href: `https://myanimelist.net/anime/${entry.mal_id}`, target: "_blank", rel: "noopener", textContent: "MyAnimeList" });

  els.entryDetails.replaceChildren(
    createElement("article", { className: "entry" }, [
      poster(entry.picture, { alt: `Poster of ${entry.title}` }),
      createElement("div", {}, [
        createElement("h1", { textContent: entry.title }),
        createElement("dl", { className: "facts" }, [
          ...fact("Type", TYPE_NAMES[entry.type] || entry.type),
          ...fact("Episodes", entry.episodes ? String(entry.episodes) : null),
          ...fact("Aired", airedText(entry.season, entry.year)),
          ...fact("Status", STATUS_NAMES[entry.status] || entry.status),
        ]),
        malLink,
      ]),
      ...entrySummary(entry.summary),
    ]),
  );
  els.quizIntro.hidden = false;
}

/* --- views and URLs --- */

// The URL is the only record of the current view, so refresh, back / forward and shared links all work.
// The URLs and their views: viewInUrl() in index.html, where it must be, to run before the first paint (a module
// like this one runs after it).

// Moving to another view: load first, then swap. The current view stays until the next one is complete, so the
// page never shrinks to a "Loading…" line and the footer never jumps.

function loadingMessage() {
  return createElement("p", { className: "loading" }, [createElement("span", { className: "spinner" }), "Loading…"]);
}

let routeSeq = 0;
let currentView = null; // null until the first view is shown
let pending = null; // what shows that the next view is loading: the "Start quiz" button, or the current view

function setPending(node) {
  pending?.removeAttribute("aria-busy");
  pending = node;
  pending?.setAttribute("aria-busy", "true");
}

/** CSS shows only the parts of the page whose data-views list this view. */
function showView(name) {
  currentView = name;
  document.documentElement.dataset.view = name;
}

const entryInUrl = () => Number(new URLSearchParams(location.search).get("entry"));

// Every entry the server has sent so far, by MAL ID. The landing page's list carries each entry's full details,
// so opening an entry from there, and then its quiz, asks the server for nothing more.
const loadedEntries = new Map();

/** An entry's details: from memory, or from the server when the landing page hasn't been loaded yet (an entry
 * or quiz page opened directly, by a link or a refresh). */
async function getEntry(malId) {
  if (!loadedEntries.has(malId)) loadedEntries.set(malId, await fetchJson(`/api/entries/${malId}`));
  return loadedEntries.get(malId);
}

/** Load what a view needs. Returns the function that fills the view in, and its page title. */
async function loadView(view, malId) {
  if (view === "our-story") return { title: "Our story", render() {} }; // static text in index.html
  if (view === "home") {
    if (els.franchiseList.querySelector(".franchise")) return { render() {} }; // already rendered, never changes
    const franchises = await fetchJson("/api/franchises");
    for (const entry of franchises.flatMap((franchise) => franchise.entries)) loadedEntries.set(entry.mal_id, entry);
    return { render: () => renderHome(franchises) };
  }
  if (view === "entry") {
    const entry = await getEntry(malId);
    return { title: entry.title, render: () => renderEntry(entry) };
  }
  const [entry, quiz] = await Promise.all([getEntry(malId), loadQuiz(malId)]);
  return { title: `${entry.title} quiz`, render: () => els.quizView.replaceChildren(quizView(entry, quiz)) };
}

/** Show the view the URL asks for. `scrollToTop`: for a new page, not for back / forward. */
async function route(scrollToTop = false) {
  const seq = ++routeSeq; // a slow answer for a view the user has already left is ignored
  const malId = entryInUrl();
  let view = viewInUrl();
  if (view === "quiz" && !otakuName()) {
    // A quiz link opened before choosing a name: the entry page is where the quiz is explained and started.
    view = "entry";
    history.replaceState(null, "", `?entry=${malId}`);
  }

  stopSearch();

  const container = { home: els.franchiseList, entry: els.entryDetails, quiz: els.quizView }[view];
  const firstView = currentView === null;
  if (firstView) {
    showView(view); // nothing to keep on screen yet
    container?.replaceChildren(loadingMessage());
  } else {
    setPending(view === "quiz" && currentView === "entry" ? $("#start-quiz") : $("main"));
  }

  let next;
  try {
    next = await loadView(view, malId);
  } catch {
    const what = view === "home" ? "the anime list" : "this entry";
    next = {
      render() {
        els.quizIntro.hidden = true;
        container.replaceChildren(createElement("p", { textContent: `Could not load ${what}.` }));
      },
    };
  }
  if (seq !== routeSeq) return;

  setPending(null);
  next.render();
  showView(view);
  document.title = next.title ? `${next.title} · Real Otaku` : "Real Otaku";
  if (scrollToTop) window.scrollTo(0, 0);
  const heading = $(`[data-views~="${view}"] h1`);
  if (heading && !firstView) focusHeading(heading);
}

function navigate(url) {
  // A second click while loading must not add the same page to the history twice.
  if (new URL(url, location.href).href !== location.href) history.pushState(null, "", url);
  route(true);
}

/* --- events --- */

els.input.addEventListener("input", (event) => {
  if (event.isComposing || state.composing) return;
  scheduleSuggest();
});
els.input.addEventListener("compositionstart", () => { state.composing = true; });
els.input.addEventListener("compositionend", () => {
  state.composing = false;
  scheduleSuggest();
});

els.input.addEventListener("keydown", (event) => {
  if (event.isComposing || event.keyCode === 229) return; // IME: Enter confirms the conversion
  const open = !els.listbox.hidden;
  switch (event.key) {
    case "ArrowDown":
      event.preventDefault();
      if (open) move(1);
      else runSuggest();
      break;
    case "ArrowUp":
      if (open) {
        event.preventDefault();
        move(-1);
      }
      break;
    case "Enter":
      event.preventDefault();
      if (open && state.active >= 0) choose(state.active);
      else if (!open) runSuggest();
      break;
    case "Escape":
      if (open) closeList();
      else els.input.value = "";
      break;
    case "Tab":
      closeList();
      break;
  }
});

els.input.addEventListener("focus", () => {
  if (state.items.length && els.input.value.trim().length >= minCharsFor(els.input.value.trim())) openList();
});

// Keep focus in the input while clicking an option.
els.listbox.addEventListener("mousedown", (event) => event.preventDefault());
els.listbox.addEventListener("click", (event) => {
  const node = event.target.closest('[role="option"]');
  if (node) choose(state.items.findIndex((item) => item.node === node));
});
els.listbox.addEventListener("mousemove", (event) => {
  const node = event.target.closest('[role="option"]');
  const index = state.items.findIndex((item) => item.node === node);
  if (node && index !== state.active) setActive(index);
});

document.addEventListener("pointerdown", (event) => {
  if (!event.target.closest(".combobox")) closeList();
});

els.debug.addEventListener("change", () => {
  if (els.input.value.trim()) runSuggest(); // re-render (ranking details are always in the API response)
});

// Links inside the app switch views without reloading; Ctrl / Cmd / middle click still open a new tab.
document.addEventListener("click", (event) => {
  const link = event.target.closest("a[data-route]");
  if (!link || event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  navigate(link.getAttribute("href"));
});

window.addEventListener("popstate", () => route());

initQuiz(() => navigate(`?entry=${entryInUrl()}&view=quiz`));
route();
