// The sound of the microphone as the hub takes it: PCM, one channel, 16 bits, 16000 samples a second. No DOM here.

// samples (Float32, `rate` a second) -> the bytes of the PCM, `to` samples a second
export function pcm(samples, rate, to = 16000) {
  const step = Math.max(1, rate / to), n = Math.floor(samples.length / step), out = new DataView(new ArrayBuffer(n * 2));
  for (let i = 0; i < n; i++) {
    // each sample is the mean of those it stands for: a plain skip would fold the high sounds over the voice
    const a = Math.floor(i * step), b = Math.max(a + 1, Math.floor((i + 1) * step));
    let sum = 0;
    for (let k = a; k < b; k++) sum += samples[k];
    out.setInt16(i * 2, Math.max(-1, Math.min(1, sum / (b - a))) * 0x7fff, true);
  }
  return new Uint8Array(out.buffer);
}

export function base64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

// The sound squeezed for the way to the hub: four bits a sample instead of sixteen (IMA ADPCM) - on a phone the stream of a
// talk is the phone's network. A piece begins with the state it is told from (the sample before it, two bytes, and the
// step, one), so the hub tells each by itself (modules/voice/sound.py spread): one that never came spoils no other.
const STEPS = [7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 25, 28, 31, 34, 37, 41, 45, 50, 55, 60, 66, 73, 80, 88, 97, 107, 118, 130, 143, 157, 173,
  190, 209, 230, 253, 279, 307, 337, 371, 408, 449, 494, 544, 598, 658, 724, 796, 876, 963, 1060, 1166, 1282, 1411, 1552, 1707, 1878, 2066,
  2272, 2499, 2749, 3024, 3327, 3660, 4026, 4428, 4871, 5358, 5894, 6484, 7132, 7845, 8630, 9493, 10442, 11487, 12635, 13899, 15289, 16818,
  18500, 20350, 22385, 24623, 27086, 29794, 32767];
const TURNS = [-1, -1, -1, -1, 2, 4, 6, 8];

// bytes - PCM, 16 bits; state - { pred, index } the piece before ended in, moved on -> the squeezed bytes
export function squeeze(bytes, state) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength), n = bytes.byteLength >> 1, out = new Uint8Array(3 + ((n + 1) >> 1));
  let { pred, index } = state;
  out[0] = pred & 255; out[1] = (pred >> 8) & 255; out[2] = index;
  for (let i = 0; i < n; i++) {
    const step = STEPS[index];
    let diff = view.getInt16(i * 2, true) - pred, code = 0, d = step >> 3;
    if (diff < 0) { code = 8; diff = -diff; }
    if (diff >= step) { code |= 4; diff -= step; d += step; }
    if (diff >= step >> 1) { code |= 2; diff -= step >> 1; d += step >> 1; }
    if (diff >= step >> 2) { code |= 1; d += step >> 2; }
    pred = Math.max(-32768, Math.min(32767, code & 8 ? pred - d : pred + d));
    index = Math.max(0, Math.min(88, index + TURNS[code & 7]));
    out[3 + (i >> 1)] |= i & 1 ? code << 4 : code;
  }
  state.pred = pred; state.index = index;
  return out;
}
