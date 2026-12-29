// The one way a part of the page is drawn. The hub sends a snapshot about once a second and most of the page says the same after
// it. A screen is a list of parts: a key, the facts the part shows and the function that builds it from them.
// - The facts are the same — the part is not built. They are plain data (words ready to be shown, numbers, marks), and the
//   builder gets nothing else, so what it shows cannot change behind them.
// - The facts changed — that one part is built and written into the nodes that stand on the page: attributes and text change, the
//   nodes stay. The element under the mouse keeps its hover, a press that lasts across a snapshot is a click.
// - What an element does (on) is known by a key, never by its place: a node is not handed over to another action, so a press that
//   began on one button does that button's or nothing. The action gets the node that stands on the page: the build it was made in
//   is thrown away, and what it remembers between presses ("asked already") belongs to the facts.
// - A node of a plugin or of a menu (given) is its owner's: it is put in its place and neither built nor taken out.
// Themes mark the nodes the core has put in (Clean: data-clean-*, its own title, its own words). An unchanged node keeps the
// marks; a changed one loses them and the theme marks it again, as it did when a changed node came in anew. Changed words are a
// new text node: a theme that watches the page for new nodes sees them. A theme's own node marked __stays is left where it is.
// Another look (lookSig) puts every part in anew.
import { lookSig } from "./dom.js";

export const part = (key, facts, make) => ({ key, facts, make });
// an element with parts of its own; cls — its class
export const box = (key, tag, cls, parts) => ({ key, tag, cls, parts });
export const given = (key, nodes) => ({ key, given: nodes });

// node does fn(the node on the page, event) on this event; key — what it does. capture — in the capture phase, a second record
export function on(node, type, key, fn, { capture = false } = {}) {
  const slot = type + (capture ? " capture" : "");
  const acts = node.__acts ||= new Map(), had = acts.has(slot);
  acts.set(slot, { key, fn });
  if (!had) node.addEventListener(type, (e) => node.__acts.get(slot)?.fn(node, e), capture);
  return node;
}
const actOf = (n) => (n.__acts ? [...n.__acts].map(([slot, a]) => slot + "=" + a.key).join("&") : "");

// --- what the core has put on a node: its attributes, its children, its markup
const attrsOf = (n) => Object.fromEntries([...n.attributes].map((a) => [a.name, a.value]));
function own(n) {
  if (n.nodeType === 3) n.__said = n.nodeValue;
  if (n.nodeType !== 1) return n;
  n.__put = { attrs: attrsOf(n), kids: [...n.childNodes], html: n.outerHTML };
  for (const c of n.childNodes) own(c);
  return n;
}
const kidsNow = (n) => [...n.childNodes].filter((c) => !c.__stays);
const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);
const sameAttrs = (a, b) => Object.keys(a).length === Object.keys(b).length && Object.keys(a).every((k) => a[k] === b[k]);

// the actions of a build that says the same go to the nodes that stay
function takeActs(old, n) {
  const fresh = [...n.querySelectorAll("*")].filter((x) => x.__acts);
  if (!fresh.length) return;
  const live = [...old.querySelectorAll("*")].filter((x) => x.__acts);
  for (const x of fresh) { const i = live.findIndex((o) => actOf(o) === actOf(x)); if (i >= 0) live.splice(i, 1)[0].__acts = x.__acts; }
}

// the node of `had` that takes the place of n: of the same kind and, when it does something, doing the same
const alike = (o, n) => o.nodeType === n.nodeType && (n.nodeType !== 1 || (o.tagName === n.tagName && !!o.__put && actOf(o) === actOf(n)));
function pair(had, nodes) {
  const left = had.filter((o) => o.nodeType === 1);
  return nodes.map((n) => {
    if (n.nodeType !== 1) return own(n);
    const i = left.findIndex((o) => alike(o, n));
    return i < 0 ? own(n) : morph(left.splice(i, 1)[0], n);
  });
}

// old says what n says; -> old
function morph(old, n) {
  const put = old.__put, html = n.outerHTML;
  if (n.__acts) old.__acts = n.__acts;   // of the same key (alike): what it does now
  if (put.html === html) { takeActs(old, n); return old; }
  const attrs = attrsOf(n), kids = kidsNow(old), fresh = [...n.childNodes];
  // the words, one text node of the core's against one of the build
  const words = (list) => list.map((c) => (c.nodeType === 1 ? "\0" : c.nodeType === 3 ? c.__said ?? c.nodeValue : "")).join("\0");
  const rewritten = !same(kids, put.kids);   // by a theme: the core's content goes in whole
  if (rewritten || words(put.kids) !== words(fresh) || !sameAttrs(put.attrs, attrs)) {   // the node itself has changed: a theme's marks on it are of what it said before
    for (const a of [...old.attributes]) if (!(a.name in attrs)) old.removeAttribute(a.name);
    for (const a of Object.keys(attrs)) if (old.getAttribute(a) !== attrs[a]) old.setAttribute(a, attrs[a]);
  }
  let next = fresh;
  if (rewritten) next.forEach(own);
  else {
    // a text that says the same stays, another one is a new node
    const stays = (c, i) => c.nodeType === 3 && kids.length === fresh.length && kids[i].nodeType === 3 && kids[i].__said === c.nodeValue;
    next = pair(kids, fresh).map((c, i) => (stays(c, i) ? kids[i] : c));
  }
  place(old, next);
  old.__put = { attrs, kids: next, html };
  return old;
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

let changed = false;
// the parts of host, in their order. Drawn again with the same facts, it does nothing. A key names one part of the list
export function drawParts(host, parts) {
  const look = lookSig(), had = host.__parts?.look === look ? host.__parts.by : new Map(), by = new Map(), nodes = [];
  for (const p of parts) {
    if (by.has(p.key)) throw new Error("two parts of one key: " + p.key);
    const x = drawn(p, had.get(p.key), host);
    by.set(p.key, x);
    nodes.push(...x.nodes);
  }
  host.__parts = { look, by };
  place(host, nodes);
  said();
}
function drawn(p, was, host) {
  if (p.given) return { nodes: p.given };
  if (p.parts) {
    const b = was?.box || document.createElement(p.tag);
    if (was?.cls !== p.cls) b.className = p.cls;
    drawParts(b, p.parts);
    return { nodes: [b], box: b, cls: p.cls };
  }
  const says = JSON.stringify(p.facts), stand = was && was.nodes.every((n) => n.parentNode === host);
  if (stand && was.says === says) return was;
  const made = [p.make(p.facts)].flat().filter(Boolean);
  built.push(p.key);
  changed = true;
  return { says, nodes: stand ? pair(was.nodes, made) : made.map(own) };
}
// what was built since the last look at it, by key: for the tests and the measure
let built = [];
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
