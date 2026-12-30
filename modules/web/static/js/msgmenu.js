// The message menu on a touch screen (the phone app; a narrow window under a finger): the feed shows no buttons under its
// messages there, a long press on a message dims the page, lifts the message as a card and shows the hub's reactions
// above it and Reply, Copy and the plugins' items (Plugin API 1.45, hub.addMessageAction) below it; a swipe to the left
// replies. In the open menu a long press on the lifted message's text selects a piece of it (the system's handles); the
// reactions and the items then act on that piece: a quote, a reaction on a part, a copy of the piece — what the selection
// bar (js/quotesel.js) does on a mouse screen. A tap on the dimmed page, the system "back" (one history step while open)
// or Esc close it. A mouse screen
// keeps the buttons under the messages, the reactions picker and the right click as they are.
import { el, icon, avatarNode } from "./dom.js";
import { S } from "./state.js";
import { messageOf, reactOn, react, reactionSet, replyTo, textBlock } from "./feed.js";
import { carried } from "./parts.js";
import { copyText } from "./markdown.js";
import { banner } from "./api.js";
import { t } from "./i18n.js";

const HOLD = 500;          // ms a finger rests on a message before the menu opens
const SLOP = 8;            // px a finger may move and still hold (more is a scroll)
const SWIPE = 72;          // px to the left that make a swipe a reply
const SWIPE_MAX = 96;      // the message follows the finger no further
const GAP = 8;             // between the reactions, the card and the menu
const MIN_CARD = 48;       // px the card keeps when the screen has no room for it
const TOUCH = "(max-width: 760px) and (hover: none) and (pointer: coarse)";
const NATIVE = "input, textarea, select, button:not(.react-chip), video, audio, [contenteditable], .tbl, pre";   // a reaction badge is part of its message

const root = document.documentElement;
const media = matchMedia(TOUCH);
// the app on a tablet with a mouse or a trackpad (a fine pointer) keeps the buttons: a mouse opens no menu
const coarse = matchMedia("(pointer: coarse)");
export const touchMenu = () => (root.classList.contains("in-app") && coarse.matches) || media.matches;
const mark = () => root.classList.toggle("msg-touch", touchMenu());
mark();
media.addEventListener?.("change", mark);
coarse.addEventListener?.("change", mark);
new MutationObserver(() => { if (root.classList.contains("msg-touch") !== touchMenu()) mark(); })
  .observe(root, { attributes: true, attributeFilter: ["class"] });

// the plugins' items: [{ ext, id, label, icon, order, run, base }]
const actions = [];
const ID = /^[a-z0-9][a-z0-9-]{0,40}$/;
export function addMessageAction(ext, base, a) {
  if (!a || !ID.test(a.id || "") || typeof a.run !== "function" || !(typeof a.label === "string" || typeof a.label === "function")) return true;
  const i = actions.findIndex((x) => x.ext === ext && x.id === a.id);
  const item = { ext, base, id: a.id, label: a.label, icon: a.icon, order: Number(a.order) || 0, run: a.run };
  if (i >= 0) actions[i] = item; else actions.push(item);
  actions.sort((x, y) => x.order - y.order);
  return false;
}

const rowOf = (n) => n?.closest?.(".feed .row");
// a message row: an entry with its key (not a step of the work, a service line, a group head, a message still on its way);
// the feed marks such rows (data-msg, feed.js item()) and hides the buttons under the messages only on them
const messageRow = (r) => !!r && r.hasAttribute("data-msg") && textBlock(r) && !!messageOf(r);
// the row of the feed that shows the message now: the feed may have built it anew since the menu opened
const liveRow = (key, was) => [...document.querySelectorAll(".feed .row[data-msg]")]
  .find((x) => x.dataset.key === key && !x.closest(".msg-menu")) || (was?.isConnected ? was : null);
