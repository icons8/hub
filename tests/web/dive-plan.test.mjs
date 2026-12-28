// The runner of the page's steps (modules/web/bundled/dive/plan.js): a stop closes everything said before it at once, the
// outcome of each step is done, not done or unknown, "undo" names what cannot come back, "go on" never sends.
import test from "node:test";
import assert from "node:assert/strict";
import { createRunner } from "../../modules/web/bundled/dive/plan.js";

const tick = () => new Promise((r) => setImmediate(r));
const settle = async () => { for (let i = 0; i < 12; i++) await tick(); };
// a step that waits for its own go-ahead: open() lets it finish
function gate() { let open; const wait = new Promise((r) => { open = r; }); return { wait, open }; }

function bench() {
  const world = { log: [], open: "maps", text: "" }, seen = [];
  const runner = createRunner({ approach: async (s) => { if (s.slow) await s.slow.wait; }, changed: (st) => seen.push(st.mode) });
  const step = (id, over = {}) => ({ id, run: () => { world.log.push(id); }, check: () => world.log.includes(id), undo: () => { world.log.push("-" + id); return "undone"; }, ...over });
  return { world, seen, runner, step };
}
const results = (r) => r.state().results.map((x) => `${x.id}:${x.result}`).join(" ");

test("a plan runs its steps in order and ends as done", async () => {
  const { world, runner, step } = bench();
  runner.start([step("open"), step("write")]);
  assert.equal(runner.state().mode, "acting");
  await settle();
  assert.deepEqual(world.log, ["open", "write"]);
  assert.equal(runner.state().mode, "done");
  assert.equal(results(runner), "open:done write:done");
});

test("a stop while the pointer is on its way: the step never runs, the state changes in the same call", async () => {
  const { world, runner, step } = bench(), way = gate();
  runner.start([step("open"), step("write", { slow: way })]);
  await settle();
  runner.stop();
  assert.equal(runner.state().mode, "stopped");
  assert.equal(results(runner), "open:done write:not");
  way.open(); await settle();
  assert.deepEqual(world.log, ["open"]);
});

test("a stop closes the queue too, and a plan started later is not touched by it", async () => {
  const { world, runner, step } = bench(), way = gate();
  runner.start([step("a", { slow: way })]);
  runner.start([step("b")]);
  runner.stop();
  way.open(); await settle();
  assert.deepEqual(world.log, []);
  runner.start([step("c")]);
  await settle();
  assert.deepEqual(world.log, ["c"]);
  assert.equal(runner.state().mode, "done");
});

test("a second request waits for the first plan to end", async () => {
  const { world, runner, step } = bench(), way = gate();
  runner.start([step("a", { slow: way })]);
  runner.start([step("b")]);
  await settle();
  assert.deepEqual(world.log, []);
  way.open(); await settle();
  assert.deepEqual(world.log, ["a", "b"]);
});

test("a step stopped halfway is unknown until the page can tell, then the truth replaces it", async () => {
  const { runner, step } = bench(), net = gate();
  let arrived = null;
  runner.start([step("send", { run: () => net.wait, check: () => arrived })]);
  await settle();
  runner.stop();
  assert.equal(results(runner), "send:unknown");
  arrived = true; net.open(); await settle();
  assert.equal(runner.state().mode, "stopped");
  assert.equal(results(runner), "send:done");
});

test("a late answer of a stopped plan does not overwrite the state of the next one", async () => {
  const { runner, step } = bench(), net = gate();
  runner.start([step("send", { run: () => net.wait, check: () => null })]);
  await settle(); runner.stop();
  runner.start([step("open")]); await settle();
  net.open(); await settle();
  assert.equal(results(runner), "open:done");
});

test("frozen: no step starts; released it goes on, stopped it does not", async () => {
  for (const end of ["thaw", "stop"]) {
    const { world, runner, step } = bench(), way = gate();
    runner.start([step("a", { slow: way }), step("b")]);
    runner.freeze();
    assert.equal(runner.state().mode, "frozen");
    way.open(); await settle();
    assert.deepEqual(world.log, []);
    runner[end](); await settle();
    assert.deepEqual(world.log, end === "thaw" ? ["a", "b"] : []);
    assert.equal(runner.state().mode, end === "thaw" ? "done" : "stopped");
  }
});

