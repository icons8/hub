// The probe that measures the room for the time in a detailed row (clean.js agoFont): the font is read when it can have changed
// (the first pass, a web font arriving, the media query changing), not on every pass; the probe is not made again while it is in the
// page, is made again when something took it out, and is gone when the detailed list or the theme is off. Stub nodes, no browser.
import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";

const CLEAN = pathToFileURL(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "clean.js")).href;

const node = (tag = "div", o = {}) => ({
  tag, dataset: {}, children: [], attrs: {}, textContent: "", isConnected: false,
  style: { setProperty() {}, getPropertyValue: () => "", removeProperty() {} },
  classList: { contains: () => false, toggle() {}, add() {}, remove() {} },
  querySelector: () => null, querySelectorAll: () => [], closest: () => null, matches: () => false,
  setAttribute() {}, removeAttribute() {}, append() {}, remove() {}, addEventListener() {}, hasAttribute: () => false,
  ...o,
});

// a page in the detailed list: `cls` is the classes of <html>, reads counts the style reads of the probe, `tick` is the 20 s pass,
// `fonts` and `media` the listeners the page registered
async function scene() {
  const cls = new Set(["th-clean", "th-clean-detail"]);
  const root = node("html", { classList: { contains: (c) => cls.has(c), toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)), add: (c) => cls.add(c), remove: (c) => cls.delete(c) } });
  const body = node("body", {
    append(x) { x.isConnected = true; this.children.push(x); },
  });
  const make = (x) => {
    const n = node(x, { getContext: () => ({ measureText: () => ({ width: 30 }) }) });
    n.remove = () => { n.isConnected = false; const at = body.children.indexOf(n); if (at >= 0) body.children.splice(at, 1); };
    return n;
  };
  const hubRow = node("div");
  const rows = [hubRow];
  const ticks = [];   // the page's 20 s passes (the head note's and the list's): a pass is all of them
  const changes = [];
  const out = { cls, body, reads: 0, tick: () => ticks.forEach((f) => f()), fonts: {}, media: { change: () => changes.forEach((f) => f()) }, listeners: {} };
  const doc = {
    documentElement: root, body, activeElement: null, readyState: "complete", head: node("head"),
    fonts: { addEventListener: (type, f) => { out.fonts[type] = f; } },
    querySelector: (q) => (q === "#list .sgroup.bare .srow" ? hubRow : null),
    querySelectorAll: (q) => (q === "#list .srow:not(.nav, .queued)" ? rows : []),
    getElementById: () => null, createElement: (x) => make(x), addEventListener() {}, removeEventListener() {},
  };
  Object.assign(globalThis, {
    document: doc, localStorage: { getItem: () => null, setItem() {} },
    addEventListener: (type, f) => { out.listeners[type] = f; }, removeEventListener() {}, requestAnimationFrame: (f) => f(), innerWidth: 1440, innerHeight: 900,
    MutationObserver: class { observe() {} disconnect() {} }, ResizeObserver: class { observe() {} disconnect() {} },
    getComputedStyle: (n) => { if (n?.className === "clean-ago-probe") out.reads++; return { getPropertyValue: () => "", fontStyle: "normal", fontWeight: "400", fontSize: "12px", fontFamily: "Geist" }; },
    matchMedia: (q) => ({ matches: false, addEventListener: (type, f) => { if (q === "(max-width: 760px)") changes.push(f); } }),   // the phone's query: the list's and the composer's listeners
    setInterval: (f, ms) => { if (ms === 20000) ticks.push(f); return 0; }, CSS: { escape: (x) => x },
  });
  const mod = await import(CLEAN + "?s=" + Math.random());
  await mod.default({
    addStyle() {}, addSlot() {}, addOptions() {}, addOrder() {}, option: (k) => k === "detail", el: (x) => node(x),
    t: (k) => k, snapshot: () => ({ sessions: [{ name: "hub", kind: "hub" }], directions: [] }), redraw() {}, locale: "en",
  });
  return out;
}

const probes = (p) => p.body.children.filter((c) => c.className === "clean-ago-probe").length;

test("the font of the probe is read at the first pass, not on every pass; a web font and the media query make it read again", async () => {
  const p = await scene();
  p.tick();
  const first = p.reads;
  assert.ok(first >= 1, "the first pass reads it");
  for (let i = 0; i < 5; i++) p.tick();
  assert.equal(p.reads, first, "five more passes read nothing");
  p.fonts.loadingdone();
  assert.equal(p.reads, first + 1, "a web font that arrived: read again, once");
  p.tick();
  assert.equal(p.reads, first + 1);
  p.media.change();
  assert.equal(p.reads, first + 2, "the media query changed: read again, once");
  p.tick();
  assert.equal(p.reads, first + 2);
});

test("a probe the page took out is made again, and a probe still in the page is not made twice", async () => {
  const p = await scene();
  p.tick(); p.tick();
  assert.equal(probes(p), 1, "one probe, however many passes");
  p.body.children.find((c) => c.className === "clean-ago-probe").remove();
  assert.equal(probes(p), 0);
  p.tick();
  assert.equal(probes(p), 1, "made again");
  assert.ok(p.reads >= 2, "and its font read again");
});

test("with the detailed list off, or the theme off, no probe is left in the page", async () => {
  const p = await scene();
  p.tick();
  assert.equal(probes(p), 1);
  p.cls.delete("th-clean-detail");
  p.tick();
  assert.equal(probes(p), 0, "the detailed list is off: the probe is gone");
  p.cls.add("th-clean-detail");
  const before = p.reads;
  p.tick();
  assert.equal(probes(p), 1, "back on: made again");
  assert.equal(p.reads, before + 1, "and read again: the old font may be another");
  p.cls.delete("th-clean");
  p.listeners["hub-theme"]();
  assert.equal(probes(p), 0, "the theme is off: the probe is gone");
});
