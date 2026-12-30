// The one way a part of the page is drawn. The hub sends a snapshot about once a second and most of the page says the same after
// it. A screen is a list of parts: a key, the facts the part shows and the function that builds it from them.
// - The facts are the same — the part is not built. They are plain data (words ready to be shown, numbers, marks), and the
//   builder gets nothing else, so what it shows cannot change behind them.
//   Where the facts are too many to write out (a section of the Settings), live() finds them itself: what the build read of the
//   snapshot (reads.js). It is built again when any of that changed, when the page itself asked for a redraw (S.acts), and once
//   a minute for the words of time.
// - The facts changed — that one part is built and written into the nodes that stand on the page: attributes and text change, the
//   nodes stay. The element under the mouse keeps its hover, a press that lasts across a snapshot is a click.
// - What an element does (on) is known by a key, never by its place: a node is not handed over to another action, so a press that
//   began on one button does that button's or nothing. The action gets the node that stands on the page: the build it was made in
//   is thrown away, and what it remembers between presses ("asked already") belongs to the facts.
// - A node of a plugin or of a menu (given) is its owner's: it is put in its place and neither built nor taken out.
// Themes mark the nodes the core has put in (Clean: data-clean-*, its own title, its own words). A node keeps the marks; one whose
// words changed loses them and the theme marks it again, as it did when a changed node came in anew. Changed words are a
// new text node: a theme that watches the page for new nodes sees them. A theme's own node marked __stays is left where it is.
// Another look (lookSig) puts every part in anew.
import { lookSig } from "./dom.js";
import { reading } from "./reads.js";
import { S, render } from "./state.js";

export const part = (key, facts, make) => ({ key, facts, make });
//   of — what it is made of besides, compared as it is (a session's record: a patch keeps the ones it does not bring)
export const live = (key, make, of = []) => ({ key, live: make, of });
// an element with parts of its own; cls — its class; data — its data-*
export const box = (key, tag, cls, parts, data = {}) => ({ key, tag, cls, parts, data });
export const given = (key, nodes) => ({ key, given: nodes });
// the same for an element that is made once by its owner (it has listeners or a state of its own)
export const within = (key, node, parts) => ({ key, node, parts, cls: "", data: {} });

// inside a build: the place of a node that draws itself (a menu, a plugin's node in a row): the node goes there and is never taken
// out of the page by a build that is thrown away
let stays = 0;
export function stay(node) {
  const m = document.createElement("i");
  m.dataset.stay = node.__stay ??= ++stays;
  m.standFor = node;
  return m;
}
// which one of a list the node is: a row is written into the row of the same name only
export const named = (node, name) => { node.__key = name; return node; };
// node does fn(the node on the page, event) on this event; key — what it does. capture — in the capture phase, a second record
export function on(node, type, key, fn, { capture = false } = {}) {
  const slot = type + (capture ? " capture" : "");
  const acts = node.__acts ||= new Map(), had = acts.has(slot);
  acts.set(slot, { key, fn });
  making?.add(node);
  if (!had) node.addEventListener(type, (e) => {
    if (type === "toggle") {
      if (!node.isConnected) return;   // a block made open says so by itself, one of a build thrown away too
      node.__told = node.open;
    }
    return holding(node, () => node.__acts.get(slot)?.fn(node, e));
  }, capture);
  return node;
}
// An action that takes time (fn gives a promise) holds its control: a build that comes meanwhile does not put the old tick back
// under the person's hand. Done — the control keeps what was chosen until the hub's own word changes, for SETTLE at the longest;
// refused (the promise gives false) — it says what the hub has at once
const SETTLE = 8000;
function holding(node, act) {
  const was = node.__want;
  let out;
  node.__busy = (node.__busy || 0) + 1;   // from the start: an action draws the page before its request has gone
  try { out = act(); } finally {
    if (typeof out?.then !== "function") {
      node.__busy--;
      if (node.__want !== was) put(node, node.__want, was);   // drawn within the action: what that build says
    }
  }
  if (typeof out?.then !== "function") return out;
  const end = (ok) => {
    node.__busy--;
    node.__until = ok === false ? 0 : Date.now() + SETTLE;
    if (node.disabled && node.__want && !node.__want.disabled) node.disabled = false;
    if (ok === false) render();
  };
  out.then(end, () => end(false));
  return out;
}
// what a node knows that its markup does not say (the entry a row shows, whom "Reply" answers): it goes with the build to the node
// that stands on the page, as its actions do
export const carry = (node, data) => { node.__data = { ...node.__data, ...data }; making?.add(node); return node; };
let making = null;   // the nodes of the build under way that do or know something: written() need not look for them
export const alsoKnown = (nodes) => { for (const n of nodes) making?.add(n); };   // built before it (ahead.js)
export function tracked(make) { const outer = making, known = making = new Set(); try { return [make(), [...known]]; } finally { making = outer; } }
export const carried = (node) => node?.__data || {};
const actOf = (n) => (n.__acts ? [...n.__acts].map(([slot, a]) => slot + "=" + a.key).join("&") : "");

