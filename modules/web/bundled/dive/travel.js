// Scrolling by voice: the page, the list of the sessions or the side panel, by a screen, by a little, to an end, or to a
// place - a question, the last answer, any words that stand there.
import { first, over } from "./controls.js";
import { plain } from "./phrases.js";

const LITTLE = 0.3, MOST = 0.8;   // of what is seen at once
const OVER = 0.2;                 // of what is seen is left over a place: the voice's own plate stands there
const seen = (n) => n && n.getClientRects().length > 0;
const scrolls = (n) => n.scrollHeight > n.clientHeight + 4 && /auto|scroll/.test(getComputedStyle(n).overflowY);
// what scrolls in a part of the page: the largest of it, itself or inside
function within(root) {
  if (!root || !seen(root)) return null;
  const all = [root, ...root.querySelectorAll("*")].filter((n) => n.clientHeight > 60 && scrolls(n) && !n.matches("textarea, pre, .dive *"));
  return all.sort((a, b) => b.clientHeight * b.clientWidth - a.clientHeight * a.clientWidth)[0] || null;
}
const PANES = { page: () => within(over()) || within(document.getElementById("main")), list: () => within(document.getElementById("list")) || document.getElementById("list"),
  panel: () => within(document.querySelector(".side:not([hidden])")) };
const holder = (n) => { for (let up = n.parentElement; up; up = up.parentElement) if (scrolls(up)) return up; return null; };

const KNOWN = {
  question: () => [...document.querySelectorAll("#main .ask-card")].filter(seen).at(-1),
  answer: () => [...document.querySelectorAll("#main .feed .row.out:not(.notify, .ask, .sent-file)")].filter(seen).at(-1),
  mine: () => [...document.querySelectorAll("#main .feed .row.me.mine")].filter(seen).at(-1),
};
const HEADS = "h1, h2, h3, h4, h5, summary, legend, .sgroup-h, .sp-lb, .set-label, .set-sub, .gt, [role=heading]";
// the place the words stand at: a heading before a plain text, the words whole before a part of them, the shortest text that has them
export function place(words) {
  const want = plain(words), roots = over() ? [over()] : [document.getElementById("main"), document.querySelector(".side:not([hidden])"), document.getElementById("list")].filter(seen);
  if (!want) return null;
  for (const root of roots) for (const css of [HEADS, "p, li, label, td, th, button, a, dt, dd, span, div, strong"]) {
    let best = null, how = 3;
    for (const n of root.querySelectorAll(css)) {
      if (!seen(n) || n.closest(".dive") || n.textContent.length > 4000) continue;
      const text = plain(n.textContent), rank = text === want ? 0 : text.startsWith(want) ? 1 : text.includes(want) ? 2 : 3;
      if (rank < how || (rank === how && rank < 3 && n.textContent.length < best.textContent.length)) { best = n; how = rank; }
    }
    if (best) return best;
  }
  return null;
}
// the headings of the page, for the model: what there is to scroll to
export function headings(most = 40) {
  const root = over() || document.getElementById("main"), out = new Set();
  for (const n of root?.querySelectorAll("h2, h3, h4, h5, .set-sub") || []) if (seen(n) && !n.closest(".md, .ask-card, .dive") && first(n)) out.add(first(n).slice(0, 60));
  return [...out].slice(0, most);
}

// went - what is shown with the light once it is there
function step(pane, where, went = null) {
  let from = null, at = null;
  return { id: "scroll", guard: () => !!pane(), shown: went, check: () => at !== null,
    run() { const f = pane(); from = f.scrollTop; f.scrollTo({ top: where(f), behavior: "instant" }); at = f.scrollTop; },
    undo() { const f = pane(); if (!f || Math.abs(f.scrollTop - at) > 2) return "kept"; f.scrollTo({ top: from, behavior: "instant" }); return "undone"; } };
}
// x: { pane, to: "down" | "up" | "top" | "end", little } or { at: words }; null - there is no such place
export function travel(x) {
  if (!x.at) {
    const pane = PANES[x.pane || "page"], part = x.little ? LITTLE : MOST;
    return pane() ? step(pane, (f) => ({ top: 0, end: f.scrollHeight, up: f.scrollTop - f.clientHeight * part, down: f.scrollTop + f.clientHeight * part })[x.to]) : null;
  }
  const node = KNOWN[x.at] ? KNOWN[x.at]() : place(x.at), box = node && holder(node);
  if (!node) return null;
  // (a page that has nothing to scroll shows the place where it stands)
  return step(() => box || document.scrollingElement, (f) => f.scrollTop + node.getBoundingClientRect().top - (f === document.scrollingElement ? 0 : f.getBoundingClientRect().top) - f.clientHeight * OVER, () => node);
}
