// The state counts under the list ("2 working · 22 idle · 106 asleep"): a row when every part fits one line, otherwise a column,
// each part on its own line. Nothing in between ("2 and 1"), and the choice does not depend on the numbers: it is made by the width of
// the column and the longest form of every part (the plural of its word, the digits it has now), so "idle" → "idles" or 2 → 3
// does not move the block, and a column dragged back and forth changes it once, at one width.
import { el, lookSig } from "./dom.js";
import { S } from "./state.js";
import { t } from "./i18n.js";
import { rolesOn } from "./roles.js";
import { tucked } from "./calmlist.js";

// the longest text of a count's word among the plural forms for a number of the same digits as n (1, 2, 5 — and 21, 22, 25: "one",
// "few", "many" of the languages that have them)
function longest(key, n) {
  const base = n < 10 ? 0 : 2 * 10 ** (String(n).length - 1);
  return [n, ...[1, 2, 5].map((k) => base + k)].map((c) => t(key, { count: c })).reduce((a, b) => (b.length > a.length ? b : a));
}

const long = new WeakMap();   // a part → its longest form (kept off the DOM: Clean's row stays the nodes it was)

// the row: a part for every state that has sessions (the footer under the list, sidebar.js)
export function stateCounts() {
  const sess = S.snap.sessions.filter((s) => !tucked(s));
  // every session is counted exactly once, the sum is the number of sessions; an unknown or empty status counts as idle
  const by = (st) => sess.filter((s) => s.status === st).length;
  // (by roles no one is asleep on the screen: the resting ones count as free)
  const wait = by("waiting"), work = by("working"), fail = by("failed"), rest = rolesOn() ? 0 : by("asleep");
  const free = sess.length - wait - work - fail - rest;
  const box = el("div", "counts");
  box.setAttribute("aria-label", t("web.sidebar.counts_aria"));
  for (const [s, n, key] of [["wait", wait, "web.sidebar.count_wait"], ["work", work, "web.sidebar.count_work"],
      ["free", free, "web.sidebar.count_free"], ["fail", fail, "web.sidebar.count_fail"], ["rest", rest, "web.sidebar.count_rest"]]) {
    if (!n) continue;
    const item = el("span", null, t(key, { count: n }));
    item.dataset.s = s;
    long.set(item, longest(key, n));
    box.append(item);
  }
  if (!box.childElementCount) box.append(el("span", null, t("web.sidebar.no_sessions")));
  // the same words: the row on the page stays, already in its form (its foot and the fonts are watched below)
  const key = lookSig() + "\0" + box.outerHTML;
  if (last?.isConnected && last.__built === key) return last;
  box.__built = key;
  return box;
}

let watched = null, last = null, fonts = false;
// once more in the next frame: from a ResizeObserver callback the new form would resize the observed foot inside the callback (the
// browser reports a loop error), and after a web font arrives (font-display: swap) the parts have another width
const refit = () => requestAnimationFrame(() => last?.isConnected && fitCounts(last));
// call it with the row already in the page: it measures the row as the page lays it out now. The foot is watched once, so a drag of the
// column's edge puts the row in the right form without a redraw of the list
export function fitCounts(box) {
  last = box;
  const foot = box.parentNode;
  if (foot && watched?.foot !== foot) {
    watched?.ro.disconnect();
    watched = { foot, ro: new ResizeObserver(refit) };
    watched.ro.observe(foot);
  }
  if (!fonts && document.fonts) {
    fonts = true;
    document.fonts.addEventListener?.("loadingdone", refit);
    document.fonts.ready?.then(refit);
  }
  // Clean keeps its own counts row as it was (its wrap, font and gaps): no mark, nothing measured
  if (document.documentElement.classList.contains("th-clean")) { box.__fit = true; return void box.removeAttribute("data-stack"); }
  if (!box.offsetParent) return;   // not shown: no layout to read; showing it resizes the foot
  // the same row, unseen, every part in its longest form and on one line: its width against the room the row has
  const probe = box.cloneNode(false);
  probe.className = "counts counts-probe";
  probe.removeAttribute("data-stack");   // the clone keeps the row's own mark: a column would measure its widest part, and the form would flip on every redraw
  probe.append(...[...box.children].map((p) => el("span", null, long.get(p) || p.textContent)));
  box.after(probe);
  const need = probe.scrollWidth, room = box.clientWidth;
  probe.remove();
  box.toggleAttribute("data-stack", need > room);
  box.__fit = true;   // the same row needs no measuring on the next redraw (sidebar.js)
}
