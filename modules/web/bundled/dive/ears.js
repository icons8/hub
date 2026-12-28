// The ears of voice control: the microphone of this browser, and nothing else listens to it. When somebody speaks is found
// here, by the loudness (gate.js); the sound is kept here too (tape.js), and the moment they fall silent the phrase goes to
// the hub's own recognition, the one its dictation has (POST /api/dive/heard, modules/web/diveweb.py): the text comes back
// in a second, in the order the phrases were said. What the model answers to a phrase comes through the hub a piece at a
// time (GET /api/dive/events).
import { post } from "/static/js/api.js";
import { createGate } from "./gate.js";
import { base64, createTape, wav } from "./tape.js";

const CONTRACT = 4;    // what the page and its server say to each other (modules/web/diveweb.py): of another number they do not talk
const TICK = 30;       // ms between looks at the level
const LOST = 10_000;   // ms without the hub's server: the microphone goes off
const BEFORE = 700;    // ms of sound kept before the first sound of a phrase: its first syllable is quieter than the gate, and a busy page looks late
const AFTER = 400;     // ... and after its last one (the end of a phrase is told later than that: gate.js QUIET)
const KNOCK = 200;     // ms: a shorter sound has no words in it, and is not sent to be made out
const OFF = new Set(["no_voice", "over", "disabled"]);   // why a phrase was not made out, when the voice cannot go on

