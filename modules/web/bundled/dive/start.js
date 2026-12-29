// The plate before the voice listens (the design of 2026-12-29): the model that hears is not on the hub yet. The hub offers
// it with its size, a press downloads it, the plate says how it goes in one line that changes in place, and then asks for
// the microphone by one more press - a microphone that turned on by itself after minutes of a download would hear a room
// nobody is speaking in. The plate's cross closes the plate and the download goes on; opened again it shows the same step.
// What the hub says of the model: GET /api/dive ("model" under why) and GET, POST /api/dive/model (modules/web/divemodel.py).
const EVERY = 1000, AWAY = 3000;   // ms between two looks at the download: the plate is open; it is closed
const LOST = 10_000;               // ms without an answer of the hub: "The connection is lost", until it answers
const DEAF = 8000;                 // ms a cancel is waited for when the hub does not say it has heard it
const HEAD = { "Content-Type": "application/json", "X-Hub": "1" };
const WHY = { network: "net", broken: "broken", http: "server", checksum: "damaged", space: "space", check: "start", check_later: "late", ffmpeg: "ffmpeg" };
const CANNOT = { platform: "get_none", lang: "get_lang", ffmpeg: "get_ffmpeg" };
const mb = (bytes) => Math.max(1, Math.round(bytes / 1e6));

// what the plate says of a state of the model → { step — one per look of the line, line, press?: "get" | "cancel" | "again" | "mic" }
export function words(t, st, { stopping = false, lost = false, lang = "en" } = {}) {
  if (lost) return { step: "lost", line: t("web.dive.why_network") };
  if (stopping) return { step: "stop", line: t("web.dive.get_stop") };
  if (st.state === "offer") return { step: "offer", line: t("web.dive.get_offer", { mb: mb(st.size) }), press: "get" };
  if (st.state === "running" && st.other) return { step: "other", line: t("web.dive.get_other") };
  if (st.state === "running" && st.phase === "check") return { step: "check", line: t("web.voicehelp.checking"), press: "cancel" };
  // (read aloud is the step, once - not a number every second)
  if (st.state === "running" && st.total > 0) return { step: "load", line: t("web.voicehelp.downloading", { done: Math.round(st.done / 1e6), total: mb(st.total) }), aloud: t("web.dive.get_begin"), press: "cancel" };
  if (st.state === "running") return { step: "begin", line: t("web.dive.get_begin"), press: "cancel" };
  if (st.state === "ready") return { step: "done", line: t("web.dive.get_done"), press: "mic" };
  if (st.state === "cannot") return { step: "cannot", line: t(`web.dive.${CANNOT[st.why] || "get_none"}`) };
  // the gigabytes a download takes, up to a tenth: "0.9" as the person's language writes it
  const gb = (Math.ceil((st.need || 0) / 1e8) / 10).toLocaleString(lang, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  return { step: "failed", line: t(`web.voicehelp.why_${WHY[st.why] || "other"}`, { gb }), press: "again" };
}

// show(view | null) draws a step on the plate ({ step, line, label?, press? }); listen() turns the microphone on, inside the
// press; refused(code) says another reason the voice cannot start for (why.js); lang - the page's language
export function createStart({ t, show, listen, refused, lang = () => "en", ask = (path, body) => fetch(path, body ? { method: "POST", headers: HEAD, body: JSON.stringify(body) } : {}).then((r) => r.json()) }) {
  let st = null, open = false, timer = 0, stopping = false, stopAt = 0, heard = 0, over = [], going = false;
  let mute = false;   // the hub did not answer the open plate's first look: said so, and asked again
  const LABEL = { get: "web.dive.get", cancel: "web.voicehelp.cancel", again: "web.voicehelp.again", mic: "web.dive.mic_on" };
  const PRESS = { get, again: get, cancel, mic: () => { shut(); listen(); } };

  function draw() {
    if (!open || (!st && !mute)) return;
    const w = words(t, st, { stopping, lost: mute || (going && performance.now() - heard > LOST), lang: lang() });
    // the words that had not gone when the talk broke off stand over the step, as they do over any reason it ended for
    show({ step: w.step, line: [w.line, ...over].join(". "), aloud: w.aloud, ...(w.press ? { label: t(LABEL[w.press]), press: PRESS[w.press] } : {}) });
  }
  function took(next) {
    heard = performance.now(); mute = false;
    // what the download left: the model is here - the hub is asked once more whether the voice can start now, and only then
    // the plate says so (until then the step stands as it was, and is looked at again); with the plate closed nothing comes
    // up, and the next press asks for the microphone at once
    if (st?.state === "running" && next.state === "ready" && open) return recheck(next);
    st = next;
    going = st.state === "running";
    // the cancel has been heard when the download is over; one that reached nobody is not waited for for ever
    if (!going || (!st.stopping && performance.now() - stopAt > DEAF)) stopping = false;
    draw();
    plan();
  }
  async function recheck(next) {
    let can = null;
    try { can = await ask("/api/dive"); } catch { draw(); return plan(); }   // not answered: the next look asks again
    if (!open) { st = next; going = false; return; }
    if (can.ok) { st = next; going = stopping = false; draw(); return plan(); }
    if (can.why === "model") { st = null; return took(can.model); }
    st = next; going = false;
    shut(); refused(can.why || "failed");
  }
  // the next look: while a download goes on, and while the open plate has nothing to say yet (the hub did not answer)
  function plan() {
    clearTimeout(timer);
    if (going || (open && (!st || mute))) timer = setTimeout(look, open ? EVERY : AWAY);
  }
  async function look() {
    try { took(await ask("/api/dive/model")); } catch { mute = !st || mute; draw(); plan(); }
  }
  function get() {
    st = { state: "running" }; going = true; stopping = false; heard = performance.now();   // drawn at once, before the hub answers
    draw();
    ask("/api/dive/model", { get: true }).then(took, plan);
  }
  function cancel() {
    stopping = true; stopAt = performance.now();
    draw();
    ask("/api/dive/model", { cancel: true }).then(took, plan);
  }
  function shut() { open = false; over = []; plan(); }

  return {
    // what GET /api/dive answered: the model is missing, or not (any other answer)
    know(can) { if (can?.why === "model" && can.model) { st = can.model; going = st.state === "running"; heard = performance.now(); plan(); } else if (can && !going) st = null; },
    // the press on the voice's key finds the model missing: the steps, not the microphone
    wanted: () => !!st && st.state !== "ready",
    // left - words of a talk that broke off for the model's sake, which had not gone
    begin(left = []) { open = true; over = left; draw(); look(); },
    close: shut,
    get open() { return open; },
  };
}
