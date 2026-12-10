// Loading skeletons of the phone (Clean, a window up to 760 px: the app's and a narrow browser's): plates in the shape of the
// list's rows and the feed's messages instead of an empty list and a line of text. The list's are in index.html (drawn before any
// script runs) and go with the first snapshot; the feed's are built here for a session whose timeline has not come yet.
// Nothing shows in the first 300 ms (CSS: .sk-late), so an answer that comes quickly never flashes; the swap moves nothing — the
// plates have the live sizes. The look is in clean/clean.css; everywhere else the old lines stay.
import { el } from "./dom.js";
import { t } from "./i18n.js";

export const WAIT_MS = 300;
// one sweep of the band, in ms: the one value in clean.css (--sk-sweep) that the animation runs on too
// read once and kept (a style read on every rebuild forces a recalculation); while it reads zero (not a phone yet) it is asked again
let sweepKept = 0;
const sweepMs = () => {
  if (sweepKept) return sweepKept;
  const v = getComputedStyle(document.documentElement).getPropertyValue("--sk-sweep").trim(), n = parseFloat(v);
  return sweepKept = n > 0 ? (v.endsWith("ms") ? n : n * 1000) : 0;
};
const began = new Map();   // session -> when its feed was first asked for (performance.now): the 300 ms count from here

export const skeletonOn = () => document.documentElement.classList.contains("th-clean") && matchMedia("(max-width: 760px)").matches;

// the plates left in the list, over it and in the footer (index.html) go; called when the list is built from the first snapshot
export function listReady() {
  document.getElementById("sk-list")?.remove();
  document.getElementById("sk-lim")?.remove();
  document.querySelector(".sk-tabs")?.remove();
  document.documentElement.classList.remove("sk-now");
}

// own messages and the agent's, bottom up as a chat reads: [kind, lines, width]
const SHAPE = [["out", 1, 120], ["in", 3], ["out", 1, 168], ["in", 2], ["out", 2, 252], ["in", 3]];

// the feed's plates for a session, or null when this page keeps the line "Loading the feed…" (Classic, a desktop window)
export function feedSkeleton(name) {
  if (!skeletonOn()) return null;
  if (!began.has(name)) began.set(name, performance.now());
  const left = Math.max(0, WAIT_MS - (performance.now() - began.get(name)));
  // `feed-loading`: the class the line had, for what finds it by the class
  const root = el("div", "feed-loading sk-feed" + (left ? " sk-late" : ""));
  root.setAttribute("role", "status");
  root.setAttribute("aria-label", t("web.main.feed_loading"));
  if (left) root.style.setProperty("--sk-wait", `${Math.round(left)}ms`);
  const art = el("div", "sk-art");
  art.setAttribute("aria-hidden", "true");
  for (const [kind, lines, width] of SHAPE) {
    if (kind === "out") {
      const b = el("div", "sk-out");
      b.style.setProperty("--n", String(lines));
      b.style.setProperty("--w", `${width}px`);
      art.append(b);
      continue;
    }
    const body = el("div", "sk-body");
    body.append(el("span", "sk-head"), ...Array.from({ length: lines }, () => el("span", "sk-line")));
    const msg = el("div", "sk-in");
    msg.append(el("span", "sk-av"), body);
    art.append(msg);
  }
  // the band goes on from where it was: the feed is rebuilt on every snapshot, and a new element would start its sweep over
  const shine = el("span", "sk-shine");
  const sweep = sweepMs();
  if (sweep) shine.style.animationDelay = `-${Math.round((performance.now() - began.get(name)) % sweep)}ms`;
  root.append(art, shine);
  return root;
}

// the session's feed has come: the next time it waits it counts its 300 ms again
export function feedSkeletonDone(name) { began.delete(name); }
