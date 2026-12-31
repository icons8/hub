// The icon of a direction picked by hand (Clean): a click on the tile opens a picker of Forma Regular icons (the popular set from the
// theme's files, a search through the page server). The choice is the core's (own_picture in the snapshot): it is drawn in the list and
// in the feed over the icon of the emoji, and "Pick automatically" takes it back. Nothing is asked for until a word is typed.
// Browserless: the picker runs on stub nodes, clean.js on the stubs of avatars.test.mjs.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { pathToFileURL } from "node:url";
import { isEmoji, tileOf } from "../../modules/web/static/clean/faces.js";
import { POPULAR, changed, fill, maskOf } from "../../modules/web/static/clean/dir-icons.js";

const DIR = path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean");
const CLEAN = pathToFileURL(path.join(DIR, "clean.js")).href;
const css = fs.readFileSync(path.join(DIR, "clean.css"), "utf8"), js = fs.readFileSync(path.join(DIR, "clean.js"), "utf8");
const REAL = { setTimeout: globalThis.setTimeout, clearTimeout: globalThis.clearTimeout, fetch: globalThis.fetch };

// --- the picker on its own: timers that run when told, nodes that remember their handlers ---

const world = () => {
  const timers = [], net = [];
  Object.assign(globalThis, {
    matchMedia: () => ({ matches: false }), fetch: (u) => { net.push(String(u)); return Promise.reject(new TypeError("no network in a test")); },
    setTimeout: (fn) => { timers.push(fn); return timers.length; }, clearTimeout: (id) => { if (id) timers[id - 1] = null; },
  });
  return { net, flush: async () => { for (let i = 0; i < timers.length; i++) { const f = timers[i]; timers[i] = null; f?.(); await new Promise((r) => setImmediate(r)); } } };
};

class Node {
  constructor(tag, cls = "", text = "") {
    Object.assign(this, { tag, className: cls, textContent: text, children: [], handlers: {}, attrs: {}, value: "", disabled: false, isConnected: true, scrollTop: 0 });
    this.style = { props: {}, setProperty(k, v) { this.props[k] = v; } };
  }
  append(...n) { this.children.push(...n); }
  replaceChildren(...n) { this.children = n; }
  addEventListener(t, f) { (this.handlers[t] ??= []).push(f); }
  setAttribute(k, v) { this.attrs[k] = v; }
  focus() { this.focused = (this.focused || 0) + 1; }
  async fire(t, e = {}) { for (const f of this.handlers[t] || []) await f({ preventDefault() {}, isComposing: false, ...e }); }
}
const el = (tag, cls, text) => new Node(tag, cls, text);
const WORDS = { search: "Search Icons8", loading: "Searching…", none: "Nothing found", failed: "failed", retry: "Try again", auto: "Pick automatically" };
const ICONS = [{ id: "aaaaaaaaaaaa", name: "rocket" }, { id: "bbbbbbbbbbbb", name: "launched-rocket" }];
const open = (o = {}) => {
  const p = new Node("div", "gpop palette"), did = [];
  p._place = () => { p.placed = true; };
  fill(p, { now: null, el, words: WORDS, load: async (ids, came) => ids.forEach((i) => came(i, "data:image/png;base64,x")), pick: (i) => did.push(i), auto: () => did.push("auto"), ...o });
  const [find, grid, reset] = p.children;
  const type = async (w, word) => { find.children[0].value = word; await find.children[0].fire("input"); if (w) await w.flush(); };
  return { p, did, q: find.children[0], grid, reset, type, names: () => grid.children.map((c) => c.attrs["aria-label"] ?? c.textContent) };
};

test("the popular set: 60 icons, a file each and no file without one, the ids in icons8.json", () => {
  assert.equal(POPULAR.length, 60);
  const listed = JSON.parse(fs.readFileSync(path.join(DIR, "icons8.json"), "utf8")).icons.directions;
  assert.deepEqual(Object.fromEntries(POPULAR.map((x) => [x.name, x.id])), listed);
  assert.equal(new Set(POPULAR.map((x) => x.id)).size, 60);
  assert.deepEqual(fs.readdirSync(path.join(DIR, "dir-icons")).sort(), POPULAR.map((x) => x.name + ".png").sort());
  for (const x of POPULAR) assert.deepEqual(fs.readFileSync(path.join(DIR, "dir-icons", x.name + ".png")).subarray(0, 8), Buffer.from("\x89PNG\r\n\x1a\n", "latin1"), x.name);
});

