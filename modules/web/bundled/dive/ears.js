// The ears of voice control: the microphone of this browser → OpenAI over WebRTC (the hub passes only the offer and the
// answer, modules/web/diveweb.py), and what comes back through the hub: words as they are said, the finished phrase, what the
// model answers to it, a piece at a time. The first sound is found here, on the sound itself: the words come two seconds later.
import { post } from "/static/js/api.js";
import { createGate } from "./gate.js";

const CONTRACT = 3;    // what the page and its server say to each other (modules/web/diveweb.py): of another number they do not talk
const TICK = 30;       // ms between looks at the level
const LOST = 10_000;   // ms without the hub's server: the microphone goes off

async function offer(pc) {
  await pc.setLocalDescription(await pc.createOffer());
  if (pc.iceGatheringState !== "complete") {
    await new Promise((ok) => {
      pc.addEventListener("icegatheringstatechange", () => { if (pc.iceGatheringState === "complete") ok(); });
      setTimeout(ok, 1500);
    });
  }
  return pc.localDescription.sdp;
}

// on: { speech(start), live(text), final(text), part({no, text}) — the next piece of the model's answer to a phrase, line({no, text, why}) — the
// whole of it, over(why), names() — what the recognizer should know, level?(rms) }
export function createEars(on) {
  // the conversation on the air. Each start has its own, so what answers late finds its own closed, never a newer one: the
  // microphone given after "off" is let go, two starts in a row leave one
  let now = null, until = 0, sounded = 0;

  function close(c) {
    if (!c || c.gone) return;
    c.gone = true;
    clearInterval(c.timer); c.sound?.close().catch(() => {});
    for (const track of c.stream?.getTracks() || []) track.stop();
    c.pc?.close();
    end(c.run);
    if (now === c) now = null;
  }
  // the page may be on its way out: the request outlives it
  const end = (run) => run && fetch("/api/dive/stop", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json", "X-Hub": "1" }, body: JSON.stringify({ run }) }).catch(() => {});

  function listen(c) {
    const sound = c.sound = new AudioContext();
    const wake = () => { if (!c.gone && sound.state !== "running") sound.resume().catch(() => {}); };
    wake(); sound.onstatechange = wake;   // a call or another device took the sound away: it comes back by itself
    const look = sound.createAnalyser(), buf = new Float32Array(look.fftSize = 1024);
    sound.createMediaStreamSource(c.stream).connect(look);
    c.gate = createGate(on.speech);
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
        if (e.k === "live") on.live(e.text);
        else if (e.k === "final") on.final(e.text);
        else if (e.k === "part") on.part?.(e);
        else if (e.k === "line") on.line(e);
      }
      if (c.gone) return;
      if (r.over || !r.events) return on.over(r.over || "failed");
    }
  }

  async function connect(c) {
    c.pc = new RTCPeerConnection();
    c.pc.addTrack(c.stream.getAudioTracks()[0], c.stream);   // its own voice comes back on a track of its own: never played
    c.pc.createDataChannel("oai-events");
    const r = await post("/api/dive/start", { sdp: await offer(c.pc), v: CONTRACT, said: true, names: on.names?.() || [] });
    if (c.gone) { end(r.data?.run); return "off"; }
    if (r.error) return r.data?.why || "failed";
    c.run = r.data.run;
    if (r.data.v !== CONTRACT) return "old";   // the page and its server are of different releases
    await c.pc.setRemoteDescription({ type: "answer", sdp: r.data.sdp });
    if (c.gone) return "off";
    c.pc.addEventListener("connectionstatechange", () => { if (!c.gone && ["failed", "closed"].includes(c.pc.connectionState)) on.over("network"); });
    listen(c);
    follow(c);
    return "";
  }

  return {
    // called inside a press: the microphone is asked for before anything else
    async start() {
      if (!window.isSecureContext) return "https";   // a page over plain http has no microphone at all
      if (!navigator.mediaDevices?.getUserMedia || !window.RTCPeerConnection) return "browser";
      close(now);
      const c = now = { stream: null, pc: null, sound: null, timer: 0, run: "", gate: null, gone: false };
      let stream;
      try { stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } }); }
      catch (e) { return e?.name === "NotAllowedError" ? "mic_denied" : "mic_none"; }
      if (c.gone) { for (const track of stream.getTracks()) track.stop(); return "off"; }
      c.stream = stream;
      stream.getAudioTracks()[0].addEventListener("ended", () => { if (!c.gone) on.over("mic_none"); });   // the headset is gone
      try { return await connect(c); } catch { return c.gone ? "off" : "failed"; }
    },
    quiet: () => (now?.sound?.state === "running" ? performance.now() - sounded : 0),   // ms the person has been silent
    noisy: () => !!now?.gate?.noisy(),
    until: () => until,   // the sound up to this moment has been looked through
    run: () => now?.run || "",   // the talk on the air, by the server's name
    ask: (no, text, ctx) => post("/api/dive/ask", { run: now?.run || "", no, text, ctx }),
    // nobody waits for the answer about a phrase any more
    drop: (no) => { if (now?.run) post("/api/dive/drop", { run: now.run, no }); },
    // the strip cannot be seen: nothing is heard
    hear(yes) { const track = now?.stream?.getAudioTracks()[0]; if (track) track.enabled = yes; if (!yes) now?.gate?.end(); },
    // a line for the hub's log: numbers and codes, never a word (book.js); the page may be on its way out
    log: (line) => { fetch("/api/dive/log", { method: "POST", keepalive: true, headers: { "Content-Type": "application/json", "X-Hub": "1" }, body: JSON.stringify(line) }).catch(() => {}); },
    stop() { close(now); },
  };
}