// --- what a person changes in a control with no word of it in the markup: a tick, a chosen option, a typed text, an opened
// block, a button an action has turned off for the time of its request. A build says what they are now, whatever they have become
// since the last one (a refused change goes back); the field that is being typed in is left alone, a later build finds it
const CONTROLS = "button, input, select, textarea, details";
// not those of a node that draws itself (stay)
const inside = (x, n) => { for (let p = x; p && p !== n; p = p.parentNode) if (p.__stay) return false; return true; };
const controls = (n) => [n, ...n.querySelectorAll(CONTROLS)].filter((x) => x.matches(CONTROLS) && inside(x, n));
const stateOf = (n) => controls(n).map((x) => ({ checked: x.checked, value: x.value, disabled: x.disabled, open: x.__keptOpen ? x.open : undefined }));
const typing = (n) => n === document.activeElement && (n.matches("textarea, select") || (n.matches("input") && !["checkbox", "radio", "button"].includes(n.type)));
function align(node, said) {
  const now = controls(node).filter((x) => x.__put);   // a theme's own button in a row is not the build's
  if (now.length !== said.length) return;
  now.forEach((x, i) => {
    const want = said[i], was = x.__want;
    x.__want = want;
    if (!x.__busy) put(x, want, was);
    else if (want.disabled) x.disabled = true;   // an action under way may be turned off by a build, not on
  });
}
function put(x, want, was) {
  if (x.disabled !== want.disabled) x.disabled = want.disabled;
  if (x.matches("details")) {
    // opened by a person, its "toggle" is still to come (the browser tells it a task later): the build does not know yet
    if (want.open !== undefined && x.open !== want.open && x.open === x.__told) x.open = x.__told = want.open;
    return;
  }
  if (x.matches("button") || typing(x)) return;
  if (x.__until > Date.now() && (!was || (was.checked === want.checked && was.value === want.value))) return;
  if (x.checked !== want.checked) x.checked = want.checked;
  if (x.type !== "file" && x.value !== want.value) x.value = want.value;
}
// a block whose opening is remembered by whoever builds it (keepopen.js)
export const keptOpen = (d) => { d.__keptOpen = true; return d; };

// --- what the core has put on a node: its attributes, its children, its markup
const attrsOf = (n) => Object.fromEntries([...n.attributes].map((a) => [a.name, a.value]));
// -> the node that goes into the page: n itself, or the one whose place it is
function own(n) {
  if (n.standFor) return n.standFor;
  if (n.nodeType === 3) n.__said = n.nodeValue;
  if (n.nodeType !== 1) return n;
  if (n.__keptOpen) n.__told = n.open;
  const html = n.outerHTML;
  if (n.__whole) {   // nobody looks inside
    for (const m of n.querySelectorAll("i[data-stay]")) if (m.standFor) m.replaceWith(m.standFor);
    n.__put = { html };
    return n;
  }
  const kids = [...n.childNodes].map((c) => { const o = own(c); if (o !== c) c.replaceWith(o); return o; });
  n.__put = { attrs: attrsOf(n), kids, html };
  return n;
}
const kidsNow = (n) => [...n.childNodes].filter((c) => !c.__stays);
const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

