// Which speech goes on with the words before it, and how the pieces of a request are put together (join.js).
import assert from "node:assert/strict";
import { test } from "node:test";
import { breaks, createJoin, glue } from "../../modules/web/bundled/dive/join.js";

const make = () => createJoin({ unfinished: (t) => t.endsWith(" for"), alone: (t) => t === "yes", denies: (t) => t.startsWith("no") });
const begins = (more, last) => {
  const j = make();
  if (last) j.heard({ text: last });
  return j.begins({ gap: 2000, due: false, done: false, open: () => false, ...more });
};

test("a speech soon after the last sound goes on with it, later only while nothing has been done", () => {
  assert.deepEqual([begins({ gap: 1000, due: true, done: true }), begins({ due: true }), begins({ due: true, done: true }), begins({ gap: 4000, due: true })], [true, true, false, false]);
  assert.deepEqual([begins({ gap: 1000 }, "a"), begins({}, "a"), begins({ open: () => true }, "a"), begins({ gap: 4000, open: () => true }, "a")], [true, false, true, false]);
  assert.deepEqual([begins({ gap: 1000 }, "yes"), begins({ gap: 1000 })], [false, false]);   // a word on its own; nothing before it
});
test("a phrase broken off waits for its end, however long", () => {
  const j = make();
  assert.ok(j.text("open it for", false).broken);
  assert.ok(j.waits && j.begins({ gap: 2400, due: false, done: false }));
  const { text, pieces, pause } = j.text("maps", false);
  assert.deepEqual({ text, pieces, pause }, { text: "open it for maps", pieces: 2, pause: 2400 });
});
test("three pieces are one request, and the longest pause is told", () => {
  const j = make();
  for (const [gap, piece] of [[900, "a"], [1200, "b"]]) { j.begins({ gap, due: true }); assert.ok(j.text(piece, true).hold); }
  const { text, pieces, pause } = j.text("c", false);
  assert.deepEqual({ text, pieces, pause }, { text: "a b c", pieces: 3, pause: 1200 });
});
test("no after a pause calls off what was said before it", () => {
  const j = make();
  j.begins({ gap: 900, due: true }); j.text("a", true);
  const got = j.text("no b", false);
  assert.deepEqual([got.text, got.dropped, j.waits], ["no b", true, false]);
});
test("a noise leaves the phrase before it to be gone on with", () => {
  const j = make();
  j.heard({ text: "a" });
  assert.ok(j.begins({ gap: 1000, open: () => false }));
  j.noise();
  assert.ok(j.begins({ gap: 1400, open: () => false }));
});
test("the pieces keep the words as they were said", () => {
  assert.deepEqual([glue("open it for.", "Maps.", true), glue("one. ", " two")], ["open it for Maps.", "one. two"]);
  assert.deepEqual([breaks("open it for", ["for"]), breaks("before", ["for"]), breaks("\u5730\u56f3\u3092", ["\u3092"])], [true, false, true]);
});
test("a command after the pause lets the words before it go first; a long dictation goes piece by piece", () => {
  const j = make();
  j.begins({ gap: 900, due: true }); j.text("a", true);
  const got = j.text("yes", false);
  assert.deepEqual([got.text, got.first.text, got.dropped], ["yes", "a", true]);
  j.begins({ gap: 900, due: true }); j.text("a".repeat(1000), true);
  const long = j.text("b".repeat(1000), false);
  assert.deepEqual([long.text.length, long.first.text.length, long.pieces], [1000, 1000, 1]);
});
