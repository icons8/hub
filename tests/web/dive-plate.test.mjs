// What the plate of voice control says and what goes into the bubble by it (modules/web/bundled/dive/plate.js).
import test from "node:test";
import assert from "node:assert/strict";
import { createSteady, face } from "../../modules/web/bundled/dive/plate.js";

const t = (k) => ({ "web.dive.listening": "Listening", "web.dive.deciding": "Deciding" })[k];
const note = { mode: "answer", line: "The north is cut", more: "" };
const act = { mode: "acting", word: "Acting", line: "Opening maps", sign: "stop", more: "", act: true };
const says = (x) => { const f = face(t, { own: null, note: null, missed: null, voice: false, thinking: false, held: !!x.note, ...x }); return [f.text, f.sign, f.note?.line || "", !!f.act]; };

test("an answer stands in the bubble, whatever the plate says", () => {
  assert.deepEqual(says({ note }), ["Listening", "wave", "The north is cut", false]);
  assert.deepEqual(says({ note, voice: true }), ["Listening", "wave", "The north is cut", false]);
  assert.deepEqual(says({ note, thinking: true }), ["Deciding", "dots", "The north is cut", false]);
});
test("while the hub acts and somebody speaks, the way to stop stays", () => {
  assert.deepEqual(says({ own: act }), ["Opening maps", "stop", "", true]);
  assert.deepEqual(says({ own: act, voice: true }), ["Listening", "stop", "", true]);
});
test("what a stop has left undone is told by the bubble", () => {
  const own = { mode: "stopped", word: "Stopped", line: "Stopped", more: "Nothing has changed", sign: "wave" };
  assert.deepEqual(says({ own }), ["Stopped", "wave", "Nothing has changed", false]);
  assert.deepEqual(says({ own: { ...own, line: "The page has changed", more: "" } }), ["Stopped", "wave", "The page has changed", false]);
});
test("why nothing was done stands beside an answer, with its press", () => {
  const f = face(t, { note, missed: { line: "Not for me", more: "", press: () => {}, label: "Do it" }, held: true });
  assert.deepEqual([f.note.line, f.note.more, f.note.label], ["The north is cut", "Not for me", "Do it"]);
});

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const state = (text, mode = "listening", more = {}) => ({ text, sign: mode === "thinking" ? "dots" : "wave", mode, note: null, act: false, ...more });
test("a state that lasts less than the one before it must stand is not shown", async () => {
  const out = [], s = createSteady((v) => out.at(-1) === v.text || out.push(v.text), { hold: 60, think: 60 });
  s.show(state("Listening")); s.show(state("Opening maps", "acting")); await wait(10); s.show(state("Opened maps", "answer")); await wait(120);
  assert.deepEqual(out, ["Listening", "Opened maps"]);
});
test("a short pause does not say Deciding, a longer one does; the bubble does not wait", async () => {
  const out = [], notes = [], s = createSteady((v) => { if (out.at(-1) !== v.text) out.push(v.text); notes.push(v.note); }, { hold: 0, think: 80 });
  s.show(state("Listening")); await wait(5); s.show(state("Deciding", "thinking")); await wait(20); s.show(state("Deciding", "thinking")); await wait(20); s.show(state("Listening")); await wait(100);
  assert.deepEqual(out, ["Listening"]);
  s.show(state("Deciding", "thinking", { note })); assert.equal(notes.at(-1), note);
  await wait(120);
  assert.deepEqual(out, ["Listening", "Deciding"]);
});
