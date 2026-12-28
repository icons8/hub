// Remarks with pictures (spec d4041261): "remark …, snap" keeps the words and one frame of the chosen window, "that's all for
// design" puts the list with its pictures into that session's field. A frame is taken when the person stops talking and is
// wiped unless they asked for it; before the message goes, pictures live in this tab's memory only.
import { S } from "/static/js/state.js";
import { boxes } from "/static/js/boxes.js";
import { addFiles, withoutMark } from "/static/js/attachments.js";
import { createBook, createReader, lead } from "./notes.js";
import { tail } from "./phrases.js";
import { createLittle, supported } from "./pip.js";

const SIDE = 2000;       // px, the longer side of a kept picture: a bigger one the model gets scaled down anyway
const FRAMES = 3, FRAME_MS = 15000;   // frames waiting for their words, and for how long
const UPLOAD_MS = 60000;
const SOON = 600;        // ms: the text of words never comes sooner after them than this
const KEPT = "hub.dive.notes";        // the words outlive a reload of the page, the pictures do not

export function attach(dive, hub) {
  const { t, el } = hub;
  const d = (key, p) => t(`web.dive.shot_${key}`, p);
  const reader = createReader((k) => d(`say_${k}`)), book = createBook();
  let track = null, asking = false, lost = false, failed = false, lastPicture = null, frames = [], back = 0, turning = 0, moving = 0, reloaded = false, awake = false;

  const little = createLittle({ el, t, onStop: () => dive.stop(), onOff: () => dive.turn(!dive.on), onName: (name) => dive.pick(name),
    onSeen: () => dive.on && dive.seen(), onClose: () => release(true) });

  // ---- the chosen window
  const live = () => !!track && track.readyState === "live" && little.open;

  function release(told) {
    const had = !!track;
    if (track) { track.onended = null; track.stop(); track = null; }
    if (little.video) little.video.srcObject = null;
    frames = [];
    if (!had) return;
    lost = true;
    little.picture(null);
    if (!told || !dive.on) return;
    dive.say({ ...offer("lost"), aside: true });
    if (!dive.runner.busy()) little.say(calm(offer("lost")));   // the strip may keep the outcome of a stop, here it is about the window
  }
  const offer = (key) => ({ line: d(key), more: d("pick"), press: pick, stay: true });

  // a press: the small window first, the browser's own question right after it
  async function pick() {
    if (!supported()) return dive.say({ line: t("web.dive.shot_unsupported"), stay: true });
    if (asking) return;
    asking = true;
    try {
      try { await little.show(); } catch { return dive.say({ line: d("unsupported"), stay: true }); }
      little.say(calm({ line: d("asking"), more: d("asking_more") }));
      const next = await capture();
      if (!little.open || !dive.on) return next.stop();   // closed while the browser was asking
      release(false);
      track = next; lost = failed = false;
      track.onended = () => release(true);
      await watch(track);
      picture();
      dive.say({ ...tale(), stay: true });
    } catch (e) {
      if (!dive.on) return;
      if (/system/i.test(e.message)) dive.say({ line: d("system"), more: d("system_more"), stay: true });   // macOS keeps screen recording to itself
      else if (e.name === "NotAllowedError" || e.name === "AbortError") dive.say(live() ? tale() : offer("none"));
      else dive.say({ line: d("refused"), stay: true });
    } finally { asking = false; }
  }
  async function capture() {
    const want = { video: { displaySurface: "window", frameRate: { max: 10 } }, audio: false, selfBrowserSurface: "include", surfaceSwitching: "exclude" };
    let stream;
    try { stream = await navigator.mediaDevices.getDisplayMedia(want); } catch (e) {
      if (e.name !== "InvalidStateError") throw e;   // the press was in the small window, and this browser counts it there only
      stream = await little.window.navigator.mediaDevices.getDisplayMedia(want);
    }
    return stream.getVideoTracks()[0];
  }

  // A still window sends its first frame once, and it can come before the video is there to take it (seen once in some
  // seventy starts of Chrome): with nothing to show the video asks for the window anew. Without a frame the choice still
  // stands, "snap" then says that it took nothing
  async function watch(one) {
    for (let i = 0; i < 5 && track === one && little.video; i++) {
      const v = little.video;
      v.srcObject = new MediaStream([one]);
      v.play().catch(() => {});
      for (let end = performance.now() + 600; performance.now() < end; await new Promise((r) => setTimeout(r, 30))) if (v.readyState >= 2 && v.videoWidth) return;
    }
  }

  // ---- frames
  function frame() {
    const v = little.video;
    if (!live() || !v || v.readyState < 2 || !v.videoWidth) return null;
    const k = Math.min(1, SIDE / Math.max(v.videoWidth, v.videoHeight));
    const c = new OffscreenCanvas(Math.round(v.videoWidth * k), Math.round(v.videoHeight * k));
    c.getContext("2d").drawImage(v, 0, 0, c.width, c.height);
    return c;
  }
  function quiet() {
    const c = frame();
    if (!c) return;
    const f = { at: Date.now(), c };
    frames = [...frames, f].slice(-FRAMES);
    setTimeout(() => { frames = frames.filter((x) => x !== f); }, FRAME_MS);
  }
  // the frame of these words: the last one not later than their end; everything up to it is wiped. The text comes a second
  // or two after the words: a frame of just now is of the next ones already (alone, it is the only one there is)
  function frameOf(at) {
    const old = frames.filter((f) => !at || f.at <= at - SOON);
    const mine = old.length ? old : frames.slice(0, 1);
    frames = frames.filter((f) => !mine.includes(f));
    return mine.at(-1)?.c || null;
  }
  const picture = () => little.picture(live() ? lastPicture || "live" : null, { pale: failed });

  // ---- what the line says about the list
  function tale() {
    const last = book.items.at(-1), n = book.size;
    if (failed) return { line: d("failed"), more: last?.text || "" };
    if (last?.pictures.length) return { line: d("taken", { n: book.pictures }), more: last.text, ...(live() ? {} : again()) };
    if (live()) return { line: last ? d("without", { n }) : d("chosen"), more: d("say") };
    if (!supported()) return { line: last ? d("noted", { n }) : d("started"), more: d("unsupported") };
    return { ...offer(lost ? "lost" : "none"), ...(last ? { line: d("without", { n }) } : book.open ? { line: d("started") } : {}) };
  }
  const again = () => (supported() ? { line: d("lost"), more: d("pick"), press: pick, stay: true } : {});
  const calm = (v) => ({ mode: "answer", word: t("web.dive.answer"), sign: "wave", stay: true, more: "", ...v });

  // the words, for the next load of the page
  function keep() {
    try {
      if (!book.size) return sessionStorage.removeItem(KEPT);
      sessionStorage.setItem(KEPT, JSON.stringify(book.items.map((x) => [x.text, x.pictures.length])));
    } catch {}
  }
  function recall() {
    let had = [];
    try { had = JSON.parse(sessionStorage.getItem(KEPT)) || []; } catch {}
    for (const [text] of had) if (text) book.add(text, null);
    reloaded = had.some(([, n]) => n);
    keep();
  }

  // ---- steps for the runner
  // wanted — a picture was asked for with these words; c — its frame, or null: it was not taken
  function note(text, { wanted = false, c = null } = {}) {
    let item = null, added = null, made = false;
    return { id: "note", text,
      run() {
        failed = wanted && live() && !c;
        if (failed) watch(track);
        const pic = c && { file: c.convertToBlob({ type: "image/png" }) };
        // "snap" on its own goes to the remark said last
        const last = book.items.at(-1);
        if (!text && last) { item = last; if (pic) item.pictures.push(added = pic); }
        else if (text || pic) { item = book.add(text, pic); made = true; }
        if (c) lastPicture = c;
        keep(); picture();
      },
      check: () => book.items.includes(item) || failed,
      told: tale,
      undo() {
        if (!book.items.includes(item)) return "kept";
        if (made) book.drop(item); else if (added) item.pictures = item.pictures.filter((p) => p !== added);
        failed = false; lastPicture = null;
        keep(); picture();
        return "undone";
      } };
  }

  // the whole list into the open session's field, as a draft; not a part of it: a picture that did not get to the hub
  // brings the list back
  function collect(name) {
    let items = null, text = "", mine = [];
    const now = () => S.drafts[name] || "";
    const out = () => {
      S.pending[name] = (S.pending[name] || []).filter((p) => !mine.includes(p));
      S.drafts[name] = ""; text = ""; delete S.dictated[name];
      book.back(items); keep();
      boxes.get(name)?.refresh();
    };
    return { id: "collect", name, target: () => document.querySelector("#main form.composer"),
      guard: () => S.cur?.name === name && !!boxes.get(name) && book.size > 0 && dive.fieldFree(name),
      async run() {
        let n = 0;
        moving++;   // out of the list and not in the field yet: the page does not reload over the pictures here either
        try {
          items = book.take();
          const files = await Promise.all(items.map((x) => Promise.all(x.pictures.map((p) => p.file))));
          if (!dive.fieldFree(name)) { book.back(items); return; }
          items.forEach((x, i) => {
            S.drafts[name] = now() + lead(i, items);
            // one by one: each puts its mark at the end of the words it belongs to
            for (const f of files[i]) addFiles(name, [new File([f], `remark-${++n}.png`, { type: "image/png" })]);
          });
        } finally { moving--; hold(); }
        boxes.get(name)?.refresh();
        text = S.dictated[name] = now(); mine = (S.pending[name] || []).slice(-n || Infinity);
        keep();
        const end = Date.now() + UPLOAD_MS;
        while (mine.some((p) => !p.meta && !p.failed) && Date.now() < end) await new Promise((r) => setTimeout(r, 50));
        const bad = mine.filter((p) => p.failed);
        if (bad.length && now() === bad.reduce((s, p) => withoutMark(s, p), text)) out();
      },
      check: () => !!text && now() === text,
      undo() { if (!text || now() !== text) return "kept"; out(); return "undone"; } };
  }

  function phrase({ text, at }) {
    const got = reader.read(text, { open: book.open, live: live() });
    const c = frameOf(at);
    if (!got) return null;
    if (got.kind === "start") { book.begin(); dive.say({ ...tale(), stay: true }); return true; }
    if (got.kind === "collect") {
      const names = got.to ? dive.names(got.to) : S.cur ? [S.cur.name] : [];
      if (!book.size || names.length !== 1) return null;   // whose it is, the listening part asks
      return [dive.acts.open(names[0]), collect(names[0])];
    }
    if (got.kind === "shot" && !live() && !book.size) { book.begin(); dive.say({ ...tale(), stay: true }); return true; }
    return [note(got.text || "", { wanted: got.shot, c: got.shot ? c || frame() : null })];
  }

  // what the small model made of a phrase: a remark that goes on the list, or whose the list is
  function plan(steps, text) {
    const [kind, id, anchor] = steps.length === 1 ? steps[0] : [];
    if (kind === "note") { const own = tail(text, anchor); return own && [note(reader.clean(own))]; }
    if (kind === "collect" && book.size && (S.snap?.sessions || []).some((s) => s.name === id)) return [dive.acts.open(id), collect(id)];
    return null;
  }

  // the strip's view for the small window; with nothing to say there it tells where the list stands
  // the pictures live in this tab only: while the voice is on and the list has some, the page does not reload under them by itself
  // (js/api.js pageHolds). Off, or five minutes with nothing said, and the hub's update goes on
  // The mark is one for the page: another plugin's is neither covered nor taken away
  function hold(on = dive.on) {
    const root = document.documentElement, mark = root.getAttribute("data-hub-hold"), yes = moving > 0 || (on && book.pictures > 0);
    if (yes && mark === null) root.setAttribute("data-hub-hold", "remarks");
    else if (!yes && mark === "remarks") root.removeAttribute("data-hub-hold");
  }
  function show(view) {
    hold();
    clearTimeout(back);
    if (!awake) {   // the first one since the microphone was turned on
      awake = true;
      picture();
      if (reloaded) { reloaded = false; dive.say({ line: d("reloaded"), more: supported() ? d("pick") : "", press: supported() ? pick : null, stay: true }); return; }
    }
    if (!little.open) return;
    const n = view.mode === "sending" && dive.draft?.files?.length;
    if (n) view = { ...view, more: d("sending", { n }) };
    else if (view.mode === "acting" && view.more) view = { ...view, more: d("how") };   // Esc and a click on another program do not get here
    else if (!view.line && !view.act && !view.more) view = { ...view, ...tale() };
    else if (view.mode === "answer" && !view.stay) {   // the line here never goes empty: after an answer, where the list stands
      view = { ...view, stay: true };
      back = setTimeout(() => little.say(calm(tale())), 8000);
    }
    little.say(view);
    if (view.sign === "ring") ring();
  }
  // the time left to take the send back runs round the stop here too
  function ring() {
    clearInterval(turning);
    turning = setInterval(() => { if (!little.ring(dive.cloud.root.style.getPropertyValue("--dive-ring"))) clearInterval(turning); }, 40);
  }

  recall();
  return {
    phrase, plan, show, pick,
    mine: (text) => book.open || !!reader.read(text, { open: book.open, live: live() }),   // each remark is a phrase of its own
    speech: (start) => { if (!start) quiet(); },
    notes: () => book.open,
    seen: () => little.seen(),
    off() {
      hold(false);   // not while the pictures are on their way to the field
      awake = false;
      release(false);
      clearTimeout(back);
      little.say({ mode: "off", word: "", sign: "", line: d("off"), more: d("on"), press: () => dive.turn(true) });
    },
  };
}
