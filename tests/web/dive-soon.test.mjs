// Acting ahead of the finished text (modules/web/bundled/dive/soon.js): once per phrase, whatever is said next.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createSoon } from "../../modules/web/bundled/dive/soon.js";
import { ending, without } from "../../modules/web/bundled/dive/phrases.js";

const wait = (ms) => new Promise((ok) => setTimeout(ok, ms));
function make(plans = true) {
  const log = [];
  let no = 0;
  const soon = createSoon({ quiet: () => 1000, read: (t) => (t.startsWith("next") ? { key: t, sure: true } : null), act: (g) => { log.push(g.key); return plans ? ++no : 0; },
    ask: (t) => { log.push(`? ${t}`); return ++no; }, drop: (n) => log.push(`- ${n}`), same: (a, b) => a === b.toLowerCase().replace(".", "") });
  return { soon, log };
}
test("a request done by its live words is known by its finished text after new words have begun", async () => {
  const { soon, log } = make();
  soon.live("next one"); await wait(150);
  soon.next(); soon.live("and"); await wait(60);
  const { at, ...did } = soon.final("Next one.").done;
  assert.ok(Math.abs(Date.now() - at) < 5000);
  assert.deepEqual(did, { key: "next one", no: 1, text: "next one" });
  assert.deepEqual(log, ["next one"]);
  assert.equal(soon.final("And.").done, null);
});
test("a request that has begun no plan has nothing to take back", async () => {
  const { soon } = make(false);
  soon.live("next one"); await wait(150);
  assert.equal(soon.final("something else").done.no, 0);
});
test("words sent to the model ahead and never finished are let go", async () => {
  const { soon, log } = make();
  soon.live("tell maps"); await wait(420);
  soon.reset();
  assert.deepEqual(log, ["? tell maps", "- 1"]);
});
test("the words of a search are cut as they were written", () => {
  assert.equal(ending("find shop-site.", 2), "shop-site");
  assert.equal(ending(without("Find the old tiles, please", 1), 2), "old tiles");
});
test("a mark at the end of the live words is no reason to ask the model again", async () => {
  const { soon, log } = make();
  soon.live("tell maps"); await wait(450);
  soon.live("tell maps."); await wait(450);
  assert.deepEqual(log, ["? tell maps"]);
});
test("two phrases that come back as one finished text are both done already", async () => {
  const { soon, log } = make();
  soon.live("next one"); await wait(150);
  soon.next(); soon.live("next two"); await wait(150);
  assert.equal(soon.final("Next one next two.".toLowerCase().replace(".", "")).done.key, "next two");
  assert.deepEqual(log, ["next one", "next two"]);
});
test("a request of a word or two waits for the end of the phrase: the live words lag behind the speech", async () => {
  const log = [], soon = () => createSoon({ quiet: () => 1000, read: (t) => (t.trim() === "next" ? { key: "next", sure: true, brief: true } : null), act: () => { log.push("next"); return 0; }, ask: () => 0, drop() {} });
  const a = soon(); a.live(" next"); await wait(300); a.live(" next on the agenda"); await wait(700);
  assert.deepEqual(log, []);
  const b = soon(); b.live(" next"); await wait(100); b.live(" next "); await wait(200);
  assert.deepEqual(log, ["next"]);
  const c = soon(); c.live(" next"); await wait(750);
  assert.deepEqual(log, ["next", "next"]);
});
