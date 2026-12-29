// Errands of voice control on the plate (kept.js): a change of one is told by itself, once, and one thing is one line.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createKept } from "../../modules/web/bundled/dive/kept.js";

function hub(...rows) {
  const h = { now: 1000, rows, awaited: new Set(), working: new Set(), marked: [], told: [], keys: [], other: new Set(), down: 0 };
  h.kept = createKept({ rows: () => h.rows, awaited: (n) => h.awaited.has(n), working: (n) => h.working.has(n), now: () => h.now,
    // the core's answer: no answer at all while the network is down; another page has said first that it told of this change
    mark: async (id, rev) => { if (h.down > 0) { h.down -= 1; return "failed"; } h.marked.push(`${id}:${rev}`); return h.other.has(id) ? "already" : "ok"; },
    tell: (x, keys) => { h.told.push(x); h.keys.push(keys); } });
  // a look; the word it brought stands on the plate at once, unless the test keeps it from there
  h.looks = async (away = false, stands = true) => { h.now += 1000; const n = h.keys.length; await h.kept.look(away); if (stands) for (const k of h.keys.slice(n)) await h.kept.shown(k); };
  return h;
}
const row = (id, state, more = {}) => ({ id, to: "maps", state, rev: 1, shown: 0, text: "rebuild the south", ...more });

test("an errand that is done is told of once, and one nobody has anything new about is not", async () => {
  const h = hub(row("e1", "done", { result: "the south is rebuilt" }), row("e2", "open", { rev: 0 }));
  await h.looks(); await h.looks();
  assert.deepEqual([h.told.map((x) => x.one?.id), h.marked], [["e1"], ["e1:1"]]);
  h.rows[0] = row("e1", "open", { rev: 2, shown: 1 });   // "no, it is not done": open again is no news
  await h.looks();
  h.rows[0] = row("e1", "dropped", { rev: 3, shown: 1, result: "no access" });
  await h.looks();
  assert.deepEqual(h.told.map((x) => [x.one.id, x.one.state]), [["e1", "done"], ["e1", "dropped"]]);
});

test("the core is told that the news was shown only when it has stood on the plate", async () => {
  // it was told so before the word came up: the voice turned off in between, and the news was lost for good
  const h = hub(row("e1", "done"));
  await h.looks(false, false);
  assert.deepEqual([h.told.length, h.marked], [1, []]);
  h.kept.lost(h.keys[0]);   // the voice went off before the plate said it
  await h.looks(true);
  assert.deepEqual([h.told.length, h.told[1].away, h.marked], [2, true, ["e1:1"]]);
});

test("one failure of the network when the core is told does not keep the news silent: it is said again", async () => {
  const h = hub(row("e1", "done"));
  h.down = 1;
  await h.looks();
  assert.deepEqual([h.told.length, h.marked], [1, []]);   // told to the person; the core has not heard
  await h.looks();
  assert.deepEqual([h.told.length, h.marked], [1, ["e1:1"]]);   // ... and hears at the next look, with no second word on the plate
});

test("the answer to the very words of an errand, shown by the window or told by the plate, is the same news as that errand done", async () => {
  // "maps answered: the south is rebuilt" and "done: rebuild the south" stood one after the other about one thing
  const h = hub(row("e7", "done"));
  h.awaited.add("maps"); h.working.add("maps");   // the turn on the words goes on: its answer is still to be shown
  await h.looks(); await h.looks(); await h.looks(); await h.looks();
  assert.deepEqual([h.told, h.marked], [[], []]);
  h.working.delete("maps");
  await h.kept.told("maps", { messages: ["m7"] });   // the window has told of the answer to the message the errand began with
  h.awaited.delete("maps");
  await h.looks(); await h.looks(); await h.looks();
  assert.deepEqual([h.told, h.marked], [[], ["e7:1"]]);   // taken as told, for every tab
});

test("an errand not done, and another errand closed in the same turn, are told of by themselves", async () => {
  // the session answered something else in the turn where it gave this one up: "not done" was taken for told and never said
  const h = hub(row("e7", "dropped", { result: "no access" }), row("e3", "done", { result: "the north is counted" }));
  h.awaited.add("maps"); h.working.add("maps");
  await h.looks();
  assert.deepEqual(h.told.map((x) => x.one?.id), ["e7"]);   // "not done" waits for no answer of the window
  h.working.delete("maps");
  await h.kept.told("maps", { messages: ["m9"] });   // the answer is to other words
  h.awaited.delete("maps");
  await h.looks();
  assert.deepEqual(h.told.map((x) => x.one?.id), ["e7", "e3"]);
});

test("a card the plate has told of is the same news as \"it waits for you\"; with no word of the window the errand is told of after a moment", async () => {
  const h = hub(row("e1", "waiting", { card: "q7" }));
  h.awaited.add("maps");
  await h.looks();
  assert.deepEqual(h.told, []);
  await h.kept.told("maps", { card: true });
  await h.looks(); await h.looks(); await h.looks();
  assert.deepEqual([h.told, h.marked], [[], ["e1:1"]]);
  const g = hub(row("e2", "waiting", { card: "q8" }));
  g.awaited.add("maps");
  await g.looks(); await g.looks(); await g.looks(); await g.looks();
  assert.deepEqual(g.told.map((x) => x.one.id), ["e2"]);
  // one that has stalled is nobody's answer: told of at once
  const s = hub(row("e3", "stalled"));
  s.awaited.add("maps"); s.working.add("maps");
  await s.looks();
  assert.deepEqual(s.told.map((x) => x.one.id), ["e3"]);
});

test("several at once are one line with their count; what the person called off themselves is no news", async () => {
  const h = hub(row("e1", "done"), row("e2", "done"), row("e3", "dropped"), row("e4", "dropped", { how: "cancelled" }));
  await h.looks(); await h.looks();
  assert.deepEqual(h.told, [{ many: { done: 2, dropped: 1 }, away: false }]);
  assert.deepEqual(h.marked.sort(), ["e1:1", "e2:1", "e3:1", "e4:1"]);
});

test("the voice was off: what has changed meanwhile is one line when it is turned on, a single change too", async () => {
  const h = hub(row("e1", "done"), row("e2", "waiting"));
  h.awaited.add("maps");   // nothing is waited with when it has just been turned on
  await h.looks(true);
  assert.deepEqual(h.told, [{ many: { done: 1, waiting: 1 }, away: true }]);
  const g = hub(row("e1", "stalled"));
  await g.looks(true);
  assert.deepEqual(g.told, [{ many: { stalled: 1 }, away: true }]);
  await g.looks(true);
  assert.equal(g.told.length, 1);
});
