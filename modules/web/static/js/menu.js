// The "More" menu: dangerous and secondary actions — kept away from the main action. A real menu:
// aria-haspopup, role=menu / menuitem, arrow keys, Home/End, Esc returns focus to the button, a click outside closes it.
// The page asks for its menus on every snapshot. A menu that is on the page is not built again: moreMenu brings it up to date
// where it stands and returns the same node, so the item under a still mouse does not blink, a press that lasts across a
// snapshot is a click, a scrolled list stays where it was. The caller must not take that node out of the page (reconcile.js stand).
// Whatever a listener needs it reads when it runs, from the items of the last call: a node knows only which item it is.
import { el, lookSig } from "./dom.js";
import { render, renderPane } from "./state.js";
import { t } from "./i18n.js";
import { actsIn, fillRows, idsOf, isAct } from "./menurows.js";

// the menus of the chat pane (the header's, the model and the parallel ones under the input field) redraw only the chat;
// any other menu — a row of the list on the left, the Settings — sits outside it and needs the full redraw; keys — the
// menu pressed and the one open before it (a press on another menu's button is inside a .menu-wrap: no close() ran)
const redraw = (...keys) => {
  const ks = keys.filter(Boolean);
  return ks.length && ks.every((k) => /^(head|model|par):/.test(k)) ? renderPane() : render();
};

let openKey = null;       // which menu is open
let focusIdx = -1;        // the focused item: an item put in anew gets the focus back
let justOpened = false;   // the entrance animates once
let bound = false;
let subAt = -1;           // the item whose own list (sub) is shown: beside the list, or in its place on a narrow screen
let subOpen = false;      // narrow screen: the own list is shown in the list's place
let subFocus = -1;        // the focused item of the own list
let keyNav = false;       // scrolling to a key's target can send pointerenter under a stationary mouse

// a narrow or touch screen: no room beside the list and no hover — an item's own list takes the list's place (a finger,
// not "hover: none": a browser without a pointer device, headless Chrome, says that too)
const narrow = () => matchMedia("(max-width: 640px), (pointer: coarse)").matches;

// the items of every menu as last asked for, by its key: voice control (bundled/dive/controls.js) names them while they are closed
export const menus = new Map();
const views = new Map();   // key → the menu on the page: its nodes and what they were drawn from

// what a part drawn only when its data changed (the critic's block) adds to its signature: which menu is open and where
export const menuState = () => `${openKey}|${subAt}|${subOpen}`;

function close(refocus) {
  const key = openKey;
  openKey = null;
  focusIdx = -1;
  subAt = -1;
  subOpen = false;
  subFocus = -1;
  redraw(key);
  if (refocus) document.querySelector(`.menu-btn[data-key="${CSS.escape(key)}"]`)?.focus();
}

function bind() {
  if (bound) return;
  bound = true;
  document.addEventListener("pointerdown", (e) => { if (openKey && !e.target.closest(".menu-wrap")) close(false); });
  // Esc with the menu open closes the menu and nothing else (otherwise it would also stop the session's turn)
  window.addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || !openKey) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    close(true);
  }, true);
}

const listActs = (v) => actsIn(v.list), subActs = (v) => [...actsIn(v.levels), ...(v.pane !== v.levels ? actsIn(v.pane) : [])];
const ownOf = (v) => v.entries[subAt];
// the item a node stands for among the items of now; none — it has gone
const itemOf = (v, id) => v.entries[v.ids.indexOf(id)];
const levelOf = (v, id) => v.levelItems[v.levelIds.indexOf(id)];
const focusOn = (b, how) => { if (b && document.activeElement !== b) b.focus(how); };
const tickedIn = (acts) => acts.find((b) => b.getAttribute("aria-checked") === "true");

function choose(it) {
  if (!it || it.disabled) return;
  close(false);
  it.onClick();
}

