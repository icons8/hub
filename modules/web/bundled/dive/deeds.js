// What the voice does with a control of the page (controls.js), each a step of the runner (plan.js): press, choose from a
// list, write in a field, open the menu of a row. What it writes to the hub goes through the guard: what cannot be taken back
// stands on the plate first (held.js), and a window or a second press the page itself asks is gone through here (passage).
// What opens another site does not: the button stays shown, for the person's own press.
import { menus } from "/static/js/menu.js";
import { again, belongs, choices, fields, folds, inRow, itemsOf, over, stateOf, valueOf } from "./controls.js";
import { begin, failed, guardedly, held, reason, refusedNow, waits, wrote as written } from "./guard.js";
import { layoutNow, putLayout } from "/static/js/groups.js";

const nap = (ms) => new Promise((r) => setTimeout(r, ms));
const fire = (node, ...kinds) => { for (const k of kinds) node.dispatchEvent(new Event(k, { bubbles: true })); };
// a key the voice itself presses: no hand of the person (main.js), which would stop what is being done
export const own = new WeakSet();
function key(at, name) { const e = new KeyboardEvent("keydown", { key: name, code: name, bubbles: true, cancelable: true }); own.add(e); return at.dispatchEvent(e); }
// the page answers a deed at once or a moment later: a refused write is known by then
const LONG = 2000;   // ms the hub's answer to a write is waited for
async function settled() {
  const over_ = () => refusedNow() || held();
  for (let i = 0; i < 15 && !over_(); i += 1) await nap(20);
  for (const end = performance.now() + LONG; waits() && !over_() && performance.now() < end;) await nap(20);
}
// an item of a menu, once the menu is open
const itemNode = (c) => [...document.querySelectorAll(".menu .menu-item")].find((n) => n.textContent.trim().startsWith(c.item.label));

// what the light stands on: a switch or a field is shown with its row, the words of it are there
const row = (n) => (n.matches("input, select, textarea") && n.closest("label")) || n;
// true - done or on the plate, false - refused by the guard or by the hub, null - the hub has not answered yet
const went = (s) => !!s.ran && !s.refused && (s.same || !!s.held || (failed() ? false : waits() ? null : true));
// a step over a control that may be drawn anew meanwhile: `from` finds it again
function step(id, c, from, more) {
  const s = { id, name: c.title, refused: "", about: about(c),
    target: () => row(c.node), guard() { const now = c.node.isConnected ? c : again(c.id, from); if (now) Object.assign(c, now); return !!now; },
    check: () => went(s), ...more(() => s) };
  const { run, undo } = s, look = () => JSON.stringify(layoutNow());
  let was = "", now = "";
  s.undo = () => {   // the arrangement of the list (a group renamed, dissolved, a session moved) is put back whole
    if (s.held?.off) return "cannot";   // it never went: there is nothing to put back
    begin(about(c));
    if (was === now) return undo();
    if (look() !== now) return "kept";
    guardedly(() => putLayout(JSON.parse(was), JSON.parse(now)));
    return "undone";
  };
  s.run = async () => {
    const mine = s.deed = begin(about(c));
    was = look(); await run(); now = look(); s.ran = true;
    await settled();
    s.refused = refusedNow(); s.held = held() ? mine : null; s.why = reason(); await s.after?.();
  };
  return s;
}
// what the plate says of a write of this control that waits (held.js). of - what its row is of, of a button that says no more than
// "Remove"; a sentence is no name
const LONG_NAME = 40;
function about(c) {
  const of = c.names && (c.item || inRow(c.node)) ? c.of || belongs(c.node, c.names[0]) : "";
  return { name: c.title, label: c.names?.[0] || c.title, of: of.length <= LONG_NAME ? of : "", sure: c.node.id === "confirm-ok" || "sure" in c.node.dataset, flips: !c.item && c.node.matches('input[type="checkbox"], [role="switch"]') ? !stateOf(c) : null, ...c.about };   // sure - it is the page's second asking; flips - what a switch is about to be
}

// The page asks once more before some of its deeds: a window ("Put to sleep?"), or the same button with other words
// ([data-sure]). The voice goes through it: the plate asks already, and one asking is enough. Not where there is something to
// fill in, nor where words typed and not saved would be lost (data-unsaved). before - what asked already before the press
const asking = () => [...document.querySelectorAll("#confirm-dlg[open] #confirm-ok, [data-sure]")].filter((n) => n.getClientRects().length > 0 && !n.disabled);
const key_ = (n) => (n.id === "confirm-ok" ? `${n.id} ${document.getElementById("confirm-title").textContent}` : `${n.textContent} ${belongs(n, "")}`);
export const asked = () => new Set(asking().map(key_));
// from - what was pressed (about)
export function passage(before, from, say) {
  const n = asking().find((x) => !before.has(key_(x)));
  if (!n || document.querySelector("[data-unsaved]")) return null;
  const dlg = n.closest("dialog"), title = n.id === "confirm-ok" ? document.getElementById("confirm-title").textContent.trim() : "";
  if (n.id === "confirm-ok" && dlg.querySelector("#confirm-text input, #confirm-text textarea, #confirm-text select")) return null;
  return press({ id: "", title: from.name, names: [title ? n.textContent.trim() : from.label], node: n, about: { title, name: from.name, of: from.of, sure: true } }, null, say);
}

