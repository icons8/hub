// What is about to leave by voice stands on the plate first (modules/web/bundled/dive/hold.js): how its time runs, by a clock
// of the test's own. It goes once, never under a sound, and never while nobody listens.
import test, { mock } from "node:test";
import assert from "node:assert/strict";
import { createHold, waiting } from "../../modules/web/bundled/dive/hold.js";
import { again, holds } from "../../modules/web/bundled/dive/phrases.js";

function bench(t, over = {}) {
  mock.timers.enable({ apis: ["setInterval"] });
  t.after(() => mock.timers.reset());
  const w = { at: 0, quiet: true, behind: 0, sent: [], closed: [], gone: () => Promise.resolve() };
  const hold = createHold({ go: (it) => { w.sent.push(it.name); return w.gone(it); }, ready: () => w.quiet, heard: () => w.at - w.behind, changed() {}, over: (it) => w.closed.includes(it.name), dropped: (it) => w.sent.push(`not ${it.name}`), now: () => w.at, ...over });
  const pass = async (ms) => { for (let i = 0; i < ms; i += 50) { w.at += 50; mock.timers.tick(50); await null; await null; await null; } };
  return { w, hold, pass };
}

test("five seconds, and it goes, once", async (t) => {
  const { w, hold, pass } = bench(t);
  hold.add({ name: "a" });
  await pass(4900); assert.deepEqual(w.sent, []);
  await pass(400); assert.deepEqual(w.sent, ["a"]);
  await pass(9000); assert.deepEqual(w.sent, ["a"]);
  assert.equal(hold.busy(), false);
});
test("a sound stops the time and it goes on; at its end two seconds are left to say no once more", async (t) => {
  const { w, hold, pass } = bench(t);
  hold.add({ name: "a" });
  await pass(1000); w.quiet = false; await pass(8000); assert.deepEqual(w.sent, []);
  w.quiet = true; await pass(3500); assert.deepEqual(w.sent, []);
  w.quiet = false; hold.look(); w.quiet = true;
  await pass(1800); assert.deepEqual(w.sent, []);
  await pass(600); assert.deepEqual(w.sent, ["a"]);
});
test("words begin it anew; a sound that was not made out leaves it to a press", async (t) => {
  const { w, hold, pass } = bench(t);
  hold.add({ name: "a" });
  await pass(4500); hold.words(); await pass(4800); assert.deepEqual(w.sent, []);
  hold.ask(); await pass(60_000); assert.deepEqual(w.sent, []);
  assert.equal(hold.send(true), true); await pass(50); assert.deepEqual(w.sent, ["a"]);
});
test("while nobody listens the time stands: another tab, a microphone that has stopped", async (t) => {
  const { w, hold, pass } = bench(t);
  hold.add({ name: "a" });
  await pass(2000);
  const at = w.at; Object.defineProperty(w, "behind", { get: () => w.at - at, configurable: true });
  await pass(60_000); assert.deepEqual(w.sent, []);
  Object.defineProperty(w, "behind", { value: 0 });
  await pass(4000); assert.deepEqual(w.sent, ["a"]);
});
test("the end of the time is heard out before it goes", async (t) => {
  const { w, hold, pass } = bench(t);
  w.behind = 300;   // the sound comes a third of a second late: what was said in the last moment is not known yet
  hold.add({ name: "a" });
  await pass(5100); assert.deepEqual(w.sent, []);
  w.quiet = false; await pass(2000); assert.deepEqual(w.sent, []);
});
test("one at a time, in their order; the next one's time begins when the one before it has gone, and a press meant for that one is not its", async (t) => {
  const { w, hold, pass } = bench(t);
  let done; w.gone = (it) => (it.name === "a" ? new Promise((ok) => { done = ok; }) : Promise.resolve());
  hold.add({ name: "a" }); hold.add({ name: "b" });
  await pass(400); hold.send(true); hold.send(true);
  await pass(9000); assert.deepEqual(w.sent, ["a"]);   // its request is on the way
  assert.equal(hold.send(true), false); assert.equal(hold.take(), null);
  done(); await pass(50); hold.send(true); await pass(200); assert.deepEqual(w.sent, ["a"]);
  await pass(5000); assert.deepEqual(w.sent, ["a", "b"]);
});
test("kept back it never goes, a request that breaks off leaves the next one its turn", async (t) => {
  const { w, hold, pass } = bench(t);
  w.gone = () => Promise.reject(new Error("no way"));
  hold.add({ name: "a" }); hold.add({ name: "b" }); hold.add({ name: "c" });
  assert.equal(hold.take().name, "a");
  await pass(12_000); assert.deepEqual(w.sent, ["b", "c"]);
});
test("what has nowhere to go any more is dropped and told of", async (t) => {
  const { w, hold, pass } = bench(t);
  hold.add({ name: "a" }); await pass(1000); w.closed.push("a"); await pass(6000);
  assert.deepEqual(w.sent, ["not a"]);
});
test("another answer to the same card takes the place of the one that waits", async (t) => {
  const { w, hold, pass } = bench(t), a = { name: "a" };
  hold.add(a); await pass(3000); hold.add({ name: "b" }, a);
  await pass(4000); assert.deepEqual(w.sent, []);
  await pass(1500); assert.deepEqual(w.sent, ["b"]);
});
test("words put to it after a sound that was not made out wait for a press too", async (t) => {
  const { w, hold, pass } = bench(t), a = { name: "a" };
  hold.add(a); hold.grown(a, true); await pass(20_000); assert.deepEqual(w.sent, []);
  hold.grown(a); await pass(5400); assert.deepEqual(w.sent, ["a"]);
});
test("the model is told what waits, that it has not been sent, and what its lines do to it", () => {
  const [pass, answer, field] = waiting([{ kind: "pass", to: "maps", text: "count the north" }, { kind: "answer", card: "q7", name: "billing", text: "Site", asks: true }, { kind: "send", name: "design", text: "wait" }]);
  assert.match(pass, /^NOT SENT YET, the words for maps.*"undo" keeps it back; "pass maps" adds to its end.*"count the north"$/);
  assert.match(answer, /q7 of billing: it waits for their word, "send" lets it go.*"answer q7" takes its place.*"Site"$/);
  assert.match(field, /the field of design.*"wait"$/);
  // the server keeps 300 characters of a line: what to do is told whole, of the words their beginning
  const [long] = waiting([{ kind: "pass", to: "the-session-of-the-northern-maps", errand: "e1234", text: "count the stations ".repeat(90) }]);
  assert.ok(long.length <= 300 && long.includes("then the whole anew") && long.endsWith("\u2026\""), long);
});
test("the same thing said again in other words is told from another one", () => {
  const first = "Let the northern stations be counted by default for the map";
  assert.equal(again("Count the northern stations for the map as a rule", first), true);
  assert.equal(again("Send the letter about the northern refunds to the bank", first), false);
  assert.equal(again("yes, build it now", "Build it"), true);   // of a few words the very words
  assert.equal(again("build the south", "Build it"), false);
  // alike but for a name or a number: two requests
  assert.equal(again("and send the letter about the refunds to Peter", "Send the letter about the refunds to Anna"), false);
  assert.equal(again("rebuild the southern tiles of table 2", "rebuild the southern tiles of table 1"), false);
  const anna = "\u0391\u03bd\u03bd\u03b1", petros = "\u03a0\u03ad\u03c4\u03c1\u03bf\u03c2";   // ... in any script
  assert.equal(again(`letter about the northern refunds goes to ${petros}`, `letter about the northern refunds goes to ${anna}`), false);
  assert.equal(again(`\u03c3\u03c4\u03b5\u03af\u03bb\u03b5 \u03b3\u03c1\u03ac\u03bc\u03bc\u03b1 \u03c3\u03ae\u03bc\u03b5\u03c1\u03b1 \u03b3\u03b9\u03b1 ${petros}`, `\u03c3\u03c4\u03b5\u03af\u03bb\u03b5 \u03b3\u03c1\u03ac\u03bc\u03bc\u03b1 \u03c3\u03ae\u03bc\u03b5\u03c1\u03b1 \u03b3\u03b9\u03b1 ${anna}`), false);
  assert.equal(holds("close ticket 10235", "close ticket 10234"), false);
  assert.equal(holds("\u8acb\u7d71\u8a08\u5317\u90e8\u8eca\u7ad9\u6578\u91cf", "\u7d71\u8a08\u5317\u90e8\u8eca\u7ad9"), true);
  // nothing of the one before is lost when this one takes its place
  assert.equal(holds("Listen, count all the stations of the north", "count the stations of the north"), true);
  for (const other of ["count the stations of the south", "count the stations of the north 2"]) assert.equal(holds("Listen, count all the stations of the north", other), false);
});