// items: {label, onClick, title?, checked?, disabled?} — an item (checked — a tick: menuitemcheckbox; disabled — visible,
// focusable and has a tooltip with the reason, but a click does nothing); {text} — an explanation without an action;
// {sep: true} — a separator; cls on any of them — the node's class (an item hidden by its style is skipped by the arrow keys).
// An item may also have note — a second, quieter line (a model's description) — and sub: {head, items, foot} — its own
// list (a model's levels): beside the list for the item under the pointer or the focus (→ goes into it, ← back), and on a
// narrow or touch screen in the list's place, opened by a tap on the item, with a way back
function bindItem(v, b) {
  b.addEventListener("click", () => {
    const it = itemOf(v, b.__item);
    if (!it?.sub || it.disabled || !narrow()) return choose(it);
    subAt = v.entries.indexOf(it);
    subOpen = true;
    subFocus = -1;
    redraw(v.key);
  });
  b.addEventListener("focus", () => showItem(v, listActs(v).indexOf(b)));
  if (v.shape !== "two") return;
  const preview = (e) => {   // room beside the list: the own list of the item under the pointer
    if (e.type === "pointermove") keyNav = false;
    const at = listActs(v).indexOf(b);
    if (at < 0 || keyNav || !v.entries[at]?.sub || subAt === at) return;
    if (v.up) {
      showItem(v, at);   // in an inactive window focus() may move activeElement without a focus event
      b.focus({ preventScroll: true });
    } else { subAt = at; fillOwn(v); }
  };
  b.addEventListener("pointerenter", preview);
  if (v.up) b.addEventListener("pointermove", preview);
}
function bindLevel(v, b) {
  b.addEventListener("click", () => {
    const it = levelOf(v, b.__item);
    if (!it?.back) return choose(it);
    subOpen = false;
    subFocus = -1;
    focusIdx = subAt;
    redraw(v.key);
  });
  b.addEventListener("focus", () => { subFocus = subActs(v).indexOf(b); });
}
function showItem(v, at) {
  if (at < 0) return;
  focusIdx = at;
  if (v.shape === "two" && v.up) subFocus = -1;
  if (v.entries[at]?.sub && subAt !== at) { subAt = at; fillOwn(v); }
}

function arrows(box, acts, at, { right, left } = {}) {
  box.addEventListener("keydown", (e) => {
    if (e.key === "ArrowRight" && right && right(e)) return;
    if (e.key === "ArrowLeft" && left && left(e)) return;
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (e.key === "Tab") return close(false);   // Tab moves on through the page, the menu closes
    if (!step && e.key !== "Home" && e.key !== "End") return;
    const all = acts(), seen = all.filter((b) => b.getClientRects().length), now = seen.indexOf(all[at()]);
    if (!seen.length) return;
    const to = step ? (Math.max(now, step > 0 ? -1 : 0) + step + seen.length) % seen.length : e.key === "Home" ? 0 : seen.length - 1;
    e.preventDefault();
    e.stopPropagation();
    seen[to]?.focus();
  });
}

// the rows of the own list of the item subAt: in the pane beside the list, or in the list's place with the way back
function fillOwn(v) {
  const own = ownOf(v), box = v.pane, of = v.ids[subAt] || "", inPlace = v.shape.startsWith("own ");
  if (!box) return;
  const bindTo = (b) => bindLevel(v, b), top = [];
  v.levelItems = [];
  v.levelIds = [];
  if (inPlace) top.push({ label: t("web.menu.back"), cls: "menu-back", back: true });
  if (own?.sub) top.push({ text: own.sub.head || own.label, cls: "menu-head", bare: true });
  if (inPlace) top.push(...(own.note ? [{ text: own.note, bare: true }] : []), { sep: true, bare: true });
  // The session picker separates Default effort from the model's levels. Keep it with the note
  // below the scroller, but in the same keyboard sequence as the levels.
  const items = own?.sub?.items || [], split = v.levels !== box ? items.findIndex((it) => it.sep) : -1;
  const foot = own?.sub?.foot ? [{ sep: true, bare: true }, { text: own.sub.foot, bare: true }] : [];
  const rows = [...top, ...items, ...foot], ids = idsOf(rows, of), cut = split < 0 ? rows.length - foot.length : top.length + split;
  rows.forEach((it, i) => { if (isAct(it)) { v.levelItems.push(it); v.levelIds.push(ids[i]); } });
  if (v.levels === box) fillRows(box, rows, ids, bindTo);
  else {
    fillRows(v.levels, rows.slice(0, cut), ids.slice(0, cut), bindTo);
    fillRows(box, rows.slice(cut), ids.slice(cut), bindTo, [v.levels]);
  }
  if (own?.sub && !inPlace) box.setAttribute("aria-label", own.sub.head || own.label);   // a reader names the group it moved into
  if (v.of !== of && v.levels !== box) v.levels.scrollTop = box.scrollTop = 0;
  v.of = of;
}

