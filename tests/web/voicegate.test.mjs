// When somebody speaks, by the loudness (voicegate.js).
import assert from "node:assert/strict";
import { test } from "node:test";
import { createGate } from "../../modules/web/static/js/voicegate.js";

// a voice: words of 300 ms with gaps of 90 ms over the noise of the room
const word = (ms) => (ms % 390 < 300 ? 0.08 + 0.04 * Math.sin(ms / 40) : 0);
function hear(level, seconds) {
  const said = [], gate = createGate((on, ms) => said.push([on, now, ms]));
  let now = 0;
  for (; now < seconds * 1000; now += 30) gate.take(level(now), now);
  return said;
}
test("a voice in a quiet room begins and ends", () => {
  const said = hear((ms) => 0.002 + (ms > 1000 && ms < 3000 ? word(ms) : 0), 6);
  assert.deepEqual(said.map(([on]) => on), [true, false]);
  assert.ok(said[1][2] > 1800 && said[1][2] < 2100, JSON.stringify(said));   // how long the voice was, without the silence after it
  assert.ok(said[0][1] < 1200 && said[1][1] > 3500 && said[1][1] < 4000, JSON.stringify(said));
});
test("steady noise is no speech without an end, and a voice over it begins and ends", () => {
  const room = (ms) => 0.03 + 0.004 * Math.sin(ms / 70), said = hear((ms) => Math.hypot(room(ms), ms > 8000 && ms < 10_000 ? word(ms) * 2 : 0), 14);
  assert.ok(said[1]?.[0] === false && said[1][1] < 5000, `the noise is taken for speech: ${JSON.stringify(said)}`);
  assert.deepEqual(said.slice(2).map(([on]) => on), [true, false]);
  assert.ok(said[2][1] > 8000 && said[3][1] < 11_500, JSON.stringify(said));
});
test("a cup put down is a short sound; in a loud room the voice is not trusted with a send", () => {
  const [, [, , ms]] = hear((ms) => (ms > 1000 && ms < 1070 ? 0.2 : 0.002), 3);
  assert.ok(ms < 200, String(ms));
  const noisy = (level) => { const g = createGate(() => {}); for (let at = 0; at < 5000; at += 30) g.take(level, at); return g.noisy(); };
  assert.deepEqual([0.002, 0.008, 0.04].map(noisy), [false, false, true]);
});
test("a long speech is one speech", () => {
  assert.deepEqual(hear((ms) => 0.004 + (ms > 500 && ms < 20_000 ? word(ms) : 0), 23).map(([on]) => on), [true, false]);
});
