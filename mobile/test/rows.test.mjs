// The hub rows' gestures (rows.mjs) played on fake elements: a finger's events in the order a WebView sends them.
import assert from "node:assert/strict";
import { afterEach, beforeEach, mock, test } from "node:test";

import { PRESS, REVEAL } from "../shell/gesture.mjs";
import { rowGestures } from "../shell/rows.mjs";

// an element with what rows.mjs touches: listeners, dataset, classes, inline style
class Fake {
  constructor() {
    this.on = {};
    this.dataset = {};
    this.isConnected = true;
    const cls = new Set();
    this.classList = { add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c) };
    const props = {};
    this.style = { transform: "", setProperty: (k, v) => { props[k] = v; }, removeProperty: (k) => { delete props[k]; } };
  }
  addEventListener(type, f) { (this.on[type] ||= []).push(f); }
  setPointerCapture() {}
  fire(type, e = {}) {
    for (const f of this.on[type] || []) f({ type, button: 0, pointerId: 1, timeStamp: Date.now(), preventDefault() {}, ...e });
  }
}

// the list as app.js draws it: a row per hub; render() draws them anew (new elements, the old ones leave the page)
function list(platform) {
  const did = [];
  const ui = { selected: "" };
  const hubs = [{ id: "a" }, { id: "b" }];
  const rows = rowGestures({
    platform,
    open: (hub) => did.push(`open ${hub.id}`),
    askRemove: (hub) => did.push(`ask ${hub.id}`),
    choose: (hub) => { ui.selected = ui.selected === hub.id ? "" : hub.id; did.push(`choose ${hub.id}`); render(); },
    selecting: () => !!ui.selected,
  });
  const row = {};
  function render() {
    for (const r of Object.values(row)) r.li.isConnected = r.face.isConnected = false;
    for (const hub of hubs) {
      const li = new Fake();
      const face = new Fake();
      li.clientWidth = 358;
      li.querySelector = () => face;
      rows.wire(li, face, hub);
      row[hub.id] = { li, face };
    }
  }
  render();
  return { did, ui, row, rows, render };
}

// a tap: down, up, and the click the WebView sends after them
function tap(face, x = 200, y = 30) {
  face.fire("pointerdown", { clientX: x, clientY: y });
  face.fire("pointerup", { clientX: x, clientY: y });
  face.fire("click");
}

// a swipe to the left by dx, in steps of 16 ms; no click after it (iOS sends none after a moved touch)
function swipeLeft(face, dx = 120, x = 300, y = 30) {
  face.fire("pointerdown", { clientX: x, clientY: y });
  for (let i = 1; i <= 6; i++) {
    mock.timers.tick(16);
    face.fire("pointermove", { clientX: x - (dx * i) / 6, clientY: y });
  }
  face.fire("pointerup", { clientX: x - dx, clientY: y });
}

beforeEach(() => mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1_000_000 }));
afterEach(() => mock.timers.reset());

test("iOS: a tap on a row opens its hub", () => {
  const l = list("ios");
  tap(l.row.a.face);
  assert.deepEqual(l.did, ["open a"]);
});

test("iOS: a swipe to the left shows \"Remove\" and opens nothing", () => {
  const l = list("ios");
  swipeLeft(l.row.a.face);
  assert.ok(l.row.a.li.classList.contains("open"));
  assert.equal(l.row.a.face.style.transform, `translateX(${-REVEAL}px)`);
  assert.deepEqual(l.did, []);
});

test("Android: a long press selects the row", () => {
  const l = list("android");
  l.row.a.face.fire("pointerdown", { clientX: 200, clientY: 30 });
  mock.timers.tick(PRESS);
  assert.equal(l.ui.selected, "a");
});
