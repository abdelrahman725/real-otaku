# Quiz — Requirements & Design

"How well does the user really know this entry?" Requirements and design of the quiz. Implemented: generation, publishing and serving (see Code and prompts); the quiz page ([`ui.md`](ui.md)) shows the live questions. Same snapshot rule as every doc: overwrite outdated entries.

**Quiz data** = the LLM-generated questions, choices and explanations.

> Status: ✅ Agreed · 🟡 Proposed · ❓ Open · ⏸ Deferred · ❌ Rejected

## Requirements

| ID | Requirement | Status |
|---|---|---|
| Q1 | A 5-question quiz on the chosen entry. Cumulative: a later entry's quiz assumes the earlier entries were watched, so generation also uses their facts, as background only. | ✅ |
| Q2 | Multiple choice, 4 choices, select all that apply. 1 to 4 are correct: the LLM picks the number from the nature of each question, usually 1. Scoring is all-or-nothing, and the page doesn't say how many are correct. Why: partial credit rewards ticking everything, and giving the count gives away part of the answer. Essay questions deferred. | ✅ (essay ⏸) |
| Q3 | After submitting, each question shows a succinct explanation of its answer. | ✅ |
| Q4 | Questions are LLM-generated; the developer can edit them by hand and add their own. | ✅ |

### What makes a good question

These rules go into the prompt.

| ID | Rule | Status |
|---|---|---|
| Q5 | Tests understanding: the rules of the anime's world, why things happen, consequences, motives, connections. May mention names, dates, places or episodes, but never depends on having memorised them. Never rests on an opinion or a theory. | ✅ |
| Q6 | Challenging (the word the UI uses too): not trivial, and the correct choices aren't obvious at first glance. Still fair: correct choices are clearly correct and wrong ones clearly wrong. A partly true choice is wrong: it can be a wrong choice, never a correct one. Why: with all-or-nothing scoring, one debatable choice spoils the question. | ✅ |
| Q30 | Sets the scene: the question says clearly which moment of the story it asks about (when, where, who is doing what), through story events, not episode numbers, without giving the answer away. Why: a player who understood the scene shouldn't spend time working out which scene is meant. | ✅ |
| Q32 | Clear and easy to read: common words and short sentences in questions, choices and explanations, and the question says explicitly what it asks for (a reason, a method, a consequence…). Why: the challenge should be in the story, not in the English or in working out what is being asked. | ✅ |
| Q7 | No giveaways: the wording doesn't hint at how many choices are correct, correct choices aren't longer or more detailed, and no choice refers to another ("both A and B"). | ✅ |

## Design

### Pipeline

Write (LLM) → Check (code) → Review (LLM) → Approve (developer) → Publish (code, proofreads first) → Serve

