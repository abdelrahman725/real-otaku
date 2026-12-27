/*
 * The quiz: the "Start quiz" button, the otaku name, and the quiz view itself
 * (questions -> submit -> results -> the next questions; the server sets how many). The text around the
 * button is in index.html.
 *
 * Kept in this browser's localStorage, as there are no accounts:
 *   otaku_name     the otaku name, asked once
 *   quiz_progress  {mal_id: {quizzes_taken, next_question_id}}, per entry:
 *                    quizzes_taken     how many quizzes were submitted, for the "3rd quiz" heading
 *                    next_question_id  the question id the next quiz starts from (docs/quiz.md Q23):
 *                                      after a quiz that ended with question 4, it is 5
 */
import { celebratePerfectScore } from "./celebration.js";
import { $, createElement, fetchJson, focusHeading, icon } from "./dom.js";

// localStorage keys
const NAME_KEY = "otaku_name";
const PROGRESS_KEY = "quiz_progress";

/* --- storage --- */

// localStorage throws when the browser blocks site data; the quiz then still works, until the page is closed.
const memory = new Map();

function load(key) {
  try {
    return localStorage.getItem(key) ?? memory.get(key) ?? null;
  } catch {
    return memory.get(key) ?? null;
  }
}

function save(key, value) {
  memory.set(key, String(value));
  try {
    localStorage.setItem(key, value);
  } catch {
    // Blocked or full: `memory` has it.
  }
}

const isObject = (value) => value !== null && typeof value === "object" && !Array.isArray(value);

/** Every entry's stored progress, by MAL ID; `{}` when missing or unreadable. */
function loadAllProgress() {
  try {
    const all = JSON.parse(load(PROGRESS_KEY));
    return isObject(all) ? all : {};
  } catch {
    return {};
  }
}

/** One entry's progress: `{ quizzesTaken, nextQuestionId }`, both 0 for an entry never quizzed. */
function loadProgress(malId) {
  const stored = loadAllProgress()[malId];
  const progress = isObject(stored) ? stored : {};
  return {
    quizzesTaken: Math.max(0, Number.parseInt(progress.quizzes_taken, 10) || 0),
    nextQuestionId: Math.max(0, Number.parseInt(progress.next_question_id, 10) || 0),
  };
}

function saveProgress(malId, { quizzesTaken, nextQuestionId }) {
  const all = { ...loadAllProgress(), [malId]: { quizzes_taken: quizzesTaken, next_question_id: nextQuestionId } };
  save(PROGRESS_KEY, JSON.stringify(all));
}

export const otakuName = () => load(NAME_KEY);

/* --- data --- */

/** Why the server sent no quiz (Q25 in docs/quiz.md). */
const NO_QUIZ = {
  not_available: "Quiz not available yet.",
  finished: "You've answered all the questions we have for this anime so far. New ones are coming.",
};

/** The quiz that starts at question id `start`: `{ questions, reason }`: a full quiz without its answers
 * (the server sets its size), or none and the reason. */
const fetchQuiz = (malId, start) => fetchJson(`/api/entries/${malId}/quiz?start=${start}`);

/** The questions' correct choices and explanations, in the same order: `[{id, correct, explanation}]`. */
function fetchAnswers(malId, questions) {
  const ids = new URLSearchParams(questions.map((question) => ["ids", question.id]));
  return fetchJson(`/api/entries/${malId}/quiz/answers?${ids}`);
}

/** All-or-nothing (Q2): every correct choice picked, and no wrong one. */
const isRight = (picked, correct) => picked.length === correct.length && correct.every((i) => picked.includes(i));

/** Everything the quiz view needs. Never fails: `problem` says why there are no questions. */
export async function loadQuiz(malId) {
  const { quizzesTaken: index, nextQuestionId } = loadProgress(malId);
  try {
    const { questions, reason } = await fetchQuiz(malId, nextQuestionId);
    if (!questions.length) return { index, questions: null, problem: NO_QUIZ[reason] ?? NO_QUIZ.not_available };
    return { index, questions, problem: null };
  } catch {
    return { index, questions: null, problem: "Could not load the quiz." };
  }
}

/* --- start and otaku name --- */

/** A loading button stays focusable, but ignores clicks. */
const isLoading = (button) => button.getAttribute("aria-busy") === "true";

/** Call once at page load. `onStart` runs when "Start quiz" is clicked and the user has a name. */
export function initQuiz(onStart) {
  showOtakuName();
  const start = $("#start-quiz");
  start.addEventListener("click", () => {
    if (isLoading(start)) return;
    if (otakuName()) onStart();
    else askName(onStart);
  });
}

/** The name in the top right corner of every view. */
function showOtakuName() {
  const name = otakuName();
  const node = $("#otaku-name");
  // a long name is cut off with "…"
  node.textContent = name ?? "";
  node.hidden = !name;
}

