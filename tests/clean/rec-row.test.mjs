// The voice recording row of the composer card: «+», ✕, «Done», the wave, the time and the record button. On a 320 phone (and a
// larger text size) they did not fit, and the record button — the one that sends — was drawn past the card's edge: off the screen
// to the right, to x = 1 in a right-to-left page. fit.js now gives way by the real width (REC_STEPS): «Done» keeps its check mark,
// then the wave goes, then «Done»; ✕, the time and the record button always stay.
// No browser: fitRec runs on stub nodes laid out like the grid of clean.css, their widths follow the classes on .dock-inner; the
// rules of clean.css are read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const DIR = path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean");
const { fitRec, REC_STEPS } = await import(pathToFileURL(path.join(DIR, "fit.js")).href);
const css = fs.readFileSync(path.join(DIR, "clean.css"), "utf8");

// The row as clean.css lays it out: an empty 1fr column, then ✕ (with room for «+» before it), «Done», the wave, the time and the
// record button, 8 apart, packed to the line end; what does not fit sticks out past the end (a grid of auto columns does).
// Widths as measured in WebKit at 320 with the largest text size: ✕ 80 with «+»'s room, «Done» 89, its mark alone 36, wave 54,
// time 32, record 36. rtl mirrors the x axis.
function row({ bar = 272, done = 89, time = 32, rtl = false } = {}) {
  const cls = new Set();
  const d = { classList: { toggle: (c, on) => (on ? cls.add(c) : cls.delete(c)), contains: (c) => cls.has(c) }, dataset: {} };
  const items = {
    cancel: () => 80,
    done: () => (cls.has("clean-rec-nodone") ? 0 : cls.has("clean-rec-done-short") ? 36 : done),
    wave: () => (cls.has("clean-rec-nowave") ? 0 : 54),
    time: () => time,
    stop: () => 36,
  };
  const X0 = 24;   // the bar's start
  const place = () => {   // x of each item along the line: the 1fr column takes what is left, never less than 0
    const shown = Object.entries(items).filter(([, w]) => w() > 0);
    const need = shown.reduce((a, [, w]) => a + w(), 0) + 8 * shown.length;   // 8 after the empty 1fr column and between each
    let x = X0 + Math.max(0, bar - need) + 8;
    const at = {};
    for (const [k, w] of shown) { at[k] = [x, x + w()]; x += w() + 8; }
    return at;
  };
  const box = (l, r) => (rtl ? { left: 320 - r, right: 320 - l } : { left: l, right: r });
  const node = (k) => ({ k, getClientRects: () => (items[k]() > 0 ? [1] : []), getBoundingClientRect: () => { const a = place()[k]; return box(a[0], a[1]); } });
  const strip = { getClientRects: () => [], children: ["cancel", "done", "wave", "time"].map(node) };
  const bar_ = { children: [strip, node("stop")], getBoundingClientRect: () => box(X0, X0 + bar), querySelector: () => strip };
  globalThis.getComputedStyle = () => ({ direction: rtl ? "rtl" : "ltr" });
  return { d, card: {}, bar: bar_, cls, place, run: () => fitRec(d, {}, bar_) };
}

test("a row with room keeps everything as it is", () => {
  const r = row({ bar: 400 });
  assert.equal(r.run(), 0);
  assert.equal(r.cls.size, 0);
  assert.equal(r.d.dataset.fit, "rec0");
});

test("320 with the largest text size: «Done» is its mark and the wave goes; the record button ends inside the row", () => {
  for (const rtl of [false, true]) {
    const r = row({ rtl });
    assert.equal(r.run(), 2, rtl ? "rtl" : "ltr");
    assert.deepEqual([...r.cls].sort(), ["clean-rec-done-short", "clean-rec-nowave"]);
    assert.ok(r.place().stop[1] <= 24 + 272, "the record button ends inside the row");
  }
});

test("each next step only when the previous one still sticks out; the less room, the more steps", () => {
  const steps = [];
  for (let bar = 420; bar >= 120; bar -= 2) steps.push(row({ bar }).run());
  assert.deepEqual(steps, [...steps].sort((a, b) => a - b));
  assert.deepEqual([...new Set(steps)], [0, 1, 2, 3]);
  assert.equal(row({ bar: 80 + 89 + 54 + 32 + 36 + 40 }).run(), 0, "exactly the room it needs — no step");
  assert.equal(row({ bar: 80 + 89 + 54 + 32 + 36 + 40 - 2 }).run(), 1);
});

test("a longer time (an hour-long recording) or a longer «Done» in another language takes the next step by itself", () => {
  assert.equal(row({ bar: 300 }).run(), 1);
  assert.equal(row({ bar: 300, time: 56 }).run(), 2);
  assert.equal(row({ bar: 340 }).run(), 0);
  assert.equal(row({ bar: 340, done: 140 }).run(), 1);
});

test("the steps are cumulative, each has a rule in clean.css, and none of them hides ✕, the time or the record button", () => {
  for (let i = 1; i < REC_STEPS.length; i++) assert.deepEqual(REC_STEPS[i].slice(0, REC_STEPS[i - 1].length), REC_STEPS[i - 1]);
  for (const n of ["done-short", "nowave", "nodone"]) assert.match(css, new RegExp(`\\.dock-inner\\.clean-rec-${n} \\.composer\\.rec`), n);
  const sels = css.split("\n").filter((l) => l.includes(".clean-rec-") && l.includes("{")).map((l) => l.slice(0, l.indexOf("{")));
  assert.ok(sels.length >= 3);
  for (const sel of sels) assert.doesNotMatch(sel, /rec-cancel|\.t\b|\.btn\.round/, sel.trim());
  assert.match(css, /\.clean-rec-done-short \.composer\.rec \.recstrip > \.rec-done \{[^}]*font-size: 0;/, "the words stay the button's name");
});
