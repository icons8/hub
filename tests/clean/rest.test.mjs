// The phone app's composer at rest (rest.js): when the card folds to one row and when it stays open. The Chromium e2e
// walks the common path; these cases are the ones it does not reach: a dock without a field, an error line, a focus on a
// button of the form, the core swapping the dock, the words of the red dot and the room left for the buttons.
// No browser: the page is a handful of stubs.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { pathToFileURL } from "node:url";
import path from "node:path";

const REST = pathToFileURL(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "rest.js")).href;
const { holds, mountRest } = await import(REST);

// an element: its class list, the nodes its selectors find (q), its box and its attributes
function node(cls = "", { q = {}, box = null, text = "", kids = 0, value = undefined, is = [] } = {}) {
  const names = new Set(cls.split(" ").filter(Boolean));
  const attrs = new Map(), props = new Map();
  const n = {
    parent: null, value, textContent: text, childElementCount: kids, dataset: {},
    classList: { contains: (c) => names.has(c), toggle: (c, on) => (on ? names.add(c) : names.delete(c)), remove: (c) => names.delete(c), add: (c) => names.add(c) },
    style: { getPropertyValue: (k) => props.get(k) ?? "", setProperty: (k, v) => props.set(k, v), removeProperty: (k) => props.delete(k) },
    getAttribute: (k) => (attrs.has(k) ? attrs.get(k) : null), setAttribute: (k, v) => attrs.set(k, String(v)), removeAttribute: (k) => attrs.delete(k),
    querySelector: (s) => { const x = q[s]; return Array.isArray(x) ? x[0] ?? null : x ?? null; },
    querySelectorAll: (s) => { const x = q[s]; return Array.isArray(x) ? x : x ? [x] : []; },
    matches: (s) => is.includes(s),
    closest: (s) => { for (let e = n; e; e = e.parent) if (e.is?.includes(s)) return e; return null; },
    contains: (o) => { for (let e = o; e; e = e.parent) if (e === n) return true; return false; },
    getBoundingClientRect: () => box ?? { left: 0, right: 0, top: 0, width: 0, height: 0 },
    getClientRects: () => (box ? [box] : []),
    is,
  };
  return n;
}
const rect = (left, width, top = 0, height = 36) => ({ left, right: left + width, top, width, height });

// a dock with a field: the text field, «+», the mic, a context of the given level, an optional error line
function dock({ text = "", error = null, level = "ok", form: hasForm = true, buttons = null } = {}) {
  const ta = node("", { value: text, box: rect(52, 286), is: [".dock-inner > form.composer > .prompt > textarea"] });
  const prompt = node("prompt", { box: rect(16, 358) });
  const attach = node("btn round attach", { box: rect(16, 36) });
  attach.setAttribute("aria-label", "Attach a file");
  const mic = node("btn round mic", { box: rect(338, 36) });
  const err = error == null ? null : node("error-text", { text: error, box: error ? rect(16, 358) : null });
  const form = hasForm ? node("composer", { q: {
    textarea: ta, ":scope > .prompt > textarea": ta, ":scope > .prompt": prompt, ":scope > .attach": attach, ":scope > .error-text": err,
    ":scope > .bar:not(.reply-bar) > :not(.spacer, .hint)": buttons ?? [mic],
  }, is: [".dock-inner > form.composer"] }) : null;
  const ctx = node("stat-ctx");
  const d = node("dock-inner", { is: [".dock-inner", ".dock"], q: {
    ":scope > form.composer": form, ".stat-ctx[data-level=\"high\"]": level === "high" ? ctx : null,
  } });
  for (const x of [ta, prompt, attach, mic, err].filter(Boolean)) x.parent = form;
  if (form) form.parent = d;
  return { d, form, ta, attach, mic };
}

