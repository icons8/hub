// The runs of the schedule's jobs over the days a calendar shows (GET /api/schedule/runs, core/schedspan.py). Asked for a new
// period and after the jobs changed (`of`), not at every snapshot. The runs that came stay on the screen while newer ones are on
// their way; a period inside one that has come (a day of the week just shown) is drawn from it at once. A failure waits a growing
// pause (backoff.js) and is asked again by itself; the page's kept first screen (S.fromCache) asks nothing.
import { S, render } from "./state.js";
import { failedOnce } from "./backoff.js";

const KEEP = 8, SLOW_MS = 300;   // periods kept; a faster answer needs no word "loading"
const periods = new Map();       // "from|to" -> {from, to, data, of, asking, failed, slow, fails, timer, nextAt}
let zone = "";
export const zoneNow = () => zone;   // the owner's time zone, "" — no answer yet
const redraw = () => { if (S.selected === ":schedule") render(); };

export function runsFor(from, to, of) {
  const key = `${from}|${to}`, p = periods.get(key) || { from, to, data: null, of: null, asking: false, failed: false, slow: false, fails: 0, timer: null, nextAt: 0 };
  periods.delete(key);
  periods.set(key, p);   // the last asked is the last to go
  for (const [k, old] of periods) if (periods.size > KEEP && old !== p) { clearTimeout(old.timer); periods.delete(k); }
  if (p.of !== of && !p.asking && !p.timer && !S.fromCache) ask(p, of);
  const wide = p.data ? null : [...periods.values()].findLast((x) => x.data && x.from <= from && x.to >= to);
  const data = p.data || wide?.data || null;
  return { data, whole: !!p.data, failed: !data && p.failed, slow: !data && p.slow,
    again: () => { clearTimeout(p.timer); Object.assign(p, { timer: null, failed: false, slow: true, fails: 0 }); render(); } };
}

function ask(p, of) {
  p.asking = true;
  const slow = setTimeout(() => { p.slow = true; if (!p.data) redraw(); }, SLOW_MS);
  fetch(`/api/schedule/runs?from=${p.from}&to=${p.to}`).then((r) => (r.ok ? r.json() : null)).catch(() => null).then((js) => {
    clearTimeout(slow);
    p.asking = p.slow = false;
    if (!Array.isArray(js?.jobs)) { p.failed = true; failedOnce(p, redraw); }
    else {
      if (js.tz !== zone) for (const x of periods.values()) Object.assign(x, { data: null, of: null });   // days of another zone
      Object.assign(p, { data: js, of, failed: false, fails: 0 });
      zone = js.tz || "";
    }
    redraw();
  });
}
