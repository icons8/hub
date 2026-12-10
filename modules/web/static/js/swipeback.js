// "Back" in the phone app, as a phone's own apps do it: the screen follows the finger and the one it came from lies under it.
// A chat goes back to the list of sessions, a section of Settings to the list of sections; the "‹" button is the same
// motion without a finger, and the app's own back (Android's system gesture, through window.__hubBack below) drives it too.
//
//   - from the leading edge (the left one; the right in a right-to-left page) a finger pulls the screen aside; the list under
//     it shifts a third of the way and is dimmed, both come to rest together. Only transform and opacity move: no layout
//   - let go past the half, or with a quick flick, and the screen goes away on its own; let go earlier and it comes back.
//     The rest of the way takes as long as it has left to go, never more than SETTLE ms, on a decelerating curve
//   - "reduce motion": nothing moves; a swipe from the edge past a short distance simply goes back
//   - only in the phone app (html.in-app), only on a narrow screen: a browser keeps its own back, and there is one gesture
//     of the system there
//
// The app asks the page whether a back is there (window.__hubBack.usable()) and leaves the edge to the page when it is;
// an app of an earlier version, a page of an earlier hub (no answer): the app's own back works as it did.
const root = document.documentElement;
const narrowQuery = matchMedia("(max-width: 760px)");
const reduced = matchMedia("(prefers-reduced-motion: reduce)");

const SLOP = 8;         // px before the direction is decided
const SETTLE = 280;     // ms for the whole width
const MIN = 120;        // ms for the shortest rest of the way
const PARALLAX = 0.3;   // the screen under moves this part of its width
const DIM = 0.18;       // how dark the screen under is at the start
const FLICK = 0.4;      // px/ms toward the inside: a flick that goes back from anywhere past a few steps
const HALF = 0.5;       // of the width: let go past it and the screen goes
const EASE = "cubic-bezier(0.32, 0.72, 0, 1)";   // --ease-drawer (css/tokens.css): a decelerating curve that starts gently, so the hand-over from the finger has no jump

let target = () => null;   // set by init: the address of the screen to go back to, or null (there is none from here)
let g = null;              // the finger: { x0, y0, id, rtl, W, samples, mode: "wait"|"drag"|"no" }
let run = null;            // what moves now: { main, aside, dim, to }
let busy = false;          // the screen is settling: a new touch waits

const $ = (id) => document.getElementById(id);
const sign = () => (getComputedStyle(root).direction === "rtl" ? -1 : 1);
const inApp = () => root.classList.contains("in-app");
const covered = () => !!document.querySelector("dialog[open], .lightbox:not([hidden]), .msg-menu");
const usable = () => inApp() && narrowQuery.matches && !!target() && !covered();

function parts() {
  const app = $("app");
  return { app, main: app?.querySelector(":scope > main"), aside: app?.querySelector(":scope > aside") };
}

function start(dir = sign()) {
  const { app, main, aside } = parts();
  if (!app || !main || !aside) return null;
  const dim = document.createElement("div");
  dim.className = "sb-dim";
  app.append(dim);
  root.classList.add("sb");
  root.classList.toggle("sb-rev", dir < 0);   // the screen goes toward the left: its shadow is on the other side
  return (run = { main, aside, dim, to: target(), W: app.clientWidth || innerWidth, dir });
}

// the screens at p (0 — as it was, 1 — gone), set at once
function place(p) {
  const { main, aside, dim, W, dir } = run;
  main.style.transform = `translate3d(${dir * p * W}px, 0, 0)`;
  aside.style.transform = `translate3d(${dir * -PARALLAX * (1 - p) * W}px, 0, 0)`;
  dim.style.opacity = String(DIM * (1 - p));
}

function clear() {
  if (!run) return;
  for (const n of [run.main, run.aside]) n.style.transform = "";
  run.dim.remove();
  root.classList.remove("sb", "sb-rev");
  run = null;
  busy = false;
}

// the rest of the way from p to the end (1 — going back, 0 — staying)
function settle(from, end, done) {
  const r = run;
  busy = true;
  if (reduced.matches) { place(end); finish(end, done); return; }
  const ms = Math.round(MIN + (SETTLE - MIN) * Math.abs(end - from));
  const at = (p) => {
    const { W, dir } = r;
    return [`translate3d(${dir * p * W}px, 0, 0)`, `translate3d(${dir * -PARALLAX * (1 - p) * W}px, 0, 0)`, DIM * (1 - p)];
  };
  const [m0, a0, d0] = at(from), [m1, a1, d1] = at(end);
  const opts = { duration: ms, easing: EASE, fill: "forwards" };
  const anims = [r.main.animate([{ transform: m0 }, { transform: m1 }], opts),
    r.aside.animate([{ transform: a0 }, { transform: a1 }], opts),
    r.dim.animate([{ opacity: d0 }, { opacity: d1 }], opts)];
  place(end);   // what stays when the animations are gone (finish() cancels them)
  Promise.all(anims.map((a) => a.finished)).then(() => finish(end, done), () => finish(end, done));
}

function finish(end, done) {
  const r = run;
  if (!r) return;
  r.main.getAnimations().forEach((a) => a.cancel());
  r.aside.getAnimations().forEach((a) => a.cancel());
  r.dim.getAnimations().forEach((a) => a.cancel());
  if (end < 1) { clear(); done?.(false); return; }
  // gone: the address changes under the screens as they are, the page draws the list in the same step, and only then the
  // screens stop being held (nothing shows in between: both are in place)
  let over = false;
  const out = () => { if (over) return; over = true; clear(); done?.(true); };
  addEventListener("hashchange", () => setTimeout(out, 0), { once: true });
  setTimeout(out, 400);   // the address was already that one: no event
  if (location.hash !== r.to) location.hash = r.to; else out();
}