// the page: the root's classes, the current dock, the focus, listeners, matchMedia, CSS.supports and a clock
function page({ anchored = true, app = true, narrow = true } = {}) {
  const w = { now: 0, listeners: {}, dock: null };
  const root = node(app ? "th-clean in-app" : "th-clean");
  globalThis.document = {
    documentElement: root, activeElement: null,
    querySelector: (s) => (s === ".dock-inner" ? w.dock?.d ?? null : null),
    querySelectorAll: (s) => (s === ".dock-inner.clean-rest" && w.dock?.d.classList.contains("clean-rest") ? [w.dock.d] : []),
    addEventListener: (t, f) => { w.listeners[t] = f; }, removeEventListener: (t) => { delete w.listeners[t]; },
  };
  globalThis.matchMedia = (q) => ({ matches: q.includes("max-width") ? narrow : false, addEventListener() {}, removeEventListener() {} });
  globalThis.CSS = { supports: (s) => anchored && s.includes("anchor-name") };
  globalThis.performance = { now: () => w.now };
  globalThis.Element = class {};   // no Web Animations here: the card changes at once
  globalThis.getComputedStyle = () => ({ direction: "ltr" });
  // timers by the page's clock w.now (a timer runs when its time has come, so a later check waits for the clock to move)
  w.timers = []; w.frames = []; w.observers = [];
  globalThis.setTimeout = (f, ms = 0) => { const t = { f, at: w.now + ms }; w.timers.push(t); return t; };
  globalThis.clearTimeout = (t) => { w.timers = w.timers.filter((x) => x !== t); };
  w.flush = () => { for (let i; (i = w.timers.findIndex((t) => t.at <= w.now)) >= 0; ) w.timers.splice(i, 1)[0].f(); };
  globalThis.requestAnimationFrame = (f) => { w.frames.push(f); return w.frames.length; };
  globalThis.cancelAnimationFrame = () => { w.frames = []; };
  w.frame = () => { const run = w.frames; w.frames = []; run.forEach((f) => f()); };
  globalThis.MutationObserver = class { constructor(f) { this.f = f; w.observers.push(this); } observe() {} disconnect() { this.off = true; } };
  w.mutate = () => w.observers.filter((o) => !o.off).forEach((o) => o.f([{}]));   // something changed in the dock
  w.fire = (type, target) => w.listeners[type]?.({ target });
  return w;
}
const resting = (x) => x.d.classList.contains("clean-rest");

test("the theme names no slot class the core never makes: every .slot-<place> of the sources is a place of SLOTS", () => {
  // the core puts `slot slot-<place with dashes>` on a plugin's root (ext.js); a selector for a place that is not in SLOTS matches nothing
  const dir = path.join(import.meta.dirname, "..", "..", "modules", "web", "static");
  const read = (...p) => fs.readFileSync(path.join(dir, ...p), "utf8");
  const block = read("js", "ext.js").match(/export const SLOTS = \{([^}]*)\}/)[1];
  const places = new Set([...block.matchAll(/^\s+"([a-z.]+)":/gm)].map((m) => m[1].replaceAll(".", "-")));
  assert.ok(places.has("session-composer") && places.size >= 8, "the places are read");
  const named = new Set();
  for (const f of ["clean.css", "fit.js", "rest.js", "clean.js"]) {
    for (const m of read("clean", f).matchAll(/\.slot-([a-z][a-z-]*)/g)) named.add(m[1]);
  }
  named.delete("host");   // the dock's own box for the places above the field (dock.js)
  for (const n of named) assert.ok(places.has(n), `.slot-${n} is not a place of SLOTS: nothing makes it`);
});

test("an empty field without the focus rests; a field with text does not", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  assert.ok(resting(w.dock));
  w.dock.ta.value = "hi";
  rest.hook();
  assert.ok(!resting(w.dock), "text holds the card open");
});

test("a dock without a field (a closed or failed session) never rests", () => {
  const w = page();
  w.dock = dock({ form: false });
  mountRest(() => true).hook();
  assert.ok(!resting(w.dock), "nothing to tap to bring the status back");
});

test("a visible error line holds the card open, an empty one does not", () => {
  assert.equal(holds(dock({ error: "The microphone is blocked" }).form), true);
  assert.equal(holds(dock({ error: "" }).form), false);
  const w = page();
  w.dock = dock({ error: "The speech was not recognized" });
  mountRest(() => true).hook();
  assert.ok(!resting(w.dock), "its retry links stay tappable");
});

test("a focus on a button of the form is not writing: the card stays one row", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  document.activeElement = w.dock.mic;
  w.fire("focusin", w.dock.mic);   // Android focuses a tapped mic
  rest.hook();
  assert.ok(resting(w.dock), "a voice recording at rest is the strip alone in the row");
  document.activeElement = w.dock.ta;
  w.fire("focusin", w.dock.ta);
  assert.ok(!resting(w.dock), "the text field's focus opens the card");
});

