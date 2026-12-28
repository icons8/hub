// Sooner than the finished text: that one comes about two seconds after the words, the live words — in half a second. Once
// the person is silent and the live words have settled, a plain request is done at once, and any other goes to the small
// model ahead of time; the finished text confirms it or, if it says something else, takes it back.
const PAUSE = 250;     // ms of silence
// ms the live words stay the same: for a request that is clear, for a name only alike, for a name that may go on
// ("shop-site…"), and for the model — the rest of the words may still be on its way
const CLEAR = 80, ALIKE = 300, LONGER = 550, ASK = 300;
// the live words come later than they are said: after "next" the rest of "next on the agenda is..." may still be on its way. A
// request of a word or two waits for the mark the recognizer ends a phrase with, or for the longer time
const ENDED = /[\s.!?\u2026\u0964\u3002]$/u;
const LOOK = 40;
const TRIES = 3;       // requests to the model ahead of time for one phrase

const LATE = 8000;     // ms the finished text of a stretch of speech may still come after the next one has begun

// quiet() — ms of silence (absent: nothing is done ahead); read(text) → a plain request or null; act(got) → the number of the
// plan it has begun, or 0; ask(text) → its number, or 0, after ripe(text) ms of silence, before(text) — ahead of that; drop(no, past) — a request to the model that nobody waits for any more;
// past — its own words were not said anew: only their finished text has not come
export function createSoon({ quiet, read, act, ask, drop, ripe = () => 0, before = () => {}, same = (a, b) => a === b }) {
  const fresh = () => ({ text: "", since: 0, done: null, sent: null, tries: 0, asks: 0, at: 0 });
  let now = fresh(), past = [], timer = 0;   // past — stretches of speech whose finished text is still on its way
  function look() {
    timer = 0;
    const still = quiet(), steady = performance.now() - now.since, wait = (ok) => ok || (timer = setTimeout(look, LOOK), false);
    if (!wait(still >= PAUSE)) return;
    const got = read(now.text);
    if (got) {
      if (got.wait) return;   // free words, or a name to ask about: the finished text says
      if (!wait(steady >= (got.longer || (got.brief && !ENDED.test(now.text)) ? LONGER : got.sure ? CLEAR : ALIKE))) return;
      if (now.done?.key !== got.key) { now.done = { key: got.key, no: 0, text: now.text, at: Date.now() }; now.done.no = act(got); } else now.done.text = now.text;
      return;
    }
    if (now.tries >= TRIES || (now.sent && same(now.sent.text, now.text)) || !wait(steady >= ASK)) return;
    if (ripe(now.text) && now.before !== now.text && now.asks < TRIES) { now.asks += 1; now.before = now.text; before(now.text); }
    if (!wait(still >= ripe(now.text))) return;
    if (now.sent) drop(now.sent.no);
    const no = ask(now.text);
    if (no) { now.tries += 1; now.sent = { text: now.text, no }; }
  }
  function forget(list) { for (const x of list) if (x.sent) drop(x.sent.no, true); }
  return {
    live(next) {
      if (!quiet || next === now.text) return;
      now.text = next; now.since = performance.now();
      timer ||= setTimeout(look, CLEAR);
    },
    // a new stretch of speech: what was done by the one before it is still to be confirmed by its finished text
    next() {
      clearTimeout(timer); timer = 0;
      if (now.done || now.sent) past.push({ ...now, at: performance.now() });
      now = fresh();
      const old = past.filter((x) => performance.now() - x.at > LATE);
      forget(old); past = past.filter((x) => !old.includes(x));
    },
    // the person goes on with the same request after a pause: the words before it stay
    more() { now.tries = 0; },
    did: () => !!now.done,
    // the finished text → what was done ahead by its live words: { done, sent }, each null when there is none
    final(text) {
      // two phrases said close together come as one finished text: both are done already
      const run = [...past, now], from = run.findIndex((_, i) => i < run.length - 1 && run.slice(i).every((x) => x.done) && same(run.slice(i).map((x) => x.done.text).join(" "), text));
      if (from >= 0) { clearTimeout(timer); timer = 0; past = []; now = fresh(); return { done: { ...run.at(-1).done, text }, sent: null }; }
      const all = [...past, now], at = all.findIndex((x) => [x.done?.text, x.sent?.text].some((y) => y && same(y, text)));
      const was = at < 0 ? all[0] : all[at], over = at < 0 ? [] : all.slice(0, at);
      forget(over);
      past = past.filter((x) => x !== was && !over.includes(x));
      if (was === now) { clearTimeout(timer); timer = 0; now = fresh(); }
      return { done: was.done, sent: was.sent };
    },
    reset() { clearTimeout(timer); timer = 0; forget([...past, now]); past = []; now = fresh(); },
  };
}