test("a picture: a popular one from the theme's file, another from the hub, never from Icons8; what is no icon has none", () => {
  assert.match(maskOf({ id: POPULAR[0].id }), /^url\("file:.*\/clean\/dir-icons\/briefcase\.png"\)$/);
  assert.equal(maskOf({ id: "eeeeeeeeeeee" }), 'url("/api/icons/picture?id=eeeeeeeeeeee")');
  for (const bad of [null, undefined, {}, { id: 5 }, { id: '");x' }]) assert.equal(maskOf(bad), "");
});

test("opened: the popular set, the field says where it searches, and nothing is asked for until a word is typed", async () => {
  const w = world(), o = open();
  await w.flush();
  assert.deepEqual(o.names(), POPULAR.map((x) => x.name));
  assert.equal(o.q.placeholder, "Search Icons8");
  assert.equal(o.q.attrs["aria-label"], "Search Icons8");
  await o.type(w, "   ");
  assert.deepEqual(w.net, [], "opening the picker and an empty word send nothing");
  await o.type(w, "moon rocket");
  assert.deepEqual(w.net, ["/api/icons/search?q=moon%20rocket"], "the hub's own address");
  assert.ok(o.p.placed);
});

test("a click picks; the current one is marked, and one found by a search stays in view; 'Pick automatically' only with a choice", async () => {
  world();
  const none = open();
  assert.equal(none.reset.textContent, "Pick automatically");
  assert.equal(none.reset.disabled, true);
  await none.grid.children[2].fire("click");
  assert.deepEqual(none.did, [POPULAR[2]]);
  const far = open({ now: ICONS[0] });
  assert.equal(far.names()[0], "rocket");
  assert.match(far.grid.children[0].className, / on$/);
  assert.equal(far.grid.children[0].attrs["aria-pressed"], "true");
  assert.equal(far.grid.children.length, 61);
  await far.reset.fire("click");
  assert.deepEqual([far.reset.disabled, far.did], [false, ["auto"]]);
  const emoji = open({ emoji: "\u{1F98A}" });
  await emoji.reset.fire("click");
  assert.deepEqual([emoji.reset.disabled, emoji.did], [false, ["auto"]], "no picture, but an emoji of its own: it goes");
  assert.match(fs.readFileSync(path.join(DIR, "dir-icons.js"), "utf8"), /auto: \(\) => \(d\.own_picture \|\| lead \? set\(null\) : noEmoji\(\)\)/, "a picture goes first, the emoji under it stays");
  const near = open({ now: POPULAR[3] });
  assert.equal(near.grid.children.length, 60, "a popular one is marked in its place");
  assert.match(near.grid.children[3].className, / on$/);
});

test("where the direction's session names icons, 'Pick automatically' works with no icon picked too, and says when it comes", async () => {
  world();
  const asks = open({ lead: true, words: { ...WORDS, lead: "with its next message" } });
  assert.deepEqual([asks.reset.disabled, asks.reset.title], [false, "with its next message"]);
  await asks.reset.fire("click");
  assert.deepEqual(asks.did, ["auto"]);
});

test("one choice per opening: a double click or a fast run over the icons tells the core once, about the first", async () => {
  world();
  const o = open({ now: ICONS[0] });
  for (const b of [o.grid.children[2], o.grid.children[2], o.grid.children[5], o.reset]) await b.fire("click");
  assert.deepEqual(o.did, [POPULAR[1]]);
});

test("the search: one request for a word, not for a letter; nothing found is said", async () => {
  const w = world(), asked = [];
  let found = ICONS;
  const o = open({ ask: async (t) => { asked.push(t); return found; } });
  await o.type(null, "r"); await o.type(null, "ro"); await o.type(w, "rocket");
  assert.deepEqual(asked, ["rocket"]);
  assert.deepEqual(o.names(), ["rocket", "launched-rocket"]);
  found = [];
  await o.type(w, "zzzz");
  assert.deepEqual(o.names(), ["Nothing found"]);
  await o.type(w, "");
  assert.equal(o.grid.children.length, 60, "an empty field: the popular set again");
});

