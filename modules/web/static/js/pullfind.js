// The phone app's search in Clean. The field is not on the list until it is asked for: a pull down on the list from its top
// brings it in above the tabs (it follows the finger; let go past half and it stays, short of it it goes back), a tap in it opens
// the search (the hub's name and limits step aside, "Cancel" stands next to the field), Cancel puts the field away again. The
// keys do the same without a finger: ⌘K, ⌘F and "/" on the list, and Tab reaches the field (it opens when it gets the focus).
// What the states look like is css (clean.css, the phone block); here: when they are, and the one thing css may not do — the ease
// of a layout change (the page keeps layout out of its transitions): a Web Animation on the row's height instead.
import { $, el } from "./dom.js";
import { t } from "./i18n.js";
import { searchHeld } from "./ext.js";

const root = document.documentElement;
const phone = matchMedia("(max-width: 760px)");
const FLAT = ":has(.wpill:not([hidden]), #slot-sidebar-header > *)";
const still = matchMedia("(prefers-reduced-motion: reduce)");
const EASE = "cubic-bezier(0.23, 1, 0.32, 1)";   // ease-out: quick at the start, soft at the end
const MS = 220;   // the longest ease (a whole row's way); a shorter way takes proportionally less
const SLOP = 8;   // px of a finger's way before it is a pull and not a tap that slipped
const HOLD = 350;   // ms a blurred empty field waits before it goes: a tap that blurred it (a row, "Cancel") lands first

// the pull is only where the field is folded away: the phone app in Clean (css has the same condition)
const ready = () => root.classList.contains("in-app") && root.classList.contains("th-clean") && phone.matches;

let pulled = false;   // the field is brought in and waits for a tap (not the open search)
let row = null, finger = null;
let settle = null;   // the ease running on the row: { anim, apply } (apply: the state it is going to)

const rowH = () => parseFloat(getComputedStyle(row).getPropertyValue("--find-row")) || 48;   // the revealed row's height, css's

// the field is open while it has text, the focus (or "Cancel" has it), or a view holds it (a plugin's own query)
function opened() {
  const f = $("filter");
  return !!f && (!!f.value || searchHeld() || !!row?.contains(document.activeElement));
}

// the row holds "Waiting for you" (the page's own tick of it) or a plugin's icons: it is as tall as the revealed one, nothing to move
// (the pill stands there only with the square ticked: clean.css hides it otherwise, and the row folds as without one)
const flat = () => row.matches(root.classList.contains("th-clean-waitbox") ? FLAT : ":has(#slot-sidebar-header > *)");

// the row is as css has it: no height of the finger's or of an ease, no class that lets the field show in a row of no height
function bare() {
  if (!row) return;
  row.classList.remove("find-anim");
  row.style.height = "";
}

// the ease is over or cut (a new touch, the field opened under it): the row is as css has it and the state it was going to is the state
function stop() {
  const s = settle;
  if (!s) return;
  settle = null;
  s.anim.cancel();
  bare();
  s.apply();
}

// the classes the css reads; the hub's name row steps aside on opening and comes back on closing, with an ease of its own, and the
// field's row goes 44 to 0 with it (not in one frame: the list would jump up by the row and slide down with the name row)
export function syncFind() {
  const f = $("filter");
  if (!f || !root.classList.contains("in-app")) return;
  row ||= f.closest(".search-row");
  const open = opened();
  if (settle && open) stop();   // (a caller that wants the field in stops the ease itself, with its own state after: openFind)
  if (open) pulled = false;
  const cl = root.classList;
  const was = cl.contains("find-open"), shown = was || cl.contains("find-pulled"), head = $("hub-switch-row");
  const go = ready() && !still.matches;
  const ease = head && was !== open && go;
  const fold = go && shown && !open && !pulled && !flat();
  const h0 = ease ? head.offsetHeight : 0;
  if (fold) row.classList.add("find-anim");   // the field stays in the row while it goes
  cl.toggle("find-open", open);
  cl.toggle("find-pulled", pulled && !open);
  if (fold) slide(rowH(), 0, () => {});
  if (!ease) return;
  const [from, to] = open ? [h0, 0] : [0, head.offsetHeight];
  if (from !== to) head.animate([{ height: from + "px", opacity: open ? 1 : 0, visibility: "visible" },
    { height: to + "px", opacity: open ? 0 : 1, visibility: "visible" }], { duration: MS, easing: EASE });
}

