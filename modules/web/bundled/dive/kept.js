// Errands of voice control (core/errands.py; spec d4704025, section 5): what the person told a session or the hub by voice
// stays open in the core until whoever has it closes it. The plate tells of a change by itself, once: it is done, it will not
// be done, it waits for the person, it has stalled. "Once" is the core's: every change has a number, and the page says that
// it has told of it - after the word has stood on the plate, not before: a voice turned off in between would have lost it.
// One thing is one line. The answer to the very words of an errand that the window has shown or the plate has told of
// (follow.js) is the same news as that errand done, and a card the plate has told of is the same as "it waits for you": the
// errand's change is taken as told with it. Nothing else is: an errand not done, or another errand of the same session
// closed in the same turn, is told of by itself.
// Nothing of the page is touched here: what is looked at and what is done comes from outside (errands.js); a test gives its own.
const TOLD = ["done", "dropped", "waiting", "stalled"];
const SAME = ["done", "waiting"];   // what the window's own word may be the news of
const GRACE = 2500;   // ms the news of an errand waits for the window's own word of the same answer, once the session's turn is over

// rows() - the snapshot's errands; awaited(name) - the window still waits for this session's answer; working(name) - its
// turn goes on; mark(id, rev) → "ok" | "already" (another page has said so) | "failed" (no answer: it is said again);
// tell({ one } | { many: { done, dropped, waiting, stalled }, away }, keys) - the plate's word, with what it is the news of
export function createKept({ rows, awaited, working, mark, tell, now = () => Date.now() }) {
  const held = new Map();    // errand → since when its news waits for the window's word
  const taken = new Set();   // "id:rev" this page has put on the plate, or has taken as told
  const owed = new Map();    // "id:rev" → [id, rev]: told here, and the core is still to be told so
  const key = (e) => `${e.id}:${e.rev}`;
  const fresh = () => rows().filter((e) => (e.rev || 0) > (e.shown || 0) && TOLD.includes(e.state) && !taken.has(key(e)));
  // the core is told, now or at the next look: one failure of the network would have kept the news silent for good
  const say = (e) => { taken.add(key(e)); held.delete(e.id); owed.set(key(e), [e.id, e.rev]); };
  async function settle() {
    for (const [k, [id, rev]] of [...owed]) {
      owed.delete(k);
      if (await mark(id, rev) === "failed") owed.set(k, [id, rev]);
    }
  }
  // not yet: the window is about to tell of this very answer, or of this very card
  function waits(e) {
    if (!SAME.includes(e.state) || !awaited(e.to)) return false;
    if (working(e.to) || !held.has(e.id)) held.set(e.id, now());
    return working(e.to) || now() - held.get(e.id) < GRACE;
  }
  return {
    // the snapshot as it is now. away - the voice has just been turned on: what changed meanwhile is told in one line
    look(away = false) {
      const due = [];
      for (const e of fresh()) {
        if (e.how === "cancelled") say(e);   // they called it off themselves: no news to them
        else if (away || !waits(e)) due.push(e);
      }
      const keys = due.map(key);
      for (const e of due) { taken.add(key(e)); held.delete(e.id); }
      if (due.length === 1 && !away) tell({ one: due[0] }, keys);
      else if (due.length) tell({ many: due.reduce((n, e) => ({ ...n, [e.state]: (n[e.state] || 0) + 1 }), {}), away }, keys);
      return settle();
    },
    // the word of these changes has stood on the plate: the core is told so
    shown(keys) {
      for (const k of keys) { const e = rows().find((x) => key(x) === k); if (e) owed.set(k, [e.id, e.rev]); }
      return settle();
    },
    // it did not come to stand there (the voice went off first): told again, the next time
    lost(keys) { for (const k of keys) taken.delete(k); },
    // the window has shown this session's answer to these messages (their numbers: an errand has the number of its
    // request), or the plate has told of it; card - of a question card it put
    told(name, { messages = [], card = false } = {}) {
      const mine = new Set(messages.map((m) => `e${String(m).slice(1)}`));
      for (const e of fresh()) if (e.to === name && (e.state === "done" ? mine.has(e.id) : e.state === "waiting" && card)) say(e);
      return settle();
    },
    clear() { held.clear(); taken.clear(); owed.clear(); },
  };
}