test("words during a send take the right to send away: thawed, it is not sent", async () => {
  const { world, runner, step } = bench(), ring = gate();
  runner.start([step("write"), step("send", { send: true, slow: ring })]);
  await settle();
  runner.freeze();
  assert.equal(runner.state().mode, "frozen");   // a sound only holds it
  assert.equal(runner.words(), true);
  assert.equal(runner.state().mode, "stopped");   // in the same call as the first word
  runner.thaw(); ring.open(); await settle();
  assert.deepEqual(world.log, ["write"]);
  assert.equal(runner.state().mode, "stopped");
  assert.equal(results(runner), "write:done send:not");
});

test("a sound with no words in it holds a send, and its time to be stopped begins anew", async () => {
  // a cough took the answer away for good: nothing went, and it did not go on by itself
  const { world, runner } = bench();
  let rings = 0, open;
  const runner2 = createRunner({ approach: async (s) => { if (s.send) { rings += 1; await new Promise((r) => { open = r; }); } } });
  runner2.start([{ id: "send", send: true, run: () => { world.log.push("send"); }, check: () => world.log.includes("send") }]);
  await settle();
  runner2.freeze(); open(); await settle();
  assert.deepEqual([runner2.state().mode, rings, world.log.length], ["frozen", 1, 0]);
  runner2.thaw(); await settle();
  assert.deepEqual([runner2.state().mode, rings, world.log.length], ["acting", 2, 0]);   // counted anew, not sent under the sound
  open(); await settle();
  assert.deepEqual([runner2.state().mode, world.log], ["done", ["send"]]);
  assert.equal(runner.state().mode, "idle");
});

test("words earlier in the plan: its send waits for a new word of the person", async () => {
  const { world, runner, step } = bench(), way = gate();
  runner.start([step("write", { slow: way }), step("send", { send: true })]);
  runner.freeze(); runner.words(); runner.thaw(); way.open(); await settle();
  assert.deepEqual(world.log, ["write"]);
  assert.equal(runner.state().why, "send");
});

test("the page is not what the plan was made for: the step does not run", async () => {
  const { world, runner, step } = bench();
  runner.start([step("open"), step("write", { guard: () => false }), step("more")]);
  await settle();
  assert.deepEqual(world.log, ["open"]);
  assert.equal(runner.state().mode, "stopped");
  assert.equal(runner.state().why, "changed");
  assert.equal(results(runner), "open:done write:not more:not");
});

test("a step that throws is not taken for done", async () => {
  const { runner, step } = bench();
  runner.start([step("open", { run: () => { throw new Error("no"); }, check: () => false }), step("write")]);
  await settle();
  assert.equal(runner.state().mode, "stopped");
  assert.equal(runner.state().why, "failed");
  assert.equal(results(runner), "open:not write:not");
});

test("undo takes the last plan back from its end and names what cannot come back", async () => {
  const { world, runner, step } = bench();
  runner.start([step("open"), step("write", { undo: () => "kept" }), step("send", { undo: undefined })]);
  await settle();
  assert.deepEqual(runner.undo(), { undone: ["open"], kept: ["write"], cannot: ["send"] });
  assert.deepEqual(world.log, ["open", "write", "send", "-open"]);
  assert.equal(runner.undo(), null);   // the same plan is not taken back twice
});

test("undo after a stop takes back only what was done", async () => {
  const { runner, step } = bench(), way = gate();
  runner.start([step("open"), step("write", { slow: way })]);
  await settle(); runner.stop();
  assert.deepEqual(runner.undo(), { undone: ["open"], kept: [], cannot: [] });
});

test("go on: the first step not done, never a send", async () => {
  const { world, runner, step } = bench(), way = gate();
  runner.start([step("open"), step("write", { slow: way }), step("send", { send: true })]);
  await settle(); runner.stop(); way.open(); await settle();
  assert.equal(runner.resume(), "going");
  await settle();
  assert.deepEqual(world.log, ["open", "write"]);
  assert.equal(runner.state().mode, "stopped");
  assert.equal(results(runner), "open:done write:done send:not");
  assert.equal(runner.resume(), "nothing");
});

test("go on stands while a step is still unknown, and goes when the page can tell", async () => {
  const { world, runner, step } = bench(), net = gate();
  let arrived = null;
  runner.start([step("save", { run: () => net.wait, check: () => arrived }), step("next")]);
  await settle(); runner.stop(); net.open(); await settle();
  assert.equal(runner.resume(), "unknown");
  arrived = true;
  assert.equal(runner.resume(), "going");
  await settle();
  assert.deepEqual(world.log, ["next"]);
});

test("nothing was running: a stop says so and does not invent results", () => {
  const { runner } = bench();
  assert.equal(runner.stop(), false);
  assert.equal(runner.state().mode, "idle");
});