test("the core swapping the dock (another chat) takes the focus of the new field, not the old one", () => {
  const w = page();
  const first = dock();
  w.dock = first;
  const rest = mountRest(() => true);
  rest.hook();
  document.activeElement = first.ta;
  w.fire("focusin", first.ta);
  assert.ok(!resting(first));
  // the old field goes with its dock without a focusout; the focus falls to the body
  document.activeElement = null;
  w.dock = dock();
  rest.hook();
  assert.ok(resting(w.dock), "the new chat opens at rest");
  // a new dock whose field already has the focus opens full
  const third = dock();
  document.activeElement = third.ta;
  w.dock = third;
  rest.hook();
  assert.ok(!resting(third));
});

test("the field losing the focus to the outside rests the card; to a button in the dock it stays open", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  document.activeElement = w.dock.ta;
  w.fire("focusin", w.dock.ta);
  w.now = 5000;
  document.activeElement = w.dock.mic;
  w.fire("focusout", w.dock.ta);
  w.flush();
  assert.ok(!resting(w.dock), "the model menu, the camera");
  w.now = 9000;
  w.fire("pointerdown", node("feed"));   // a tap in the feed
  assert.ok(resting(w.dock));
});

test("a tap on an empty spot of the card: the field loses the focus inside the window of the tap, the card still rests when the window is over", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  document.activeElement = w.dock.ta;
  w.fire("focusin", w.dock.ta);
  w.now = 5000;
  w.fire("pointerdown", w.dock.d);   // the tap starts in the dock
  document.activeElement = null;     // and lands on nothing that takes the focus
  w.fire("focusout", w.dock.ta);
  w.flush();
  assert.ok(!resting(w.dock), "the window of the tap: the card does not shrink under the finger");
  w.now = 5000 + 699;
  w.flush();
  assert.ok(!resting(w.dock), "still inside the window");
  w.now = 5000 + 800;
  w.flush();
  assert.ok(resting(w.dock), "the window is over, the field is empty and has no focus: no tap outside the dock is needed");
});

test("a field that has the focus again when the window of a tap is over keeps the card open", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  document.activeElement = w.dock.ta;
  w.fire("focusin", w.dock.ta);
  w.now = 5000;
  w.fire("pointerdown", w.dock.d);
  document.activeElement = null;
  w.fire("focusout", w.dock.ta);
  w.flush();
  document.activeElement = w.dock.ta;   // the tap put the focus back into the field
  w.fire("focusin", w.dock.ta);
  w.now = 6000;
  w.flush();
  assert.ok(!resting(w.dock));
});

test("typing in another field of the page (a search) does not make the card look again; typing in its own field does", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  let looks = 0;
  const was = document.querySelector;
  document.querySelector = (s) => { if (s === ".dock-inner") looks++; return was(s); };
  w.fire("input", node("search", { is: ["#search"] }));
  assert.equal(looks, 0, "a key in the search field: the card is not looked at");
  w.fire("input", w.dock.ta);
  assert.ok(looks > 0, "a key in the card's own field: it is");
  w.dock.ta.value = "hi";
  w.fire("input", w.dock.ta);
  assert.ok(!resting(w.dock), "and the text holds the card open");
});

test("without anchor positioning, outside the app or in a wide window nothing rests", () => {
  for (const o of [{ anchored: false }, { app: false }, { narrow: false }]) {
    const w = page(o);
    w.dock = dock();
    mountRest(() => true).hook();
    assert.ok(!resting(w.dock), JSON.stringify(o));
  }
});

test("while the red dot shows, «+» says in words that the conversation is near its limit", () => {
  const w = page();
  w.dock = dock({ level: "high" });
  const rest = mountRest(() => true, (k, fb) => `[${k}] ${fb}`);
  rest.hook();
  assert.equal(w.dock.attach.getAttribute("aria-label"), "[web.clean.attach_near_limit] Attach a file. The conversation is near its limit");
  document.activeElement = w.dock.ta;
  w.fire("focusin", w.dock.ta);
  assert.equal(w.dock.attach.getAttribute("aria-label"), "Attach a file", "the tab shows the percent again: the plain label is back");
  const calm = dock();
  w.dock = calm;
  document.activeElement = null;
  rest.hook();
  assert.equal(calm.attach.getAttribute("aria-label"), "Attach a file", "no dot, no extra words");
});