const own = (r, n) => rowOf(n) === r;
// the target of the row's own "Reply" (the button is in the markup, hidden on a touch screen), or of the low one a tall
// message gets once measured
function replyTarget(r) {
  const b = [...r.querySelectorAll("button")].find((x) => carried(x).reply && own(r, x));
  if (b) return carried(b).reply;
  const tall = [...r.querySelectorAll("[data-tall]")].find((x) => carried(x).low && own(r, x));
  return tall ? carried(tall).low.target : null;
}
// what "Copy" takes: the message as written; the owner's own words as he sees them; else the row's text
function textOf(r, m) {
  if (m.mine) {
    const w = [...r.querySelectorAll(".own-text")].find((x) => own(r, x));
    if (w) return w.textContent;
  }
  if (m.text) return m.text;
  const md = [...r.querySelectorAll(".md, .own-text")].filter((x) => own(r, x));
  return (md.length ? md.map((x) => x.innerText.trim()).join("\n\n") : (r.querySelector(":scope > .b") || r).innerText).trim();
}
const badgeOf = (target) => ((S.snap.reactions || {}).badges || {})[target] || "";
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

let open = null;   // { box, lift, card, bar, list, row, key, id, back }
// the click of the finger's release after the long press that opened the menu or after a swipe: it chooses nothing,
// however long the finger held; kept until that click comes, or the next press or key (a release sends none at all)
let eat = false;

function item(name, label, run, cls = "") {
  const b = el("button", "mm-item" + (cls ? " " + cls : ""));
  b.type = "button";
  b.setAttribute("role", "menuitem");
  b.append(el("span", "mm-label", label), name);
  b.addEventListener("click", () => { const piece = chosen(); close(true, () => run(piece)); });
  return b;
}

// a piece of the lifted message selected in the open menu (a long press on its text, as in a messenger): the reactions and
// the items act on it — Reply quotes it, Copy copies it, a reaction goes on it (part); none — on the whole message
const textBox = (row) => [...row.querySelectorAll(".md, .summary, .own-text")].find((n) => n.parentElement.closest(".row") === row);
function fragment() {
  const sel = document.getSelection();
  if (!open || !sel || sel.isCollapsed || !sel.rangeCount) return null;
  const box = textBox(open.card), range = sel.getRangeAt(0);
  if (!box || !range.intersectsNode(box)) return null;
  const r = range.cloneRange(), inside = box.contains(r.startContainer) && box.contains(r.endContainer);
  if (!box.contains(r.startContainer)) r.setStart(box, 0);
  if (!box.contains(r.endContainer)) r.setEnd(box, box.childNodes.length);
  return ((inside && sel.toString().trim()) || r.toString().trim()) || null;
}
// the piece at the press on an item (a touch may clear the selection before the click), else the piece now
const chosen = () => (open && open.pick !== undefined ? open.pick : fragment());
function plugIcon(a, m, r) {
  let name = null;
  try { name = typeof a.icon === "function" ? a.icon(m, r) : a.icon; } catch { name = null; }   // a plugin's fault: no icon
  if (typeof name !== "string" || !name) return el("span", "icon mm-noicon");
  if (/\.svg$/.test(name) && !/[:/]{2}|^\//.test(name)) {   // a file of the plugin, painted in the text's color
    const s = el("span", "icon mm-svg");
    s.style.setProperty("--mm-icon", `url("${a.base}${name}")`);
    s.setAttribute("aria-hidden", "true");
    return s;
  }
  return icon(name);
}

