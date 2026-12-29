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