function askName(onNamed) {
  const dialog = $("#name-dialog");
  const form = dialog.querySelector("form");
  const input = form.elements.otakuName;
  form.onsubmit = (event) => {
    event.preventDefault();
    const name = input.value.trim();
    if (!name) {
      input.value = ""; // only spaces: let the browser's own "required" message explain
      input.reportValidity();
      return;
    }
    save(NAME_KEY, name);
    showOtakuName();
    dialog.close();
    onNamed();
  };
  $("#name-cancel").onclick = () => dialog.close();
  dialog.showModal();
}

/* --- quiz view --- */

const ORDINAL_SUFFIX = { one: "st", two: "nd", few: "rd", other: "th" };
const ordinalRules = new Intl.PluralRules("en", { type: "ordinal" });

/** 1 -> "1st", 2 -> "2nd", 11 -> "11th", 23 -> "23rd" */
const ordinal = (n) => `${n}${ORDINAL_SUFFIX[ordinalRules.select(n)]}`;

/** The quiz view for an entry and its already loaded quiz (see loadQuiz). */
export function quizView(entry, quiz) {
  const root = createElement("article", { className: "quiz" });
  renderQuiz(root, entry, quiz);
  return root;
}

function renderQuiz(root, entry, { index, questions, problem }) {
  // No quiz to take, so no number: "Death Note quiz", not "Death Note - 4th quiz".
  const title = questions ? `${entry.title} - ${ordinal(index + 1)} quiz` : `${entry.title} quiz`;
  const heading = createElement("h1", { textContent: title });
  const back = createElement("p", {}, [
    createElement("a", { className: "with-icon", href: `?entry=${entry.mal_id}`, "data-route": "" }, [icon("arrow-left"), "Back"]),
  ]);
  if (!questions) {
    root.replaceChildren(back, heading, createElement("p", { className: "quiz-problem", textContent: problem }));
    return;
  }

  const result = createElement("div", { className: "result", hidden: true });
  const problems = createElement("p", { className: "form-problem", role: "alert" });
  const submit = createElement("button", { type: "submit", className: "button", textContent: "Submit" });
  const fieldsets = questions.map(questionFieldset);
  const instructions = createElement("p", { className: "instructions", textContent: "Select all the answers that apply" });
  const form = createElement("form", {}, [instructions, ...fieldsets, submit, problems]);

  const unanswered = () => fieldsets.flatMap((fieldset, i) => (checkedChoices(fieldset).length ? [] : [i + 1]));

  // Looks disabled until every question is answered, but stays clickable: a click says what is missing.
  function updateSubmit() {
    const missing = unanswered();
    submit.setAttribute("aria-disabled", String(missing.length > 0));
    if (problems.textContent) showMissing(missing); // already shown: keep it up to date
  }

  function showMissing(missing) {
    const noun = missing.length === 1 ? "question" : "questions";
    problems.textContent = missing.length ? `Still to answer: ${noun} ${missing.join(", ")}` : "";
  }

  form.addEventListener("change", updateSubmit);
  updateSubmit();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (isLoading(submit)) return;
    const missing = unanswered();
    if (missing.length) {
      showMissing(missing);
      return;
    }
    const answers = fieldsets.map(checkedChoices);
    submit.setAttribute("aria-busy", "true");
    let solutions;
    try {
      solutions = await fetchAnswers(entry.mal_id, questions);
    } catch {
      submit.removeAttribute("aria-busy");
      problems.textContent = "Could not check your answers. Please try again.";
      return;
    }
    // Never backwards: an older quiz submitted later, in another tab, must not bring back seen questions.
    const { nextQuestionId } = loadProgress(entry.mal_id);
    saveProgress(entry.mal_id, {
      quizzesTaken: index + 1,
      nextQuestionId: Math.max(nextQuestionId, questions.at(-1).id + 1),
    });
    if (!root.offsetParent) return; // the user has left the quiz meanwhile
    const rights = solutions.map(({ correct }, i) => isRight(answers[i], correct));
    solutions.forEach((solution, i) => markQuestion(fieldsets[i], solution, answers[i], rights[i]));
    instructions.remove();
    problems.remove();
    submit.remove();
    form.classList.add("is-done");
    showResult(result, root, entry, rights.filter(Boolean).length, questions.length);
  });

  root.replaceChildren(back, heading, result, form);
}

/** The indexes 0 .. count-1 in random order (Fisher-Yates shuffle). */
function shuffled(count) {
  const order = [...Array(count).keys()];
  for (let i = order.length - 1; i > 0; i--) {
    const j = Math.floor(Math.random() * (i + 1));
    [order[i], order[j]] = [order[j], order[i]];
  }
  return order;
}