// the row from `from` px to `to` (the field shows in it, anchored to the bottom, the list under it follows); `apply` sets the state
// the row ends in
function slide(from, to, apply) {
  stop();
  // nothing to ease (no motion asked for, or the finger came back where it started): the row is css's at once, whatever the finger left
  if (still.matches || from === to) { bare(); apply(); return syncFind(); }
  row.classList.add("find-anim");
  row.style.height = to + "px";
  const anim = row.animate([{ height: from + "px" }, { height: to + "px" }],
    { duration: Math.max(MS / 2, MS * Math.abs(to - from) / rowH()), easing: EASE });
  settle = { anim, apply };
  anim.onfinish = () => { if (settle?.anim === anim) { stop(); syncFind(); } };
}

// the finger's way ends with the field put away: the class goes with the state (a field gone is not "closed" once more by an ease)
function away(from) {
  slide(from, 0, () => { pulled = false; root.classList.remove("find-pulled"); });
}

function put(from) {
  slide(from, rowH(), () => { pulled = true; });
}

// "Cancel" (and Esc with a keyboard): the text goes, the field goes
function cancel() {
  const f = $("filter");
  if (f.value && !searchHeld()) { f.value = ""; f.dispatchEvent(new Event("input")); }
  if (document.activeElement === f || row.contains(document.activeElement)) document.activeElement.blur();
  pulled = false;
  syncFind();
}

function start(e) {
  const list = $("list");
  lost();   // a second finger (or a touch that never ended) lands on a gesture under way: it is not a pull any more, the field goes as for a cancel
  if (settle) { stop(); syncFind(); }   // a touch lands in the middle of an ease: the ease is over, its state is the state
  if (!ready() || e.touches.length !== 1 || opened() || !list || !onList()) return;
  if (e.target.closest(".aside-foot, .nav-pop, input, .find-cancel")) return;
  // the field already in: a swipe up on the header strip puts it away again (the list is for scrolling); not in: a pull from the list's top
  const near = e.target.closest(".search-row, .active-bar");
  if (pulled ? !near : list.scrollTop > 0) return;
  const p = e.touches[0];
  finger = { x: p.clientX, y: p.clientY, on: false, mode: pulled ? "away" : "pull", p: 0, at: 0, last: 0 };
}

function move(e) {
  if (!finger || finger.dead) return;
  const p = e.touches[0], dy = p.clientY - finger.y, dx = p.clientX - finger.x;
  if (!finger.on) {
    const pull = finger.mode === "pull";
    if (Math.abs(dx) > 10 && Math.abs(dx) > Math.abs(dy) || (pull ? dy < -4 || $("list").scrollTop > 0 : dy > 4)) { finger.dead = true; return; }
    if (Math.abs(dy) < SLOP) return;
    finger.on = true;
    finger.y = p.clientY;   // the field starts from nothing under the finger, not with the slop's jump
    stop();
    // a row that holds "Waiting for you" or a plugin's icons is as tall as the revealed one: the field then comes in beside them at the
    // let-go, with nothing to follow
    finger.flat = flat();
    if (!finger.flat) row.classList.add("find-anim");
    finger.last = performance.now();
    return move(e);
  }
  if (e.cancelable) e.preventDefault();   // the list's own bounce is not what a pull is
  const h = rowH(), d = p.clientY - finger.y;
  const was = finger.p;
  finger.p = Math.max(0, Math.min(h, finger.mode === "pull" ? d : h + d));
  if (!finger.flat) row.style.height = finger.p + "px";
  const now = performance.now();
  finger.v = (finger.p - was) / Math.max(1, now - finger.last);   // px/ms, the sign of the last stretch
  finger.last = now;
}

