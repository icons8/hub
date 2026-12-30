// Everything on the page a person can press, choose, fold or write in, by the words on it: buttons, tabs, switches, lists of
// choices, headings that fold, the items of the menus (closed ones too), the heads of the list's groups, the fields. No list
// of allowed ones: what the voice may not do is decided by what it does (guard.js, rights.js). A new button of the page or of
// a plugin is covered from its first day.
import { t } from "/static/js/i18n.js";
import { menus } from "/static/js/menu.js";

const PRESS = 'button, a[href], summary, select, input[type="checkbox"], input[type="radio"], [role="button"], [role="tab"], [role="switch"], [role="menuitem"], [role="menuitemcheckbox"], [role="menuitemradio"], [role="radio"], [role="option"]';
const FIELD = 'textarea, [contenteditable=""], [contenteditable="true"], input:not([type]), ' + ["text", "search", "number", "url", "email", "tel", "date", "time", "datetime-local"].map((x) => `input[type="${x}"]`).join(", ");
// not here whatever it does: the voice's own plate, a session's row (it is opened by its name), what its menu has (deeds.js menuOf)
const NOT = '.dive, [aria-hidden="true"], [inert], #list .avatar, #list .gmore';
const ROW = "#list li > .srow:not(.more-done)";
// what the line "act" does (asks.js) has no other way: its buttons are not named
const ASKED = () => new Set(["web.main.stop", "web.main.stop_turn", "web.main.sleep", "web.dialogs.sleep_ok"].map((k) => low(t(k))));
export const askedBy = (c, names = ASKED()) => (names.has(low(c.names[0])) && (!!c.item || !!c.node.closest(".head, .dock, .gpop, .menu, #list, dialog"))) || (!!c.node?.closest(".strip-row") && low(c.names[0]) === low(t("web.strip.remove")));
// what has a line of its own: a card's answers (reply.js), the field's send
const THEIRS = ".ask-card, form.composer .send";
// a field that is not written in: the message goes by its own lines (pass, send); a password, a PIN and the value of a secret are
// typed by hand - said aloud, they would be heard by the room and by the model
const CLOSED = 'form.composer textarea, .ask-card *, .sec-fields *, [data-secret], [data-secret] *, [autocomplete="one-time-code"], [autocomplete*="password"]';
export const secrets = () => /^#\/settings\/secrets\b/.test(location.hash) || !!document.querySelector('.sec-dlg[open], [data-settings-tab="secrets"][aria-selected="true"]');

