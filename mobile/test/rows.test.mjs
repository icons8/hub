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
function list(platform, dir = "ltr") {
  const did = [];
  const ui = { selected: "" };
  const hubs = [{ id: "a" }, { id: "b" }];
  const rows = rowGestures({
    platform,
    rtl: () => dir === "rtl",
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

test("iOS, right to left: a swipe to the right shows \"Remove\" at the left edge, a swipe to the left does not, a flick back closes", () => {
  const l = list("ios", "rtl");
  swipeLeft(l.row.a.face, -120, 60);   // to the right: the line's end is on the left
  assert.ok(l.row.a.li.classList.contains("open"), "open");
  assert.equal(l.row.a.face.style.transform, `translateX(${REVEAL}px)`, "the row slides right, the button shows on the left");
  assert.deepEqual(l.did, []);
  // a flick to the left (back toward the line's start) closes it
  const face = l.row.a.face;
  face.fire("pointerdown", { clientX: 200, clientY: 30 });
  for (let i = 1; i <= 4; i++) { mock.timers.tick(16); face.fire("pointermove", { clientX: 200 - 25 * i, clientY: 30 }); }
  face.fire("pointerup", { clientX: 100, clientY: 30 });
  assert.equal(l.row.a.li.classList.contains("open"), false, "closed");
  // a swipe to the left never shows it right to left
  swipeLeft(l.row.b.face, 120);
  assert.equal(l.row.b.li.classList.contains("open"), false);
  assert.equal(l.row.b.face.style.transform, "");
  // a full swipe to the right asks at once
  swipeLeft(l.row.b.face, -250, 40);
  assert.deepEqual(l.did, ["ask b"]);
});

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

// a touch that turns into the list's scroll: down, a move along y, and the WebView takes it (no up, no click)
function scroll(face, x = 200, y = 30) {
  face.fire("pointerdown", { clientX: x, clientY: y });
  mock.timers.tick(16);
  face.fire("pointermove", { clientX: x, clientY: y + 40 });
  face.fire("pointercancel", { clientX: x, clientY: y + 40 });
}

test("iOS: a scroll that began on a row while another was open does not eat the next tap on it", () => {
  const l = list("ios");
  swipeLeft(l.row.a.face);
  scroll(l.row.b.face);   // closes a; iOS sends no click after it
  assert.ok(!l.row.a.li.classList.contains("open"));
  mock.timers.tick(300);
  tap(l.row.b.face);
  assert.deepEqual(l.did, ["open b"]);
});

test("iOS: a swipe let go back closed does not eat the next tap on the row", () => {
  const l = list("ios");
  swipeLeft(l.row.a.face, 30);   // not far enough: back closed, and no click after the moved touch
  assert.ok(!l.row.a.li.classList.contains("open"));
  mock.timers.tick(300);
  tap(l.row.a.face);
  assert.deepEqual(l.did, ["open a"]);
});

test("iOS: the click a swipe's own touch ends with still opens nothing", () => {
  const l = list("ios");
  swipeLeft(l.row.a.face);
  l.row.a.face.fire("click");
  assert.deepEqual(l.did, []);
});

test("iOS: after the list is drawn anew (a card came, back from \"By address\") the first tap is not spent", () => {
  for (const on of ["a", "b"]) {
    const l = list("ios");
    swipeLeft(l.row.a.face);
    l.render();   // the open row leaves the page with the rest
    mock.timers.tick(300);
    tap(l.row[on].face);
    assert.deepEqual(l.did, [`open ${on}`], on);
  }
});

test("Android: the selection a long press made stays when the finger lets go (the list was drawn anew under it)", () => {
  for (const hold of [700, 2500]) {
    const l = list("android");
    const old = l.row.a.face;
    old.fire("pointerdown", { clientX: 200, clientY: 30 });
    mock.timers.tick(hold);
    old.fire("pointerup", { clientX: 200, clientY: 30 });
    l.row.a.face.fire("click");   // the click lands on the row drawn anew
    assert.equal(l.ui.selected, "a", `held ${hold} ms`);
  }
});

test("Android: while selecting, a tap on another row moves the selection, a tap on the selected one ends it", () => {
  const l = list("android");
  l.row.a.face.fire("pointerdown", { clientX: 200, clientY: 30 });
  mock.timers.tick(PRESS);
  l.row.a.face.fire("pointerup", { clientX: 200, clientY: 30 });
  l.row.a.face.fire("click");
  mock.timers.tick(1500);
  tap(l.row.b.face);
  assert.equal(l.ui.selected, "b");
  mock.timers.tick(300);
  tap(l.row.b.face);
  assert.equal(l.ui.selected, "");
});

test("iOS: a quick flick to the right closes an open row", () => {
  const l = list("ios");
  swipeLeft(l.row.a.face);
  const face = l.row.a.face;
  face.fire("pointerdown", { clientX: 200, clientY: 30 });
  for (const x of [210, 220, 230]) { mock.timers.tick(16); face.fire("pointermove", { clientX: x, clientY: 30 }); }
  face.fire("pointerup", { clientX: 230, clientY: 30 });
  assert.ok(!l.row.a.li.classList.contains("open"));
  assert.equal(face.style.transform, "");
});

test("Android: after a selection, a click with no touch of its own (Enter, TalkBack) is not swallowed", () => {
  const l = list("android");
  l.row.a.face.fire("contextmenu");   // the system's long press, a right click or Shift+F10
  assert.equal(l.ui.selected, "a");
  l.row.b.face.fire("click");         // TalkBack activates another row, or Enter on it
  assert.equal(l.ui.selected, "b", "the selection moves to the second row");
  mock.timers.tick(300);
  l.row.b.face.fire("click");
  assert.equal(l.ui.selected, "", "a click on the selected row ends the selection");
});

test("iOS: a finger's tremble as it lets go (5 px back in 8 ms) does not close the row a swipe opened", () => {
  const l = list("ios");
  const face = l.row.a.face;
  face.fire("pointerdown", { clientX: 300, clientY: 30 });
  for (let i = 1; i <= 6; i++) { mock.timers.tick(16); face.fire("pointermove", { clientX: 300 - 20 * i, clientY: 30 }); }
  mock.timers.tick(8);
  face.fire("pointermove", { clientX: 185, clientY: 30 });
  face.fire("pointerup", { clientX: 185, clientY: 30 });
  assert.ok(l.row.a.li.classList.contains("open"));
});

test("iOS: a flick to the right after a pause closes the row (the pause is not part of the speed)", () => {
  for (const pause of [120, 300]) {
    const l = list("ios");
    const face = l.row.a.face;
    face.fire("pointerdown", { clientX: 300, clientY: 30 });
    for (let i = 1; i <= 6; i++) { mock.timers.tick(16); face.fire("pointermove", { clientX: 300 - (250 * i) / 6, clientY: 30 }); }
    mock.timers.tick(pause);
    for (let i = 1; i <= 5; i++) { mock.timers.tick(12); face.fire("pointermove", { clientX: 50 + 20 * i, clientY: 30 }); }
    face.fire("pointerup", { clientX: 150, clientY: 30 });
    assert.ok(!l.row.a.li.classList.contains("open"), `paused ${pause} ms`);
    assert.deepEqual(l.did, [], `paused ${pause} ms: nothing asked`);
  }
});