// ---- the finger

// px/ms toward the inside over the last 100 ms before the finger left; a finger that stopped before it left has none
function speed(was, now) {
  const s = was.samples, last = s[s.length - 1];
  if (now - last.t > 100) return 0;
  const old = s.find((p) => now - p.t <= 100) || s[0];
  if (last.t > old.t) return (last.dx - old.dx) / (last.t - old.t);
  return last.dx > old.dx ? Infinity : 0;   // the moves came in one instant
}

// The edge is a strip of its own (css/base.css .sb-edge): the browser scrolls it up and down only (touch-action: pan-y), so a
// finger that goes across it is the page's whole way, as pointer events, with no listener on the page that waits to be
// told no (it would hold every scroll of every screen until the script answered). It stands over the chat down to the
// field, and over a section of Settings to the bottom; anywhere else on the screen the page is as it was.
let edge = null;
function fit() {
  const dock = document.querySelector("main > .dock");
  edge.style.bottom = `${dock ? Math.max(0, innerHeight - dock.getBoundingClientRect().top) : 0}px`;
}
// called after each redraw of the page: the strip stands only where a back is
export function syncSwipeBack() {
  const on = usable();
  if (on && !edge) edge = build();
  if (!edge) return;
  edge.hidden = !on;
  if (on) fit();
}
addEventListener("resize", () => { if (edge && !edge.hidden) fit(); });

function build() {
  const n = document.createElement("div");
  n.className = "sb-edge";
  n.setAttribute("aria-hidden", "true");
  n.addEventListener("pointerdown", (e) => {
    g = null;
    if (busy || e.pointerType !== "touch" || !e.isPrimary) return;
    n.setPointerCapture(e.pointerId);
    g = { id: e.pointerId, x0: e.clientX, y0: e.clientY, rtl: sign() < 0, samples: [{ t: e.timeStamp, dx: 0 }], mode: "wait" };
  });
  n.addEventListener("pointermove", (e) => {
    if (!g || g.mode === "no" || e.pointerId !== g.id) return;
    const dx = (g.rtl ? g.x0 - e.clientX : e.clientX - g.x0), dy = e.clientY - g.y0;
    if (g.mode === "wait") {
      if (Math.hypot(dx, dy) < SLOP) return;
      // up and down, or back toward the edge: not a back
      if (dx <= 0 || Math.abs(dx) < Math.abs(dy) * 1.2) { g.mode = "no"; return; }
      g.mode = "drag";
      if (!reduced.matches && !start()) { g.mode = "no"; return; }
    }
    g.samples.push({ t: e.timeStamp, dx });
    if (g.samples.length > 20) g.samples.shift();
    g.dx = dx;
    if (run) place(Math.max(0, Math.min(1, dx / run.W)));
  });
  n.addEventListener("pointerup", (e) => {
    const was = g;
    if (!was || e.pointerId !== was.id) return;
    g = null;
    if (was.mode !== "drag") return;
    const v = speed(was, e.timeStamp);
    const dx = was.dx || 0;
    if (reduced.matches) {   // nothing moved: a swipe of a few steps goes back
      if (dx >= 48 || v >= FLICK) { const to = target(); if (to && location.hash !== to) location.hash = to; }
      return;
    }
    const p = Math.max(0, Math.min(1, dx / run.W));
    settle(p, (p >= HALF && v > -FLICK / 2) || (v >= FLICK && dx >= 16) ? 1 : 0);
  });
  n.addEventListener("pointercancel", () => cancelDrag());
  document.documentElement.append(n);
  return n;
}

function cancelDrag() {
  const was = g;
  g = null;
  if (was?.mode === "drag" && run) settle(Math.max(0, Math.min(1, (was.dx || 0) / run.W)), 0);
}

// ---- the button and the app's own back

// "‹" of a chat or of a section: the same motion without a finger; false — nothing to move here (the caller goes by itself)
export function goBack(to) {
  if (!usable() || busy || reduced.matches || !to || to !== target() || g?.mode === "drag") return false;
  if (!start()) return false;
  place(0);
  settle(0, 1);
  return true;
}

// the app's back (a system gesture the page does not see): started(side) → pulled(p) → ended(true|false); ended(true) goes
// back as the button does. `side` is the edge the system's gesture came from: 1 the left, -1 the right (it is the direction
// the screen goes, whatever the page's own). Each answers whether the page took it (false: the app does what it did before)
window.__hubBack = {
  usable,
  started(side) {
    if (!usable() || busy || reduced.matches || run) return false;
    return !!start(side < 0 ? -1 : side > 0 ? 1 : sign()) && (place(0), true);
  },
  pulled(p) { if (!run || busy) return false; place(Math.max(0, Math.min(1, Number(p) || 0))); return true; },
  ended(go, p) {
    if (!run || busy) return false;
    const at = Math.max(0, Math.min(1, Number(p) || 0));
    settle(at, go ? 1 : 0);
    return true;
  },
  // a back with nothing before it (the keyboard's, the button): the button's motion
  back() {
    const to = target();
    return !!to && goBack(to);
  },
};

export function initSwipeBack(whereTo) { target = whereTo; }
