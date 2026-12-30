// The draft of a dictation: the words made out so far, while the person still speaks (the setting voice.live, off by default;
// the snapshot says voice_draft where this hub can give one - by which recognition, the page does not ask). Beside the
// recording (recorder.js) the same microphone's sound goes to the hub as it is made (mictap.js), several times a second,
// and each answer carries the words (POST /api/voice/draft, modules/web/draftweb.py). They are drawn over the field by
// voicemirror.js; nothing of them is in the field, in its kept draft or in what is sent.
// The recording and its exact text do not depend on this: whatever fails here - no audio thread, no connection, a slow
// machine, another recording that has the draft - only leaves the words as they are, or none.
import { S } from "./state.js";
import { loadTap, phone, soundContext, tapOn } from "./mictap.js";
import { base64, pcm, squeeze } from "./tape.js";
import { createGate } from "./voicegate.js";

const RATE = 16000;
const LOUD = 0.003;     // the least level taken for a voice: the person has pressed the microphone, a quiet voice is one too
const EVERY = 250;      // ms between requests at least
const BATCH = 40;       // pieces in a request at most: four seconds of the sound
const BACKLOG = 100;    // pieces that wait at most: ten seconds without the hub, and the draft of this recording is over
const STUCK = 8000;     // ms a request may be on its way
const AGAIN = 700;      // ms before one that did not get there is sent again
const HEAD = { "Content-Type": "application/json", "X-Hub": "1" };

let now = null;         // the draft going on or waiting for its exact text: {id, key, text, …}
const listeners = new Set();
export const onDraft = (fn) => listeners.add(fn);
const changed = () => { for (const fn of listeners) fn(); };

export const draftOn = () => !!S.snap?.voice_draft && !!window.AudioContext && !!window.AudioWorkletNode;
// the words to show over the field of this target (recorder.js: its key); "" - none
export const draftWords = (key) => (now?.key === key ? now.text : "");

const newId = () => [...crypto.getRandomValues(new Uint8Array(8))].map((x) => x.toString(16).padStart(2, "0")).join("");

// the recording into the field `key` has begun
export async function draftStart(stream, key) {
  draftDrop();
  if (!draftOn()) return;
  const me = now = { id: newId(), key, text: "", n: 0, queue: [], flying: null, timer: 0, rest: 0, loud: null, live: true, thin: phone(), squeezed: { pred: 0, index: 0 }, sound: null };
  try {
    const sound = me.sound = soundContext();
    sound.resume?.().catch?.(() => {});
    await loadTap(sound);
    if (!me.live) return sound.close().catch(() => {});   // it stopped while the audio thread was starting
    const ms = (frames) => frames / sound.sampleRate * 1000;
    const gate = createGate(() => {}, LOUD);
    tapOn(sound, stream, (data) => {
      if (!me.live) return;
      if (!data.sound) { if (gate.take(data.level, ms(data.upto)) && gate.speaking()) me.loud = ms(data.upto); return; }
      const bytes = pcm(data.sound, sound.sampleRate, RATE);
      me.queue.push({ n: me.n++, ...(me.loud === null ? {} : { still: Math.max(0, Math.round(ms(data.upto) - me.loud)) }),
        ...(me.thin ? { adpcm: base64(squeeze(bytes, me.squeezed)), size: bytes.length >> 1 } : { pcm: base64(bytes) }) });
      if (me.queue.length > BACKLOG) return silence(me);
      carry(me);
    });
  } catch { silence(me); }
}

// one request at a time; one that did not get there is sent again as it was: the hub takes a piece once, by its number
function carry(me) {
  if (me.flying || !me.live || !me.queue.length) return;
  const wait = me.rest - performance.now();
  if (wait > 0) { me.timer ||= setTimeout(() => { me.timer = 0; carry(me); }, wait); return; }
  const pieces = me.queue.slice(0, BATCH), stop = me.flying = new AbortController(), late = setTimeout(() => stop.abort(), STUCK);
  me.rest = performance.now() + EVERY;
  fetch("/api/voice/draft", { method: "POST", headers: HEAD, signal: stop.signal, body: JSON.stringify({ id: me.id, pieces }) }).then(async (r) => {
    if (r.status >= 500) throw r.status;
    const got = r.ok ? await r.json() : { off: "refused" };
    if (!me.live) return;
    me.queue.splice(0, pieces.length);
    if (typeof got.text === "string" && got.text && got.text !== me.text) { me.text = got.text; changed(); }
    if (got.off) silence(me);
  }).catch(() => { me.rest = performance.now() + AGAIN; }).finally(() => { clearTimeout(late); me.flying = null; carry(me); });
}

// no more words will come: the capture ends, what is seen stays until the exact text
function silence(me) {
  if (!me.live) return;
  me.live = false;
  clearTimeout(me.timer);
  me.flying?.abort();
  me.queue = [];
  me.sound?.close?.().catch?.(() => {});
}

// the recording has stopped: its words stay on screen until draftEnd. -> the draft's id, for the request of the exact text
// (POST /api/voice: the hub ends the draft first); undefined - this recording has none
export function draftStop() {
  if (!now) return undefined;
  silence(now);
  return now.id;
}
// the exact text of the recording with this draft is in the field, or nothing will come: no speech, a failure (the recording
// is kept for a retry). undefined - that recording had none: the draft of another one that goes on meanwhile stays
export function draftEnd(id) {
  if (now && now.id === id) draftDrop();
}
// ... whichever is going on: cancelled, or another recording begins
export function draftDrop() {
  if (!now) return;
  const me = now;
  now = null;
  silence(me);
  if (me.n) fetch("/api/voice/draft", { method: "POST", keepalive: true, headers: HEAD, body: JSON.stringify({ id: me.id, stop: true }) }).catch(() => {});
  changed();
}