test("a failed search is named and the popular set stays; 'Try again' asks for the same word and keeps the focus", async () => {
  const w = world(), asked = [];
  let down = true;
  const o = open({ ask: async (t) => { asked.push(t); if (down) throw new TypeError("Failed to fetch"); return ICONS; } });
  await o.type(w, "moon");
  assert.deepEqual(o.names(), ["failed", ...POPULAR.map((x) => x.name)]);
  await o.grid.children[5].fire("click");
  assert.deepEqual(o.did, [POPULAR[4]], "they can be picked as before");
  const retry = o.grid.children[0].children[0], before = o.q.focused;
  assert.equal(retry.textContent, "Try again");
  down = false;
  await retry.fire("click"); await w.flush();
  assert.deepEqual(asked, ["moon", "moon"]);
  assert.deepEqual(o.names(), ["rocket", "launched-rocket"]);
  assert.equal(o.q.focused, before + 1);
});

// the pictures of 30 found icons, come(id, url) by hand
const MANY = Array.from({ length: 30 }, (_, i) => ({ id: "many" + String(i).padStart(8, "0"), name: "n" + i }));
const loading = async (w, o = {}) => {
  const net = {};
  const got = open({ ask: async () => MANY, load: (ids, came, signal) => { Object.assign(net, { ids, came, signal }); return new Promise((ok, no) => Object.assign(net, { ok, no })); }, ...o });
  got.q.value = "rocket";
  await got.q.fire("keydown", { key: "Enter" });   // at once: the timers (the 4 s among them) run only when told
  const tick = () => new Promise((r) => setImmediate(r));
  await tick();
  return { ...got, net, tick, mask: (i) => got.grid.children[i].children[0].style.props["--dir-ic"] };
};

