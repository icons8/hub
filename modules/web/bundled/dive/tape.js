// The sound of the microphone as it comes, the last minutes of it, and a phrase cut out of it for the hub's recognition: from a
// moment before its first sound (the first syllable is not lost) to a moment after its last. No DOM here.

// rate — samples a second; keep — seconds kept
export function createTape(rate, keep = 150) {
  let pieces = [], held = 0;   // { at — ms when its last sample came, data: Float32Array }
  return {
    rate,
    push(data, at) {
      pieces.push({ at, data }); held += data.length;
      while (pieces.length > 1 && held - pieces[0].data.length > keep * rate) held -= pieces.shift().data.length;
    },
    // the samples between two moments (ms, the clock push() was given)
    cut(from, to) {
      const out = [];
      let n = 0;
      for (const p of pieces) {
        const start = p.at - p.data.length / rate * 1000;
        if (p.at <= from || start >= to) continue;
        const a = Math.max(0, Math.round((from - start) / 1000 * rate)), b = Math.min(p.data.length, Math.round((to - start) / 1000 * rate));
        if (b > a) { out.push(p.data.subarray(a, b)); n += b - a; }
      }
      const all = new Float32Array(n);
      let at = 0;
      for (const x of out) { all.set(x, at); at += x.length; }
      return all;
    },
  };
}

// a WAV file of the samples, one channel, 16 bits, `to` samples a second: what the recognition takes as it is
export function wav(samples, rate, to = 16000) {
  const step = Math.max(1, rate / to), n = Math.floor(samples.length / step), out = new DataView(new ArrayBuffer(44 + n * 2));
  const text = (at, s) => { for (let i = 0; i < s.length; i++) out.setUint8(at + i, s.charCodeAt(i)); };
  const hz = Math.round(rate / step);
  text(0, "RIFF"); out.setUint32(4, 36 + n * 2, true); text(8, "WAVEfmt "); out.setUint32(16, 16, true); out.setUint16(20, 1, true); out.setUint16(22, 1, true);
  out.setUint32(24, hz, true); out.setUint32(28, hz * 2, true); out.setUint16(32, 2, true); out.setUint16(34, 16, true); text(36, "data"); out.setUint32(40, n * 2, true);
  for (let i = 0; i < n; i++) {
    // each sample of the file is the mean of those it stands for: a plain skip would fold the high sounds over the voice
    const a = Math.floor(i * step), b = Math.max(a + 1, Math.floor((i + 1) * step));
    let sum = 0;
    for (let k = a; k < b; k++) sum += samples[k];
    out.setInt16(44 + i * 2, Math.max(-1, Math.min(1, sum / (b - a))) * 0x7fff, true);
  }
  return new Uint8Array(out.buffer);
}

export function base64(bytes) {
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(s);
}
