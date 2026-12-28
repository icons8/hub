// The sound of the microphone as the hub takes it (tape.js): PCM, 16 kHz, 16 bits, one channel, whatever the microphone gave.
import assert from "node:assert/strict";
import { test } from "node:test";
import { base64, pcm } from "../../modules/web/bundled/dive/tape.js";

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