// the frame of an open menu, without its rows; its shape — "list"; "two" — the list and the own list beside it; "own <id>" — on
// a narrow screen an item's own list in the list's place; "tall" — there, a list whose items have own lists
function frame(v) {
  const menu = v.menu = el("div", "menu" + (v.up ? " up" : "") + (justOpened ? " enter" : ""));   // up — above the button (the row is at the bottom)
  menu.addEventListener("animationend", (e) => { if (e.target === menu) menu.classList.remove("enter"); });   // not again if the node is moved
  menu.setAttribute("role", "menu");
  v.of = null;
  v.list = v.pane = v.levels = null;
  if (v.shape.startsWith("own ")) {
    v.pane = v.levels = menu;
    menu.classList.add("sub-only");
    arrows(menu, () => subActs(v), () => subFocus, { left: () => (subActs(v)[0].click(), true) });
    return;
  }
  v.list = v.shape === "list" ? menu : el("div", "menu-list");
  if (v.list !== menu) menu.append(v.list);
  if (v.shape === "two") {
    v.pane = el("div", "menu-sub");
    v.pane.setAttribute("role", "group");
    v.levels = v.up ? el("div", "menu-levels") : v.pane;
    arrows(v.pane, () => subActs(v), () => subFocus, { left: () => (listActs(v)[subAt]?.focus(), true) });
    menu.append(v.pane);
    menu.classList.add("has-sub");
    if (v.up) menu.addEventListener("keydown", () => { keyNav = true; }, true);
  }
  arrows(v.list, () => listActs(v), () => focusIdx, { right: () => {
    if (!v.entries[focusIdx]?.sub) return false;
    if (!v.pane) return (listActs(v)[focusIdx].click(), true);
    const subs = subActs(v);
    if (!subs.length) return false;
    (tickedIn(subs) || subs[0]).focus();
    return true;
  } });
}

function focusBack(v, fresh) {
  if (openKey !== v.key || !v.menu?.isConnected) return;
  // Keep the stretched height at opening. A taller level list scrolls within it (still capped by
  // max-height on resize), instead of moving the bottom-anchored models from under the pointer.
  if (fresh && v.shape === "two" && v.up) {
    const height = v.pane.getBoundingClientRect().height;
    if (height) v.pane.style.height = `${height}px`;
  }
  const at = document.activeElement;
  if (!fresh && at && at !== document.body && at.isConnected) return;   // the focus did not go with a row
  const acts = listActs(v), subs = subActs(v), how = { preventScroll: !fresh };
  // a narrow screen's own list: the focused one again, else the chosen level, else the first
  if (v.shape.startsWith("own ")) return focusOn(subs[subFocus] || tickedIn(subs) || subs[1] || subs[0], how);
  if (subs[subFocus]) return focusOn(subs[subFocus], how);
  if (focusIdx < 0) return;
  // an item hidden by its style (the head's switches on a wide screen) cannot take the focus: the first one shown does
  const want = acts[Math.min(focusIdx, acts.length - 1)];
  focusOn(want?.getClientRects().length ? want : acts.find((b) => b.getClientRects().length), how);
}

// the menu is aligned to the button's right edge; if the button wrapped to the start of the line and there is no room
// on the left, open it to the right of the button (in a narrow window the menu went under the side panel and its items were
// clipped). Placed again only when the button, the pane or the menu's own width has changed
function putInside(v) {
  const { menu, wrap } = v;
  if (!menu?.isConnected) return;
  // one left edge for every item: the column of the tick only while a tick is seen, then for all of them (a plugin's
  // "Files" beside the core's plain items had a gap of its own); the head's switches hidden on a wide screen do not count
  menu.classList.toggle("ticks", [...menu.querySelectorAll('.menu-item[aria-checked="true"]')].some((b) => b.getClientRects().length));
  const p = (wrap.closest("main") || document.body).getBoundingClientRect(), b = wrap.getBoundingClientRect();
  const at = [innerWidth, p.left, p.right, b.left, b.right, menu.offsetWidth].map(Math.round).join(" ");
  if (v.at === at) return;
  v.at = at;
  menu.classList.remove("from-left");
  menu.style.translate = "";
  const m = menu.getBoundingClientRect();
  // a right-to-left page aligns it to the button's left edge (inset-inline-end): there the overflow is on the right
  if (getComputedStyle(menu).direction === "rtl" ? m.right > p.right : m.left < p.left) menu.classList.add("from-left");
  // still past an edge of the screen (a wide menu on a phone: the levels in the list's place) — moved back inside it
  const r = menu.getBoundingClientRect(), gap = 8;
  if (r.width > innerWidth - 2 * gap) return;
  const dx = r.left < gap ? gap - r.left : r.right > innerWidth - gap ? innerWidth - gap - r.right : 0;
  if (dx) menu.style.translate = `${Math.round(dx)}px 0`;
}

function press(v) {
  subAt = -1;   // opened or closed by its button: the own list of the chosen item, not one seen before
  subOpen = false;
  subFocus = -1;
  keyNav = false;
  const before = openKey, open = before === v.key;
  openKey = open ? null : v.key;
  justOpened = !open;
  focusIdx = open ? -1 : !v.focusChecked ? 0   // focusChecked — a pick from a list: focus goes to the chosen one
    : Math.max(0, v.entries.findIndex((it) => it.checked));
  redraw(v.key, before);
}