// the one that is chosen now among the neighbours of an item: in its own list (the levels of a model), else in the menu, with its level
function chosen(key, item) {
  const all = menus.get(key) || [], own = all.find((it) => it.sub?.items?.includes(item)), name = (it, up) => [up?.label, it.label].filter(Boolean).join(" ").replace(/\s+/g, " ").trim();
  const level = (it) => { const x = it.sub?.items?.find((s) => s.checked && s.onClick); return x ? name(x, it) : ""; };
  if (own && level(own)) return level(own);
  const top = all.find((it) => it.checked && it.onClick && it !== item && it !== own);
  return top ? level(top) || name(top) : own?.checked ? name(own) : null;
}
const REDRAW = 1500;   // ms
const STOOD = "it stands as it stood: look what the page asks for";
// want - true or false for a switch or what folds, null - a plain press; say - what a refused write answers
export function press(c, want, say) {
  const from = location.hash, key = c.item && c.node.dataset.key;
  let was = null, other = null, at = from;
  // one of a choice (tabs, "Brief | Detailed", the models of a menu): the one chosen before it, to go back to
  function read() {
    was = stateOf(c);
    if (key) { other = was === false ? chosen(key, c.item) : null; return; }
    const mark = ["aria-pressed", "aria-selected", "aria-checked"].find((a) => c.node.hasAttribute(a));
    other = mark ? [...c.node.parentElement.children].find((n) => n !== c.node && n.getAttribute(mark) === "true") || null
      : c.node.matches('input[type="radio"]') ? document.querySelector(`input[type="radio"][name="${CSS.escape(c.node.name)}"]:checked`) : null;
  }
  const hit = (node) => guardedly(() => node.click(), say);
  const item = (name) => { const got = itemsOf(key).find(([n]) => n === name); if (got) guardedly(() => got[1].onClick(), say); return !!got; };
  const box = () => c.node.matches('input[type="checkbox"], input[type="radio"]');
  return step(folds(c) && typeof want === "boolean" ? (want ? "unfold" : "fold") : "press", c, undefined, (me) => ({
    async run() {
      read();
      me().same = typeof want === "boolean" && want === was;   // it is so already
      if (!me().same) { if (c.item) guardedly(() => c.item.onClick(), say); else hit(c.node); }
    },
    async after() {
      at = location.hash;
      // a switch the page left as it stood, with nothing written: it wants something first (a name, a consent) and says so itself
      // (a page draws itself anew in a moment, on a busy machine a longer one)
      // (an item of a menu says how it stood when the menu was read)
      const stands = () => { const now = c.node.isConnected && !c.item ? c : again(c.id); return !!now && stateOf(now) === was; };
      if (typeof want === "boolean" && !me().same && !me().refused && !me().held && !written()) {
        for (const end = performance.now() + REDRAW; stands() && performance.now() < end;) await nap(50);
        if (stands() && !asking().length) me().stood = STOOD;   // (it asks once more: passage)
      }
      if (!me().refused) return;
      // the switch says what is: nothing was changed. The item of a closed menu is shown where it stands
      if (box() && c.node.checked !== was) { if (other) other.checked = true; else c.node.checked = was; }
      if (c.item && c.node.isConnected) { c.node.click(); me().shown = () => itemNode(c); }
    },
    check: () => (me().stood ? false : went(me())),
    undo() {
      if (location.hash !== at) return "kept";   // gone somewhere else since: that is the person's own move
      if (at !== from) { location.hash = from || "#/"; return "undone"; }
      if (key) {   // the one chosen before; a tick of its own, which has taken nobody's place, is taken off again
        const on = (name) => itemsOf(key).find(([n]) => n === name)?.[1].checked, back = other && !(on(other) && on(c.title)) ? other : was !== null ? c.title : "";
        return back && item(back) ? "undone" : "cannot";
      }
      if (other?.isConnected) { hit(other); return "undone"; }
      const now = c.node.isConnected ? c : again(c.id);
      if (!now || was === null) return "cannot";
      if (stateOf(now) !== was) guardedly(() => now.node.click(), say);
      return "undone";
    } }));
}

// a card's answer and the field's send have lines of their own: the light shows the button, nothing is pressed
export const point = (c) => ({ id: "press", name: c.title, refused: "own", target: () => c.node, shown: () => (c.item ? itemNode(c) : c.node), check: () => false, run() { if (c.item) c.node.click(); } });

