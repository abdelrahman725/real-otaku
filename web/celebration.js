/*
 * The celebration after a perfect quiz score: golden stars falling from the top of the screen for a few
 * seconds. It never blocks the page: clicks pass through it, and it removes itself once the last star
 * has fallen. CSS runs the animation (styles.css, "celebration"); this file only builds it. Screen readers
 * skip it (aria-hidden), and so does "reduce motion", as the score and its message already say the same.
 */
import { createElement, icon } from "./dom.js";

const STARS = 40;

const random = (min, max) => min + Math.random() * (max - min);

/*
 * A star falls at a steady speed (light things reach their top speed almost at once) while it sways side
 * to side like a pendulum, each with its own size and timing, so no two stars move alike.
 */
function star() {
  const swayTime = random(1.6, 3);
  const svg = icon("star");
  svg.classList.add("star");
  svg.style.cssText = [
    `--x: ${random(0, 100)}vw`,
    `--size: ${random(14, 30)}px`,
    `--shade: ${Math.random() < 0.5 ? "#f2b705" : "#ffcf33"}`,
    `--delay: ${random(0, 4)}s`,
    `--fall-time: ${random(4.5, 6.5)}s`,
    `--sway: ${random(12, 40)}px`,
    `--sway-time: ${swayTime}s`,
    `--sway-delay: ${-random(0, swayTime)}s`, // negative: start mid-swing
  ].join(";");
  return svg;
}

export function celebratePerfectScore() {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  const stars = Array.from({ length: STARS }, star);
  const shower = createElement("div", { className: "celebration", "aria-hidden": "true" }, stars);
  let falling = stars.length;
  shower.addEventListener("animationend", () => {
    if (--falling === 0) shower.remove(); // only the falls end: the sways repeat
  });
  document.body.append(shower);
}
