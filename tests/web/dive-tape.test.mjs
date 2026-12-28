// The sound of the microphone as it is kept, and a phrase cut out of it for the hub's recognition (tape.js).
import assert from "node:assert/strict";
import { test } from "node:test";
import { base64, createTape, wav } from "../../modules/web/bundled/dive/tape.js";

// pieces of 100 ms at 1000 samples a second; every sample is the ms it was taken at
function taped(seconds, keep) {
  const tape = createTape(1000, keep);
  for (let end = 100; end <= seconds * 1000; end += 100) tape.push(Float32Array.from({ length: 100 }, (_, i) => end - 100 + i), end);
  return tape;
}
test("a phrase is cut out with the moment before its first sound and the moment after its last", () => {
  const got = taped(3).cut(1250, 1820);
  assert.equal(got.length, 570);
  assert.deepEqual([got[0], got.at(-1)], [1250, 1819]);
});
test("a phrase that began before the tape did, or ends after it, is what there is of it", () => {
  assert.deepEqual([taped(1).cut(-400, 300).length, taped(1).cut(900, 1500).length, taped(1).cut(2000, 3000).length], [300, 100, 0]);
});
test("only the last minutes are kept", () => {
  const got = taped(10, 2).cut(0, 10_000);
  assert.ok(got.length >= 2000 && got.length <= 2100, String(got.length));
  assert.equal(got.at(-1), 9999);
});
test("the file is a WAV of 16 kHz, one channel, 16 bits, whatever the microphone gave", () => {
  const second = Float32Array.from({ length: 48_000 }, (_, i) => Math.sin(i / 48_000 * 2 * Math.PI * 440) * 0.5);
  const file = wav(second, 48_000), v = new DataView(file.buffer);
  const tag = (at) => String.fromCharCode(...file.subarray(at, at + 4));
  assert.deepEqual([tag(0), tag(8), tag(12), tag(36)], ["RIFF", "WAVE", "fmt ", "data"]);
  assert.deepEqual([v.getUint16(20, true), v.getUint16(22, true), v.getUint32(24, true), v.getUint32(28, true), v.getUint16(34, true)], [1, 1, 16_000, 32_000, 16]);
  assert.deepEqual([v.getUint32(40, true), file.length, v.getUint32(4, true)], [32_000, 44 + 32_000, 36 + 32_000]);
  let loud = 0;
  for (let i = 0; i < 16_000; i++) loud = Math.max(loud, Math.abs(v.getInt16(44 + i * 2, true)));
  assert.ok(loud > 0.45 * 0x7fff && loud <= 0.5 * 0x7fff, String(loud));   // the voice is as loud as it was
  // a sound too loud for the file is its loudest, not folded over
  assert.equal(new DataView(wav(Float32Array.from([3, -3]), 16_000).buffer).getInt16(44, true), 0x7fff);
  assert.equal(new DataView(wav(Float32Array.from([3, -3]), 16_000).buffer).getInt16(46, true), -0x7fff);
});
test("a long phrase is written as text for the request without running out of arguments", () => {
  const bytes = Uint8Array.from({ length: 300_000 }, (_, i) => i % 251);
  assert.deepEqual([...Buffer.from(base64(bytes), "base64")], [...bytes]);
});