function end() {
  const g = finger;
  finger = null;
  if (!g?.on) return;
  const h = rowH();
  // half-way decides; a quick flick decides before that
  const v = performance.now() - g.last > 80 ? 0 : g.v || 0;   // a finger that stopped before it lifted is not a flick
  const keep = Math.abs(v) > 0.8 ? v > 0 : g.p >= h / 2;
  if (g.flat) { pulled = keep; syncFind(); return; }
  (keep ? put : away)(g.p);
}

// the system took the finger (a call, a swipe from the edge): the gesture was not finished, so nothing is kept, whatever its speed or way:
// a field being pulled in goes back, a field being pushed away comes back to stand
function lost() {
  const g = finger;
  finger = null;
  if (!g?.on || g.flat) return;
  (g.mode === "pull" ? away : put)(g.p);
}

// the list of sessions is on the screen (not a chat, not the settings' list screen: no search row there)
const onList = () => $("app").dataset.view === "list" && !$("app").hasAttribute("data-settings");

// ⌘K already comes through focusSearch (ext.js); ⌘F and "/" are the same on the list of the phone app, where the field is a folded one
export function findKey(e) {
  const slash = e.key === "/" && !e.metaKey && !e.ctrlKey;   // (Shift+7 is "/" on some layouts: the key says what it types)
  const find = (e.metaKey || e.ctrlKey) && !e.shiftKey && !e.altKey && e.code === "KeyF";
  if (!(slash || find) || e.altKey || e.isComposing || !ready() || document.querySelector("dialog[open]")) return false;
  const f = $("filter");
  if (!f || !onList()) return false;
  if (slash && e.target.closest?.("input, textarea, select, [contenteditable]")) return false;   // the person is typing a slash
  e.preventDefault();
  openFind(f);
  f.select();
  return true;
}

function openFind(f) {
  finger = null;   // a finger still pulling is not the one that asked
  stop();   // a field going away (its ease still runs): it stays, the state is the one asked for here
  bare();
  pulled = true;   // the field is in layout before it takes the focus (a folded one takes none), then it is open
  syncFind();
  f.focus();
}

export function bindPullFind() {
  const f = $("filter"), aside = f?.closest("aside");
  if (!f || !aside) return;
  row = f.closest(".search-row");
  const x = el("button", "find-cancel", t("web.sidebar.find_cancel"));
  x.type = "button";
  x.addEventListener("click", cancel);
  f.closest(".search").after(x);
  // the way in without a finger: a button only a screen reader and the Tab key see (css), first in the list's order; reached or
  // pressed it opens the search and the focus goes into the field (the folded field itself takes no focus: it is not on the screen)
  const way = el("button", "sr find-way", t("web.sidebar.find"));
  way.type = "button";
  way.addEventListener("click", () => openFind(f));
  way.addEventListener("focus", () => openFind(f));
  row.before(way);   // not inside the row: the row's first child stays the field (themes and tests measure by it)
  aside.addEventListener("touchstart", start, { passive: true });
  aside.addEventListener("touchmove", move, { passive: false });
  aside.addEventListener("touchend", end);
  aside.addEventListener("touchcancel", lost);
  f.addEventListener("focus", syncFind);
  f.addEventListener("input", syncFind);
  // folding moves the list up by the row: not before the tap that blurred the field has landed (a row pressed with the field
  // empty would slip from under the finger); "Cancel" and the field's own × take the focus meanwhile
  f.addEventListener("blur", () => setTimeout(syncFind, HOLD));
  f.addEventListener("keydown", (e) => { if (e.key === "Escape" && ready()) cancel(); });
  // a field brought in and left is not waiting when the list comes back from a chat
  addEventListener("hashchange", () => { if (pulled && !f.value) { pulled = false; syncFind(); } });
  syncFind();
}
