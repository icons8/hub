// A frame counter for measuring how smooth the page feels on a device (a debug tool, off unless asked): a small plate in a corner says
// the frames per second now, the lowest rate in the last 5 seconds, and how many frames took longer than 20 ms in them. It is counted
// from requestAnimationFrame and performance.now(). Nothing loads or runs without the flag — main.js imports this file only when
// localStorage "hub.debug.fps" is "1" (the address ?fps=1 sets it, ?fps=0 clears it, so the app's window, which opens the page
// without a query, keeps it); without the flag there is no loop and no node.

export const SLOW_MS = 20, WINDOW_MS = 5000, SECOND_MS = 1000;

// The frames of the last WINDOW_MS in a ring of times (data-oriented: one typed array, no objects per frame). `push(t)` is a frame
// shown at t; `read(now)` gives { fps, min, slow }: fps — frames in the last second up to `now`, min — the lowest such count over
// the windows that end at a frame inside the last 5 s (the last 4 s of them have a full second behind), slow — gaps over SLOW_MS
export function frameStats(capacity = 2048) {
  const ts = new Float64Array(capacity);
  let head = 0, size = 0;   // the newest at (head - 1), `size` of them kept
  const at = (i) => ts[(head - size + i + capacity) % capacity];   // i-th oldest
  return {
    push(t) {
      ts[head] = t;
      head = (head + 1) % capacity;
      if (size < capacity) size++;
    },
    reset() { head = 0; size = 0; },
    read(now) {
      let first = 0;
      while (first < size && at(first) < now - WINDOW_MS) first++;
      if (first >= size) return { fps: 0, min: 0, slow: 0, frames: 0 };
      let fps = 0;
      for (let i = size - 1; i >= first && at(i) > now - SECOND_MS; i--) fps++;
      // the rate at every frame: how many frames stood in the second before it (two pointers over the ring)
      let min = fps, from = first, slow = 0;
      for (let i = first; i < size; i++) {
        if (i > first && at(i) - at(i - 1) > SLOW_MS) slow++;
        while (at(from) <= at(i) - SECOND_MS) from++;
        if (at(i) - SECOND_MS >= now - WINDOW_MS) min = Math.min(min, i - from + 1);
      }
      return { fps, min, slow, frames: size - first };
    },
  };
}

export const text = (r) => `${r.fps} fps · min ${r.min} · ${r.slow} > ${SLOW_MS} ms`;

// Starts the plate; returns the function that stops it and takes the plate away. `env` is for tests (a fake clock and loop)
export function startFps(env = {}) {
  const doc = env.document || document, now = env.now || (() => performance.now());
  const raf = env.raf || ((f) => requestAnimationFrame(f)), caf = env.caf || ((id) => cancelAnimationFrame(id));
  const stats = frameStats();
  const plate = doc.createElement("div");
  plate.id = "fps-meter";
  plate.setAttribute("aria-hidden", "true");
  plate.style.cssText = "position:fixed;z-index:2147483000;inset-block-start:calc(env(safe-area-inset-top, 0px) + 4px);inset-inline-end:4px;"
    + "padding:2px 6px;border-radius:6px;pointer-events:none;font:600 11px/1.4 ui-monospace,Menlo,monospace;font-variant-numeric:tabular-nums;"
    + "background:rgba(0,0,0,.72);color:#fff;white-space:nowrap";
  doc.body.append(plate);
  let id = 0, shown = "", last = 0, alive = true;
  const frame = (t) => {
    if (!alive) return;
    stats.push(t);
    if (t - last >= 500) {
      last = t;
      const s = text(stats.read(t));
      if (s !== shown) plate.textContent = shown = s;
    }
    id = raf(frame);
  };
  id = raf(frame);
  // a hidden page has no frames: the gap is not a slow frame, the count starts over when it is back
  const back = () => { if (!doc.hidden) { stats.reset(); last = now(); } };
  doc.addEventListener?.("visibilitychange", back);
  return () => { alive = false; caf(id); doc.removeEventListener?.("visibilitychange", back); plate.remove(); };
}
