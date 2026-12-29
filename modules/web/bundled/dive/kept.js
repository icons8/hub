// Errands of voice control (core/errands.py; spec d4704025, section 5): what the person told a session or the hub by voice
// stays open in the core until whoever has it closes it. The plate tells of a change by itself, once: it is done, it will not
// be done, it waits for the person, it has stalled. "Once" is the core's: every change has a number, the page that says
// first that it tells of it is the one that tells, the others keep quiet.
// One thing is one line. An answer of the session that the window has shown or the plate has told of (follow.js) is the same
// news as "done" for the words that went to it: the errand's change is taken as told with it, not told again.
// Nothing of the page is touched here: what is looked at and what is done comes from outside (errands.js); a test gives its own.
const TOLD = ["done", "dropped", "waiting", "stalled"];
const GRACE = 2500;   // ms the news of an errand waits for the window's own word of the same answer, once the session's turn is over

// rows() - the snapshot's errands; awaited(name) - the window still waits for this session's answer; working(name) - its
// turn goes on; mark(id, rev) → true: this page is the one that tells of that change; tell({ one } | { many: { done, dropped,
// waiting, stalled }, away }) - the plate's word
export function createKept({ rows, awaited, working, mark, tell, now = () => Date.now() }) {
  const held = new Map();    // errand → since when its news waits for the window's word
  const taken = new Set();   // "id:rev" this page has asked to tell of, or has taken as told
  const fresh = () => rows().filter((e) => (e.rev || 0) > (e.shown || 0) && TOLD.includes(e.state) && !taken.has(`${e.id}:${e.rev}`));
  const take = (e) => { taken.add(`${e.id}:${e.rev}`); held.delete(e.id); return mark(e.id, e.rev); };
  // not yet: the window is about to tell of this very answer, or of this very card
  function waits(e) {
    if (e.state === "stalled" || !awaited(e.to)) return false;
    if (working(e.to) || !held.has(e.id)) held.set(e.id, now());
    return working(e.to) || now() - held.get(e.id) < GRACE;
  }
  async function say(due, away) {
    const told = (await Promise.all(due.map(async (e) => (await take(e)) && e))).filter(Boolean);
    // the core's answer took a moment: an errand that stands otherwise by now (given to the hub meanwhile) is not told of as it was
    const mine = told.filter((e) => rows().some((x) => x.id === e.id && x.rev === e.rev && x.state === e.state));
    if (mine.length === 1 && !away) return tell({ one: mine[0] });
    const many = {};
    for (const e of mine) many[e.state] = (many[e.state] || 0) + 1;
    if (mine.length) tell({ many, away });
  }
  return {
    // the snapshot as it is now. away - the voice has just been turned on: what changed meanwhile is told in one line
    look(away = false) {
      const due = [];
      for (const e of fresh()) {
        if (e.how === "cancelled") take(e);   // they called it off themselves: no news to them
        else if (away || !waits(e)) due.push(e);
      }
      return due.length ? say(due, away) : Promise.resolve();
    },
    // the window has shown this session's answer or card, or the plate has told of it: its errands' news is that
    told(name) { for (const e of fresh()) if (e.to === name && e.state !== "stalled") take(e); },
    clear() { held.clear(); taken.clear(); },
  };
}
