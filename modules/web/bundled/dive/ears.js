// The ears of voice control: the microphone of this browser, and nothing else listens to it. Its sound goes to the hub all the
// time the microphone is on, a tenth of a second at a time (POST /api/dive/sound, modules/web/diveweb.py), taken in the
// browser's audio thread (tap.js): nothing is cut
// out by the loudness and made out alone. The hub makes the stream out with the recognition its dictation has
// (modules/voice/stream.py) and tells what was said as it grows and when a thought has ended; what the model answers comes
// the same way, a piece at a time (GET /api/dive/events). The loudness is looked at here only to tell that a voice sounds
// now (gate.js): the plate shows it, and what is about to be sent waits.
import { post } from "/static/js/api.js";
import { V as RECORDER, pressed } from "/static/js/recorder.js";
import { createGate } from "./gate.js";
import { base64, pcm, squeeze } from "./tape.js";

const CONTRACT = 6;    // what the page and its server say to each other (modules/web/diveweb.py): of another number they do not talk
const TICK = 200;      // ms between looks at whether the sound runs at all
const RATE = 16000;    // samples a second the sound goes to the hub as
const BATCH = 40;      // pieces in a request at most: four seconds of the sound
const BACKLOG = 100;   // pieces that wait for the way at most: older ones are of no use to the talk
const STUCK = 8000;    // ms a request of the sound may be on its way: at a second of delay one with forty pieces is still alive
const AGAIN = 700;     // ms before a request that did not get there is sent again
const LOST = 10_000;   // ms without the hub's server: the microphone goes off
const MAKE_OUT = 30_000;   // ms the server may take over what was said, until it says its own (POST /api/dive/start: wait)
const SPARE = 5000;        // ms over that its word is waited for
const OFF = new Set(["no_voice", "model", "over", "disabled"]);   // why the sound was not taken, when the voice cannot go on
const HEAD = { "Content-Type": "application/json", "X-Hub": "1" };
// the page is in the phone app, or in the browser of a phone or a tablet: its network is the phone's
const phone = () => document.documentElement.classList.contains("in-app") || /Android|iPhone|iPad|iPod/i.test(navigator.userAgent)
  || (navigator.maxTouchPoints > 1 && /Macintosh/.test(navigator.userAgent));

