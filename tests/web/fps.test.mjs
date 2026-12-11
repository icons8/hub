// The frame counter (js/fps.js): the numbers it shows, that it counts a stall and forgets old frames, and that nothing of it is on the
// page without the flag (main.js loads it only through a dynamic import behind localStorage "hub.debug.fps"). No clock of the machine
// and no browser: the frames are made up times, the plate stands on stub nodes.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { frameStats, startFps, text } from "../../modules/web/static/js/fps.js";

const feed = (stats, from, to, step) => { for (let t = from; t <= to; t += step) stats.push(t); };

test("a steady 60 per second reads 60, its lowest is 60 and no frame is slow", () => {
  const s = frameStats();
  feed(s, 0, 6000, 1000 / 60);
  const r = s.read(6000);
  assert.ok(r.fps >= 59 && r.fps <= 61, r.fps);
  assert.ok(r.min >= 58, r.min);
  assert.equal(r.slow, 0);
  assert.match(text(r), /^\d+ fps · min \d+ · 0 > 20 ms$/);
});

test("a stall inside the last 5 seconds lowers the minimum and counts as a slow frame", () => {
  const s = frameStats();
  feed(s, 0, 3000, 1000 / 60);
  feed(s, 3300, 6000, 1000 / 60);   // 300 ms with no frame at all
  const r = s.read(6000);
  assert.ok(r.min <= 50, `min ${r.min}`);
  assert.ok(r.fps >= 58, `now ${r.fps}`);   // the second behind "now" is clean again
  assert.equal(r.slow, 1);
});

test("frames older than 5 seconds are forgotten, and a silent page reads 0", () => {
  const s = frameStats();
  feed(s, 0, 2000, 1000 / 60);
  const old = s.read(2000);
  assert.ok(old.fps >= 59);
  const gone = s.read(9000);
  assert.deepEqual([gone.fps, gone.min, gone.slow, gone.frames], [0, 0, 0, 0]);
  const stalled = frameStats();
  feed(stalled, 0, 4000, 1000 / 60);
  assert.equal(stalled.read(5000).fps, 0, "no frame in the last second: 0 now");
});

test("a slow device: 30 per second is 30, every frame of 33 ms is slow", () => {
  const s = frameStats();
  feed(s, 0, 6000, 1000 / 30);
  const r = s.read(6000);
  assert.ok(r.fps >= 29 && r.fps <= 31, r.fps);
  assert.ok(r.slow > 100, r.slow);
});

test("the ring keeps working past its capacity", () => {
  const s = frameStats(64);
  feed(s, 0, 4000, 8);   // 500 frames into 64 places
  const r = s.read(4000);
  assert.equal(r.frames, 64);
  assert.ok(r.fps >= 63 && r.fps <= 65, r.fps);
});

const stubPage = () => {
  const nodes = [];
  const listeners = {};
  const doc = {
    hidden: false, body: { append: (n) => nodes.push(n) },
    createElement: () => ({ style: {}, attrs: {}, textContent: "", setAttribute(k, v) { this.attrs[k] = v; }, remove() { nodes.splice(nodes.indexOf(this), 1); } }),
    addEventListener: (type, f) => { listeners[type] = f; }, removeEventListener: (type) => { delete listeners[type]; },
  };
  let t = 0, pending = null, cancelled = 0;
  const env = { document: doc, now: () => t, raf: (f) => { pending = f; return 7; }, caf: () => { cancelled++; pending = null; } };
  const run = (frames, step) => { for (let i = 0; i < frames && pending; i++) { t += step; const f = pending; pending = null; f(t); } };
  return { env, nodes, listeners, doc, run, cancelled: () => cancelled, pending: () => pending };
};

test("the plate is made when the counter starts, says the numbers, and goes with the stop", () => {
  const p = stubPage();
  assert.equal(p.nodes.length, 0, "nothing on the page before the start");
  const stop = startFps(p.env);
  assert.equal(p.nodes.length, 1);
  assert.equal(p.nodes[0].attrs["aria-hidden"], "true");
  p.run(200, 1000 / 60);   // ~3.3 s of 60 per second
  assert.match(p.nodes[0].textContent, /^(59|60|61) fps · min \d+ · 0 > 20 ms$/);
  stop();
  assert.equal(p.nodes.length, 0);
  assert.equal(p.cancelled(), 1);
  assert.equal(p.pending(), null, "the loop is over");
});

test("a page that was hidden counts from scratch when it is back, its gap is not a slow frame", () => {
  const p = stubPage();
  startFps(p.env);
  p.run(120, 1000 / 60);
  p.doc.hidden = true;
  p.doc.hidden = false;
  p.listeners.visibilitychange();
  p.run(120, 1000 / 60);
  assert.match(p.nodes[0].textContent, / 0 > 20 ms$/);
});

test("main.js loads the counter only behind the flag and by a dynamic import: no code, loop or node without it", () => {
  const main = readFileSync(new URL("../../modules/web/static/js/main.js", import.meta.url), "utf8");
  assert.ok(!/^import .* from "\.\/fps\.js"/m.test(main), "a static import would load it for everyone");
  assert.match(main, /localStorage\.getItem\("hub\.debug\.fps"\) === "1"\) import\("\.\/fps\.js"\)/);
  assert.match(main, /location\.hash\.match\(\/\^#\\\/fps\\\/\(on\|off\)\$\/\)/, "the link that switches it");
  assert.equal([...main.matchAll(/import\(["']\.\/fps\.js["']\)/g)].length, 1);
});
