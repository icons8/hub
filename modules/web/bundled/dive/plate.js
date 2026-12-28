// What the plate and the bubble by it say. The plate is one line of one size: the state ("Listening", "Deciding", "Opening
// maps") and a short word on the right; all that is told to the person — an answer, a question, why nothing was done — stands
// in the bubble and stays there while they speak. No DOM here.

const HOLD = 400;    // ms a state stands before the next one takes its place: a shorter one only blinks
const THINK = 800;   // ms after the ears have told the end of the voice (0.7 s of silence themselves): sooner than that the person may go on with
                     // the same request (join.js GAP), and the plate goes on listening

// own — the line of the runner (words.js said); st — its state; note — a line of the page's own; missed — nothing was done for a
// phrase, and why; voice — somebody is speaking; thinking — a phrase is being made
// out: { act } — a press stops that too → { text, sign, mode, act, side, note }
export function face(t, { own, note, missed, voice, thinking, held, to = "" }) {
  const act = !!own?.act, state = (text, sign, mode) => ({ text, sign, mode, act });
  const listening = state(to ? t("web.dive.listening_for", { name: to }) : t("web.dive.listening"), "wave", "listening");
  if (to) listening.short = t("web.dive.only_for", { name: to });   // the name is what matters: that it listens is seen by the wave
  const heard = state(t("web.dive.listening"), "wave", "listening");   // beside a word on the right: no room for a name, and it has just been named
  const top = voice ? (act ? { ...heard, sign: own.sign } : listening)   // the way to stop what is being done stays
    : act ? state(own.line || own.word, own.sign, own.mode)
      : thinking ? { ...state(t("web.dive.deciding"), "dots", "thinking"), act: !!thinking.act }
        : own && (own.mode === "stopped" ? !held : !added(own)) ? state(own.mode === "stopped" ? own.word : own.line || own.word, own.sign, own.mode) : listening;
  if (voice && thinking?.act) top.act = true;
  return { ...top, side: act && own.press ? { label: own.label, press: own.press, hold: own.hold } : null, note: bubble(own, note, missed) };
}

// the bubble: a line of the page's own, else what the runner has to add to the plate ("Stopped" — what was done and what was
// not); beside either of them the line about a phrase nothing was done for
function bubble(own, note, missed) {
  const base = note || (own && !own.act && added(own));
  if (!missed) return base || null;
  if (!base) return { ...missed, stay: true };
  // the names to choose from and the press of an answer stay
  if (base.press && !base.label) return { ...base, line: `${missed.line}. ${base.line}` };
  const more = [missed.line, base.more].filter(Boolean).join(". ");
  return missed.press ? { ...base, more, press: missed.press, label: missed.label, session: "" } : { ...base, more };
}
function added(own) {
  if (own.mode === "stopped") return own.line !== own.word ? own : own.more ? { ...own, line: own.more, more: "" } : null;
  return own.more || own.press ? own : null;   // a step that tells its own end: "Snapped, 2 in all" and what to do next
}

// the plate says one thing at a time: a state waits until the one before it has stood for a while, and one that has gone by
// then is not shown at all. What is not words — the bubble, the right to stop — goes at once
export function createSteady(show, { hold = HOLD, think = THINK, clock = () => performance.now() } = {}) {
  let now = null, at = 0, next = null, since = 0, timer = 0;
  const same = (a, b) => !!a && a.text === b.text && a.sign === b.sign;
  function put(v) { if (!same(now, v)) at = clock(); now = v; next = null; show(v); }
  function look() {
    clearTimeout(timer);
    if (!next) return;
    const left = Math.max(at + hold, now.mode === "listening" && next.mode === "thinking" ? since + think : 0) - clock();
    if (left <= 0) return put(next);
    timer = setTimeout(look, left);
  }
  return {
    show(v) {
      // the time to stop has begun, or it was stopped: that is said without waiting
      if (!now || same(now, v) || ["off", "sending", "stopped"].includes(v.mode)) { clearTimeout(timer); return put(v); }
      if (!next || next.mode !== v.mode) since = clock();
      next = v;
      if (Math.max(hold, think)) show(now = { ...now, note: v.note, act: v.act, voice: v.voice });
      look();
    },
    // the next line comes at once: the plate has been taken away
    clear() { clearTimeout(timer); now = next = null; },
  };
}