// one of a list, by its place in it
export function choose(c, index, say) {
  const put = (v) => guardedly(() => { c.node.value = v; fire(c.node, "input", "change"); }, say);
  let was = "", now = "";
  return step("choose", c, choices, (me) => ({ text: c.options[index],
    async run() { was = c.node.value; now = [...c.node.options].filter((o) => !o.disabled)[index].value; put(now); },
    after() { if (me().refused) c.node.value = was; },
    undo() {
      const at = c.node.isConnected ? c : again(c.id, choices);
      if (!at) return "cannot";
      c.node = at.node;
      if (c.node.value !== now) return "kept";
      put(was); return "undone";
    } }));
}

let wrote = null;   // the field written in last: Enter is for it
// the field is left: a window that is not in front (the voice hears there too) tells its page of no focus at all
function leave(n) {
  let left = false;
  n.addEventListener("blur", () => { left = true; }, { once: true });
  n.blur();
  if (!left) { n.dispatchEvent(new FocusEvent("blur")); n.dispatchEvent(new FocusEvent("focusout", { bubbles: true })); }
}
// words in a field, in place of what stood there, as the person would: typed, and the field left
export function type(c, text, say) {
  let was = "";
  function put(v) {
    const n = c.node;
    guardedly(() => {
      n.focus({ preventScroll: true });
      if (n.matches("input, textarea")) Object.getOwnPropertyDescriptor(n.matches("input") ? HTMLInputElement.prototype : HTMLTextAreaElement.prototype, "value").set.call(n, v);
      else n.textContent = v;
      fire(n, "input", "change");
      leave(n);
    }, say);
  }
  const number = c.node.matches('input[type="number"]'), said = text.trim().replace(/[\s\u00a0\u202f]/g, ""), sum = Number(/^\d{1,3}(?:,\d{3})+$/.test(said) ? said.replaceAll(",", "") : said.replace(",", "."));   // 200,000 - thousands; 0,5 - a half
  const fits = !number || (said === "" ? "optional" in c.node.dataset : Number.isFinite(sum));
  if (number && fits) text = said && String(sum);
  let took = "";
  return step("type", c, fields, (me) => ({ text,
    async run() { was = took = valueOf(c.node); wrote = fits ? c.node : null; if (!fits) return; put(text); took = valueOf(c.node); },   // (words in a field of numbers would save a nought)
    after() { if (me().refused) { if (c.node.isConnected) { c.node.value = was; } } },
    check: () => fits && (took === text || (number && took !== "" && Number(took) === Number(text))) && went(me()),
    undo() {
      const at = c.node.isConnected ? c : again(c.id, fields);
      if (!at) return "cannot";
      c.node = at.node;
      if (valueOf(c.node) !== took) return "kept";
      put(was); return "undone";
    } }));
}

// Enter in the field written in last: what a field with no button of its own waits for; null - it is gone
export function enter(say) {
  if (!wrote?.isConnected) return null;
  const n = wrote;
  return step("press", { id: "", title: "Enter", node: n }, undefined, () => ({ undo: () => "cannot",
    async run() { guardedly(() => { if (key(n, "Enter")) n.form?.requestSubmit(); }, say); } }));
}

// the menu a right press brings up: of a session's row, of a group's head
export function menuOf(node, title, plain = false) {   // plain - the name is no session's
  const open = () => document.querySelector(".gpop");
  return { id: "menu", name: title, plain, target: () => node, guard: () => node.isConnected, check: () => !!open(),
    async run() {
      node.scrollIntoView({ block: "nearest" });
      const r = node.getBoundingClientRect();
      node.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: r.x + Math.min(r.width / 2, 120), clientY: r.y + r.height / 2 }));
      await nap(60);
    },
    undo() { if (!open()) return "kept"; key(window, "Escape"); return open() ? "cannot" : "undone"; } };
}

// what lies over the page or beside the session, by its own way out: a window, a picture, a menu, the side panel; null - nothing
const WAYS = [".lightbox .lb-close", ".gpop", "#flib-viewer .flib-vx", ".side button"];
const seen = (n) => n && n.getClientRects().length > 0;
const cross = (n) => !n.closest(".side") || n.matches(".tl-x") || /#i-close$/.test(n.querySelector("use")?.getAttribute("href") || "") || n.textContent.trim() === "\u00d7";   // the panel's own cross
// panel - the side panel too ("close"); "back" leaves it where it is
export function shut(panel = true) {
  if (over()) return null;   // (a window over the page is closed by js/pageacts.js, as its "Keep")
  for (const way of panel ? WAYS : WAYS.slice(0, -1)) {
    const n = [...document.querySelectorAll(way)].find((x) => seen(x) && cross(x));
    if (n) return { id: "close", undo: () => "cannot", target: () => n, check: () => !seen(n) || !n.isConnected,
      async run() { if (n.matches(".gpop")) key(window, "Escape"); else n.click(); await nap(200); } };
  }
  return null;
}