// the actions of a build that says the same go to the nodes that stay, and what they know
function takeActs(old, n) {
  const all = [...n.querySelectorAll("*")], fresh = all.filter((x) => x.__acts), know = all.filter((x) => x.__data);
  if (know.length) { const had = [...old.querySelectorAll("*")].filter((x) => x.__data); if (had.length === know.length) know.forEach((x, i) => { had[i].__data = x.__data; }); }
  if (!fresh.length) return;
  const live = [...old.querySelectorAll("*")].filter((x) => x.__acts);
  for (const x of fresh) { const i = live.findIndex((o) => actOf(o) === actOf(x)); if (i >= 0) live.splice(i, 1)[0].__acts = x.__acts; }
}

// the node of `had` that takes the place of n: of the same kind and, when it does something, doing the same
// (a button or a field that does what no record says stands for itself: it is put in anew)
const PRESSED = "button, input, select, textarea";
// (its style starts an animation part way: a node that stands is already in it, and goes on as it was)
export const timed = (node) => { node.__timed = true; return node; };
// (a whole one — a block that finishes itself later, a diagram, a link that waits for its title — is never written into: another one goes in)
export const whole = (node) => { node.__whole = true; return node; };
// (a link leads where it led, an option is the value it was: a press that began on one is never another's)
const LEADS = { A: "href", OPTION: "value" };
const leads = (o, n) => { const a = LEADS[n.tagName]; return !a || (o.__key !== undefined && o.__key === n.__key) || (a === "value" ? o.value === n.value : (o.__put?.attrs?.[a] ?? null) === n.getAttribute(a)); };
const alike = (o, n) => o.nodeType === n.nodeType && (n.nodeType !== 1 || (o.tagName === n.tagName && !!o.__put && actOf(o) === actOf(n)
  && !o.__whole && !n.__whole && (!!n.__acts || !n.matches(PRESSED)) && o.__key === n.__key && leads(o, n)));
const sameWhole = (o, n) => o.__put?.html === n.outerHTML && !!o.__whole === !!n.__whole && actOf(o) === actOf(n) && o.__key === n.__key;

function pair(had, nodes) {
  const left = had.filter((o) => o.nodeType === 1), take = (i) => (i < 0 ? null : left.splice(i, 1)[0]);
  // first the ones that say the same as before, then the ones that changed
  const same = nodes.map((n) => { if (n.nodeType !== 1 || n.standFor) return null; const html = n.outerHTML; return take(left.findIndex((o) => o.__put?.html === html && (alike(o, n) || (o.__whole && sameWhole(o, n))))); });
  return nodes.map((n, i) => {
    const o = same[i] || (n.nodeType === 1 && !n.standFor ? take(left.findIndex((x) => alike(x, n))) : null);
    return o ? morph(o, n) : own(n);
  });
}

