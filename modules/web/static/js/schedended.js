// The schedule's finished jobs. The snapshot carries only the newest of them and `schedule_ended` — how many there are
// (core/snapcut.py); while it has fewer, the schedule screen asks for the whole list (/api/schedule/ended). The list is
// asked again when the snapshot's finished jobs change — their count or which they are: a job that finishes while a
// week-old one is cleaned up keeps the count. Nothing is asked from the app's kept first screen (S.fromCache: the hub may
// not answer); a failure (the hub's reader busy, no network) waits a growing pause (backoff.js), not the next redraw.
import { S, render } from "./state.js";
import { failedOnce } from "./backoff.js";

export const LIVE = ["active", "paused", "expired"];
// list: the last list that came; of: the snapshot's finished jobs it came for; asking: those of the request under way
const w = { list: null, of: "", asking: "", fails: 0, timer: null, nextAt: 0 };

// the snapshot's jobs with the finished ones it leaves out; its own rows win by id
export function withEnded(snap) {
  const want = S.snap.schedule_ended || 0;
  const ended = snap.filter((j) => !LIVE.includes(j.state));
  if (want <= ended.length) { w.list = null; w.of = ""; return snap; }   // the snapshot has them all
  const of = want + "|" + ended.map((j) => `${j.id}@${j.since}`).join(",");
  if (of !== w.of && !w.asking && !w.timer && !S.fromCache) ask(of);
  if (!w.list) return snap;
  const ids = new Set(snap.map((j) => j.id));
  return snap.concat(w.list.filter((j) => !ids.has(j.id) && !LIVE.includes(j.state)));
}

function ask(of) {
  w.asking = of;
  fetch("/api/schedule/ended").then((r) => (r.ok ? r.json() : null)).catch(() => null).then((js) => {
    w.asking = "";
    if (!Array.isArray(js)) return failedOnce(w, render);
    Object.assign(w, { list: js, of, fails: 0 });
    render();
  });
}
