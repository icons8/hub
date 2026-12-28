// One request said with a pause in it. The recognizer ends a phrase at the first silence, and its text comes two seconds
// after the words: by then the person has often gone on. Here is which speech goes on with the words before it, and how the
// pieces are put together; main.js does what comes of it. No DOM and no timers here.
export const GAP = 1500;     // ms between the last sound and the next one: it is one request, whatever has been done already
export const LATER = 3000;   // …and this long while nothing has been done for the words before it: later on it is as likely a talk nearby
export const WAIT = 2500;    // ms after the last sound that a phrase broken off ("open the card for") waits for its end
export const MOST = 1800;           // characters: a longer dictation goes piece by piece (diveweb.py TEXT_MAX)
const ASKED = 12_000;        // ms: the plate has asked for the rest of it, and it is still being said
export const LEAST = 700;    // …and never less than this after its text has come: the text is late, the person is not

// unfinished(text) — it breaks off in the middle; alone(text) — "stop", "yes", "send": never a part of another phrase;
// denies(text) — of these and of others the ones that call off what was said before the pause: "stop", "undo", "no, …"
export function createJoin({ unfinished, alone, denies }) {
  let half = null;   // the words before the pause: { text, held, cut, pieces, pause, … }; held — nothing has been done for them yet, cut — the model was asked and is waited for no more
  let last = null;   // the phrase heard last, all of it: what a speech that begins soon after it goes on with
  let on = false;    // the speech of now goes on with the words before it
  return {
    get half() { return half; },
    get on() { return on; },
    alone,
    // words wait for the end of the request: held, or already asked about and dropped for the sake of the rest
    get waits() { return !!half && !!(half.held || half.cut); },
    // speech begins. gap — ms since the last sound; due — the text of the words before it has not come; done — something was
    // done by their live words; open() — nothing has been done yet for the phrase heard last → does it go on with them
    begins({ gap, due, done, open }) {
      if (half?.held) on = true;
      else if (due) on = gap < GAP || (gap < LATER && !done);
      else on = !!last && ((last.broken && gap < ASKED) || gap < GAP || (gap < LATER && open(last)));
      if (on && !due && !half) half = { ...last, held: false };
      if (!on) half = null;
      last = null;
      if (on) this.gap = Math.round(gap);
      return on;
    },
    // a finished text has come. more — the speech that goes on with it has begun already → { text, … } to be done now,
    // { hold: true } — not yet; before — the words it was put to; first — words held until now that are done before these
    text(text, more) {
      const before = half;
      if (alone(text) || (before && denies(text))) { this.drop(); return { text, pieces: 1, pause: 0, before, dropped: true, first: before && (before.held || before.cut) && !denies(text) ? before : null }; }
      if (before && before.text.length + text.length > MOST) { half = null; on = false; return { ...this.text(text, more), before, first: before.held || before.cut ? before : null, apart: true }; }
      const piece = { text: before ? glue(before.text, text, unfinished(before.text)) : text, pieces: (before?.pieces || 0) + 1, pause: before ? Math.max(before.pause || 0, this.gap || 0) : 0 };
      if (more || unfinished(piece.text)) { half = { ...before, ...piece, held: true }; return { hold: true, broken: !more, before }; }
      half = null; on = false;
      return { ...piece, before };
    },
    // the end of the held words is not coming → they, or null
    release() { const h = this.waits ? half : null; this.drop(); return h; },
    // a sound with no words in it: the phrase before it may still be gone on with
    noise() { if (half && !this.waits) { last = half; half = null; } on = false; },
    // the phrase has been given to the page: what to go on with, if the person does
    heard(phrase) { last = alone(phrase.text) ? null : phrase; },
    drop() { half = last = null; on = false; },
  };
}

// a full stop after a phrase broken off is the recognizer's, not the person's
export const glue = (a, b, broken = false) => `${broken ? a.replace(/[\s.\u2026\u3002]+$/u, "") : a.trimEnd()} ${b.trimStart()}`;

// does the text end with a word that cannot end a phrase; forms — the page's words for that, plain. In a language written
// without spaces the word is only the end of the text
const SOLID = /[\u3040-\u30ff\u3400-\u9fff]/u;
export const breaks = (said, forms) => forms.some((f) => said === f || said.endsWith(` ${f}`) || (SOLID.test(f) && said.endsWith(f)));