// old says what n says; -> old
function morph(old, n) {
  const put = old.__put, html = n.outerHTML;
  if (n.__acts) old.__acts = n.__acts;   // of the same key (alike): what it does now
  if (n.__data || old.__data) old.__data = n.__data;
  if (put.html === html) { takeActs(old, n); return old; }
  const attrs = attrsOf(n), kids = kidsNow(old), fresh = [...n.childNodes];
  // its own words: the text right in it, not in the elements inside (those are looked at one by one)
  const words = (list) => list.filter((c) => c.nodeType === 3).map((c) => c.__said ?? c.nodeValue).join("\0");
  const rewritten = !same(kids, put.kids);   // by a theme: the core's content goes in whole
  // it says something else: a theme's marks on it are of what it said before. Else only what the core has changed is changed: the
  // value a theme gave an attribute stays, and so do the attributes of its own
  const anew = rewritten || words(put.kids) !== words(fresh);
  for (const a of anew ? [...old.attributes].map((x) => x.name) : Object.keys(put.attrs)) if (!(a in attrs)) old.removeAttribute(a);
  for (const a of Object.keys(attrs)) if (!(a === "style" && old.__timed && n.__timed) && (anew || put.attrs[a] !== attrs[a]) && old.getAttribute(a) !== attrs[a]) old.setAttribute(a, attrs[a]);
  old.__timed = n.__timed;
  let next = fresh;
  if (rewritten) next = next.map(own);
  else {
    // a text that says the same stays, another one is a new node
    const stays = (c, i) => c.nodeType === 3 && kids.length === fresh.length && kids[i].nodeType === 3 && kids[i].__said === c.nodeValue;
    next = pair(kids, fresh).map((c, i) => (stays(c, i) ? kids[i] : c));
  }
  place(old, next);
  old.__put = { attrs, kids: next, html };
  return old;
}

// one node for its owner's own list (a row of a chat, keptturns.js): had — the one on the page, n — its fresh build; -> the node of the row
// known — its nodes that do or know something (making)
const STATES = /<(?:input|select|textarea|details)|disabled/;
export function written(had, n, known = null) {
  if (!had || !alike(had, n)) { changed = moved = true; const node = own(n); node.__known = known; return node; }
  const html = n.outerHTML, said = STATES.test(html) ? stateOf(n) : null;
  if (had.__put.html !== html) { changed = moved = true; morph(had, n); had.__known = null; }
  else if (known) had.__known = handed(had, n, known);
  else morph(had, n);
  if (said) align(had, said);
  return had;
}
// the row says the same: what the nodes of its build do and know goes to the ones that stand. -> those, in the order of known
function handed(old, n, known) {
  let mine = old.__known;
  if (!mine || mine.length !== known.length || !known.every((x, i) => actOf(x) === actOf(mine[i]))) {
    const all = (r) => [r, ...r.querySelectorAll("*")].filter((x) => x.__acts || x.__data), was = all(old), now = all(n);
    if (was.length !== now.length) { takeActs(old, n); return null; }
    mine = known.map((x) => was[now.indexOf(x)]).filter(Boolean);
    if (mine.length !== known.length) { takeActs(old, n); return null; }
  }
  known.forEach((x, i) => { mine[i].__acts = x.__acts; mine[i].__data = x.__data; });
  return mine;
}
// a place of a plugin's own view: what it shows now is written into what stands there
export const redraw = (host, nodes) => drawParts(host, [live("all", () => nodes, [{}])]);
// the page itself wrote on a node a build has made (a class for a moment): the next build is compared with what is there now
export function wrote(node) { if (node.__put) node.__put = { ...node.__put, attrs: attrsOf(node), html: "" }; }
// and put nodes in the place of one, as the next build will have them
export function swap(node, nodes) {
  const kids = node.parentNode?.__put?.kids, i = kids ? kids.indexOf(node) : -1;
  if (i >= 0) kids.splice(i, 1, ...nodes.map((n) => (n.__put || n.nodeType !== 1 ? n : own(n))));
  node.replaceWith(...nodes);
}

// --- the order. which of the nodes not to move: the longest chain that goes on in the old order (pos — the old place, -1 — new)
export function still(pos) {
  const tails = [], prev = new Array(pos.length).fill(-1), keep = new Set();
  pos.forEach((p, i) => {
    if (p < 0) return;
    let lo = 0, hi = tails.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (pos[tails[mid]] < p) lo = mid + 1; else hi = mid; }
    if (lo) prev[i] = tails[lo - 1];
    tails[lo] = i;
  });
  for (let i = tails.length ? tails[tails.length - 1] : -1; i >= 0; i = prev[i]) keep.add(i);
  return keep;
}
// the node a person is on: under the mouse or a finger, else the one with the focus. It is not moved, the others go around it
const held = (nodes) => { const hot = nodes.findIndex((n) => n.nodeType === 1 && n.matches(":hover")); return hot >= 0 ? hot : nodes.findIndex((n) => n.contains?.(document.activeElement)); };