function build(r, m) {
  const box = el("div", "msg-menu");
  box.setAttribute("role", "dialog");
  box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-label", t("web.msgmenu.label"));
  const shade = el("div", "mm-shade");
  shade.addEventListener("click", () => close());
  // the lifted message: a copy of the row in a feed of its own, so the feed's look holds; its text can be selected, nothing
  // in it is pressed (no link, button or fold works on the copy)
  const lift = el("div", "feed mm-lift" + (r.classList.contains("mine") ? " mm-own" : ""));
  // a theme pads its feed its own way: the card has its own padding (the owner's bubble is the card itself: none)
  lift.style.margin = "0";
  lift.style.padding = r.classList.contains("mine") ? "0" : "12px 16px";
  const card = r.cloneNode(true);
  card.classList.add("mm-card");
  card.removeAttribute("id");
  card.querySelectorAll("[id]").forEach((n) => n.removeAttribute("id"));
  card.setAttribute("aria-hidden", "true");
  card.querySelectorAll("a, button, input, select, textarea, summary, [tabindex]").forEach((n) => n.setAttribute("tabindex", "-1"));
  // the owner's bubble is the card: its tint (often see-through) goes over the page's own background, not the shade
  const bubble = r.classList.contains("mine") && r.querySelector(":scope > .b");
  if (bubble) {
    const tint = getComputedStyle(bubble).backgroundColor;
    card.querySelector(":scope > .b").style.background = `linear-gradient(${tint}, ${tint}), var(--background)`;
  }
  lift.append(card);
  // a tap on the card closes the menu; while a piece is selected it only clears the selection (the system does that)
  lift.addEventListener("pointerdown", () => { if (open) open.tapSel = !!fragment(); }, true);
  lift.addEventListener("click", (e) => {
    e.preventDefault();
    if (!(open?.tapSel || fragment())) close();
  });
  // the press on an item or a reaction takes the selected piece with it and does not clear the selection
  box.addEventListener("pointerdown", (e) => { if (open) open.pick = e.target.closest?.(".mm-items, .mm-react") ? fragment() : undefined; }, true);
  box.addEventListener("mousedown", (e) => { if (e.target.closest?.(".mm-items, .mm-react")) e.preventDefault(); });
  box.append(shade, lift);
  // reactions: on a session's message the hub takes one from (the module on); the owner's own carries the core's receipts
  if (!m.mine && m.target && reactOn()) {
    const bar = el("div", "mm-react");
    bar.setAttribute("role", "group");
    bar.setAttribute("aria-label", t("web.feed.react_add"));
    const cur = badgeOf(m.target);
    for (const e of reactionSet()) {
      const b = el("button", "mm-emoji");
      b.type = "button";
      b.title = e === cur ? t("web.feed.react_remove") : t("web.feed.react_pick", { emoji: e });
      b.setAttribute("aria-label", b.title);
      b.setAttribute("aria-pressed", String(e === cur));
      b.append(avatarNode(e, "react-emoji"));
      // on a selected piece: that piece gets the reaction (as the selection bar does); else the message, a second press takes it off
      b.addEventListener("click", () => {
        const piece = chosen();
        close(true, () => (piece ? react(m.session, m.target, e, piece, true)
          : react(m.session, m.target, e === cur ? "" : e, m.text || textOf(r, m))));
      });
      bar.append(b);
    }
    box.append(bar);
  }
  const list = el("div", "mm-items");
  list.setAttribute("role", "menu");
  const to = replyTarget(r);
  if (to) list.append(item(icon("reply"), t("web.feed.reply"), (piece) => replyTo(piece ? { ...to, quote: piece } : to)));
  const text = textOf(r, m);
  if (text) list.append(item(icon("copy"), t("web.quote.copy"), (piece) => copyText(piece || text).catch(() => banner(t("web.markdown.copy_failed")))));
  for (const a of actions) {
    let label = null;
    try { label = typeof a.label === "function" ? a.label(m, r) : a.label; } catch { label = null; }
    if (typeof label !== "string" || !label) continue;
    // the row as the feed has it at the press: a snapshot may have built it anew while the menu was open
    const run = () => { try { a.run(m, liveRow(r.dataset.key, r)); } catch (err) { banner(String(err?.message || err)); } };
    list.append(item(plugIcon(a, m, r), label, run, "mm-plugin"));
  }
  if (list.childNodes.length) box.append(list);
  return { box, lift, card, bar: box.querySelector(".mm-react"), list: list.childNodes.length ? list : null };
}

