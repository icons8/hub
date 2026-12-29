// Errands of voice control on the plate (kept.js): a change of one is told by itself, once, and one thing is one line.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createKept } from "../../modules/web/bundled/dive/kept.js";

function hub(...rows) {
  const h = { now: 1000, rows, awaited: new Set(), working: new Set(), marked: [], told: [], other: new Set() };
  h.kept = createKept({ rows: () => h.rows, awaited: (n) => h.awaited.has(n), working: (n) => h.working.has(n), now: () => h.now,
    // the core's answer: another page said first that it tells of this change
    mark: async (id, rev) => { h.marked.push(`${id}:${rev}`); return !h.other.has(id); }, tell: (x) => h.told.push(x) });
  h.looks = async (away = false) => { h.now += 1000; await h.kept.look(away); };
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

test("another tab told of it first: this one keeps quiet", async () => {
  const h = hub(row("e1", "done"));
  h.other.add("e1");
  await h.looks(); await h.looks();
  assert.deepEqual([h.told, h.marked], [[], ["e1:1"]]);
});

test("the answer the window shows or the plate tells of is the same news: the errand is not told of again", async () => {
  // "maps answered: the south is rebuilt" and "done: rebuild the south" stood one after the other about one thing
  const h = hub(row("e1", "done"));
  h.awaited.add("maps"); h.working.add("maps");   // the turn on the words goes on: its answer is still to be shown
  await h.looks(); await h.looks(); await h.looks(); await h.looks();
  assert.deepEqual([h.told, h.marked], [[], []]);
  h.working.delete("maps");
  h.kept.told("maps");   // the window has told of the answer
  h.awaited.delete("maps");
  await h.looks(); await h.looks(); await h.looks();
  assert.deepEqual([h.told, h.marked], [[], ["e1:1"]]);   // taken as told, for every tab
});

test("the window waits for the session but tells nothing of this change: the errand is told of after a moment", async () => {
  const h = hub(row("e1", "waiting", { card: "q7" }));
  h.awaited.add("maps");
  await h.looks();
  assert.deepEqual(h.told, []);
  await h.looks(); await h.looks(); await h.looks();
  assert.deepEqual(h.told.map((x) => x.one.id), ["e1"]);
  // one that has stalled is nobody's answer: told of at once
  const g = hub(row("e2", "stalled"));
  g.awaited.add("maps"); g.working.add("maps");
  await g.looks();
  assert.deepEqual(g.told.map((x) => x.one.id), ["e2"]);
});

test("several at once are one line with their count; what the person called off themselves is no news", async () => {
  const h = hub(row("e1", "done"), row("e2", "done"), row("e3", "dropped"), row("e4", "dropped", { how: "cancelled" }));
  await h.looks(); await h.looks();
  assert.deepEqual(h.told, [{ many: { done: 2, dropped: 1 }, away: false }]);
  assert.deepEqual(h.marked.sort(), ["e1:1", "e2:1", "e3:1", "e4:1"]);
});

test("an errand that stands otherwise by the time the core has answered is not told of as it was", async () => {
  // "maps does not answer" came up under the plate a moment after the person had given that errand to the hub in the list
  const h = hub(row("e1", "stalled"));
  const told = h.kept.look();
  h.rows[0] = row("e1", "open", { to: "hub" });   // given to the hub meanwhile
  await told;
  assert.deepEqual([h.told, h.marked], [[], ["e1:1"]]);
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
