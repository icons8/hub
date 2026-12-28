// The runner of the page's steps: what the hub does on the page by a request, one step after another, and what the person
// is told about it. No DOM here: a step brings its own hands (js/pageacts.js), the pointer comes in as `approach`.
//
// A step: { id, run(), check() → true | false | null, guard?() → boolean, undo?() → "undone" | "kept", send? }
//   run     does it; may return a promise
//   check   asks the page whether it is done; null — cannot tell yet
//   guard   asked right before run: is the page still what the plan was made for
//   undo    takes it back; "kept" — the person has changed it since, it stays theirs. No undo — it cannot come back
//   send    leaves the page for good: words said by the person take the right to do it away (a sound alone only holds it),
//           "go on" never does it
//
// A stop closes every plan asked for before it, in the same call: whatever answers later belongs to a closed number.

const DONE = "done", NOT = "not", UNKNOWN = "unknown";
const resultOf = (step) => {
  let v;
  try { v = step.check(); } catch { v = null; }
  return v === true ? DONE : v === false ? NOT : UNKNOWN;
};

export function createRunner({ approach = async () => {}, changed = () => {} } = {}) {
  let last = 0;          // the number of the newest plan
  let closed = 0;        // plans up to this number are closed
  let plan = null;       // the plan on the screen: { no, steps, results, at, began }
  let mode = "idle";     // idle | acting | frozen | stopped | done
  let why = "";          // stopped by: "asked", "changed", "failed", "send"
  let queue = [];
  let release = null;    // lets a frozen plan go on

  const state = () => ({ mode, why, no: plan?.no || 0, step: mode === "acting" || mode === "frozen" ? plan.steps[plan.at] : null,
    results: plan ? plan.steps.map((s, i) => ({ id: s.id, step: s, result: plan.results[i] })) : [], waiting: queue.length });
  const set = (next, reason = "") => { mode = next; why = reason; changed(state()); };
  const live = (p) => p === plan && p.no > closed;

  function halt(p, reason) {
    closed = Math.max(closed, p.no);
    queue = [];
    release?.(); release = null;
    set("stopped", reason);
  }

  // the frozen time is over, or the plan is closed; a send that heard words has lost its right
  async function thawed(p, step) {
    while (live(p) && mode === "frozen") await new Promise((ok) => { release = ok; });
    if (!live(p)) return false;
    if (step.send && p.heard) { halt(p, "send"); return false; }
    return true;
  }

  async function one(p, i) {
    const step = p.steps[i];
    p.at = i;
    changed(state());
    // a sound while a send can still be stopped only holds it (a cough, a door): no words came of it — its time to be
    // stopped begins anew
    do { p.paused = false; await approach(step); if (!await thawed(p, step)) return false; } while (step.send && p.paused);
    if (step.guard && !step.guard()) { halt(p, "changed"); return false; }
    p.began = true;
    try { await step.run(); } catch { p.threw = true; }
    p.began = false;
    p.results[i] = resultOf(step);
    if (!live(p)) { if (p === plan) changed(state()); return false; }   // stopped meanwhile: only the truth about this step
    if (p.results[i] === DONE) return true;
    halt(p, "failed");
    return false;
  }

  async function go(p) {
    for (let i = 0; i < p.steps.length; i++) {
      if (p.results[i] === DONE) continue;
      if (p.again && p.steps[i].send) return halt(p, "send");
      if (!await one(p, i)) return;
    }
    if (!live(p)) return;
    set("done");
    const next = queue.shift();
    if (next) begin(next);
  }

  function begin(p) { plan = p; set("acting"); go(p); }

  return {
    state,
    busy: () => mode === "acting" || mode === "frozen",
    start(steps) {
      const p = { no: ++last, steps: [...steps], results: steps.map(() => NOT), at: 0 };
      if (mode === "acting" || mode === "frozen") { queue.push(p); changed(state()); } else begin(p);
      return p.no;
    },
    // more steps for the plan that has just ended well: a request whose next step is known only after the last one. "Undo"
    // takes all of them back; false — it is over, a stop or another plan came after it
    more(no, steps) {
      if (plan?.no !== no || mode !== "done" || plan.undone || no <= closed) return false;
      plan.steps.push(...steps); plan.results.push(...steps.map(() => NOT)); plan.heard = false;
      set("acting"); go(plan);
      return true;
    },
    // true — something was stopped
    stop() {
      if (mode !== "acting" && mode !== "frozen") { closed = last; queue = []; return false; }
      if (plan.began) plan.results[plan.at] = resultOf(plan.steps[plan.at]) === DONE ? DONE : UNKNOWN;
      closed = last;
      halt(plan, "asked");
      return true;
    },
    // a sound: what is being done waits for its end
    freeze() {
      if (mode !== "acting") return;
      plan.paused = true;
      set("frozen");
    },
    // the person has said words: a send that has not begun is not theirs to make any more. true — one was taken away
    words() {
      if (mode !== "acting" && mode !== "frozen") return false;
      plan.heard = true;
      const step = plan.steps[plan.at];
      if (!step.send || plan.began) return false;
      halt(plan, "send");
      return true;
    },
    thaw() {
      if (mode !== "frozen") return;
      set("acting");
      release?.(); release = null;
    },
    // "going" | "unknown" (a step may have happened: not repeated) | "nothing"
    resume() {
      if (mode !== "stopped") return "nothing";
      plan.results = plan.results.map((r, i) => (r === UNKNOWN ? resultOf(plan.steps[i]) : r));
      if (plan.results.includes(UNKNOWN)) { changed(state()); return "unknown"; }
      const left = plan.steps.filter((s, i) => plan.results[i] !== DONE);
      if (!left.length || left[0].send) return "nothing";
      begin({ no: ++last, steps: plan.steps, results: plan.results, at: 0, again: true });
      return "going";
    },
    undo() {
      if (!plan || plan.undone || mode === "acting" || mode === "frozen") return null;
      const out = { undone: [], kept: [], cannot: [] };
      for (let i = plan.steps.length - 1; i >= 0; i--) {
        if (plan.results[i] === NOT) continue;
        const s = plan.steps[i], got = s.undo ? s.undo() : "cannot";
        (out[got] || out.kept).push(s.id);
      }
      plan.undone = true;
      if (!out.undone.length && !out.kept.length && !out.cannot.length) return null;
      set("idle");
      return out;
    },
    // the last words were read: nothing on the screen, "undo" still knows the plan
    rest() { if (mode === "done" || mode === "stopped") set("idle"); },
  };
}