// on: { speech(start), final(text) — the text of a phrase, "" — a sound with no words; part({no, text}) — the next piece of the
// model's answer to a phrase, line({no, text, why}) — the whole of it, over(why), level?(rms) }
export function createEars(on) {
  // the conversation on the air. Each start has its own, so what answers late finds its own closed, never a newer one: the
  // microphone given after "off" is let go, two starts in a row leave one
  let now = null, until = 0, sounded = 0;

  function close(c) {
    if (!c || c.gone) return;
    c.gone = true;
    clearInterval(c.timer); c.sound?.close().catch(() => {});
    for (const track of c.stream?.getTracks() || []) track.stop();
    end(c.run);
    if (now === c) now = null;
  }
  // the page may be on its way out: the request outlives it
  const end = (run) => run && fetch("/api/dive/stop", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json", "X-Hub": "1" }, body: JSON.stringify({ run }) }).catch(() => {});

  function listen(c) {
    const sound = c.sound = new AudioContext();
    const wake = () => { if (!c.gone && sound.state !== "running") sound.resume().catch(() => {}); };
    wake(); sound.onstatechange = wake;   // a call or another device took the sound away: it comes back by itself
    const from = sound.createMediaStreamSource(c.stream), look = sound.createAnalyser(), buf = new Float32Array(look.fftSize = 1024);
    from.connect(look);
    // every sound as it comes: a phrase is cut out of it when it has ended. It plays nowhere (the gain is none)
    c.tape = createTape(sound.sampleRate);
    const grab = sound.createScriptProcessor(4096, 1, 1), mute = sound.createGain();
    mute.gain.value = 0;
    grab.onaudioprocess = (e) => c.tape.push(new Float32Array(e.inputBuffer.getChannelData(0)), performance.now());
    from.connect(grab); grab.connect(mute); mute.connect(sound.destination);
    c.gate = createGate((start, ms = 0, still = 0) => { on.speech(start, ms, still); if (!start) phrase(c, ms, still); });
    c.timer = setInterval(() => {
      // a sound that does not run is not silence: nothing has been looked through, so nothing is sent (send.js)
      if (sound.state !== "running" || !c.stream.getAudioTracks()[0]?.enabled) {
        c.gate.end();
        return;
      }
      look.getFloatTimeDomainData(buf);
      let sum = 0;
      for (const v of buf) sum += v * v;
      const level = Math.sqrt(sum / buf.length), at = performance.now();
      until = at;
      on.level?.(level);
      if (c.gate.take(level, at)) sounded = at;
    }, TICK);
  }
  // A phrase has ended: ms — how long its sound was, still — how long ago it ended. It is sent at once, and the texts are told
  // in the order the phrases were said, whichever comes back first
  function phrase(c, ms, still) {
    const to = performance.now() - still, sound = ms < KNOCK ? null : c.tape.cut(to - ms - BEFORE, to + AFTER);
    const made = sound?.length ? post("/api/dive/heard", { run: c.run, wav: base64(wav(sound, c.tape.rate)) }) : Promise.resolve({ data: { text: "" } });
    c.texts = (c.texts || Promise.resolve()).then(() => made).then((r) => {
      if (c.gone) return;
      on.final(r.error ? "" : String(r.data?.text || ""));
      if (r.error && OFF.has(r.data?.why)) on.over(r.data.why);
    });
  }

  async function follow(c) {
    let lost = 0;
    for (let after = 0; !c.gone;) {
      let r;
      try { r = await (await fetch(`/api/dive/events?run=${c.run}&after=${after}`)).json(); lost = 0; }
      catch {   // the page's server restarts: it will say that the conversation is over. No server for long: nobody hears
        lost ||= performance.now();
        if (performance.now() - lost > LOST) { if (!c.gone) on.over("network"); return; }
        await new Promise((ok) => setTimeout(ok, 1000));
        continue;
      }
      if (c.gone) return;
      after = r.next ?? after;
      for (const e of r.events || []) {
        if (c.gone) return;   // an earlier one of these turned the microphone off
        if (e.k === "part") on.part?.(e);
        else if (e.k === "line") on.line(e);
      }
      if (c.gone) return;
      if (r.over || !r.events) return on.over(r.over || "failed");
    }
  }

  async function connect(c) {
    // said - this page names the phrases its words for a session are made of (modules/voice/heard.py)
    const r = await post("/api/dive/start", { v: CONTRACT, said: true });
    if (c.gone) { end(r.data?.run); return "off"; }
    if (r.error) return r.data?.why || "failed";
    c.run = r.data.run;
    if (r.data.v !== CONTRACT) return "old";   // the page and its server are of different releases
    listen(c);
    follow(c);
    return "";
  }

  return {
    // called inside a press: the microphone is asked for before anything else
    async start() {
      if (!window.isSecureContext) return "https";   // a page over plain http has no microphone at all
      if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext) return "browser";
      close(now);
      const c = now = { stream: null, sound: null, tape: null, texts: null, timer: 0, run: "", gate: null, gone: false };
      let stream;
      try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }   // as the hub's dictation asks for it
      catch (e) { return e?.name === "NotAllowedError" ? "mic_denied" : "mic_none"; }
      if (c.gone) { for (const track of stream.getTracks()) track.stop(); return "off"; }
      c.stream = stream;
      stream.getAudioTracks()[0].addEventListener("ended", () => { if (!c.gone) on.over("mic_none"); });   // the headset is gone
      try { return await connect(c); } catch { return c.gone ? "off" : "failed"; }
    },
    quiet: () => (now?.sound?.state === "running" ? performance.now() - sounded : 0),   // ms the person has been silent
    noisy: () => !!now?.gate?.noisy(),
    until: () => until,   // the sound up to this moment has been looked through
    run: () => now?.run || "",
    ask: (no, text, ctx) => post("/api/dive/ask", { run: now?.run || "", no, text, ctx }),
    // nobody waits for the answer about a phrase any more
    drop: (no) => { if (now?.run) post("/api/dive/drop", { run: now.run, no }); },
    // the strip cannot be seen: nothing is heard
    hear(yes) { const track = now?.stream?.getAudioTracks()[0]; if (track) track.enabled = yes; if (!yes) now?.gate?.end(); },
    // a line for the hub's log: numbers and codes, never a word; the page may be on its way out
    log: (line) => { fetch("/api/dive/log", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json", "X-Hub": "1" }, body: JSON.stringify(line) }).catch(() => {}); },
    stop() { close(now); },
  };
}
