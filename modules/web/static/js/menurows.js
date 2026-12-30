// The rows of a menu (menu.js) on the page: which node stands for which item, across the redraws of the page. An item is known by
// what it says, not by its place: a node is never handed over to another item, so a press that began on "Files" does "Files" or
// nothing, whatever has come into the list meanwhile. A row that says the same stays the same node; one whose tick, note or
// tooltip has changed is put in anew, alone. What is compared is the items, not the markup: a theme may rewrite what it shows
// (Clean renames an item, adds one of its own marked __stays, dom.js placeNodes).
import { el, placeNodes } from "./dom.js";

// an item can be chosen: not a line of text and not a separator
export const isAct = (it) => !it.text && !it.sep;

// the names of the items of a list, in its order; of — whose list it is (a level of another model is another item). Items that say
// the same are told apart by their hints, then by their number among how many: one of them gone, none of the others is taken for it
export function idsOf(items, of = "") {
  const count = (list) => list.reduce((m, x) => m.set(x, (m.get(x) || 0) + 1), new Map());
  const names = items.map((it) => (it.sep ? "sep" : it.text ? "text " + it.text : "act " + it.label)), often = count(names);
  const full = items.map((it, i) => (often.get(names[i]) > 1 && isAct(it) ? names[i] + JSON.stringify([it.title, it.note]) : names[i]));
  const total = count(full), seen = new Map();
  return full.map((x, i) => {
    seen.set(x, (seen.get(x) || 0) + 1);
    const number = total.get(x) > 1 ? ` ${seen.get(x)}` + (isAct(items[i]) ? `/${total.get(x)}` : "") : "";
    return `${of}|${x}${number}`;
  });
}

const saysOf = (it) => JSON.stringify([it.label, it.mark, it.note, it.title, it.checked, it.disabled, it.cls, it.text, it.sep, it.bare, it.back, !!it.sub]);

function rowNode(it) {
  const cls = it.cls ? " " + it.cls : "";
  if (it.sep || it.text) {
    const n = el("div", (it.sep ? "menu-sep" : "menu-text") + cls, it.text);
    if (!it.bare) n.setAttribute("role", it.sep ? "separator" : "presentation");
    return n;
  }
  const b = el("button", "menu-item" + (it.checked !== undefined ? " check" : "") + (it.note || it.sub ? " two" : "") + cls);
  b.type = "button";
  b.tabIndex = -1;
  if (it.back) { b.textContent = it.label; return b; }
  const main = el("span", "menu-label", it.label);
  if (it.mark) main.append(el("span", "menu-mark", it.mark));
  b.append(main);
  if (it.note) b.append(el("span", "menu-note", it.note));
  if (it.note && !it.title) b.title = it.note;   // a line cut to one row: the whole of it on hover
  if (it.sub) b.setAttribute("aria-haspopup", "menu");
  b.setAttribute("role", it.checked !== undefined ? "menuitemcheckbox" : "menuitem");
  if (it.checked !== undefined) b.setAttribute("aria-checked", String(!!it.checked));
  if (it.title) b.title = it.title;
  if (it.disabled) b.setAttribute("aria-disabled", "true");
  return b;
}

// box shows these items: their nodes that stay, and new ones for the rest; bind(node) gives a new item its listeners, which ask
// whose node it is (node.__item) when they run. first — nodes
// that stand before them (the scroller of the levels, which has rows of its own)
export function fillRows(box, items, ids, bind, first = []) {
  const had = box.__rows || new Map(), now = new Map();
  items.forEach((it, i) => {
    const says = saysOf(it), was = had.get(ids[i]);
    if (was?.says === says) { now.set(ids[i], was); return; }
    const node = rowNode(it);
    if (isAct(it)) { node.__item = ids[i]; bind(node); }
    now.set(ids[i], { node, says });
  });
  box.__rows = now;
  placeNodes(box, [...first, ...[...now.values()].map((x) => x.node)]);
}
// the nodes of the items of a box, in their order
export const actsIn = (box) => [...(box?.__rows?.values() || [])].map((x) => x.node).filter((n) => n.__item !== undefined);