/** Choices are shown in a new random order each time (Q21); each checkbox keeps its choice's index. */
function questionFieldset(question, number) {
  return createElement("fieldset", { className: "question" }, [
    createElement("legend", { textContent: `${number + 1}. ${question.text}` }),
    ...shuffled(question.choices.length).map((i) =>
      createElement("label", { className: "choice" }, [
        createElement("input", { type: "checkbox", value: String(i) }),
        createElement("span", { className: "choice-text", textContent: question.choices[i] }),
      ]),
    ),
  ]);
}

const checkedChoices = (fieldset) =>
  [...fieldset.querySelectorAll("input:checked")].map((input) => Number(input.value));

/** Lock a question and show its outcome, in words as well as colour, and why. */
function markQuestion(fieldset, { correct: correctChoices, explanation }, answer, right) {
  fieldset.querySelector("legend").append(
    createElement("span", { className: right ? "verdict is-right" : "verdict is-wrong", textContent: right ? "✓ Right" : "✗ Wrong" }),
  );
  fieldset.querySelectorAll(".choice").forEach((label) => {
    const input = label.querySelector("input");
    input.disabled = true;
    const choice = Number(input.value);
    const correct = correctChoices.includes(choice);
    const chosen = answer.includes(choice);
    if (!correct && !chosen) return;
    let [outcome, note] = ["is-wrong", "Wrong"];
    if (correct) [outcome, note] = chosen ? ["is-right", "Correct"] : ["is-missed", "Correct, you missed it"];
    label.classList.add(outcome);
    label.append(createElement("span", { className: "choice-note", textContent: note }));
  });
  fieldset.append(createElement("p", { className: "explanation", textContent: explanation }));
}

/*
 * The line under the score: one of a few variants, picked at random, by the share of right answers (not
 * their count, so it holds for any quiz size; the server sets the size). Light anime flavour, never mocking.
 * Each tier holds from its `share` up to the next one; any right answer at all is at least the second-lowest.
 */
const SCORE_MESSAGES = [
  {
    share: 1,
    variants: [
      (name) => `Perfecto, ${name}. Senpai has noticed you!`,
      (name) => `Flawless, ${name}. You're a real otaku, no doubt about it.`,
      (name) => `Wow, ${name}! You should really be proud!`,
    ],
  },
  {
    share: 0.8,
    variants: [
      (name) => `So close, ${name}! Perfection is within reach.`,
      (name) => `A true otaku, ${name}; only a detail got away.`,
      (name) => `${name}, your power level is impressive. Perfection is one step away.`,
    ],
  },
  {
    share: 0.6,
    variants: [
      (name) => `More right than wrong, ${name}. You clearly know the story.`,
      (name) => `Solid, ${name}. You followed the story; a few of its twists slipped past you.`,
    ],
  },
  {
    share: 0.4,
    variants: [
      (name) => `Your senses are sharpening, ${name}; the plot twists still got you.`,
      (name) => `${name}, you're getting there. A rewatch might unlock your next form.`,
    ],
  },
  {
    share: Number.MIN_VALUE, // the smallest number above 0: any right answer
    variants: [
      (name) => `${name}, you found a clue. The rest of the story is waiting for a rewatch.`,
      (name) => `A first spark, ${name}. Every power-up starts somewhere.`,
    ],
  },
  {
    share: 0,
    variants: [
      (name) => `Every legend starts at zero, ${name}. Your training arc begins now.`,
      (name) => `Not this time, ${name}. Even the strongest heroes lose their first fight.`,
      (name) => `A blank scroll, ${name}. Rewatch, come back, and fill it in.`,
    ],
  },
];

function scoreMessage(score, total) {
  const { variants } = SCORE_MESSAGES.find(({ share }) => score / total >= share);
  return variants[Math.floor(Math.random() * variants.length)](otakuName());
}

function showResult(result, root, entry, score, total) {
  const heading = createElement("h2", { className: "score", textContent: `${score} / ${total}` });
  const next = createElement("button", { type: "button", className: "button", textContent: "Take the next quiz" });
  next.addEventListener("click", async () => {
    if (isLoading(next)) return;
    next.setAttribute("aria-busy", "true"); // the results stay until the next questions are ready
    renderQuiz(root, entry, await loadQuiz(entry.mal_id));
    if (!root.offsetParent) return; // the user has left the quiz meanwhile
    window.scrollTo(0, 0);
    focusHeading(root.querySelector("h1"));
  });
  result.replaceChildren(
    heading,
    createElement("p", { className: "score-message", textContent: scoreMessage(score, total) }),
    next,
  );
  result.hidden = false;
  window.scrollTo(0, 0);
  focusHeading(heading);
  if (score === total) celebratePerfectScore();
}
