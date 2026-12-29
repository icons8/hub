// The sound of the microphone as the hub takes it (tape.js): PCM, 16 kHz, 16 bits, one channel, whatever the microphone gave.
import assert from "node:assert/strict";
import { test } from "node:test";
import { base64, pcm, squeeze } from "../../modules/web/bundled/dive/tape.js";

test("a piece of the sound is PCM of 16 kHz, one channel, 16 bits, whatever the microphone gave", () => {
  const quarter = Float32Array.from({ length: 12_000 }, (_, i) => Math.sin(i / 48_000 * 2 * Math.PI * 440) * 0.5);   // 250 ms at 48 kHz
  const bytes = pcm(quarter, 48_000), v = new DataView(bytes.buffer);
  assert.equal(bytes.length, 4000 * 2);
  let loud = 0;
  for (let i = 0; i < 4000; i++) loud = Math.max(loud, Math.abs(v.getInt16(i * 2, true)));
  assert.ok(loud > 0.45 * 0x7fff && loud <= 0.5 * 0x7fff, String(loud));   // the voice is as loud as it was
  assert.equal(pcm(Float32Array.from({ length: 11_025 }, () => 0.1), 44_100).length, 4000 * 2);   // another microphone: the same quarter
  // a sound too loud for 16 bits is its loudest, not folded over
  const over = new DataView(pcm(Float32Array.from([3, -3]), 16_000).buffer);
  assert.deepEqual([over.getInt16(0, true), over.getInt16(2, true)], [0x7fff, -0x7fff]);
  assert.equal(pcm(new Float32Array(0), 48_000).length, 0);   // the word that the voice is over goes with no sound in it
});
test("the bytes are written as text for the request", () => {
  const bytes = Uint8Array.from({ length: 300_000 }, (_, i) => i % 251);
  assert.deepEqual([...Buffer.from(base64(bytes), "base64")], [...bytes]);
});

test("the sound is squeezed four times, a piece told from the state the one before ended in, as the hub spreads it", () => {
  // (the two pieces below are what modules/voice/sound.py squeeze makes of the same samples: the page and the hub agree)
  const samples = Int16Array.from({ length: 400 }, (_, i) => Math.trunc(9000 * Math.sin(i / 7) * Math.sin(i / 90)));
  const bytes = (from, to) => new Uint8Array(samples.slice(from, to).buffer), state = { pred: 0, index: 0 };
  const one = squeeze(bytes(0, 200), state), after = { ...state }, two = squeeze(bytes(200, 400), state);
  assert.equal(one.length, 3 + 100);   // three bytes of the state, four bits a sample
  assert.equal(base64(one), "AAAAcHc2NDQzIoDazcy8zLqsqpoJMVRENDQ0MyQiAoDKzLy9vKy7u6uZKFJENDVDQzIjIgGYyr29vbu8rKqqmCBCRDQ0NCQzMhIBmNu8zbu8y7qrmgkQUzQ1NDQzMyQRgaja28vLyw==");
  assert.equal(base64(two), "L/s2uqurqQggNEVDQzMkIyIRgKnbvLy8rKurqpgAMjQ1NEMyIhIBmLnLy7qaiDFFREMzIxKQzN3by8u7rKuaCDJVNDU0QzMkIgGQur7Ny7vMqquqiRhDRERDQzNDIhIBmMrMzLvMug==");
  assert.deepEqual([(two[0] | (two[1] << 8)) << 16 >> 16, two[2]], [after.pred, after.index]);   // the second begins where the first ended
});
