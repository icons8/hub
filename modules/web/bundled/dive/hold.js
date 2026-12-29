// What is about to leave the hub by voice - words for a session, an answer to a card, what stands in the field - stands on
// the plate first, whole and with whom it is for: WAIT ms in which the person reads it, lets it go at once or keeps it back.
// One thing at a time, in their order. The time runs only while nobody speaks and nothing they said is still to be read:
//   a sound with no words (a cough)   the time stops for it and goes on
//   words                             the time begins anew once the model has read them: they may add to it or take it back
//   a sound that was not made out     nobody knows what it was: no time runs any more, it waits for a press or for "send"
//   the text is scrolled or held under a finger   it is being read: the time stands, and begins anew after that
//   the microphone's sound is not looked through (another tab)   the time stands: a "no" would not be heard
// No DOM here and no words of the plate: what leaves and how comes from outside (main.js); a test gives its own.
export const WAIT = 5000;
const REST = 2000;     // ms left at least after a sound: a short "no" may be lost by the recognition, and is said once more
const HEARD = 150;     // ms of sound past the end of the time that must be looked through before it leaves
const LATE = 500;      // ms the sound may be behind: later, nobody listens now
const EVERY = 50;

// go(item) - sends it, resolves when its fate is known; ready(item) - the time may run now; heard() - up to when the sound
// has been looked through; over(item) - it has nowhere to go any more (the card is closed): it is dropped, dropped(item) told
// grace - ms a press does nothing after a new item has come up: it was meant for the one before it
export function createHold({ go, ready, heard, changed, over = () => false, dropped = () => {}, wait = WAIT, grace = 300, now = () => performance.now() }) {
  let items = [], leaving = null, timer = 0, at = 0, last = 0, reads = false;
  const head = () => (leaving ? null : items[0] || null);

  function start() { last = now(); timer ||= setInterval(look, EVERY); }
  function rest() {
    if (items.length || leaving) return;
    clearInterval(timer); timer = 0;
  }
  // mark: a new number each time the time stops, goes on or begins anew - the plate draws the rest of it by that
  function set(it, runs) {
    if (it.runs === runs) return;
    it.runs = runs; it.mark += 1;
    changed();
  }
  function anew(it) { it.left = wait; it.end = 0; it.runs = null; }
  function still(it) { anew(it); it.runs = false; it.mark += 1; }
  function look() {
    const t = now(), dt = t - last, it = head();
    last = t;
    if (!it) return;
    if (over(it)) { drop(it); dropped(it); return changed(); }
    it.since ??= t;
    if (it.free) return void leave(it);
    if (it.asks || reads || !ready(it) || heard() < t - LATE) {
      if (it.runs) it.left = Math.max(it.left, Math.min(REST, wait));
      it.end = 0;
      return set(it, false);
    }
    if (!it.runs) return set(it, true);
    it.left = Math.max(0, it.left - dt);
    if (it.left) return;
    it.end ||= t;
    if (heard() >= it.end + HEARD) leave(it);
  }
  function drop(it) { items = items.filter((x) => x !== it); rest(); }
  async function leave(it) {
    items = items.filter((x) => x !== it);
    leaving = it;
    changed();
    try { await go(it); } catch {} finally { leaving = null; look(); rest(); changed(); }
  }

  return {
    head, get items() { return items; }, get leaving() { return leaving; }, busy: () => !!leaving || items.length > 0,
    // instead - the one whose place it takes
    add(it, instead = null) {
      Object.assign(it, { id: ++at, mark: 0, asks: !!it.asks, since: null }); anew(it);
      const i = instead ? items.indexOf(instead) : -1;
      if (i < 0) items.push(it); else items[i] = it;
      start(); look(); changed();
    },
    // more words were put to it: another text, its time anew. asks - what they said after them was not made out
    grown(it, asks = false) { it.asks = asks; anew(it); it.since = null; look(); changed(); },
    look,   // now, not at the next look: a sound has begun
    // the person has said words: whatever is to come of them, the time begins anew after that
    words() { for (const it of items) still(it); },
    // a sound was not made out: each waits for their word or press
    ask() { for (const it of items) { it.asks = true; still(it); } changed(); },
    // the person scrolls its text or holds it under a finger: the time stands, and begins anew once they let go
    read(yes) {
      reads = yes;
      const it = head();
      if (it) { still(it); changed(); }
    },
    // let go at once. press - by a key or a button. → false: nothing stands there to go
    send(press = false) {
      const it = head();
      if (!it) return false;
      if (!press || (it.since !== null && now() - it.since >= grace)) leave(it);
      return true;
    },
    // these go as soon as each comes up: the person has said so
    release(some) { for (const it of some) it.free = true; },
    // kept back: the one on the plate. → it
    take() { const it = head(); if (it) { drop(it); look(); } return it; },
    clear() { const all = items; items = []; rest(); return all; },
    all: wait,
  };
}

// the same for the model: what stands on the plate when a phrase is said, and what its lines do to it. The server keeps 300
// characters of a line (modules/voice/decide.py did): what to do comes first, of the words their beginning
const LINE = 300;
export function waiting(items) {
  return items.map((it) => {
    const what = it.kind === "pass" ? `${it.errand ? `the words about ${it.errand}` : "the words"} for ${it.to}` : it.kind === "answer" ? `the answer to ${it.card} of ${it.name}` : it.kind === "ask" ? `"${it.what}"` : `the text in the field of ${it.name}`;
    const more = it.kind === "pass" ? `; "${it.errand ? `add ${it.errand}` : `pass ${it.to}`}" adds to its end - to change it, "undo" and then the whole anew` : it.kind === "answer" ? `; "answer ${it.card}" takes its place` : "";
    const head = `NOT SENT YET, ${what}: ${it.asks ? 'it waits for their word, "send" lets it go' : 'it leaves by itself after this phrase, "send" lets it go now'}, "undo" keeps it back${more}. It says: `;
    const room = Math.max(20, LINE - head.length - 4), text = it.text.replace(/\s+/g, " ");
    return `${head}"${text.length > room ? `${text.slice(0, room)}\u2026` : text}"`;
  });
}