test("'Searching…' stays until the pictures of the first screen have come; the rest come into their cells", async () => {
  const o = await loading(world());
  assert.deepEqual(o.net.ids, MANY.map((x) => x.id), "asked for together, not a request for each");
  for (const x of MANY.slice(1, 24)) o.net.came(x.id, "data:image/png;base64," + x.name);
  await o.tick();
  assert.deepEqual(o.names(), ["Searching…"]);
  o.net.came(MANY[0].id, "");   // one that failed holds up nobody
  await o.tick();
  assert.equal(o.grid.children.length, 30);
  assert.equal(o.mask(1), 'url("data:image/png;base64,n1")');
  assert.match(o.mask(0), /^linear-gradient\(transparent/, "no picture: an empty cell, not a black square");
  o.net.came(MANY[29].id, "data:image/png;base64,late");
  assert.equal(o.mask(29), 'url("data:image/png;base64,late")');
});

test("the grid shows after 4 s with what it has, and says so when no picture came at all; Enter picks what is seen, not before", async () => {
  const w = world(), waits = [], hold = globalThis.setTimeout;
  globalThis.setTimeout = (f, ms) => { waits.push(ms); return hold(f); };
  const slow = await loading(w);
  assert.deepEqual(waits, [4000]);
  assert.deepEqual(slow.names(), ["Searching…"]);
  await slow.q.fire("keydown", { key: "Enter" });
  assert.deepEqual([slow.did, slow.names()], [[], ["Searching…"]], "nor does it start the search again");
  await w.flush();
  assert.equal(slow.grid.children.length, 30);
  await slow.q.fire("keydown", { key: "Enter" });
  assert.deepEqual(slow.did, [], "no picture yet: nothing to pick by Enter");
  slow.net.came(MANY[3].id, "data:image/png;base64,x");
  await slow.q.fire("keydown", { key: "Enter" });
  assert.deepEqual(slow.did, [MANY[3]]);
  const dead = await loading(world());
  dead.net.no(new TypeError("Failed to fetch"));
  await dead.tick();
  assert.deepEqual(dead.names(), ["failed", ...POPULAR.map((x) => x.name)], "not a grid of empty cells");
});

test("the pictures are over: a cell whose picture did not come goes, a popular one among the found stays", async () => {
  const list = [POPULAR[3], ...MANY], o = await loading(world(), { ask: async () => list });
  o.net.came(MANY[4].id, "data:image/png;base64,x");
  for (const x of MANY.slice(0, 4)) o.net.came(x.id, "");
  o.net.ok();
  await o.tick();
  assert.deepEqual(o.grid.children.filter((c) => !c.hidden).map((c) => c.attrs["aria-label"]), [POPULAR[3].name, MANY[4].name]);
  const none = await loading(world(), { ask: async () => list });
  none.net.no(new TypeError("Failed to fetch"));
  await none.tick();
  assert.deepEqual(none.grid.children.filter((c) => !c.hidden).map((c) => c.attrs["aria-label"]), [POPULAR[3].name], "no picture came: only the one the theme has");
});

test("another word, or the picker closed: the pictures on their way are given up", async () => {
  const o = await loading(world());
  assert.equal(o.net.signal.aborted, false);
  const first = o.net.signal;
  await o.q.fire("keydown", { key: "Escape" });
  o.q.value = "";
  o.p._stop();
  assert.equal(first.aborted, true);
  o.net.ok();
  await o.tick();
  assert.deepEqual(o.names(), ["Searching…"], "nothing is drawn into a closed picker");
  assert.match(js, /for \(const n of m\.removedNodes \|\| \[\]\) n\._stop\?\.\(\);/);
});

test("a slow answer to an earlier word does not overwrite a later one", async () => {
  const w = world();
  let slow;
  const o = open({ ask: (t) => (t === "slow" ? new Promise((r) => { slow = r; }) : Promise.resolve([ICONS[1]])) });
  await o.type(w, "slow");
  assert.deepEqual(o.names(), ["Searching…"]);
  await o.type(w, "fast");
  slow([ICONS[0]]);
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(o.names(), ["launched-rocket"]);
});

test("Enter takes the first found, but not the one of the word before; Esc clears the word first, then the popup is the core's", async () => {
  const w = world(), asked = [];
  const o = open({ ask: async (t) => { asked.push(t); return t === "rocket" ? ICONS : []; } });
  await o.type(w, "rocket");
  await o.type(null, "rocketx");   // typed on, the search for it has not gone yet
  await o.q.fire("keydown", { key: "Enter" });
  assert.deepEqual([o.did, asked], [[], ["rocket", "rocketx"]], "the word in the field is searched at once");
  await o.type(w, "rocket");
  await o.q.fire("keydown", { key: "Enter", isComposing: true });
  assert.deepEqual(o.did, [], "an Enter that ends an IME composition picks nothing");
  await o.q.fire("keydown", { key: "Enter" });
  assert.deepEqual(o.did, [ICONS[0]]);
  assert.equal(o.p._esc(), true);
  assert.equal(o.q.value, "");
  assert.equal(o.p._esc(), false);
});

// --- clean.js: the list, the feed, the click ---

const node = (tag = "div", o = {}) => ({
  tag, dataset: {}, children: [], attrs: {}, textContent: "",
  style: { props: {}, setProperty(k, v) { this.props[k] = v; }, getPropertyValue(k) { return this.props[k] || ""; }, removeProperty(k) { delete this.props[k]; } },
  classList: { contains: () => false, toggle() {}, add() {}, remove() {} },
  querySelector: () => null, querySelectorAll: () => [], closest: () => null, matches: () => false,
  setAttribute() {}, removeAttribute() {}, append() {}, remove() {}, addEventListener() {}, hasAttribute: () => false,
  ...o,
});
const row = (name, { fork = false } = {}) => {
  const txt = node("div"), nm = node("span", { childNodes: [{ nodeType: 3, nodeValue: name }] });
  return node("div", { txt, querySelector: (q) => (q === ":scope > .txt" ? txt : q === ".nm" ? nm : null), closest: (q) => (q === "li.forks" && fork ? {} : null) });
};
const avOf = (who, { cls = [] } = {}) => {
  const b = node("b", { textContent: who }), line = node("div", { dataset: { clean: "" }, querySelector: (q) => (q === ":scope > b" ? b : null) });
  const set = new Set(cls);
  return node("span", { classList: { contains: (c) => set.has(c), toggle() {}, add() {}, remove() {} }, closest: (q) => (q === ".byline" ? line : null) });
};

async function scene({ sessions, rows = [], avs = [], directions = ["roadmap"], avatars = true, clean = CLEAN, features }) {
  Object.assign(globalThis, REAL);   // the picker's tests hold the timers; here the real ones
  const cls = new Set(["th-clean"]);
  const root = node("html", { classList: { contains: (c) => cls.has(c), toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)), add: (c) => cls.add(c), remove: (c) => cls.delete(c) } });
  let seen = null;   // the observer of <body>: the popups the core opens
  const doc = {
    documentElement: root, body: node("body"), activeElement: null, readyState: "complete", head: node("head"),
    querySelector: () => null,
    querySelectorAll: (q) => (q === "#list .srow:not(.nav, .queued)" ? rows : q === ".byline .av" ? avs : []),
    getElementById: () => null, createElement: (x) => node(x), addEventListener() {},
  };
  Object.assign(globalThis, {
    document: doc, localStorage: { getItem: () => null, setItem() {} },
    addEventListener() {}, removeEventListener() {}, dispatchEvent() { return true; }, requestAnimationFrame: (f) => f(), innerWidth: 1440, innerHeight: 900,
    MutationObserver: class { constructor(f) { this.f = f; } observe(n, o) { if (n === doc.body && o.childList && !o.subtree) seen = this.f; } disconnect() {} },
    ResizeObserver: class { observe() {} disconnect() {} },
    getComputedStyle: () => ({ getPropertyValue: () => "" }), matchMedia: () => ({ matches: false, addEventListener() {} }),
    setInterval: () => 0, CSS: { escape: (x) => x }, fetch: async () => ({ ok: false }),
  });
  const mod = await import(clean + "?d=" + Math.random());
  await mod.default({
    addStyle() {}, addSlot() {}, addOptions() {}, addOrder() {}, option: (k) => k === "avatars" && avatars, el: (tag, c, text) => new Node(tag, c, text),
    t: (k) => k, snapshot: () => ({ sessions, directions, features }), redraw() {}, locale: "en",
  });
  return {
    popup(name) {
      const p = new Node("div", "gpop palette");
      Object.assign(p, { dataset: { name }, classList: { contains: (c) => c === "gpop" || c === "palette" }, _place() {} });
      seen([{ addedNodes: [p] }]);
      return p;
    },
  };
}