| ID | Decision | Status |
|---|---|---|
| Q8 | Generate offline; a quiz request never calls an LLM. Why: generation is slow, and only stored questions can be checked and edited. | ✅ |
| Q9 | **KB only:** the writer gets the entry's whole KB notes ([`knowledge_base.md`](knowledge_base.md)), plus earlier entries' notes (Q1), and the prompt tells it to use nothing it knows from elsewhere. A wrong choice must be ruled out by the KB, not just missing from it. Why: the KB is a summary, so something it never mentions may still be true in the anime. | ✅ |
| Q10 | ~10 questions per call, and each call sees the existing questions (live and draft). Why: one big call gets repetitive, and separate calls duplicate each other. | ✅ |
| Q11 | Check (code): valid format, 4 different choices, at least 1 correct. | ✅ |
| Q12 | Review: a fresh LLM call gets the KB and the new questions *without* the answers, answers them, and classes any problem as wording (fixable by rewording alone) or content. A question it answers differently, or with a content problem, is dropped and replaced by a new one, written knowing why the dropped ones failed, so a batch stays close to its target size (Q33). A question with only a wording problem is kept, with the reviewer's note; nothing is ever changed automatically. Why: the writer already "knows" its answers, so it can't see that a wrong choice is defensible; and with all-or-nothing scoring, a debatable question is worse than none. | ✅ |
| Q31 | Replacements: the writer writes them, getting the rejected questions and the reviewer's reasons, and they are reviewed like the rest. At most 3 rounds (the first batch, then up to 2 of replacements); if questions are still missing, the batch ends smaller and the run says so. Why the writer, not the reviewer: the reviewer is useful because it answers blind; it can't review questions it wrote itself. Why a cap: each round takes minutes of the plan's usage, and a part of the KB that keeps producing unfair questions won't improve with more tries, so the loop can never run forever. | ✅ |
| Q33 | Quality over quantity: the batch size is a target, not a quota. The writer does its best to reach it, but returns fewer questions rather than weak ones; the replacement rounds (Q31) then try again for the missing ones. The reviewer isn't told about the target. Why: an LLM treats a requested number as a must and pads with weak questions, and a reviewer that knows the target could become lenient. | ✅ |
| Q13 | Proofread, automatically inside `publish`: before moving anything, one light LLM call (Claude Sonnet 5.5, low effort, no KB) fixes spelling, grammar and punctuation mistakes in the questions being published. Its prompt is strict: change nothing else (no rewording, style or meaning changes), and return a text unchanged if it has no such mistake. It gets and returns only the texts, so it can't change which choices are correct. The prompt alone keeps it to such fixes: code adds no size limit, since a text can legitimately have many typos. If the call fails, nothing is published. Why inside `publish`: it is the one step every question goes through, generated or hand-written, and it runs on the final text. Why an LLM, not a spell-checker: names like Ryuk or Shinigami trip spell-checkers, which also miss grammar. Limit: hand edits made directly in the live file aren't proofread. | ✅ |
| Q14 | Approve and publish: generation adds its questions to the end of the draft file, keeping what is already there. Each draft question shows its position in the draft (`number`, from 1) so the developer can refer to it; code rewrites it on every save, so unlike an `id` it changes when questions before it leave. The developer marks each approved draft question `"ok": true`; `publish` moves only those to the live file, gives each an `id` (Q15) and drops the draft-only fields (`number`, `ok`, notes). The server reads only the live file. Why: a question can't be published twice, and a forgotten mark only delays a question, never serves an unreviewed one. | ✅ |
| Q15 | Every live question has an `id`: a whole number given once at publish from a `next_id` counter at the top of the live file, never changed or reused. Questions are served in id order. Why: the served order stays stable however the file is edited (Q23). Why a counter, not "highest id + 1": deleting the last question would hand its id to the next new one. | ✅ |
| Q28 | To consider: explanations aren't checked. The reviewer never sees them, so an explanation can add a detail from the writer's memory (seen in the first Death Note draft). Option: the reviewer also checks each explanation against the KB. | ⏸ |
| Q16 | Maybe needed: the KB lines are numbered, and the writer lists the lines behind each answer, so its claims can be checked. Why: a model can't reliably tell what it read from what it remembers. Add it if reviews find answers the KB doesn't support. | ⏸ |

### LLM

| ID | Decision | Status |
|---|---|---|
| Q17 | Claude Opus 5.6 writes and reviews, run by Claude Code on the developer's plan (no API billing), while staying LLM-agnostic: switching to another LLM called through its API (e.g. a free top-tier model) changes nothing else in the pipeline. How: every LLM step goes through one function, `complete(system_prompt, user_input, schema) → JSON`, the only code that knows which LLM runs; the model is a setting per step. Today it runs Claude Code in headless mode (`claude -p`): our prompt replaces Claude Code's own, with no tools, run outside the repo so it loads no project instructions or memory, and JSON checked against our schema. So the model sees exactly what an API call would send, and an API version of the function can replace it later. The prompts are plain text files, and our own code validates every answer. Why not a framework (LangChain, LiteLLM): one function is simpler than a dependency. Why not an interactive session: the LLM step would not be a function, so switching would mean restructuring. A new LLM may still need prompt tuning, so compare its drafts before switching. | ✅ |
| Q29 | Effort (how much the model thinks before answering): `xhigh` for writing and reviewing, `low` for proofreading; each is a setting. Why: writing needs the most reasoning and creativity (many ideas, keep the best, tempting but clearly wrong choices), and reviewing must find flaws the writer missed; both run offline and rarely, so time and plan usage matter less than quality. Proofreading is a mechanical task. Compare a draft at `high` if `xhigh` turns out slow without better questions. | 🟡 |

