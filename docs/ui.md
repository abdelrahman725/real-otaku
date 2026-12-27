# Web UI — Requirements & Design

What the user sees: the landing, entry, quiz and "Our story" pages. Quiz content and scoring are in [`quiz.md`](quiz.md), the API in [`resolver.md`](resolver.md). Same snapshot rule as every doc: overwrite outdated entries.

> Status: ✅ Agreed · 🟡 Proposed · ❓ Open · ⏸ Deferred · ❌ Rejected

## Requirements

| ID | Requirement | Status |
|---|---|---|
| U1 | Minimal look, responsive, works across browsers. | ✅ |
| U2 | Landing page: site name, the problem with typical trivia quizzes and how this one differs, search, and all the entries grouped by franchise, in [`animes.md`](animes.md) order. Posters load as they scroll into view. Why: even hundreds of entries are a small JSON; the posters are the heavy part. | ✅ |
| U3 | Entry page: the entry's details, then an introduction to the quiz and "Start quiz". | ✅ |
| U14 | The entry's summary ([`knowledge_base.md`](knowledge_base.md), Section 8), when it has one, shows last in the entry's details. | ✅ |
| U4 | Quiz page: the quiz's questions (how many is set by the server, 5 today), then the score with right, wrong and missed answers marked, and a succinct explanation per question. Under the score, a short message with the otaku name that fits the share of right answers: a few light, anime-flavoured, never-mocking variants per level, picked at random. Score and message are centred. Every perfect score plays a celebration: golden stars fall from the top of the screen for several seconds, over the page without blocking it; no sound, and none under reduced motion. | ✅ |
| U12 | "Our story" page: what the site is, its purpose, how questions are generated (in brief, for players), and the data licences. A footer on every page links to it and to GitHub, and credits the author. | ✅ |
| U5 | The user gives an otaku name once, before their first quiz; every page shows it. | ✅ |

## Design

| ID | Decision | Status |
|---|---|---|
| U6 | Plain HTML, CSS and JavaScript modules, with no framework or build step. Why: a few small views don't justify either. | ✅ |
| U7 | Static text lives in the HTML; JavaScript renders only what depends on data. The quiz logic has its own file. | ✅ |
| U8 | One page whose URL always matches the view. Why: refresh, back / forward and shared links work. Only that view is ever drawn: a small script in the page's `<head>` reads the view from the URL before the first paint, and CSS hides every part not marked for it. Why: the app's script runs only after the page is drawn, so a refresh or a direct link would otherwise flash the landing page first. | ✅ |
| U13 | Load first, then swap: the current page stays until the next one, quiz questions included, is ready; "Start quiz" shows the loading state. Why: the layout never jumps, however slow the server is. | ✅ |
| U9 | The otaku name and quiz progress are kept in localStorage. Why: no accounts needed. | ✅ |
| U10 | Black and white, light or dark following the system. Colour only marks quiz answers, always with a text label (the exceptions: the footer's red heart and blue book icons, and the perfect-score celebration, which is decoration and adds no information). Why: colour-blind users. | 🟡 |