const PIC = { id: "aaaaaaaaaaaa", name: "rocket" }, URL_PIC = 'url("/api/icons/picture?id=aaaaaaaaaaaa")';
const sessions = (o = {}) => [
  { name: "hub", kind: "hub" },
  { name: "writer", role: "agent", icon: "\u{1F3A8}", own_picture: PIC },
  { name: "roadmap", icon: "\u{1F9ED}", ...o },
  { name: "roadmap-run", raised_by: "roadmap" },
  { name: "writer-fix", raised_by: "writer" },
  { name: "backlogged", backlog: true },
];
const ic = (n) => n.style.props["--clean-ic"] || "";
const face = (r) => r.style.props["--clean-face"];

test("the list: the picture picked wins over the icon of the emoji; taken back, the emoji's icon is there again, then the compass", async () => {
  const dir = row("roadmap");
  await scene({ sessions: sessions({ own_icon: "\u{1F3A8}" }), rows: [dir] });
  assert.match(ic(dir), /^url\("\/static\/clean\/.+\.svg"\)$/, "an emoji picked before is still drawn by its Forma icon");
  const emoji = ic(dir);
  await scene({ sessions: sessions({ own_icon: "\u{1F3A8}", own_picture: PIC }), rows: [dir] });
  assert.equal(ic(dir), URL_PIC);
  assert.equal(dir.dataset.cleanTile, "1");
  assert.equal(face(dir), undefined);
  await scene({ sessions: sessions({ own_icon: "\u{1F3A8}", own_picture: null }), rows: [dir] });
  assert.equal(ic(dir), emoji);
  await scene({ sessions: sessions(), rows: [dir] });
  assert.equal(ic(dir), "", "the compass is the tile's own");
  assert.equal(dir.dataset.cleanTile, "1");
});