// host's children are nodes, in their order; only what has to move moves, and what a theme marked __stays stays
export function place(host, nodes) {
  const want = new Set(nodes);
  for (const c of [...host.childNodes]) if (!want.has(c) && !c.__stays) c.remove();
  const at = new Map([...host.childNodes].map((n, i) => [n, i]));
  let pos = nodes.map((n) => at.get(n) ?? -1);
  if (pos.every((p, i) => p >= 0 && (!i || p > pos[i - 1]))) return;
  const h = held(nodes);
  // around it: what is on the wrong side of it moves
  if (h >= 0 && pos[h] >= 0) pos = pos.map((p, i) => (i < h ? (p < pos[h] ? p : -1) : i > h ? (p > pos[h] ? p : -1) : p));
  const keep = still(pos);
  for (let i = nodes.length - 1, next = null; i >= 0; next = nodes[i--]) if (!keep.has(i)) host.insertBefore(nodes[i], next);
}

let changed = false, moved = false;   // since the last word of it (said); in the drawing under way
// the parts of host, in their order. Drawn again with the same facts, it does nothing. A key names one part of the list.
// -> whether anything was built or moved
export function drawParts(host, parts) {
  const look = lookSig(), had = host.__parts?.look === look ? host.__parts.by : new Map(), by = new Map(), nodes = [], outer = moved;
  moved = false;
  for (const p of parts) {
    if (by.has(p.key)) throw new Error("two parts of one key: " + p.key);
    const x = drawn(p, had.get(p.key), host);
    by.set(p.key, x);
    nodes.push(...x.nodes);
  }
  // the same parts in the same order: nothing is moved, wherever a theme has put them since (Clean sorts the list its own way)
  const was = host.__parts?.nodes;
  host.__parts = { look, by, nodes };
  if (!was || !same(was, nodes) || nodes.some((n) => n.parentNode !== host)) { place(host, nodes); moved = true; }
  said();
  const any = moved;
  moved = outer;
  return any;
}
function drawn(p, was, host) {
  if (p.given) return { nodes: p.given };
  if (p.parts) {
    const b = p.node || was?.box || document.createElement(p.tag);
    if ((was?.cls || "") !== p.cls) b.className = p.cls;
    if (!was) Object.assign(b.dataset, p.data);
    moved = drawParts(b, p.parts) || moved;
    return { nodes: [b], box: b, cls: p.cls };
  }
  const stand = was && was.nodes.every((n) => n.parentNode === host), says = p.live ? `${S.acts} ${Math.floor(Date.now() / 60000)}` : JSON.stringify(p.facts);
  if (stand && was.says === says && (!p.live || (same(was.of, p.of) && was.same(S.snap)))) return was;
  const read = p.live && reading(p.live, () => S.snap), made = [read ? read.value : p.make(p.facts)].flat().filter(Boolean);
  built.push(p.key);
  changed = moved = true;
  if (!stand) return { says, same: read?.same, of: p.of, nodes: made.map(own) };
  const said = made.map((n) => (n.nodeType === 1 && !n.standFor ? stateOf(n) : null)), nodes = pair(was.nodes, made);
  nodes.forEach((n, i) => { if (said[i]) align(n, said[i]); });
  return { says, same: read?.same, of: p.of, nodes };
}
// what was built since the last look at it, by key: for the tests and the measure
let built = [];
export const builtNow = (key) => { built.push(key); };   // by the owner of a list of its own
export const builtParts = () => { const list = built; built = []; return list; };

// a theme that follows the core's parts by more than new nodes hears of a drawing that changed something, once a task
let queued = false;
function said() {
  if (built.length > 500) built = [];   // nobody looks
  if (!changed || queued) return;
  changed = false;
  queued = true;
  queueMicrotask(() => { queued = false; dispatchEvent(new Event("hub-drawn")); });
}
