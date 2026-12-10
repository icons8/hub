// The "In background" chip in the phone app's one bar (Clean): there the status pill stands in the row under the name
// (.head-name > .head-sub), and clean.js headNote puts its chip after the pill. It looked for its chip only as a child of the
// header, so every sweep added one more (six in 42 s at 820 px) and a note that went away left them all. Browserless: clean.js
// loads on stub nodes, the sweep runs over a header of the app's shape.
import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import path from "node:path";

const CLEAN = pathToFileURL(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "clean.js")).href;

const node = (tag = "div", o = {}) => ({
  tag, dataset: {}, style: {}, attrs: {}, kids: [], textContent: "", hidden: false, parent: null,
  classList: { contains: () => false, toggle() {}, add() {}, remove() {} },
  querySelector: () => null, querySelectorAll: () => [], closest: () => null, matches: () => false,
  get firstElementChild() { return this.kids[0] || null; },
  get previousElementSibling() { return this.parent ? this.parent.kids[this.parent.kids.indexOf(this) - 1] || null : null; },
  setAttribute(k, v) { this.attrs[k] = String(v); }, removeAttribute(k) { delete this.attrs[k]; },
  append(...xs) { for (const x of xs) { if (x && typeof x === "object") x.parent = this; this.kids.push(x); } },
  prepend(...xs) { for (const x of xs) { if (x && typeof x === "object") x.parent = this; this.kids.unshift(x); } },
  after(...xs) {
    for (const x of xs) x.remove?.();
    const at = this.parent.kids.indexOf(this) + 1;
    for (const x of xs) x.parent = this.parent;
    this.parent.kids.splice(at, 0, ...xs);
  },
  remove() { if (this.parent) { this.parent.kids.splice(this.parent.kids.indexOf(this), 1); this.parent = null; } },
  addEventListener() {},
  ...o,
});

const isBg = (k) => /\bclean-bg\b/.test(k?.className || "");

async function scene() {
  const h2 = node("h2", { textContent: "a-session", title: "a-session" });
  const pill = node("span", { className: "pill", textContent: "idle" });
  const sub = node("div", { className: "head-sub" });
  sub.append(pill);
  const name = node("div", { className: "head-name" });
  name.append(h2, sub);
  const extras = [node("span", { className: "muted", textContent: "Becomes a mini-hub after the current task" })];
  const head = node("div", { className: "head" });
  head.append(node("button", { className: "btn back" }), name);
  head.querySelectorAll = (q) => (q === ":scope > .head-meta > :not(.dir-recap, .sep)" ? extras : []);
  head.querySelector = (q) => {
    for (const part of q.split(",").map((x) => x.trim())) {
      const found = {
        "h2": h2,
        ":scope > .clean-bg": head.kids.find(isBg),
        ":scope > .head-name > .head-sub > .clean-bg": sub.kids.find(isBg),
        ":scope > .pill": head.kids.find((k) => k.className === "pill"),
        ":scope > .head-name > .head-sub > .pill": sub.kids.find((k) => k.className === "pill"),
      }[part];
      if (found) return found;
    }
    return null;
  };
  const root = node("html", { classList: { contains: (c) => c === "th-clean" || c === "in-app", toggle() {}, add() {}, remove() {} } });
  const doc = {
    documentElement: root, body: node("body"), activeElement: null, readyState: "complete", head: node("head"),
    querySelector: (q) => (q === "main > .head" ? head : null), querySelectorAll: () => [],
    createElement: (x) => node(x), addEventListener() {}, getElementById: () => null,
  };
  const redraws = [];
  Object.assign(globalThis, {
    document: doc, localStorage: { getItem: () => null, setItem() {} },
    addEventListener: (type, fn) => { if (type === "hub-redraw") redraws.push(fn); }, removeEventListener() {},
    dispatchEvent() {}, KeyboardEvent: class { constructor(type, o) { Object.assign(this, { type }, o); } },
    requestAnimationFrame: (f) => f(), innerWidth: 820, innerHeight: 1180,
    MutationObserver: class { observe() {} disconnect() {} }, ResizeObserver: class { observe() {} disconnect() {} },
    getComputedStyle: () => ({ getPropertyValue: () => "", display: "block" }),
    matchMedia: () => ({ matches: false, addEventListener() {} }), setInterval: () => 0, CSS: { escape: (x) => x },
  });
  globalThis.window = globalThis;
  const el = (tag, cls, text) => node(tag, { className: cls || "", textContent: text || "" });
  const mod = await import(CLEAN + "?s=" + Math.random());
  await mod.default({ addStyle() {}, addSlot() {}, addOptions() {}, addOrder() {}, option: () => false, el, t: (k) => k, snapshot: () => ({}), redraw() {}, locale: "en" });
  const sweep = () => redraws.forEach((f) => f());
  const chips = () => [...head.kids, ...sub.kids].filter(isBg);
  return { sweep, chips, extras, pill };
}

test("in the app's row under the name the note's chip is one, whatever the number of sweeps", async () => {
  const s = await scene();
  s.sweep(); s.sweep(); s.sweep();
  const chips = s.chips();
  assert.equal(chips.length, 1, "one chip, not one per sweep");
  assert.equal(chips[0].previousElementSibling, s.pill, "the chip stands after the status");
  assert.equal(chips[0].firstElementChild.textContent, "Becomes a mini-hub after the current task");
});

test("a note that went away takes its chip from the row under the name", async () => {
  const s = await scene();
  s.sweep();
  assert.equal(s.chips().length, 1);
  s.extras.length = 0;
  s.sweep();
  assert.equal(s.chips().length, 0);
});