// the stack (reactions, card, menu) where the message is; moved up so the menu stays above the screen's bottom, the card
// cut at the top of the screen when the message is taller than the room left
function place(parts, r) {
  const { box, lift, card, bar, list } = parts;
  const cs = getComputedStyle(box);
  const top = parseFloat(cs.paddingTop) || GAP, bottom = innerHeight - (parseFloat(cs.paddingBottom) || GAP);
  const rr = r.getBoundingClientRect();
  lift.style.left = `${rr.left}px`;
  lift.style.width = `${rr.width}px`;
  const barH = bar ? bar.offsetHeight + GAP : 0, listH = list ? list.offsetHeight + GAP : 0;
  // a landscape screen with several plugin items leaves no room: the card keeps at least one line of the message
  const room = Math.max(MIN_CARD, bottom - top - barH - listH);
  const ls = getComputedStyle(lift);
  // a theme may let the message's block hang below its row (the owner's bubble): the card is as tall as what is drawn
  const top0 = card.getBoundingClientRect().top;
  const drawn = Math.max(card.offsetHeight, ...[...card.children].map((n) => n.getBoundingClientRect().bottom - top0));
  const h = Math.min(drawn + (parseFloat(ls.paddingTop) || 0) + (parseFloat(ls.paddingBottom) || 0), room);
  lift.style.height = `${h}px`;
  let y = rr.top;
  y = Math.max(top + barH, Math.min(y, bottom - listH - h));
  lift.style.top = `${y}px`;
  // the message's own side: the owner's own words stand on the right, as in the feed
  const right = r.classList.contains("mine");
  const side = (n) => {
    if (!n) return;
    const w = n.offsetWidth;
    const x = right ? Math.min(rr.right, innerWidth - GAP) - w : Math.max(rr.left, GAP);
    n.style.left = `${Math.max(GAP, Math.min(x, innerWidth - GAP - w))}px`;
  };
  if (bar) { bar.style.top = `${y - barH}px`; side(bar); }
  if (list) { list.style.top = `${y + h + GAP}px`; side(list); }
}

// the message's row stays in the feed under the card, unseen; by its key, so a row the feed builds anew is unseen too
const held = document.head.appendChild(document.createElement("style"));
const hold = (key) => { held.textContent = key == null ? "" : `.feed:not(.mm-lift) .row[data-key="${CSS.escape(key)}"] { visibility: hidden; }`; };

// the system "back" (a button, an edge swipe) closes the menu, not the chat: the menu holds one history step, marked
// with its own number in history.state. Closing goes back only while that step is the current one: a choice that moved
// the page on (a plugin's item that opens another chat) keeps where it led. A back still on its way when the menu opens
// again: the new step is taken once it has landed.
let serial = 0, backing = false;
const step = (id) => history.pushState({ ...(history.state || {}), hubMsgMenu: id }, "");
function openMenu(r) {
  const m = messageOf(r);
  if (!m) return;
  close(false);
  document.getSelection()?.removeAllRanges();
  const parts = build(r, m);
  if (!parts.list && !parts.bar) return;
  if (reduced()) parts.box.classList.add("still");
  document.body.append(parts.box);
  place(parts, r);
  parts.box.classList.add("on");
  open = { ...parts, row: r, key: r.dataset.key, id: ++serial, back: document.activeElement, later: backing };
  hold(open.key);
  if (!backing) step(open.id);
  (parts.list || parts.bar).querySelector("button")?.focus({ preventScroll: true });
}

// then — the choice, made once the menu is gone and before the history step is given back
export function close(refocus = true, then = null) {
  if (!open) return;
  const { box, back, id } = open;
  open = null;
  hold(null);
  box.classList.remove("on");
  box.classList.add("off");
  const gone = () => box.remove();
  if (box.classList.contains("still")) gone(); else { box.addEventListener("transitionend", gone, { once: true }); setTimeout(gone, 250); }
  if (refocus && back?.isConnected) back.focus?.({ preventScroll: true });
  then?.();
  if (history.state?.hubMsgMenu === id) { backing = true; history.back(); }
}
addEventListener("popstate", () => {
  if (backing) {
    backing = false;
    if (open?.later) { open.later = false; step(open.id); }
    return;
  }
  if (open && history.state?.hubMsgMenu !== open.id) close(false);
});
addEventListener("keydown", (e) => { eat = false; if (e.key === "Escape" && open) { e.preventDefault(); e.stopPropagation(); close(); } }, true);
// a new size (the screen turned, the keyboard): the stack goes where the message is now
addEventListener("resize", () => { if (open) place(open, liveRow(open.key, open.row) || open.row); });
addEventListener("hashchange", () => { if (open) close(false); });
// only a scroll the owner made closes the menu: the feed also scrolls by itself (a new row, a message measured anew)
let touched = -Infinity;
const USER = 500;   // ms after the owner's own wheel, touch move or key that a scroll is his
for (const ev of ["wheel", "touchmove", "keydown"]) addEventListener(ev, (e) => { if (e.isTrusted) touched = performance.now(); }, { capture: true, passive: true });
const userScroll = () => performance.now() - touched < USER;