const short = (s) => (s || "").replace(/\s+/g, " ").trim();
const low = (s) => s.toLowerCase();
// the first words in a node; past - parts of it that are passed by
export function first(node, past = "option, .sr, kbd") {
  const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) if (/\p{L}/u.test(n.data) && !n.parentElement.closest(past)) return short(n.data);
  return "";
}
// the caption proper, without the hint and the counter that stand after it
const head = (s) => short(short(s).split(/[,:;(\u2014\u2013]/)[0]);
// a control with a picture alone is known by its label, its hint, or by the picture itself
const picture = (node) => (node.querySelector("svg use")?.getAttribute("href") || "").split("#i-")[1]?.replaceAll("-", " ") || "";
function namesOf(node) {
  const input = node.matches("input, select, textarea, [contenteditable]"), label = input ? node.closest("label") : null, aria = node.getAttribute("aria-label");
  const by = node.getAttribute("aria-labelledby"), near = by && document.getElementById(by.split(" ")[0]);
  const all = [input ? short(aria) : "", node.matches("select, textarea, [contenteditable]") && !label ? "" : first(label || node), near ? first(near) : "", head(aria), short(aria), head(node.title), head(node.placeholder)];
  // a row that begins with a number or a time ("in 3 min") is known by all it says
  if (node.matches("summary") && /\d/.test(all[1])) all.unshift(short(node.innerText).slice(0, 80));
  const got = [...new Set(all.filter((x) => x && x.length <= 80))];
  return got.length || input ? got : [picture(node)].filter(Boolean);
}
const shows = (node) => node.getClientRects().length > 0 && (node.checkVisibility?.({ visibilityProperty: true }) ?? true);
function usable(node) {
  if (node.disabled || node.getAttribute("aria-disabled") === "true" || node.closest(NOT) || node.matches(`${ROW}, .live-nav`)) return false;
  return shows(node) || !!node.closest("#nav-extra") || (node.matches("input") && shows(node.closest("label") || node));
}

// on, off (unfolded, folded), or null - it has no such state: a button to press
const MARKS = ["aria-checked", "aria-pressed", "aria-selected", "aria-expanded"];
export function stateOf(c) {
  if (c.item) return c.item.checked === undefined ? null : !!c.item.checked;
  const n = c.node, mark = MARKS.find((a) => n.hasAttribute(a) && !(a === "aria-expanded" && (n.hasAttribute("aria-haspopup") || n.id === "navmenu")));
  return n.matches('input[type="checkbox"], input[type="radio"]') ? n.checked : n.matches("summary") ? n.parentElement.open : mark ? n.getAttribute(mark) === "true" : null;
}
export const aside = (c) => !!c.node.closest("#nav-extra") && !shows(c.node);   // an item of the closed \u2630 menu
export const folds = (c) => !c.item && (c.node.matches("summary") || (c.node.hasAttribute("aria-expanded") && !c.node.hasAttribute("aria-haspopup") && !c.node.matches("select, input, #navmenu")));

export const inView = (node) => { const r = node.getBoundingClientRect(); return r.width > 0 && r.bottom > 0 && r.right > 0 && r.top < innerHeight && r.left < innerWidth; };
export const over = () => [...document.querySelectorAll("dialog[open]")].at(-1) || null;   // under an open window nothing is within reach

// a row of a list of things: its buttons say what they do and not to what ("Choose"), alone on the screen too
const ROWS = ".sp-row, article, .inst-row, .cx-row, .bus-hub, .bus-inv, .sec-card, .tools-card-row, .tl-item, .plugin-give";
export const inRow = (n) => n.matches("button, a") && !!n.closest(ROWS);
const HEADS = "h1, h2, h3, h4, h5, legend";
// what a control with a caption others have too belongs to: the name of its row, else the first words of the block it stands in;
// past its row - the heading over it, not what the first row of the group says. past - names several of them share: they tell
// nothing apart
export function belongs(node, name, past = new Set()) {
  const row = node.closest(ROWS), other = (text) => text && low(text) !== low(name) && !past.has(text.slice(0, 60));
  const own = first(row?.querySelector(".sp-lb, h4, .bus-name, .sec-name") || document.createElement("i"));
  if (other(own)) return own.slice(0, 60);
  for (let up = node.parentElement, i = 0; up && i < 9 && !up.matches("main, body, #list, dialog"); up = up.parentElement, i += 1) {
    const over_ = row && up !== row && up.contains(row) ? [...up.querySelectorAll(HEADS)].filter((h) => !h.closest(ROWS) && shows(h) && (h.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING)).map((h) => first(h)).filter(other).at(-1) : "";
    const text = over_ || (i < 7 ? first(up, 'option, .sr, a, select, label:has(input), button:not([aria-expanded]):not(.srow), .plugin-icon') : "");
    if (other(text)) return text.slice(0, 60);
  }
  return "";
}
// a cross closes what it stands in: which, its caption does not say
const crossed = (n) => /#i-close$/.test(n.querySelector("svg use")?.getAttribute("href") || "") || /^[\u00d7\u2715]$/.test(n.textContent.trim());
// several with one caption: under the messages ("Copy") - the last one in sight; anywhere else each is told by what it belongs to
function apart(all) {
  const by = new Map(), out = [];
  for (const c of all) { const k = low(c.names[0]); by.set(k, [...(by.get(k) || []), c]); }
  for (const same of by.values()) {
    const loose = same.filter((c) => c.node.closest(".feed .row")), rest = same.filter((c) => !loose.includes(c));
    if (loose.length) out.push({ ...(loose.findLast((c) => inView(c.node)) || loose.at(-1)), one: loose.length === 1, loose: true });
    const named_ = rest.map((c) => ({ ...c, of: same.length > 1 || inRow(c.node) || c.node.matches(".fork-toggle") || crossed(c.node) ? belongs(c.node, c.names[0]) : "", one: true }));
    // two rows of one name ("Model" of each engine): what stands over them tells, where it is not the same for them all (two phones of
    // one name under one heading keep their name, and are numbered)
    for (const of of new Set(named_.map((c) => c.of).filter(Boolean))) {
      const twins = named_.filter((c) => c.of === of), over_ = twins.length > 1 ? twins.map((c) => belongs(c.node, c.names[0], new Set([of]))) : [];
      if (new Set(over_).size === twins.length && over_.every(Boolean)) twins.forEach((c, i) => { c.of = over_[i]; });
    }
    out.push(...named_);
  }
  return out;
}
// a caption keeps its number while the page lives: an answer of the model about it may come after the page has been redrawn
const numbers = new Map();
function numberOf(key) {
  if (!numbers.has(key)) numbers.set(key, `c${numbers.size + 1}`);
  return numbers.get(key);
}
function numbered(all, kind = "") {
  const all_ = apart(all).map((c) => ({ ...c, title: c.of ? `${c.names[0]} / ${c.of}` : c.names[0] })), by = new Map();
  for (const c of all_) by.set(low(c.title), [...(by.get(low(c.title)) || []), c]);
  // those that nothing tells apart are numbered as they stand on the page, by numbers no other caption ends in
  for (const same of [...by.values()].filter((x) => x.length > 1)) { let n = 0; for (const c of same) { do n += 1; while (by.has(low(`${c.title} ${n}`))); c.title += ` ${n}`; } }
  return all_
    .map((c) => ({ id: numberOf(kind + low(c.title)), ...c }));
}
// the items of a menu, open or closed: its own and those of their lists
export const itemsOf = (key) => (menus.get(key) || []).filter((it) => it.label && it.onClick && !it.disabled)
  .flatMap((it) => [[short(it.label), it], ...(it.sub?.items || []).filter((s) => s.label && s.onClick && !s.disabled).map((s) => [`${short(it.label)} ${short(s.label)}`, s])]);

// the closed menus on the screen: [{ node - its button, key, title }]
export function closed() {
  if (over()) return [];
  const all = [...document.querySelectorAll('.menu-btn[data-key][aria-expanded="false"]')].filter((n) => shows(n) && !n.closest(`${NOT}, .ask-card`));
  return all.map((node) => ({ node, key: node.dataset.key, title: namesOf(node)[0] || "" }));
}
const item = (menu) => itemsOf(menu.key).map(([name, it]) => ({ id: numberOf(`${menu.key} ${low(name)}`), title: name, names: [name], node: menu.node, item: it, one: true }));

// -> [{ id, title, names, node, item?, of?, one }]; node - what is pressed; item - an item of a closed menu, whose button node is.
// What folds is apart from what is pressed: a row that unfolds and its switch have one caption
export function controls() {
  const got = [];
  for (const node of (over() || document).querySelectorAll(PRESS)) {
    if (!usable(node) || node.matches("select") || node.closest(THEIRS)) continue;
    const names = namesOf(node);
    if (names.length) got.push({ names, node });
  }
  return [...numbered(got.filter((c) => !folds(c))), ...numbered(got.filter(folds), "fold "), ...closed().flatMap(item)].filter((c) => !askedBy(c));
}
// what a press by voice does not do: shown to the person, for their own
export function theirs() {
  const got = [...(over() || document).querySelectorAll(PRESS)].filter((n) => n.closest(THEIRS) && !n.closest(NOT) && shows(n)).map((node) => ({ names: namesOf(node), node }));
  return numbered(got.filter((c) => c.names.length), "own ").filter((c) => !askedBy(c) && !c.node.matches(".card-x"));
}
// it leads to another site: only the person's own hand opens one
export const outside = (c) => !c.item && c.node.matches("a[href]") && (c.node.target === "_blank" || new URL(c.node.href, location.href).origin !== location.origin);
// the lists to choose from: [{ id, title, node, options: [words] }]
export function choices() {
  const all = [...(over() || document).querySelectorAll("select")].filter((n) => usable(n) && !n.closest(THEIRS)).map((node) => ({ names: namesOf(node), node })).filter((c) => c.names.length);
  return numbered(all, "list ").map((c) => ({ ...c, options: [...c.node.options].filter((o) => !o.disabled).map((o) => short(o.textContent)) }));
}
// the fields: [{ id, title, node }]
export function fields() {
  const all = [...(over() || document).querySelectorAll(FIELD)].filter((n) => usable(n) && !n.readOnly && !n.matches(CLOSED)).map((node) => ({ names: namesOf(node), node })).filter((c) => c.names.length);
  return numbered(all, "field ");
}
export const valueOf = (node) => (node.matches("input, textarea") ? node.value : node.textContent);
// the same control when the page has drawn it anew; one of several under the messages is not known again once it is gone
export function again(id, from = controls) {
  const c = from().find((x) => x.id === id);
  return c?.one ? c : null;
}