// on: { speech(start) — a voice sounds, or has fallen silent; final(text, unsure) — what was said, "" — a sound with no words
// (unsure — a voice sounded, and no words came of it);
// missed(false, text) — a sound that was not made out: nobody knows what was said (text — the beginning of a long one that
// was made out before its end failed); words?({text}) — the thought as it is so far;
// part({no, text}) — the next piece of the model's answer to a phrase, line({no, text, why}) — the whole of it, over(why),
// level?(rms) }. Every sound ends in one final or one missed, in the order of the sounds: the hub sees to it
export function createEars(on) {
  // the conversation on the air. Each start has its own, so what answers late finds its own closed, never a newer one: the
  // microphone given after "off" is let go, two starts in a row leave one
  let now = null, until = 0, sounded = 0;

  function close(c) {
    if (!c || c.gone) return;
    c.gone = true;
    clearInterval(c.timer); clearTimeout(c.waking); c.sound?.close().catch(() => {}); c.flying?.abort?.();
    if (c.devices) navigator.mediaDevices.removeEventListener?.("devicechange", c.devices);
    for (const track of [...(c.stream?.getTracks() || []), ...(c.plain?.getTracks() || [])]) track.stop();
    end(c.run);
    if (now === c) now = null;
  }
  // the page may be on its way out: the request outlives it
  const end = (run) => run && fetch("/api/dive/stop", { method: "POST", keepalive: true, headers: HEAD, body: JSON.stringify({ run }) }).catch(() => {});

  // the next piece of the sound. begun — the sounds the gate has found so far: the hub answers each of them once; at — the
  // sample of the stream it begins at (of the 16 kHz it goes as): the hub sees a piece that never came, and puts silence
  // where it was. upto — the ms of the sound's own clock it ends at: how long the voice has been still is counted by it
  function piece(c, samples, first = null, upto = 0) {
    const sound = pcm(samples, c.sound.sampleRate);
    // squeezed four times where the traffic is dear (the phone app, a phone's browser); on a computer it goes as it is: a
    // little of the sound is lost in the squeezing, and there every bit of what was said counts for more than the traffic
    const body = { n: c.n++, ...(c.thin ? { adpcm: base64(squeeze(sound, c.squeezed)), size: sound.length >> 1 } : { pcm: base64(sound) }), speaking: c.gate.speaking(), begun: c.begun,
      still: c.loud === null ? 0 : Math.max(0, Math.round(upto - c.loud)),
      ...(first === null ? { last: true } : { at: Math.round(first * RATE / c.sound.sampleRate) }) };   // last — ... and the hub does not wait for a piece lost before it
    // the owner keeps the talks: the same moment of the microphone with nothing done to it goes along (bare)
    if (first !== null && c.bare.length) body.bare = base64(pcm(c.bare.shift(), c.sound.sampleRate));
    c.queue.push(body);
    trim(c);
    carry(c);
  }
  // what waits for the way longer than BACKLOG pieces is too late to be of use: the oldest go, and the hub, which sees by the
  // samples that they never came, takes what was being said then for not made out. The piece that says the sound has stopped
  // is never one of them: without it the hub would wait for the end of a voice that has ended
  function trim(c) {
    for (let at = 0; c.queue.length > BACKLOG && (at = c.queue.findIndex((x) => !x.last)) >= 0;) c.queue.splice(at, 1);
  }
  // The pieces go one request at a time: those that came while it was on its way go together in the next. On a slow way
  // (a phone through a tunnel) a request a piece filled every connection the page has - ten a second, each waiting half a
  // second - and the sound came to the hub half a minute late, or not at all.
  // A request that did not get there (the network changed, the tunnel dropped it, the hub's server answered with an error of
  // its own) is sent again, the whole of it, after a pause: the hub takes a piece once, by its number. It is tried for as
  // long as its pieces are of use - BACKLOG of them wait, ten seconds of the sound, and that long without the hub's server
  // the voice goes off by itself. One that hangs is given up after STUCK ms: with one request on its way at a time, a
  // request that never answers would stop the sound for good
  function carry(c) {
    if (c.flying || !c.queue.length || c.gone) return;
    const rest = c.rest - performance.now();
    if (rest > 0) {   // the way has just failed: not again before the pause is over, whatever piece comes meanwhile
      c.waking ||= setTimeout(() => { c.waking = 0; carry(c); }, rest);
      return;
    }
    const pieces = c.queue.splice(0, BATCH), stop = new AbortController(), timer = setTimeout(() => stop.abort(), STUCK);
    const back = () => { c.queue.unshift(...pieces); trim(c); c.rest = performance.now() + AGAIN; };   // in their place before what has come since
    c.flying = stop;
    fetch("/api/dive/sound", { method: "POST", headers: HEAD, signal: stop.signal, body: JSON.stringify({ run: c.run, pieces }) }).then(async (r) => {
      if (r.ok || c.gone) return;
      if (r.status >= 500) return back();
      const why = (await r.json().catch(() => ({}))).why;
      if (OFF.has(why) && !c.gone) on.over(why);
    }, () => { if (!c.gone) back(); })
      .finally(() => { clearTimeout(timer); c.flying = null; carry(c); });
  }

  // The sound is taken in the browser's audio thread (tap.js) and comes here as messages: a tenth of a second of it at a
  // time, and its loudness every 30 ms. While the page is busy they wait, none is lost; the voice is told by the sound's own
  // clock (the number of the sample), so a busy page does not move its beginning or its end
  async function listen(c) {
    // it plays nothing, so it has no output device (sinkId none; a browser that refuses it gets the default one)
    let sound;
    try { sound = new AudioContext({ sinkId: { type: "none" } }); } catch { sound = new AudioContext(); }
    c.sound = sound;
    const wake = () => { if (!c.gone && sound.state !== "running") sound.resume().catch(() => {}); };
    wake(); sound.onstatechange = wake;   // a call or another device took the sound away: it comes back by itself
    await sound.audioWorklet.addModule(new URL("./tap.js", import.meta.url));
    if (c.gone) return;
    const from = sound.createMediaStreamSource(c.stream), tap = new AudioWorkletNode(sound, "hub-tap", { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: "explicit" });
    const mute = sound.createGain(), ms = (frames) => frames / sound.sampleRate * 1000;
    mute.gain.value = 0;   // it plays nowhere; the way to the output only keeps the sound running
    c.gate = createGate((start) => { if (start) c.begun += 1; on.speech(start); });
    tap.port.onmessage = ({ data }) => {
      if (!c.gone && c.run && !c.idle && byHand()) hand(c);
      if (c.gone || !c.run || c.idle) return;
      if (data.sound) return piece(c, data.sound, data.first, ms(data.upto));
      // the sound is looked through up to the moment this was measured, not the moment it is read: it may have waited for a
      // busy page, and a "stop" said meanwhile is still among the messages behind it (send.js counts on `until`)
      until = performance.now() - Math.max(0, Date.now() - data.when);
      on.level?.(data.level);
      if (c.gate.take(data.level, ms(data.upto))) { c.loud = ms(data.upto); sounded = until; }
    };
    from.connect(tap); tap.connect(mute); mute.connect(sound.destination);
    c.from = from; c.tap = tap;
    c.timer = setInterval(() => {
      // a sound that does not run is not silence: nothing has been looked through, so nothing is sent (send.js). The hub is
      // told once that the voice is over, lest it wait for the end of what was being said
      const off = sound.state !== "running" || !c.stream.getAudioTracks()[0]?.enabled || c.taking || byHand();
      if (off && !c.idle && c.run) { c.idle = true; c.gate.end(); piece(c, new Float32Array(0)); }
      if (!off) c.idle = false;
    }, TICK);
    said(c);
    if (c.trace) bare(c, sound).catch(() => {});
  }
  // The person records by hand: the microphone of a field or of a card, the space held (recorder.js). That sound is the
  // dictation's: the voice does not listen to it and gives none of it to its model - the same words went twice, as dictated
  // and as said to the voice. Words they had begun before the press are the dictation's too: that sound has no text for the
  // voice, and no "not made out" either. What was said and ended before it is the voice's, as it was. When the recording
  // is over the voice listens again by itself (the timer)
  const byHand = () => !!(RECORDER.rec || RECORDER.opening || pressed());
  function hand(c) {
    const begun = c.gate.speaking();
    c.idle = true; c.gate.end(); piece(c, new Float32Array(0));
    if (begun) { c.dropped.add(c.begun); on.final("", false); }   // (this sound alone: one that ended before it still has its text to come)
  }
  // for the owner's trace: what the sound is made of here
  function said(c) {
    const track = c.stream.getAudioTracks()[0], { deviceId, groupId, ...set } = track?.getSettings?.() || {};
    api.trace({ k: "page", text: `${c.sound.sampleRate} Hz; ${track?.label || ""}; ${JSON.stringify(set)}; ${navigator.userAgent}` });
  }

  // The microphone follows the system. The person turned the voice on with the laptop's own microphone and put a headset
  // on: the browser kept the stream it had opened, and they spoke into a microphone the voice did not hear - until they
  // turned it off and on. When the system's microphone becomes another one, or the one in use is gone, the voice takes the
  // microphone anew, by itself.
  function watch(c) {
    c.stream.getAudioTracks()[0].addEventListener("ended", () => take(c));   // the headset is gone
    if (c.devices) return;
    c.devices = async () => {
      // the browser names the system's own microphone "default", with the group of the device behind it
      const all = await navigator.mediaDevices.enumerateDevices?.().catch(() => []) || [];
      const system = all.find((d) => d.kind === "audioinput" && d.deviceId === "default")?.groupId;
      const mine = c.stream?.getAudioTracks()[0]?.getSettings?.().groupId;
      if (!c.gone && system && mine && system !== mine) take(c);
    };
    navigator.mediaDevices.addEventListener?.("devicechange", c.devices);
  }
  async function take(c) {
    if (c.gone || c.taking || !c.from) return;
    c.taking = true;
    // what was being said into the microphone that goes has its end here: its text comes as it is, and nothing the new
    // one hears is put to it
    if (c.run && !c.idle) { c.idle = true; c.gate.end(); piece(c, new Float32Array(0)); }
    let next = null;
    try { next = await navigator.mediaDevices.getUserMedia({ audio: true }); } catch {}
    if (c.gone) { for (const track of next?.getTracks() || []) track.stop(); return; }
    const old = c.stream;
    if (!next) {   // no microphone at all now; the one there was may still be alive
      c.taking = false;
      if (old.getAudioTracks()[0]?.readyState !== "live") on.over("mic_none");
      return;
    }
    c.from.disconnect();
    c.stream = next; c.from = c.sound.createMediaStreamSource(next); c.from.connect(c.tap);
    for (const track of old.getTracks()) track.stop();   // (its "ended" is not told of a track stopped here)
    watch(c);
    said(c);
    if (c.trace && c.plain) { for (const track of c.plain.getTracks()) track.stop(); c.plain = null; bare(c, c.sound).catch(() => {}); }
    c.taking = false;
  }

  // Only where the owner keeps the talks: the microphone once more, with nothing done to its sound by the browser (no echo
  // taken out, no noise, no loudness set). It goes to the hub beside what is heard, a piece for a piece, and is kept in the
  // trace: when the hub hears something else than was said, the two tell whether the microphone or the browser made it so.
  // Nothing is made out of it
  async function bare(c, sound) {
    const plain = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
    if (c.gone) { for (const track of plain.getTracks()) track.stop(); return; }
    c.plain = plain;
    const tap = new AudioWorkletNode(sound, "hub-tap", { numberOfInputs: 1, numberOfOutputs: 1, channelCount: 1, channelCountMode: "explicit" }), mute = sound.createGain();
    mute.gain.value = 0;
    tap.port.onmessage = ({ data }) => { if (data.sound && !c.gone && !c.idle) { c.bare.push(data.sound); if (c.bare.length > 8) c.bare.shift(); } };
    sound.createMediaStreamSource(plain).connect(tap); tap.connect(mute); mute.connect(sound.destination);
    const { deviceId, groupId, ...set } = plain.getAudioTracks()[0]?.getSettings?.() || {};
    api.trace({ k: "page", text: `bare: ${plain.getAudioTracks()[0]?.label || ""}; ${JSON.stringify(set)}` });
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
        // a sound has one end, and it is final: of one the page gave up for not made out, whatever comes later is dropped
        else if (["said", "missed"].includes(e.k) && (e.sound <= c.lost || c.dropped.has(e.sound))) continue;
        else if (e.k === "said") on.final(String(e.text || ""), e.unsure === true);   // unsure — a voice sounded and no words came of it
        // text — what was made out of its beginning; why — "muffled": the sound had nothing of a voice's consonants in it
        else if (e.k === "missed") on.missed(false, String(e.text || ""), String(e.why || ""));
        else if (e.k === "words") on.words?.(e);
      }
      if (c.gone) return;
      if (r.over || !r.events) return on.over(r.over || "failed");
    }
  }

  async function connect(c) {
    // said - this page names the phrases its words for a session are made of (modules/voice/heard.py)
    const r = await post("/api/dive/start", { v: CONTRACT, said: true });
    if (c.gone) { end(r.data?.run); return "off"; }
    // (the server of a release before wants a WebRTC offer first and names no reason: it is "old" too)
    if (r.error) return r.data?.why || (r.data?.error === "sdp" ? "old" : "failed");
    c.run = r.data.run;
    if (r.data.wait > 0) c.wait = r.data.wait * 1000;
    c.trace = r.data.trace === true;   // the owner keeps the talks of this hub to look into them later
    if (r.data.v !== CONTRACT) return "old";   // the page and its server are of different releases
    try { await listen(c); } catch { return c.gone ? "off" : "browser"; }   // no audio thread of its own here
    if (c.gone) return "off";
    follow(c);
    return "";
  }

  const api = {
    // called inside a press: the microphone is asked for before anything else
    async start() {
      if (!window.isSecureContext) return "https";   // a page over plain http has no microphone at all
      if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext || !window.AudioWorkletNode) return "browser";
      close(now);
      const c = now = { stream: null, sound: null, n: 0, begun: 0, lost: 0, dropped: new Set(), loud: null, bare: [], plain: null, queue: [], flying: null, rest: 0, waking: 0, squeezed: { pred: 0, index: 0 }, thin: phone(), idle: false, timer: 0, run: "", gate: null, gone: false, wait: MAKE_OUT };
      let stream;
      try { stream = await navigator.mediaDevices.getUserMedia({ audio: true }); }   // as the hub's dictation asks for it
      // (the system gives the browser itself no microphone - Chrome says so in the error's words: another place to allow it in)
      catch (e) { return e?.name !== "NotAllowedError" ? "mic_none" : /system/i.test(e?.message || "") ? "mic_system" : "mic_denied"; }
      if (c.gone) { for (const track of stream.getTracks()) track.stop(); return "off"; }
      on.granted?.();   // the microphone is open: what comes next is the hub's answer
      c.stream = stream;
      watch(c);
      try { return await connect(c); } catch { return c.gone ? "off" : "failed"; }
    },
    quiet: () => (now?.sound?.state === "running" ? performance.now() - sounded : 0),   // ms the person has been silent
    noisy: () => !!now?.gate?.noisy(),
    until: () => until,   // the sound up to this moment has been looked through
    run: () => now?.run || "",
    patience: () => (now?.wait || MAKE_OUT) + SPARE,   // ms in which the hub tells what a sound was, or that it was not made out
    device: () => now?.stream?.getAudioTracks()[0]?.label || "",   // the microphone by the name the browser gives it
    // the page has waited that long and said "not made out" itself: the sounds so far have had their end
    lose() { if (now) now.lost = now.begun; },
    // a line of the owner's trace of the talk (modules/voice/trace.py): what was heard, what the plate said, what went where.
    // Only where the owner has turned the trace on: else nothing of it leaves the page
    trace(row) {
      if (now?.trace && now.run) fetch("/api/dive/trace", { method: "POST", keepalive: true, headers: HEAD, body: JSON.stringify({ run: now.run, ...row }) }).catch(() => {});
    },
    // file - the mark of a file the hub read for this very phrase (read): it goes to the model with it
    ask: (no, text, ctx, file = "") => post("/api/dive/ask", { run: now?.run || "", no, text, ctx, ...(file ? { file } : {}) }),
    // a file the model asked to read: the hub reads it for the model, the page is told where it is (modules/web/diveread.py)
    read: (path, cwd) => post("/api/dive/read", { run: now?.run || "", path, cwd }),
    // nobody waits for the answer about a phrase any more
    drop: (no) => { if (now?.run) post("/api/dive/drop", { run: now.run, no }); },
    // the strip cannot be seen: nothing is heard
    // (back in sight, the sound is taken again at once: the first words of what is said do not wait for the timer)
    hear(yes) {
      const track = now?.stream?.getAudioTracks()[0];
      if (track) track.enabled = yes;
      if (!yes) now?.gate?.end();
      else if (track && now.sound?.state === "running") now.idle = false;
    },
    // a line for the hub's log: numbers and codes, never a word; the page may be on its way out
    log: (line) => { fetch("/api/dive/log", { method: "POST", keepalive: true, headers: HEAD, body: JSON.stringify(line) }).catch(() => {}); },
    stop() { close(now); },
  };
  return api;
}