// the finger: a long press opens the menu, a swipe to the left replies. Pointer events of a touch only, on a touch screen
let press = null;   // { row, x, y, timer, swipe: { node, mark, dx, armed }|null, to }
function drop() {
  if (!press) return;
  clearTimeout(press.timer);
  const sw = press.swipe;
  if (sw) {
    sw.node.classList.remove("mm-swiping");
    sw.node.style.transform = "";
    sw.mark.remove();
  }
  press = null;
}
addEventListener("pointerdown", (e) => {
  drop();
  eat = false;
  // a second finger (a pinch) ends the press: only the first one presses
  if (e.pointerType === "mouse" || !e.isPrimary || !touchMenu() || open) return;
  const r = rowOf(e.target);
  if (!messageRow(r) || e.target.closest(NATIVE)) return;
  press = { row: r, x: e.clientX, y: e.clientY, swipe: null, to: null };
  press.timer = setTimeout(() => {
    const r = press?.row;
    drop();
    if (!r?.isConnected) return;
    eat = true;
    navigator.vibrate?.(10);
    openMenu(r);
  }, HOLD);
}, true);
addEventListener("pointermove", (e) => {
  if (!press || e.pointerType === "mouse" || !e.isPrimary) return;
  const dx = e.clientX - press.x, dy = e.clientY - press.y;
  if (!press.swipe) {
    if (Math.hypot(dx, dy) <= SLOP) return;
    clearTimeout(press.timer);
    // a swipe to the left of a message that can be replied to; anything else is the page's scroll
    const to = dx < 0 && Math.abs(dx) > Math.abs(dy) * 1.5 ? replyTarget(press.row) : null;
    if (!to) { drop(); return; }
    const node = press.row.querySelector(":scope > .b") || press.row;
    const mark = el("span", "mm-swipe");
    mark.append(icon("reply"));
    mark.setAttribute("aria-hidden", "true");
    press.row.append(mark);
    node.classList.add("mm-swiping");
    press.swipe = { node, mark, dx: 0, armed: false };
    press.to = to;
  }
  const sw = press.swipe, x = Math.max(-SWIPE_MAX, Math.min(0, dx));
  sw.dx = x;
  sw.node.style.transform = `translateX(${x}px)`;
  sw.mark.style.setProperty("--mm-pull", String(Math.min(1, -x / SWIPE)));
  const armed = -x >= SWIPE;
  if (armed !== sw.armed) { sw.armed = armed; sw.mark.classList.toggle("armed", armed); if (armed) navigator.vibrate?.(10); }
}, true);
addEventListener("pointerup", (e) => {
  if (!press || !e.isPrimary) return;
  const sw = press.swipe, to = press.to;
  if (sw) eat = true;
  drop();
  if (sw?.armed && to) replyTo(to);
}, true);
addEventListener("pointercancel", () => drop(), true);
addEventListener("scroll", (e) => {
  if (!userScroll()) return;
  if (press && !press.swipe) drop();
  if (open && !open.box.contains(e.target)) close(false);
}, true);
addEventListener("click", (e) => {
  if (eat) { eat = false; e.preventDefault(); e.stopPropagation(); return; }
  // on a touch screen a reaction badge under a session's message opens this menu (its reactions), not the inline picker
  const chip = touchMenu() && e.target.closest?.(".feed .row .reactions > .react-chip:not(.to-answer)");
  const r = chip && rowOf(chip);
  if (!r || !messageRow(r)) return;
  const m = messageOf(r);
  if (!m?.target || m.mine) return;
  e.preventDefault();
  e.stopPropagation();
  openMenu(r);
}, true);
// Android sends the system menu after a long press: on a message it is this menu instead
addEventListener("contextmenu", (e) => {
  if (!touchMenu() || !messageRow(rowOf(e.target)) || e.target.closest(NATIVE)) return;
  e.preventDefault();
}, true);