test("the list: a letter for an icon gives way to a picture; an executor wears its direction's; a specialist keeps its character", async () => {
  const dir = row("roadmap"), run = row("roadmap-run", { fork: true }), writer = row("writer"), fix = row("writer-fix", { fork: true });
  await scene({ sessions: sessions({ own_icon: "R" }), rows: [dir] });
  assert.equal(dir.dataset.cleanTile, undefined, "a sign that is no emoji is shown as it is");
  await scene({ sessions: sessions({ own_icon: "R", own_picture: PIC }), rows: [dir, run, writer, fix] });
  assert.equal(dir.dataset.cleanTile, "1");
  assert.equal(ic(dir), URL_PIC);
  assert.equal(ic(run), URL_PIC);
  assert.equal(face(run), undefined);
  for (const r of [writer, fix]) { assert.equal(ic(r), ""); assert.ok(face(r)); }
});

test("the feed: the byline of a direction and of its executor is the tile with the picture", async () => {
  const dirAv = avOf("roadmap", { cls: ["emoji", "kit-img"] }), execAv = avOf("roadmap-run"), writerAv = avOf("writer", { cls: ["emoji", "kit-img"] });
  for (const own_icon of [null, "R"]) {
    await scene({ sessions: sessions({ own_icon, own_picture: PIC }), avs: [dirAv, execAv, writerAv] });
    for (const a of [dirAv, execAv]) assert.deepEqual([a.dataset.cleanDir, ic(a), a.dataset.cleanAv], ["1", URL_PIC, undefined]);
    assert.equal(writerAv.dataset.cleanDir, undefined);
  }
});

test("the click: the core's popup becomes the picker for a direction only, wherever it was opened from; with the avatars off it stays the palette", async () => {
  const s = await scene({ sessions: sessions({ own_picture: PIC }) });
  for (const name of ["roadmap", "backlogged"]) assert.equal(s.popup(name).children[0]?.className, "pal-find dir-find", name);
  assert.match(s.popup("roadmap").children[1].children[0].className, / on$/, "its own picture is marked");
  for (const name of ["hub", "writer", "roadmap-run", "writer-fix", "gone"]) assert.equal(s.popup(name).children.length, 0, name);
  for (const [features, name, disabled] of [[undefined, "backlogged", true], [["auto_icon"], "backlogged", false], [["auto_icon"], "roadmap", true]]) {
    const f = await scene({ sessions: sessions(), features });
    assert.equal(f.popup(name).children[2].disabled, disabled, `${features} ${name}: a direction with nobody leading it has nobody to ask`);
  }
  const off = await scene({ sessions: sessions(), avatars: false });
  assert.equal(off.popup("roadmap").children.length, 0);
  assert.match(js, /dirIcons\.pickIn\(n, .*\); placePalette\(n\);/, "filled first, then placed: its size changed");
});

test("a pick made in another browser is noticed once, whatever order the sessions come in", () => {
  const a = { name: "a", own_picture: PIC }, b = { name: "b", own_picture: ICONS[1] };
  assert.deepEqual([null, { sessions: [{ name: "a" }] }, { sessions: [a, b] }, { sessions: [b, a, { name: "c" }] }, { sessions: [b] }, {}, {}].map(changed),
    [false, false, true, false, true, true, false]);
});