### Storage

| ID | Decision | Status |
|---|---|---|
| Q18 | One JSON file per entry, `content/questions/<mal_id>.json` (live), with drafts in `content/questions/drafts/<mal_id>.json`. Why not SQLite: the data is small, read-only at runtime and always read whole by MAL ID, so a database adds nothing and makes hand-editing harder. Reconsider if the app must write data (accounts, statistics). Why not YAML: a bare `No` becomes `false`. Why not in `kb/`: that folder holds only the knowledge base that scripts and the KB pipeline build; the questions are edited by hand. Why `content/`: it holds what players are served (the questions and the entry summaries, KB Section 8), apart from the knowledge base in `kb/` and the code in `web/`; the drafts are the one part not served. | ✅ |
| Q19 | The server validates the live files at startup and names the broken question. Why: hand edits cause typos. | ✅ |
| Q20 | Adding your own question: write it in the draft file, without an `id`, marked `"ok": true`, then publish. Edit a live question in place; its id stays. | ✅ |

A live file (two choices shown). `correct` sits on each choice, so reordering can't break the answers.

```json
{
  "next_id": 8,
  "questions": [
    {
      "id": 7,
      "text": "Long before he had any proof, what pointed L toward Light as a possible Kira?",
      "choices": [
        { "text": "The deaths fell in the hours when a student would be free", "correct": true },
        { "text": "Naomi Misora passed her findings to L before she disappeared", "correct": false }
      ],
      "explanation": "The timing, the leak of police information and the FBI deaths each narrowed the suspects down."
    }
  ]
}
```

### Serving

| ID | Decision | Status |
|---|---|---|
| Q21 | Choice order is random: the frontend shuffles each time a question is shown, never the LLM. Why: order is presentation only, and LLMs are poor at randomness. | ✅ |
| Q22 | The page fetches the answers (each question's correct choices and explanation) only after the player submits. | ✅ |
| Q26 | The page scores (all-or-nothing, Q2); the server only returns the answers of the questions asked for. Why: scoring is a simple comparison, so the server needs neither the player's choices nor any scoring logic. No cheating concern: the site is non-commercial, with no accounts or leaderboard. | ✅ |
| Q23 | Retaking an entry's quiz gives the next 5 questions, fetched from the server. The browser keeps, per entry (localStorage, by MAL ID), the id the next quiz starts from: the next quiz is the first 5 questions with an id at or above it. On submit it becomes the last question's id + 1, so leaving or refreshing an unfinished quiz gives the same questions again. A deleted question is simply skipped and new ones get higher ids, so players never skip or repeat a question. Why: no accounts or server-side state needed. Limit: it is per browser. | ✅ |
| Q24 | A quiz is always 5 questions and never repeats one: it starts only when the player has at least 5 unseen questions (ids at or above the saved start). Otherwise there is no quiz (Q25). | ✅ |
| Q27 | The saved start never goes backwards: on submit it becomes the higher of its current value and the last question's id + 1. Why: an older quiz submitted later, in another tab, would otherwise bring back seen questions. | ✅ |
| Q25 | With no quiz, the server says why and the page tells the player: the entry has fewer than 5 questions ("Quiz not available yet"), or the player has fewer than 5 unseen left ("You've answered all the questions we have so far"). Those unseen questions wait: the next publish gives new questions higher ids, so they start the player's next quiz. | ✅ |

## Code and prompts

- `src/real_otaku/quiz/`: generate, publish, the question files and `complete()` (`llm.py`). The two quiz endpoints are in `api.py`, with every endpoint, and their models in `schemas.py`. Commands: `uv run real-otaku-quiz generate | publish | show-input <mal_id>`.
- `src/real_otaku/quiz/prompts/`: the three prompts as plain text. `write.md` holds the good samples (written by the developer) and the bad examples.