test("a button of the bottom row that comes or goes later (fit.js, a plugin) moves the end of the placeholder at rest", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  assert.equal(w.dock.form.style.getPropertyValue("--rest-end"), "44px");
  // the mic moves left (a dictation button took its place): no sweep follows, the row itself changed
  w.dock.mic.getBoundingClientRect = () => rect(294, 36);
  w.mutate();
  w.frame();
  assert.equal(w.dock.form.style.getPropertyValue("--rest-end"), "88px", "measured again after the change of the row");
  // changes in a card that is open are not measured: no layout read for nothing
  document.activeElement = w.dock.ta;
  w.fire("focusin", w.dock.ta);
  w.mutate();
  assert.equal(w.frames.length, 0, "no frame is asked for while the card is open");
  assert.equal(w.dock.form.style.getPropertyValue("--rest-end"), "");
});

test("a dock the core put in anew is watched, the old one is not; the theme off stops the watch", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  const first = w.observers.filter((o) => !o.off);
  assert.equal(first.length, 1);
  w.dock = dock();
  rest.hook();
  assert.equal(w.observers.filter((o) => !o.off).length, 1, "one watch, on the present dock");
  rest.reset();
  assert.equal(w.observers.filter((o) => !o.off).length, 0, "the theme is off: nothing watches");
});

test("the language changes while the red dot shows: the old words are not kept as the button's own label", () => {
  const w = page();
  w.dock = dock({ level: "high" });
  let lang = "en";
  const words = { en: "Attach a file. The conversation is near its limit", de: "Datei anhängen. Das Gespräch ist fast voll" };
  const rest = mountRest(() => true, (k, fb) => (k === "web.clean.attach_near_limit" ? words[lang] : fb));
  rest.hook();
  assert.equal(w.dock.attach.getAttribute("aria-label"), words.en);
  lang = "de";
  rest.hook();
  assert.equal(w.dock.attach.getAttribute("aria-label"), words.de, "the new language's words");
  document.activeElement = w.dock.ta;
  w.fire("focusin", w.dock.ta);   // the card opens: the dot is not on «+» any more
  assert.equal(w.dock.attach.getAttribute("aria-label"), "Attach a file", "the button's own label is back, not the English words of the dot");
  assert.equal(w.dock.attach.dataset.cleanLabel, undefined);
});

test("at rest the placeholder ends 8 before the nearest button on its right, however many there are", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.hook();
  assert.equal(w.dock.form.style.getPropertyValue("--rest-end"), "44px", "the mic alone: 374 − 338 + 8");
  const dictation = node("btn round mic dictate", { box: rect(294, 36) });
  w.dock = dock({ buttons: [node("spacer"), dictation, node("btn round mic", { box: rect(338, 36) })] });
  rest.hook();
  assert.equal(w.dock.form.style.getPropertyValue("--rest-end"), "88px", "the dictation mic beside it: 374 − 294 + 8");
  document.activeElement = w.dock.ta;
  w.fire("focusin", w.dock.ta);
  assert.equal(w.dock.form.style.getPropertyValue("--rest-end"), "", "the full card keeps the theme's own padding");
});

test("a dock the core just put in rests at once (early), one the sweep has seen is left to the sweep", () => {
  const w = page();
  w.dock = dock();
  const rest = mountRest(() => true);
  rest.early();
  assert.ok(resting(w.dock), "at rest before the frame sweep has run");
  // the sweep's business: a held card is not folded by the early pass
  w.dock.ta.value = "hi";
  w.dock.d.classList.toggle("clean-rest", false);
  rest.early();
  assert.ok(!resting(w.dock), "early looks only at a dock it has not met");
  // another chat's dock: rests at once, a field already holding text does not
  w.dock = dock({ text: "draft" });
  rest.early();
  assert.ok(!resting(w.dock), "a draft holds the card open");
  const off = mountRest(() => false);
  w.dock = dock();
  off.early();
  assert.ok(!resting(w.dock), "Clean off: nothing");
});