test("the CSS: the picture is a mask in the text color, the ring is the cell's; a finger's sizes on a phone", () => {
  assert.match(css, /\.pal-e \.dir-ic \{ display: block; width: 28px; height: 28px; background: var\(--c-t1\);\s*-webkit-mask: var\(--dir-ic\)/);
  assert.match(css, /\.pal-e\.dir-e\.on \{ box-shadow: inset 0 0 0 2px var\(--foreground\); \}/);
  assert.match(css, /\.dir-retry \{ min-height: 44px; \}/);
  assert.match(css, /\.dir-find input \{ font-size: max\(16px, var\(--c-fs\)\); \}/);
});

// --- what the page sends ---

test("a pick carries the direction's own emoji: a server from before the update would take it off otherwise", async () => {
  // the previous server reads `icon` alone, and none means "remove"; the new files are served before the restart
  const src = fs.readFileSync(path.join(DIR, "..", "js", "groups.js"), "utf8");
  const code = [/^export const iconOf = .*$/m, /^export async function setPicture[^]*?^}$/m].map((re) => src.match(re)[0].replace("export ", "")).join("\n");
  const S = { snap: { sessions: [{ name: "maps", own_icon: "🦊", icon: "🦊" }, { name: "search", own_icon: null, icon: "🧭" }] } };
  const sent = [], picture = { id: "aaaaaaaaaaaa", name: "rocket" };
  const setPicture = new Function("S", "post", "banner", `${code}\nreturn setPicture;`)(S, async (url, body) => { sent.push(JSON.parse(JSON.stringify(body))); return {}; }, () => {});
  const before = (body) => body.icon || null;
  for (const pic of [picture, null]) {
    await setPicture("maps", pic);
    await setPicture("search", pic);   // the icon of its profile is not its own: it does not become so
  }
  assert.deepEqual(sent.map(before), ["🦊", null, "🦊", null]);
  assert.deepEqual(sent.map((b) => b.icon), ["🦊", "", "🦊", ""]);
  assert.deepEqual(sent.map((b) => b.picture), [picture, picture, null, null]);
});

test("what the tile draws of an icon is what the core takes for a choice (core/diricon.py drawn)", () => {
  // the other half is tests/test_dir_autoicon.py: diricon.drawn on the same file
  const signs = JSON.parse(fs.readFileSync(path.join(import.meta.dirname, "emoji-signs.json"), "utf8"));
  const older = Number(process.versions.unicode) < 17 ? ["★"] : [];   // Extended_Pictographic before Unicode 17
  const draws = (icon) => tileOf(icon) !== "" || !isEmoji(icon);
  assert.deepEqual(signs.drawn.filter((s) => !draws(s) && !older.includes(s)), []);
  assert.deepEqual(signs.compass.filter(draws), []);
});

// --- a page of the last release without pictures, still open in a browser, on the snapshot of a hub that has them ---

const BEFORE = "v1.20.3";
const git = (...args) => execFileSync("git", args, { cwd: path.join(DIR, "..", "..", "..", ".."), maxBuffer: 1 << 28, stdio: ["ignore", "pipe", "ignore"] });
const released = (() => { try { git("cat-file", "-e", `${BEFORE}:modules/web/static/clean/clean.js`); return true; } catch { return false; } })();

test("an earlier page draws a direction by its emoji, whatever picture the snapshot names", { skip: !released && `no ${BEFORE} in this clone` }, async (t) => {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "hub-oldpage-"));
  t.after(() => fs.rmSync(tmp, { recursive: true, force: true }));
  execFileSync("tar", ["-x", "-C", tmp], { input: git("archive", BEFORE, "--", "modules/web/static/clean", "modules/web/static/js") });
  fs.writeFileSync(path.join(tmp, "package.json"), '{"type": "module"}');
  const clean = pathToFileURL(path.join(tmp, "modules/web/static/clean/clean.js")).href;
  assert.doesNotMatch(fs.readFileSync(new URL(clean), "utf8"), /own_picture/);
  const look = async (own) => {
    const dir = row("roadmap"), av = avOf("roadmap", { cls: ["emoji", "kit-img"] });
    await scene({ sessions: sessions(own), rows: [dir], avs: [av], clean });
    return [ic(dir), dir.dataset.cleanTile, ic(av), av.dataset.cleanDir];
  };
  const without = await look({ own_icon: "\u{1F3A8}" });
  assert.match(without[0], /\.svg"\)$/);
  assert.deepEqual(await look({ own_icon: "\u{1F3A8}", own_picture: PIC }), without);
  assert.deepEqual(await look({ own_picture: PIC }), await look({}));
});