// the button by its description (moreMenu's button); an attribute without a value is taken off
function drawButton(v, label, { cls = "btn quiet menu-btn", parts = [label], disabled = false, attrs = {} } = {}) {
  const b = v.btn;
  b.className = cls;
  b.disabled = disabled;
  for (const a of new Set([...Object.keys(v.attrs || {}), ...Object.keys(attrs)])) {
    if (attrs[a] == null) b.removeAttribute(a);
    else if (v.attrs?.[a] !== attrs[a]) b.setAttribute(a, attrs[a]);
  }
  v.attrs = attrs;
  b.replaceChildren(...parts.map((x) => (typeof x === "string" ? x : el("span", x[0], x[1]))));
}

function drawMenu(v, label) {
  const inPlace = subOpen && narrow() && ownOf(v)?.sub, withSub = v.entries.some((it) => it.sub);
  const shape = inPlace ? "own " + v.ids[subAt] : !withSub ? "list" : narrow() ? "tall" : "two", fresh = !v.menu || v.shape !== shape;
  if (fresh) {
    v.menu?.remove();
    v.shape = shape;
    v.at = null;
    frame(v);
    justOpened = false;
  }
  v.menu.setAttribute("aria-label", label);
  if (v.list) fillRows(v.list, v.items, v.rowIds, (b) => bindItem(v, b));
  fillOwn(v);
  if (fresh) v.wrap.append(v.menu);
  return fresh;
}

// the numbers the state keeps (the item with the focus, the one whose own list is shown) go with their items when the list changes
function follow(v, ids) {
  const to = (at) => (at < 0 || !v.ids ? at : ids.indexOf(v.ids[at]));
  const sub = to(subAt), at = to(focusIdx);
  if (sub < 0) subOpen = false;   // the item whose own list was shown has gone
  if (sub < 0) subFocus = -1;
  subAt = sub;
  if (at >= 0) focusIdx = at;     // gone: the one that has come to its place
}

// key — which menu it is; items — above; label — what the button says. up — opens above the button; focusChecked — the focus goes
// to the chosen item; cls — classes of the wrap; button — how the button looks where it is not a plain one: {cls, parts: strings
// and [class, text] spans, disabled, attrs}. -> .menu-wrap: the one on the page, up to date, or a new one
export function moreMenu(key, items, label = t("web.menu.more"), { up = false, focusChecked = false, cls = "", button } = {}) {
  bind();
  if (menus.size > 200) {   // the ones on the page stay
    for (const [k, x] of views) if (!x.wrap.isConnected) views.delete(k);
    for (const k of menus.keys()) if (!views.has(k)) menus.delete(k);
  }
  menus.set(key, items);
  const look = lookSig(), open = openKey === key;
  let v = views.get(key);
  if (!v?.wrap.isConnected || v.look !== look) {   // not on the page, or a theme has marked its nodes for another look
    v = { key, look, wrap: el("div"), btn: el("button") };
    v.btn.type = "button";
    v.btn.dataset.key = key;
    v.btn.setAttribute("aria-haspopup", "menu");
    v.btn.addEventListener("click", () => press(v));
    v.wrap.append(v.btn);
    views.set(key, v);
  }
  const entries = items.filter(isAct), rowIds = idsOf(items), ids = rowIds.filter((_, i) => isAct(items[i]));
  if (open) {
    follow(v, ids);
    if (subAt < 0 && entries.some((it) => it.sub)) subAt = Math.max(0, entries.findIndex((it) => it.checked));   // the chosen one's own list first
  }
  Object.assign(v, { items, entries, rowIds, ids, up, focusChecked });
  const wrapCls = "menu-wrap" + (cls ? " " + cls : "");
  if (v.wrapCls !== wrapCls) v.wrap.className = v.wrapCls = wrapCls;
  const face = JSON.stringify([label, button]);
  if (v.face !== face) { v.face = face; drawButton(v, label, button); }
  if (v.open !== open) { v.open = open; v.btn.setAttribute("aria-expanded", String(open)); }
  if (!open) {
    v.menu?.remove();
    v.menu = null;
    return v.wrap;
  }
  const says = JSON.stringify([label, items, menuState(), narrow()]);   // without the functions
  let fresh = false;
  if (!v.menu || v.says !== says) {
    fresh = drawMenu(v, label);
    v.says = says;
    queueMicrotask(() => focusBack(v, fresh));   // the node is not on the page yet
  }
  requestAnimationFrame(() => putInside(v));
  return v.wrap;
}
