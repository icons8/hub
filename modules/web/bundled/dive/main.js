// Voice control of the page (spec d4041261): the person speaks, the hub opens, searches, scrolls and puts words into a
// field, and a strip over the page shows every moment who is in control. Experimental: off until turned on in
// Settings → Plugins (default_off), and only in a build that has the ears (GET /api/dive); the microphone is turned on only by the person's press.
//
// What was heard goes: the first sound → everything freezes (and a send is cancelled); the live words → "stop"; the finished
// phrase → the page's own phrases, then the parts attached (remarks with pictures), then the small model: it looks at the page
// and reads the hub, does what was asked step by step and answers (loop.js). What it reads for an answer goes to OpenAI with
// the phrase: the end of the feed of the session asked about, the list's lines, the words on the screen; never the secrets.
import { acts, fieldFree } from "/static/js/pageacts.js";
import { go } from "/static/js/dialogs.js";
import { ago } from "/static/js/dom.js";
import { shortEngine } from "/static/js/engines.js";
import { S } from "/static/js/state.js";
import { setLiveKey } from "/static/js/livekey.js";
import { createBook } from "./book.js";
import { createCloud } from "./cloud.js";
import { createEars } from "./ears.js";
import { GUARD, release as unguard } from "./controls.js";
import { going } from "/static/js/drafts.js";
import { settled } from "./look.js";
import { after, called, context, here, live as alive, obey, places, pressable, spoken, theirs } from "./intents.js";
import { createJoin, glue, LEAST, MOST, WAIT } from "./join.js";
import { createLoop, meant } from "./loop.js";
import { createPhrases, ending, plain, without } from "./phrases.js";
import { createPass, hubName, reader } from "./pass.js";
import { createSteady, face } from "./plate.js";
import { createRunner } from "./plan.js";
import { createQuick } from "./quick.js";
import { headline, known, reads } from "./reads.js";
import { attachSend } from "./send.js";
import { attach as remarks } from "./shots.js";
import { createSoon } from "./soon.js";
import { createSounds } from "./sounds.js";
import { NAME, said, undone, unheard, which } from "./words.js";
import { trouble } from "./why.js";

const TOUCH = matchMedia("(pointer: coarse)");
const MODIFIERS = new Set(["Shift", "Control", "Alt", "Meta", "CapsLock", "Fn"]);
const LOOK = 150;            // ms the light stands on the target before the step, so that the eye finds it
const SILENT = 3000;         // ms after the person fell silent: no text came of that sound
const LONGER = 1500;         // ms more when these words go on with others that wait for them
const VOICE = 250;           // ms: a shorter sound is a knock, not a word that was not made out
const DEAF = 3;              // sounds in a row with no text for any: the words do not come through at all
const HOLD = 2000;           // ms a plan stands still while somebody speaks: a "stop" is heard by then, talk nearby may go on for long
const SETTLED = 900;         // ms the live words stay the same: they are being worked on, and the plate says so
const STEADY = 3500;         // ms: the finished text is not coming (a noise with no end to it), the live words are the phrase
const MISS = 5000, OFFER = 9000;   // ms the plate says that nothing was made out; that it was taken for a talk nearby, with the press
const TYPING = 2000;         // ms since the last key: the person is typing, the page is not theirs to lose
const TAIL = 8000;           // ms after the person fell silent: the text of those words may still come
const SOON = 600;            // ms: no text comes sooner than this after its words, so it is not of the words that ended just now
const PLAN = 12_000;         // ms the small model may be silent about a phrase
const WHOLE = 90_000;        // ms for all its rounds about one
const ANSWER = 60_000;       // ms the strip's own question waits for a "yes": a later one is not about it
const FRESH = 60_000;        // ms an answer or a place is still what "it" and "more" are about
const RIPE = 900;            // ms of silence before words are passed on: sooner the person may only be taking a breath
const IDLE = 5 * 60_000;     // ms with nothing said to the hub: the microphone goes off by itself

export function createDive(hub, { ears = createEars, parts = [attachSend], changed = () => {}, steady = {}, direct = true } = {}) {   // direct: false — every page is as one with no session open (the tests of the model's way)
  const t = hub.t, words = createPhrases(t), quick = createQuick(t, createSounds(t));
  let on = false, first = true, heard = "", note = null, shown = null;
  let no = 0, closed = 0, starts = 0, stopped = 0;   // phrases and beginnings of speech; those up to the last stop are closed
  let begun = [];              // stretches of speech whose text has not come yet: { from, to } (to 0 — still going on)
  let doubt = "", stoppedAt = 0;   // after a stop: "tail" — text of the words before it may still come, "word" — of the stop word itself
  let talking = false, soundFrom = 0, soundTo = 0, quiet = 0, silent = 0, idle = 0, typed = 0, hands = 0, saidFrom = 0, round = 0;
  const asked = new Map();     // phrase number → what the model is doing about it: { no, text, ahead, then, acted, doing, plan }
  const ends = [];             // who waits for the end of a plan: { no, ok }
  let led = null;              // the place a longer request began with, opened ahead: { id, plan }
  let held = null;             // an answer that waits for what a newer phrase turns out to be
  let latest = 0;              // the newest phrase answered on the plate
  let spoke = 0;               // when the hub last said or did something for the person
  let before = [];             // the last phrases and the sessions they were about: "open it", "ask him"
  let ahead = false;           // a request is done by its live words: the person has fallen silent already
  let question = null;         // { yes(), names?: (name) → void }
  let missed = null;           // a line about a phrase nothing was done for: { line, press, label }; it stands beside an answer, not over it
  let voiced = "", settledAt = 0, stood = null;   // the live words since the last finished text; when they stopped changing; the ones taken for the phrase
  let tail = "", since = "", open_ = 0;   // the live words since the last beginning of speech; those of the sounds before it, still without a text; the wait for the end of a phrase broken off
  let spokenAt = null;         // the session on the screen when the person began to speak; "" — there was none, null — not known
  let memo = null;             // whom the last words are said to: { text, open, at, to }
  let doneAt = 0, passedAt = 0;   // when the page was last changed for the person, when words of theirs were last passed on
  let lately = "";             // the last finished text
  let worded = false;          // words have come of the sound that goes on now
  let turnOf = 0;              // when the plate last had something new to say
  let focus = "", draft = null;   // the session last spoken of; the draft put by voice: { name, text, files? }
  const named = (name) => NAME + name + NAME;

  // the light and the pointer on what the step is about to touch
  async function near(step) {
    const target = step.target?.();
    if (!target || step.swift) return cloud.aim(null);   // a plain request: what it opens is the answer by itself
    target.scrollIntoView?.({ block: "nearest" });
    await cloud.aim(target);
    await new Promise((r) => setTimeout(r, LOOK));
  }
  let cold = 0;
  const runner = createRunner({
    async approach(step) {
      await near(step);
      await step.hold?.();
    },
    changed(st) {
      clearTimeout(cold);
      // what was said against it may be with the model: then it waits for the answer
      if (st.mode === "frozen") cold = setTimeout(function go() { if (weighed()) cold = setTimeout(go, HOLD); else runner.thaw(); }, HOLD);
      if (["done", "stopped"].includes(st.mode)) turnOf = Date.now();
      for (const e of ends.filter((x) => st.no > x.no || (st.no === x.no && ["done", "stopped", "idle"].includes(st.mode)))) { ends.splice(ends.indexOf(e), 1); e.ok(st); }
      if (!on) return;
      if (st.mode === "done" || st.mode === "stopped") first = false;
      if (st.mode === "done" || st.mode === "stopped") note = null;
      draw();
      if (st.mode === "done") spoke = doneAt = Date.now();
      const end = st.mode === "done" && st.results.at(-1), no = st.mode === "stopped" && st.results.find((r) => r.step.refused);
      if (no) return say({ line: t("web.dive.press_only"), aim: no.step.target?.() });
      if (end?.id === "collect") draft = { name: end.step.name, text: S.drafts[end.step.name], files: [...(S.pending[end.step.name] || [])] };   // the remarks put into a field
      if (end && draft && ["write", "collect"].includes(end.id)) say({ line: t("web.dive.send_ready", { name: named(draft.name) }), more: t(sendable() ? "web.dive.send_how" : "web.dive.send_press"), stay: true });
    },
  });
  const cloud = createCloud({ el: hub.el, t, onStop: stop, onClose: shut, onName: pick, onRead: read, ...("swap" in steady ? { swap: steady.swap } : {}) });
  const plate = createSteady((v) => { cloud.show(v); for (const p of attached) p.show?.(v.whole); }, steady);
  const mic = ears({ speech, live, final, call: (e) => loop.call(asked.get(e.no), e), part: (e) => loop.part(asked.get(e.no), e.text), answer: (e) => loop.answer(asked.get(e.no), e), over: (why) => turn(false, why), names: spoken, level: (v) => cloud.level(v) });
  const unfinished = (text) => words.broken(text) && !quick.question(text);
  // the words before a pause and after it are one request, unless they stand on their own
  const join = createJoin({ unfinished, alone: (text) => !!words.kind(text) || words.stops(text) || attached.some((p) => p.mine?.(text)), denies: (text) => words.stops(text) || words.denies(text) });
  const loop = createLoop({ reads, act, end, reply: (id, text, ok) => mic.tell?.(id, text, ok), busy: (a, words) => (words && asked.has(a.no) && a.no === no ? show(a, words) : draw()) });
  const book = createBook({ log: (line) => mic.log?.(line), quiet: (e) => idling() && turnOf < e.came, silent: (e) => miss(unheard(t, e.text).line, e) });
  // the finished text is written a little otherwise: "DevOps" and "Dev Ops?" are the same words
  const same = (a, b) => plain(a).replaceAll(" ", "") === plain(b).replaceAll(" ", "");
  // a plain request by the live words, and any other sent to the model ahead of its finished text
  const soon = createSoon({ quiet: mic.quiet,
    read(text) {
      if (question || doubt || starts <= stopped) return null;
      if (unfinished(text)) return { wait: true };
      if (kindOf(text) === "undo") return { do: "undo", key: "undo", sure: true, brief: true };
      return kindOf(text) || (words.undoing(text) && !opened()) ? null : request(text);
    },
    ripe: (text) => (goesTo(text) ? RIPE : 0),
    act(got) {
      const was = runner.state().no;
      awake(); closed = no; forget(); ahead = true;
      try { obeyed(got, heard); } finally { ahead = false; }
      return runner.state().no === was ? 0 : runner.state().no;   // an answer or a question has begun no plan: nothing to take back
    },
    ask: (text) => (!question && !doubt && starts > stopped && !kindOf(text) && goesTo(text) ? ahead_(text) : question || doubt || words.kind(text) || starts <= stopped || plain(text).split(" ").length < 2 || quick.begun(text) || quick.retold(text) || attached.some((p) => p.notes?.()) ? 0 : inquire(text, true, aboutOne(text))),
    drop: (n, past) => (!passes.has(n) ? drop(n) : past || passing.cancel(passes.get(n))), same });
  // somebody is speaking: a plan goes on only after the end of these words
  const thaw = () => { if (!talking) runner.thaw(); };
  const sendable = () => attached.some((p) => p.send && p.ready());

  // --- what the strip shows: the runner's state, else a line of our own, else what is being heard
  function draw() {
    if (!on) return;
    const st = runner.state();
    const quiet = { mode: "listening", word: t("web.dive.listening"), sign: "wave", line: "", more: "" };
    // what is being said is not printed: the wave shows that it is heard
    const view = () => {
      const own = ownOf(st);
      const at = question ? null : [...asked.values()].findLast((a) => !a.ahead && !a.over && note?.no !== a.no);
      const hearing = !question && { mode: "thinking", word: t("web.dive.deciding"), sign: "dots", line: "", more: "" };
      const thinking = at && { mode: "thinking", word: t("web.dive.deciding"), sign: "dots", line: looking(at.doing), more: "", act: true };
      const now = (own?.act && own) || (!note && own?.stay && own) || thinking || (made() && hearing) || note || own || (sounded() && hearing) || quiet;
      if (!missed || now.act || now === hearing) return now;
      if (now === quiet) return { ...quiet, mode: "answer", stay: true, ...missed };
      // the names to choose from and the press of an answer stay
      if (now.press && !now.label) return { ...now, line: `${missed.line}. ${now.line}` };
      if (now.mode === "ask" && !now.press) return { ...now, more: [missed.line, now.more].filter(Boolean).join(". "), press: missed.press, label: missed.label };
      return now.mode === "ask" || !missed.press ? { ...now, more: [missed.line, now.more].filter(Boolean).join(". ") } : { ...now, more: missed.line, press: missed.press, label: missed.label };
    };
    const now = view(), voiced_ = voice();
    if (now !== quiet && !talking) book.seen();
    // a sound with no words in it does not touch the plate: what is held up by it is shown as it was
    const own = ownOf(st.mode === "frozen" && !voiced_ ? { ...st, mode: "acting" } : st);
    plate.show({ ...face(t, { own, note, missed, voice: voiced_, thinking: now.mode === "thinking" && now, held: !!note, to: attached.some((p) => p.notes?.()) ? "" : reader(opened()) }), voice: talking, whole: voiced_ ? under(now, quiet) : now });
    if (["answer", "ask", "stopped"].includes(now.mode)) for (const e of book.open) if (turnOf >= e.came) book.close(e, (!runner.busy() && note?.how) || now.mode);
  }
  // what is being done: words on their way to a session, else the steps of the page; what can be stopped comes first
  function ownOf(st) {
    const p = passing.view(), steps = st.mode === "stopped" && st.no === seenStop ? null : said(t, st, { first, touch: TOUCH.matches });
    return p && (p.act || !steps?.act) ? p : steps;
  }
  // somebody is speaking: words of it have come. A knock, a cough or music has none
  const voice = () => talking && worded;
  // while the person speaks the plate says first that it listens; what it was saying stands under that, with its presses
  function under(now, quiet) {
    if (now === quiet) return now;
    const more = [now.line || (now.mode === "thinking" ? "" : now.word), now.press && !now.label ? "" : now.more].filter(Boolean).join(". ");
    return { ...quiet, sign: now.act ? "stop" : quiet.sign, more, act: now.act, press: now.press, label: now.press ? now.label || now.more : "" };
  }
  // the words have been said and are being made out: the finished text is still to come
  const made = () => !doubt && !talking && !!voiced && settledAt > 0;
  const unsaid = () => begun.filter((b) => b.to && !b.told && b.ms >= VOICE);   // sounds like a voice whose text has not come
  const sounded = () => !doubt && !talking && unsaid().length > 0;
  // a phrase said while a plan was going on is still with the model
  const weighed = () => [...asked.values()].some((a) => !a.ahead && a.then !== "answer" && a.held && a.held === runner.state().no);   // a question is not against it
  // nobody works on anything and the plate has nothing of its own to say
  const idling = () => !runner.busy() && !passing.busy() && !passing.sending() && !question && ![...asked.values()].some((a) => !a.ahead);
  // an answer has been on the plate for its time: it does not come back with the next line
  function read(what) {
    if (!on) return shut();   // the bubble says why the voice is off
    if (what === "note") { const q = question; question = note = null; q?.no?.(); seenIt(); }
    const st = runner.state();
    if (st.mode === "stopped") seenStop = st.no;   // it may be gone on with, but its line does not come back
    else if (what === "note" || idling()) runner.rest();
    draw();
  }
  // nothing was done for what was said: the plate says so, and why
  function miss(line, e = null, press = null, label = "") {
    clearTimeout(missing);
    const mine = missed = { line, more: "", press, label };
    missing = setTimeout(function go() { if (missed !== mine) return; if (cloud.held?.()) { missing = setTimeout(go, 1000); return; } missed = null; draw(); }, press ? OFFER : MISS);
    if (e) book.close(e, press ? "not_mine" : "unheard");
    draw();
  }
  let seenStop = 0, missing = 0, torn = false;   // torn — the live words of the phrase being said have lost their beginning
  const seenIt = () => { clearTimeout(missing); missed = null; };
  // it was taken for people talking to each other; one press does it after all
  function notMine(text, e, rule) {
    if (e) e.rule = rule;
    miss(t("web.dive.not_mine"), e, () => insist(text), t("web.dive.do_it"));
  }
  function insist(text) {
    seenIt(); awake(); book.text(text, "insisted");
    inquire(text, false, { ...aboutOne(text), mine: true });
  }
  // what the model is at while the person waits
  function looking(doing) {
    if (!doing) return "";
    return doing.id ? t("web.dive.reading", { name: named(doing.id) }) : t(doing.tool === "read" ? "web.dive.reading_screen" : "web.dive.reading_hub");
  }
  // a line of the strip: an answer goes out by itself, `stay` — it stands until the next request; press — the second line is
  // a button; aside — nobody asked for it now: it does not cover a question or the outcome of a stop
  function say({ line, more = "", stay = false, long = false, mode = "answer", how = "", aim = null, press = null, label = "", aside = false, from = null, session = "" }) {
    if (aside && (question || ["acting", "frozen", "stopped"].includes(runner.state().mode)) && !(runner.state().mode === "stopped" && runner.state().no === seenStop && !question)) return;
    shown = { line, more, stay, long, mode, press, label }; spoke = turnOf = Date.now();
    if (!aside) seenIt();
    note = { mode, word: t(mode === "ask" ? "web.dive.ask" : "web.dive.answer"), sign: "wave", line, more, stay, long, press, label, no, from, how, session };
    draw();
    if (aim) cloud.aim(aim);
  }
  // why the voice went off or did not answer; a code without words of its own is a lost connection
  const reason = (code) => { const key = `web.dive.why_${code}`, line = t(key); return line === key ? t("web.dive.why_network") : line; };
  const tell = (key, args = {}) => say({ line: t(`web.dive.${key}`, { ...args, ...(args.name ? { name: named(args.name) } : {}) }) });
  function ask(line, more, yes, names) {
    say({ line, more, mode: "ask", stay: true });
    const q = question = { yes, names };
    if (yes) setTimeout(() => { if (question === q) { question = null; note = null; q.no?.(); draw(); } }, ANSWER);
  }
  // which of the names said about as clearly: the answer is a name, said or pressed
  function choose(ids, go) {
    const all = places(), near = ids.map((id) => all.find((p) => p.id === id)).filter(Boolean);
    if (!near.length) return say(unheard(t, heard));
    const by = (title) => near.find((p) => p.title === title);
    ask(which(t, near.map((p) => p.title)), t("web.dive.which_more"), null, (title) => { if (by(title)) go(by(title).id); });
    question.said = (text) => { const id = quick.name(text, near); return near.find((p) => p.id === id)?.title || ""; };
    thaw();
  }
  function pick(name) {
    if (question?.names) { const q = question; question = null; note = null; q.names(name); } else go(name);
  }
  // the phrase is a name and nothing else: "billing", "to billing", also one the list writes in other letters; not a request
  // of its own ("open billing") and not a refusal ("not billing")
  const nots = new Set(["not", "don", "no", "without", ...t("web.dive.shot_say_not").split(",").map(plain)]);
  function bare(text, name) {
    const said = plain(text), own = plain(name), at = ` ${said} `.indexOf(` ${own} `);
    const words = (at < 0 ? said.split(" ").slice(0, -1) : ` ${said} `.replace(` ${own} `, " ").trim().split(" ")).filter(Boolean);
    return words.length < 2 && words.every((w) => w.length < 4 && !nots.has(w));
  }

  // --- stopping
  // words whose text has not come; what is older than TAIL was no speech
  function owed() {
    const old = Date.now() - TAIL;
    begun = begun.filter((b) => !b.to || b.to > old);
    return begun.some((b) => !b.told);
  }
  // a text has come: it is of the first words, and of all that ended early enough to be a part of the same phrase
  function came() {
    owed();
    const first = begun[0], cut = Date.now() - SOON, left = begun.filter((b) => !b.to || (b !== first && b.to > cut));
    saidFrom = begun.filter((b) => !left.includes(b)).at(-1)?.from || Date.now();
    begun = left;
  }
  function stop() {
    // what was said before the stop and has not come as text yet may come later and look like the next phrase
    const was = question || join.waits || unsaid().length > 0 || [...asked.values()].some((a) => !a.ahead);
    if (!doubt && owed()) doubt = "tail";
    begun = talking ? begun.slice(-1) : [];
    closed = no; stopped = starts; stoppedAt = Date.now(); forget(); held = null; question = null; heard = ""; hushed();
    note = null; seenIt(); soon.reset(); apart();
    const passed = passing.stop();
    if (passing.sending()) { runner.stop(); return say({ line: t("web.dive.too_late") }); }
    if (!runner.stop() && !passed) { if (was) say({ line: t("web.dive.stopped") }); else draw(); }
  }
  // the word "stop" itself: with nothing to stop it is answered too
  function halted(entry, now = true) {
    book.close(entry, "stopped", "stop");
    if (now) stop();
    if (runner.state().mode !== "stopped" && passing.view()?.mode !== "stopped" && !passing.sending()) say({ line: t("web.dive.stopped") }); else draw();
  }
  // the words before a pause wait for nothing more
  function apart() { clearTimeout(open_); join.drop(); for (const b of begun) b.on = false; }
  const hushed = () => { clearTimeout(still); voiced = ""; settledAt = 0; torn = false; };
  let still = 0, lived = 0, took = null;   // lived — the plan the phrase of now has done by its live words; took — what was taken back of the first half of a request, and when

  // nobody waits for the model about this phrase, about any phrase up to this one
  function drop(n) { const a = asked.get(n); if (!a) return; if (a.ahead && note?.from === a) note = null; asked.delete(n); loop.drop(a); mic.drop?.(n); book.close(a.entry, a.no <= closed ? "stopped" : "newer"); }
  function late() { const h = held; held = null; if (h && h.a.no >= latest) show(h.a, h.words); }
  function forget(upTo = no) { for (const n of [...asked.keys()]) if (n <= upTo) drop(n); }

  const recent = () => (Date.now() - spoke < FRESH ? focus : "");   // what "it" and "more" are about

  // --- hearing
  // ms — how long the sound was, without the silence it was ended by; still — that silence
  function speech(start, ms = Date.now() - soundFrom, still = 0) {
    clearTimeout(silent);
    if (start) {
      if (doubt && !talking && Date.now() - Math.max(stoppedAt, quiet) > TAIL) doubt = "";   // the text it waited for never came
      const on = goesOn();
      talking = true; worded = false; lately = ""; soundFrom = Date.now(); starts += 1; since = on ? `${since} ${tail}`.trim() : ""; tail = "";
      heard = on && (heard || join.half?.text) ? `${heard || join.half.text} ` : "";
      begun.push({ from: Date.now(), to: 0, on });
      if (!on) spokenAt = opened();
      if (!voiced) torn = false;
      if (on) soon.more(); else soon.next();
      runner.freeze(); for (const p of attached) p.speech?.(true);
      return draw();
    }
    talking = false; quiet = Date.now(); soundTo = quiet - still; book.sound(false, still);
    if (begun.length) Object.assign(begun.at(-1), { to: Date.now(), ms, typed: typed > soundFrom });
    for (const p of attached) p.speech?.(false);
    // a sound with no words in it: a cough, a door, a chair. It takes nothing away from what was asked before it
    silent = setTimeout(wordless, SILENT);
    draw();
  }
  // this speech goes on with the words before it: they were said a moment ago, or nothing has been done for them yet
  function goesOn() {
    if (question || doubt || starts <= stopped) { apart(); return false; }
    return join.begins({ gap: soundTo ? Date.now() - soundTo : Infinity, due: begun.some((b) => b.to && !b.told && b.ms >= VOICE), done: soon.did(),
      open: (was) => { const a = asked.get(was.no); if (was.pass) return passing.alive(was.pass); return !!a && !a.acted && !a.over && !a.said && !a.head; } });
  }
  // the first words after the pause: nobody waits for what was asked by the ones before it
  function anew() {
    const h = join.half;
    if (!h || h.held || h.cut) return;
    h.cut = true; h.plan ||= asked.get(h.no)?.plan || 0;
    book.close(h.entry, "joined");
    if (h.pass) passing.cancel(h.pass); else if (h.no) drop(h.no);
  }
  // the words before the pause were said for nothing: the page goes back, unless the whole of it asks for the same
  function back(h, whole) {
    if (!h?.plan || runner.state().no !== h.plan) return false;
    if (whole && request(whole)?.key === h.key) return true;
    takenBack();
    return false;
  }
  function takenBack() { if (runner.busy()) runner.stop(); const r = runner.undo(); if (r) took = { at: Date.now(), r }; note = null; }
  // the end of the words that wait for it does not come: they are done as they are, or the plate says that they break off
  function release() {
    const h = join.release();
    clearTimeout(open_);
    if (!h) return false;
    const rest = `${since} ${tail}`.replace(/\s+/g, " ").trim(), long = h.text.length + rest.length > MOST;   // the live words since the pause
    const text = plain(rest) && !long ? glue(h.text, rest, unfinished(h.text)).trim() : h.text;
    since = "";
    if (plain(rest)) stood = { text: rest, at: Date.now(), key: "", was: runner.state().no, no, reply: false };   // the finished text of the rest may still come
    hushed(); heard = "";
    if (!h.held) back(h, "");
    const entry = book.text(text, "live_words", h);
    if (unfinished(text)) { entry.rule = "unfinished"; miss(`${t("web.dive.unfinished")}: \u00ab${text}\u00bb`, entry, ...Object.values({ press: () => insist(text), label: t("web.dive.do_it"), ...toHub(text) })); join.heard({ text, entry, broken: true }); thaw(); return true; }
    // the words of the rest are the live ones: they go to a session only with their finished text
    if (plain(rest) && !long && goesTo(text)) { stood = null; book.close(entry, "joined"); passOn(text, goesTo(text), { live: rest, head: h.text }); return true; }
    given(text, entry, h);
    if (plain(rest) && long) given(rest, book.text(rest, "live_words"), h);
    return true;
  }
  // the phrase to the page, whole; what comes of it is remembered while the person may still go on
  function given(text, entry, piece) {
    const was = runner.state().no;
    lived = 0;
    hear(text, entry);
    const a = [...asked.values()].findLast((x) => !x.ahead && x.text === text), at = runner.state().no;
    join.heard({ text, entry, no: a?.no || 0, pass: passing.of(entry), plan: at > was ? at : lived, key: request(text)?.key, pieces: piece.pieces, pause: piece.pause });
  }
  function wordless() {
    if (join.waits && !talking) {
      if (plain(tail) && Date.now() - quiet < SILENT + LONGER) return void (silent = setTimeout(wordless, LONGER));
      for (const b of begun) if (b.to) b.told = true;
      if (release()) return draw();
    }
    join.noise();
    if (!weighed()) thaw();
    if (voiced) return draw();
    const all = unsaid().filter((b) => !b.typed);   // the keys under the fingers are no words
    for (const b of begun) if (b.to) b.told = true;   // their text may still come: when they began is remembered (came)
    if (!all.length || doubt) return draw();
    if (book.nothing(all.at(-1).ms) < DEAF) return miss(t("web.dive.not_heard"));
    miss(t("web.dive.deaf"), null, async () => { seenIt(); await turn(false, MUTE); turn(true); }, t("web.dive.do_again"));
  }
  function live(text) {
    heard += text; voiced += text; tail += text; settledAt = 0;
    if (words.stops(tail)) { stop(); doubt = "word"; return; }   // its own finished text is still to come
    if (plain(tail) && !join.alone(tail) && !words.leads(tail)) { anew(); if (join.on) passing.cancel(passing.newest()); }
    soon.live(heard);
    clearTimeout(still);
    if (!plain(voiced)) return;
    if (talking && !worded && plain(tail)) { worded = true; draw(); }
    still = setTimeout(() => { settledAt = Date.now(); draw(); still = setTimeout(instead, STEADY - SETTLED); }, SETTLED);
  }
  // the finished text has not come: the live words are the phrase. It may still come later, and is not done twice
  function instead() {
    const text = voiced.trim();
    if (!on || !plain(text)) return;
    if (doubt) return hushed();
    if (join.waits) return void (release() && draw());
    // words to a session go by their finished text: they wait for it, and after that stay in the session's field
    const a = passing.newest();
    if (!kindOf(text, a) && goesTo(text)) { if (!a || !same(a.live, text)) passOn(text, goesTo(text)); hushed(); return draw(); }
    if (words.kind(text) === "send") { hushed(); return tell("again"); }   // words go to a session by the finished text only
    if (torn) { hushed(); return miss(t("web.dive.not_heard")); }
    const was = runner.state().no, reply = !!question;
    final(text, "live_words"); stood = { text, at: Date.now(), key: request(text)?.key, was, no, reply };
  }
  // a request the page reads by itself: { do, key, … } or null
  function request(text) {
    const open = place(), told = !!note?.from, got = quick.read(text, { focus: about(open), places: places(), controls: pressable(), theirs: theirs() });
    if (open && !quick.plainly(text, got, { open, told })) return null;
    return got && { ...got, key: [got.do, got.id || "", got.want ?? "", got.do === "find" ? plain(text) : ""].join(" ") };
  }
  function obeyed(got, text) {
    held = null;
    if (got.do === "undo") return takeBack(text);
    if (got.do === "ask" || got.do === "more") return tellAbout(got.id, text, got.do === "more");
    if (got.do === "info") { question = null; thaw(); return say({ line: got.id.split("+").map(fact).join(" "), long: true, from: { live: ahead } }); }
    if (got.do === "which") return choose(got.ids, (id) => obeyed({ do: "open", id }, text));
    const what = obey(got, text, { focus });
    for (const s of what.steps || []) s.swift = true;
    done(what, text);
  }
  function final(text, rule = "") {
    clearTimeout(silent);
    const ms = unsaid().at(-1)?.ms || 0, words_ = plain(voiced);   // no words and no such sound — a knock nobody meant
    const near = (a, b) => same(a, b) || plain(a).startsWith(plain(b)) || plain(b).startsWith(plain(a));
    // the text of the words that were taken for the phrase already, not of others said since
    const old = stood && Date.now() - stood.at < 15_000 && plain(text) && (!words_ || (same(text, stood.text) ? !same(text, voiced) : !near(text, voiced) && near(text, stood.text))) ? stood : null;
    const all = heard, voicedAll = voiced;
    heard = "";
    if (old) {
      stood = null;
      if (old.reply || same(old.text, text) || plain(old.text).startsWith(plain(text)) || (old.key && request(text)?.key === old.key)) { came(); return thaw(); }
      // it says something else: what was done by the live words is taken back
      forget(old.no);
      if (runner.state().no > old.was) { if (runner.busy()) runner.stop(); runner.undo(); }
    } else stood = null;
    const over = !!plain(text) && !same(voiced, text) && words_.replaceAll(" ", "").startsWith(plain(text).replaceAll(" ", ""));   // the rest of them are of the next phrase
    // an end with no text in it, though words have come: a rest of the phrase before, or words whose text is lost, and then
    // they are the phrase themselves (instead)
    const rest = !!words_ && ` ${lately}`.endsWith(` ${words_}`);
    if (!plain(text) && !join.waits && !torn && (rest || words_.includes(" "))) { came(); covered(); if (rest) { hushed(); soon.final(""); } else heard = all; thaw(); return draw(); }
    if (!old || !words_) { hushed(); torn = over; }
    if (plain(text)) lately = plain(text);
    if (!plain(text)) { came(); covered(); if (join.waits && !coming(false) && release()) return draw(); soon.final(""); thaw(); return doubt || !(words_ || ms) ? draw() : (book.nothing(ms), miss(t("web.dive.not_heard"))); }
    seenIt();
    const more = coming(over);
    // the live words left over from this text belong to the next one
    if (over) tail = ending(voicedAll, words_.split(" ").length - plain(text).split(" ").length); else if (!more && (!talking || same(tail, text))) tail = "";
    since = "";
    const got = join.text(text, more && !question && !doubt);
    if (got.dropped) for (const b of begun) b.on = false;
    // words that waited, and what came after the pause stands on its own: they are done first
    if (got.first && !(got.first.cut && got.first.plan)) {
      const h = got.first, sounds = begun, from = saidFrom;
      given(h.text, book.text(h.text, rule, h), h);
      begun = sounds; saidFrom = from;   // the sound of these words was counted when they came
      if (got.dropped && ["yes", "resume"].includes(words.kind(text))) { came(); if (!over) covered(); if (unsaid().length) silent = setTimeout(wordless, SILENT); return draw(); }   // said to nothing: the request itself is the answer
    } else if (got.dropped && got.before && words.denies(text) && words.kind(text) !== "undo") back(got.before, "");
    if (got.hold) { heard = all; return hold(got, over); }
    clearTimeout(open_);
    const entry = book.text(got.text, rule, { ...got, alike: plain(all) ? same(all, got.text) : null }), h = got.before;
    if (!got.dropped && !got.apart && h && !h.held) {
      anew();
      if (back(h, got.text)) { came(); if (!over) covered(); thaw(); book.close(entry, "done", "joined"); join.heard({ ...h, text: got.text, entry, cut: false }); return draw(); }
    }
    given(got.text, entry, got);
    if (!over) covered();
    if (unsaid().length) silent = setTimeout(wordless, SILENT);
    draw();
  }
  // the speech that goes on with these words has begun, and its own text is still to come
  function coming(over) {
    const first = begun[0], cut = Date.now() - SOON;
    return begun.some((b) => b.on && !b.told && b !== first && (!b.to || b.to > cut)) || (over && !!begun.at(-1)?.on);
  }
  // not all of the request has been said: nothing is done, the plate listens
  function hold(got, over) {
    came(); if (!over && got.broken) covered();
    clearTimeout(open_);
    if (got.broken) open_ = setTimeout(() => { if (!talking && !unsaid().length && release()) draw(); }, Math.max(LEAST, soundTo + WAIT - Date.now()));
    else if (!talking) silent = setTimeout(wordless, SILENT);
    thaw(); draw();
  }
  // no words were left over from this text: the sounds up to now were its own
  function covered() { for (const b of begun) if (b.to) b.told = true; }
  function hear(text, entry) {
    const own_ = passing.match(text), now = spokenAt;   // these words are on their way to a session already
    if (!own_) return decide(text, entry, null);
    if (own_.head) { text = glue(own_.head, text); own_.head = ""; }
    spokenAt = own_.place;   // they were said there, wherever the person is now
    try { return decide(text, entry, own_); } finally { spokenAt = now; }
  }
  function decide(text, entry, own_) {
    const before = soon.final(text), early = before.sent && asked.get(before.sent.no);
    const mine = early && same(before.sent.text, text);   // the model has been at these very words
    if (early && !mine) { if (note?.from === early) note = null; drop(before.sent.no); }
    // nothing was said since the stop: whatever comes now was said before it
    const late = starts <= stopped && Date.now() - stoppedAt < TAIL, was = doubt;
    came();
    if (was || late) {
      doubt = "";
      if (was === "word" && words.stops(text)) stoppedAt = 0;   // the stop's own words are here: what comes next was said after it
      if (words.stops(text) && !longer(text)) return halted(entry, runner.busy());   // it has stopped the hub already, by the live words
      // "stop the session": its first word has stopped the hub, the whole of it is a request
      if (was !== "word" || !words.begins(text)) {
        entry.rule = "after_stop";
        if (question) return draw();
        if (late && Date.now() - stoppedAt < 2500) return book.close(entry, "stopped"), draw();   // said before the stop: "Stopped" is the answer
        return tell("again");
      }
    }
    if (words.stops(text) && !longer(text)) return halted(entry);
    if (before.done) {
      if (same(before.done.text, text) || request(text)?.key === before.done.key) { if (note?.from) note.from.live = false; entry.at = before.done.at; lived = before.done.no; return book.close(entry, "done", "live"); }   // done already, by the live words
      if (note?.from?.live) { note = null; forget(); }
      if (before.done.no && runner.state().no === before.done.no && words.kind(text) !== "undo") takenBack();   // it was the beginning of something else
    }
    runner.freeze();   // a text may come without its beginning heard: a send does not go under it either
    awake();
    if (early && !mine) unlead(early, text);
    const kind = kindOf(text, own_);
    const taken = () => { if (mine) drop(early.no); passing.cancel(own_); };   // done without the model: what it was asked ahead is waited for no more
    if (kind) { taken(); entry.rule = kind; return own[kind](text); }
    if (words.refuses(text)) { forget(mine ? early.no - 1 : no); runner.stop(); passing.drop(own_); question = null; }   // "no, open maps": the request itself stays
    if (question?.names) {
      const names = question.said ? [question.said(text)].filter(Boolean) : dive.names(text);
      if (names.length === 1 && (question.said || bare(text, names[0]))) { taken(); return pick(names[0]); }
    }
    const p = { no: no + 1, text, at: Date.now() };
    for (const part of attached) {
      const got = part.phrase?.(p);
      if (got === true) { taken(); question = null; book.close(entry, "done", "remarks"); return thaw(); }
      if (Array.isArray(got)) { taken(); entry.rule = "remarks"; return run(got); }
    }
    const got = request(text);
    if (got) { passing.cancel(own_); forget(); entry.rule = got.do; return obeyed(got, text); }
    const to = own_?.byHand ? own_.asked : goesTo(text);
    if (own_ && own_.asked !== to) passing.cancel(own_);
    if (to) {
      entry.rule = "direct";
      if (mine) drop(early.no);
      passing.text(passing.alive(own_) ? own_ : passOn(text, to, { live: "" }), text, entry);
      thaw(); return draw();
    }
    entry.rule = "model";
    if (mine) {
      early.text = text; early.entry = entry;
      if (early.over) { asked.delete(early.no); early.ahead = false; book.close(entry, "answer"); return thaw(); }   // answered already, by the live words
      draw(); return loop.sure(early);
    }
    if (!attached.some((x) => x.notes?.()) && quick.retold(text)) { thaw(); return notMine(text, entry, "retold"); }
    inquire(text, false, aboutOne(text));
  }
  // --- the words said to a session go to it as they are (pass.js)
  // the session on the screen; "" — another page of the hub. And the one that was there when the person began to speak
  const opened = () => (direct && /^#\/s\//.test(location.hash) && S.cur?.name && here() === S.cur.name ? S.cur.name : "");
  const place = () => (direct ? spokenAt ?? opened() : "");
  // what "it" is: with a session open, only what the plate has just told of
  const about = (open) => (open && !note?.from ? "" : recent());
  // "wait, check the numbers first": it has stopped the hub, and is said to the session
  const longer = (text) => !!place() && plain(text).split(" ").length > 3;
  // the forms that are words to the session when the plate has nothing they could be about: "yes", "go on", "send it"
  function kindOf(text, own_ = null) {
    const kind = words.kind(text), st = runner.state(), busy = runner.busy(), pending = passing.pending(own_);
    if (!kind || kind === "off" || !place() || question) return kind;
    const mine = !!draft && S.cur?.name === draft.name && S.drafts[draft.name] === draft.text;
    return { yes: false, no: busy || pending || (took && Date.now() - took.at < 1000), resume: busy || st.mode === "stopped",
      undo: busy || pending || st.mode === "stopped" || (doneAt > passedAt && Date.now() - doneAt < FRESH), send: busy || mine }[kind] ? kind : "";
  }
  // whom a phrase is said to: the session it names, else the one on the screen; "" — it is for the page or for the model
  function goesTo(text) {
    const open = place();
    if (memo?.text !== text || memo.open !== open || Date.now() - memo.at > 3000) memo = { text, open, at: Date.now(), to: whose(text, open) };
    return memo.to;
  }
  function whose(text, open) {
    if (!direct || attached.some((p) => p.notes?.() || p.mine?.(text)) || !plain(text)) return "";
    const all = places(), named = quick.told(text, all);
    if (named) return named === "hub" ? hubName() : named;
    if (!open || request(text) || leadOf(text)) return "";
    const other = quick.about(text, all);
    return other && other !== open && quick.question(text) ? "" : open;
  }
  const passes = new Map();   // the numbers soon.js knows them by
  function passOn(text, to, more = {}) {
    awake(); seenIt(); note = null; question = null; spoke = passedAt = Date.now();
    return passing.begin({ text, live: text, asked: to, place: place(), ended: () => (talking ? Date.now() : soundTo || quiet), entry: null, ...more });
  }
  function ahead_(text) { passes.clear(); passes.set(++no, passOn(text, goesTo(text))); return no; }

  // to the small model; ahead — by the live words: it reads, but does nothing before the finished text
  // about — one session the question is about: its data goes with the question, one round without tools answers it
  function inquire(text, ahead = false, about = {}) {
    const n = ++no, a = { no: n, text, ahead, from: Date.now(), at: Date.now(), entry: ahead ? null : book.open.at(-1), held: runner.busy() ? runner.state().no : 0, ...about };
    if (a.id) a.doing = { tool: "session", id: a.id };
    if (a.id || quick.question(text)) a.then = "answer";
    else if (quick.presses(text)) a.then = "act";   // "turn off the sounds" is not a question about them, whatever the model reads first
    asked.set(n, a);
    if (!ahead) draw();
    watch(a);
    const got = a.then === "answer" || attached.some((x) => x.notes?.()) ? null : leadOf(text);
    if (got) begin(a, got); else pass(a);
    return n;
  }
  const leadOf = (text) => quick.lead(text, { focus: about(place()), places: places(), controls: pressable(), theirs: theirs() });
  // "open the settings and …": the page opens the place at once, as it does by a plain request, and the model goes on with the
  // rest. a.led — the plan that has done it
  async function begin(a, got) {
    if (here() !== got.id) {
      const what = obey({ do: "open", id: got.id }, a.text, { focus });
      if (what.steps) {
        for (const s of what.steps) s.swift = true;
        const st = await new Promise((ok) => run(what.steps, "", a.ahead, { a, over: () => { drop(a.no); ok(null); }, begun: (n) => { a.plan = n; ends.push({ no: n, ok }); } }));
        if (st?.no === a.plan && st.mode === "done") { led = { id: got.id, plan: a.plan }; await settled(); }
      }
    }
    if (asked.get(a.no) !== a) return;
    if (here() === got.id) {
      if (led?.id === got.id && runner.state().no === led.plan) { a.led = led; a.plan = led.plan; }
      if (S.cur?.name === got.id) focus = got.id;
      a.begun = got.id; a.rest = got.rest;
    }
    pass(a);
  }
  // it was not said to the hub, or the finished text begins otherwise: the place opened ahead is left again
  function unlead(a, text = "") {
    if (!a?.led || runner.state().no !== a.led.plan || (text && (leadOf(text)?.id === a.led.id || request(text)?.id === a.led.id))) return;
    led = null; if (runner.busy()) runner.stop(); runner.undo();
  }
  // the phrase to the model: with the data of one session, or with the names of the page and the tools
  function pass(a) {
    const sent = (r) => { if (r?.error) lost(a.no, r.data?.why || "failed"); };
    if (a.id) return void Promise.resolve(a.details || a.full ? reads.session({ id: a.id }) : reads.soon({ id: a.id })).then((data) => asked.get(a.no) === a && mic.ask(a.no, a.text, { data, shown: a.head?.text || "", details: !!a.details }, "answer")).then(sent, () => lost(a.no, "slow"));
    mic.ask(a.no, a.rest || a.text, context(t, { focus: recent(), before, near: quick.near(a.text, places()), notes: attached.some((x) => x.notes?.()), done: a.begun || "", mine: a.mine }, a.text)).then(sent, () => lost(a.no, "slow"));
  }
  const aboutOne = (text) => { const id = quick.about(text, places()); return id ? { id, guessed: true } : {}; };
  // a plain question about one session: its line is in the snapshot, so it stands on the plate at once; what the line does
  // not say the small model adds after it
  function tellAbout(id, text, details) {
    question = null; focus = id; thaw();
    const live = ahead, n = inquire(text, false, { id, details, head: details ? null : headline(id) }), a = asked.get(n);
    if (a) a.live = live;
    if (a?.head) show(a, "");
  }
  // what the page knows without asking: who works, who waits, the limits
  function fact(what) {
    if (what === "speed") return t("web.dive.about_speed");
    if (what === "can") return t("web.dive.about_can");
    const got = known[what]();
    if (what === "limits") return `${got.map((w) => t("web.dive.limit_left", { name: shortEngine(w.id), window: w.window.toLocaleLowerCase(), n: w.left })).join("; ") || t("web.dive.limit_none")}.`;
    if (what === "news") return got.length ? `${t("web.dive.news")} ${got.slice(0, 3).map((x) => `${named(x.id)}: ${x.text}`).join(" ")}${got.length > 3 ? ` +${got.length - 3}` : ""}` : `${t("web.dive.news_none")}.`;
    if (what === "waiting") return got.length ? `${t("web.dive.wait_one", { names: got.map(named).join(", ") })}.` : `${t("web.dive.nobody")}.`;
    return got.length ? `${t("web.dive.works_now", { names: got.slice(0, 8).map(named).join(", ") })}${got.length > 8 ? ` +${got.length - 8}` : ""}.` : `${t("web.dive.works_none")}.`;
  }
  function watch(a) {
    setTimeout(() => {
      if (asked.get(a.no) !== a) return;
      if (question?.a === a) a.at = Date.now();   // the strip's own question to the person stands
      if (Date.now() - a.at > PLAN || Date.now() - a.from > WHOLE) lost(a.no, "slow"); else watch(a);
    }, 1000);
  }
  // no answer about a phrase: the plan it held up may have been what the phrase was against
  function lost(n, code) {
    const was = asked.get(n);
    if (!was) return;
    const newer = latest > n || [...asked.values()].some((a) => a.no > n && !a.ahead);
    if (!was.head && !newer) { if (was.entry) was.entry.rule = `lost_${code}`; book.close(was.entry, "lost"); }
    drop(n);
    if (was.head) return draw();   // the session's own line stands
    if (newer) return;   // something newer was said since: the page is about that now
    if (held) { late(); return miss(slow(code)); }   // nothing of the newer phrase, but there is an answer to the one before
    heard = "";
    const st = runner.state();
    if (st.mode === "frozen" && was.then !== "answer" && [was.held, was.plan].includes(st.no)) runner.stop();
    if (was.then === "answer") thaw();
    if (question) draw(); else say({ line: slow(code), more: `\u00ab${was.text}\u00bb`, stay: true, long: true, ...toHub(was.text) });
  }
  // nothing said is lost: a press passes it to the session on the screen, else to the hub
  function toHub(text) { const to = opened() || hubName(); return to ? { press: () => dive.passTo(text, to), label: to === hubName() ? t("web.dive.to_hub") : t("web.dive.to_name", { name: to }) } : {}; }
  // a phrase came to nothing at the model's: it is silent or broke off, the voice itself is there
  const slow = (code) => (["failed", "slow"].includes(code) ? t("web.dive.why_slow") : reason(code));
  const own = {
    off: () => turn(false),
    undo: (text) => takeBack(text),
    resume() { if (question) return own.yes(); if (runner.busy()) return thaw(); note = null; const r = runner.resume(); if (r === "unknown") draw(); else if (r === "nothing") tell("nothing"); },
    yes() { if (question && !question.yes) { thaw(); return draw(); } const q = question; question = null; if (q?.yes) { note = null; q.yes(); } else { thaw(); if (!runner.busy()) tell("nothing"); } },
    no() { const q = question; question = null; note = null; forget(); q?.no?.(); if (took && Date.now() - took.at < 1000) say({ line: undone(t, took.r) }); else if (![passing.stop(), runner.stop()].some(Boolean)) tell("nothing"); },
    send(text) {
      if (question?.glued) return own.yes();
      if (runner.busy()) return thaw();   // the words are still on their way into the field
      if (question) return draw();
      if (mic.noisy?.()) return tell("send_press");   // a "wait" said in this noise may not be heard in time
      if (talking || begun.length || asked.size) return tell("again");   // somebody speaks again: whose words these are is not known
      if (hands > saidFrom) return tell("page_changed");
      if (!draft || S.drafts[draft.name] !== draft.text || S.cur?.name !== draft.name) return tell("nothing_to_send");
      const by = attached.find((p) => p.send);
      if (!by?.ready()) return tell("send_press");
      by.send(draft, text);
    },
  };

  // --- the work of the small model
  // a call that touches the page → what came of it, for the model
  async function act(a, tool, args) {
    if (a.entry) a.entry.kind = tool;
    if (tool === "look") return after();
    held = null; forget(a.no - 1);   // the page is about this phrase now
    if (tool === "note" || tool === "collect") {
      // a list is begun by the word "remark" itself (shots.js): talk nearby does not begin one
      const mine = (tool === "collect" || attached.some((x) => x.notes?.())) && attached.map((part) => part.plan?.([[tool, args.id || "", args.from || ""]], a.text)).find(Boolean);
      a.whole = !!mine;
      return mine ? step(a, mine) : "There are no remarks for this, or these words are not in the phrase.";
    }
    const got = called(tool, args, a.text, { focus, then: a.then });
    if (got.bad) return got.bad;
    // the name said as an answer to the strip's own question, heard by the model
    if (question?.names && got.steps?.[0].id === "open" && got.about && bare(a.text, got.about)) { drop(a.no); pick(got.about); return ""; }
    if (got.steps) { if (got.about) focus = got.about; a.whole = !!got.draft; return step(a, got.steps, got.draft && a.text); }
    drop(a.no);
    return done(got, a.text) || "";
  }
  // whole — words put into a field end the phrase, as a question or a line of the page's own does: nothing more is waited for
  // from the model, so that "send" said at once finds nobody at work
  async function step(a, steps, spoken = "") {
    a.acted = true;   // a call that was refused before it came to a step is nothing done
    const st = await new Promise((ok) => run(unlit(steps), spoken, false, { a, plan: a.plan, over: () => drop(a.no), begun: (n) => { a.plan = n; ends.push({ no: n, ok }); } }));
    if (a.whole) return drop(a.no);
    if (st.no !== a.plan || st.mode !== "stopped") return { done: true, screen: await after() };
    if (st.why === "asked" || st.why === "send") return "The person has stopped it.";
    const refused = st.results.some((r) => r.step.refused);
    if (refused) a.told = true;
    return { done: false, why: refused ? "Only the person may press this. The page has shown them the place." : "The page did not do it.", screen: await after() };
  }
  // its last word about a phrase
  function end(a, { text = "", why: code }) {
    if (!asked.has(a.no) || a.no <= closed) return;
    if (a.no < latest) return drop(a.no);   // something newer has been answered since
    if (a.id) return ended(a, meant(text), text, code);
    if (a.head && meant(text) !== "answer") { asked.delete(a.no); return draw(); }   // the line itself stays the answer
    if (code) return lost(a.no, code);
    if (a.ahead) a.over = true; else asked.delete(a.no);
    if (a.no === no) heard = "";
    const kind = meant(text), told = a.told || a.acted;
    if (kind === "ignore" && !a.acted) unlead(a);
    if (a.acted) before = [...before, { text: a.text, about: focus ? [focus] : [] }].slice(-3);
    // a question of the strip stands until something else is asked for
    if (kind === "ignore" || (kind !== "answer" && told) || (question && kind === "clarify")) {
      if (told) book.close(a.entry, "done");
      if (kind !== "ignore" || told) return draw();
      thaw(); if (held) late();
      if (a.mine) return done({ say: "clarify" }, a.text);
      return notMine(a.text, a.entry, "model");
    }
    held = null; forget(a.no - 1);
    if (kind !== "answer") return a.led && kind === "done" ? (book.close(a.entry, "done"), draw()) : done(kind === "repeat" ? { repeat: true } : { say: "clarify" }, a.rest || a.text);
    if (a.told) return draw();
    thaw();
    answer(a, text);
  }
  // the one round about a session is over: its words, nothing to add to the line, or the data did not answer it
  function ended(a, kind, text, code) {
    // asked once more with all that can be read of the session, under the same number: the finished text still finds it
    if (kind === "clarify" && !code) {
      // it was no question about the session, only had its name and a word of a question in it: once more as any other phrase
      if (a.guessed && !a.head && !quick.question(a.text)) {
        Object.assign(a, { id: "", guessed: false, then: "", doing: null, said: "", at: Date.now() });
        return pass(a);
      }
      // no answer in all that is known of the session: its own line stands, or the phrase was heard wrong
      if (a.full && a.ahead) { a.answer = { text }; return; }   // the finished text may say something else
      if (a.full) { asked.delete(a.no); return a.head ? draw() : held ? late() : done({ say: "clarify" }, a.text); }
      a.full = true;
      a.said = ""; a.at = Date.now();
      return pass(a);
    }
    const line = kind === "done" && !a.head && !code;   // nothing to say beyond the session's own line, and it is not on the plate yet
    if (line) a.head = headline(a.id);
    if (kind !== "answer" && !a.head) return lost(a.no, code || "failed");
    if (a.ahead) a.over = true; else asked.delete(a.no);
    focus = a.id; before = [...before, { text: a.text, about: [a.id] }].slice(-3);
    if (kind === "answer" || line) show(a, line ? "" : text); else draw();
  }
  function answer(a, text) {
    // it names none: the one it was read from, if that is one and there is such a session
    const said = names(text), from = [...(a.sources || [])].filter((id) => alive().some((s) => s.name === id)), about = said.length || from.length !== 1 ? said : from;
    if (about.length) focus = about[0];   // of several the first is what the answer is about
    before = [...before, { text: a.text, about }].slice(-3);
    question = null;
    show(a, text);
  }
  // an answer on the plate: the session's own line, if there is one, and after it what the model says, as it comes
  function show(a, words) {
    if (a.no < latest) return;   // something newer has been answered since
    // a newer phrase is being worked on: it may be a talk nearby, so the answer waits for it, and does not flash before its own
    if ([...asked.values()].some((b) => b.no > a.no && !b.ahead)) { held = { a, words }; return; }
    held = null; latest = a.no; forget(a.no - 1);
    // the answer is short; the rest — for the asking, by the word or by this press
    // about the session this answer names or was read from, not the one spoken of before it
    const id = a.id || (a.then && (names(words)[0] || a.read)), more = id && !a.details ? { press: () => { awake(); tellAbout(id, a.text, true); }, label: t("web.dive.details") } : {};
    const head = a.head ? t({ waits: "web.dive.brief_waits", works: "web.dive.brief_works", rests: "web.dive.brief_rests" }[a.head.kind], { name: named(a.head.id), text: a.head.text }) : "", own = link(words, names(words));
    say({ line: head && own ? `${head}${/[.!?\u2026]$/.test(head) ? "" : "."} ${own}` : head || own, more: a.head?.ts ? ago(a.head.ts) : "", long: true, from: a, session: own || id === opened() ? "" : id || "", ...more });   // cut to a few lines is only what is whole in that session's feed
  }
  // the sessions an answer names, in the order of its words; each stands there as a press
  const names = (text) => (S.snap?.sessions || []).filter((s) => s.state !== "removed" && s.name.length > 2).map((s) => [at(text, s.name), s.name]).filter(([i]) => i >= 0).sort((x, y) => x[0] - y[0]).map(([, n]) => n);
  const at = (said, name) => { const text = said.toLowerCase(), n = name.toLowerCase(); for (let i = text.indexOf(n); i >= 0; i = text.indexOf(n, i + 1)) if (!/[\p{L}\p{N}_-]/u.test(text[i - 1] || "") && !/^(?:[\p{L}\p{N}_]|-[\p{L}\p{N}])/u.test(text.slice(i + name.length))) return i; return -1; };
  function link(text, names) {
    let out = "", rest = text;
    for (const n of names) { const i = at(rest, n); if (i < 0) continue; out += rest.slice(0, i) + named(n); rest = rest.slice(i + n.length); }
    return out + rest;
  }
  // a place that opens is seen by itself: the light is for what is written into and pressed
  const unlit = (steps) => steps.map((s) => (["open", "view", "back", "close", "scroll"].includes(s.id) ? Object.assign(s, { swift: true }) : s));
  // what a phrase came to: steps of the page, an answer or a question
  function done(got, text) {
    question = null;
    if (got.about) focus = got.about;
    if (got.steps) return run(unlit(got.steps), got.draft && text);
    thaw();
    if (got.undo) return undo();
    if (got.repeat) return shown ? say(shown) : tell("nothing");
    if (got.whom) return whom(got, text);
    if (got.say === "clarify") {
      const all = places(), sole = quick.sole(text, all), near = quick.guess(text, all);
      if (sole) return obeyed({ do: "open", id: sole }, text);
      return near.length ? choose(near, (id) => obeyed({ do: "open", id }, text)) : say({ line: unheard(t, text).line, how: "unheard", stay: true, ...toHub(text) });
    }
    tell(got.say, got.args);
    if (got.aim) cloud.aim(got.aim);
  }
  function whom(got, text) {
    if (!got.names.length) return say(unheard(t, text));
    ask(t("web.dive.whom"), t("web.dive.whom_more", { names: got.names.map(named).join(", ") }), null,
      (name) => {
        if (!fieldFree(name)) { tell("field_busy", { name }); setTimeout(() => { if (on && !question && !runner.busy()) whom(got, text); }, 2500); return; }   // the words are not lost: asked again
        focus = name; run([acts.open(name), acts.write(name, got.whom)], text);
      });
  }
  // more: { plan, begun } — of the model's rounds: the plan these steps go on with, and who waits to know its number
  function run(steps, spoken = "", now = ahead, more = null) {
    const start = (all) => { const n = more?.plan && runner.more(more.plan, all) ? more.plan : runner.start(all); more?.begun(n); };
    const begin = () => {
      note = null; question = null;
      const put = steps.find((s) => s.id === "write");
      if (put) {
        draft = { name: put.name, text: put.text };
        if (spoken && words.glued(put.text)) start([...steps, glued(put)]);
        else start(steps);
      } else start(steps);
      if (talking && !now) runner.freeze(); else runner.thaw();
    };
    if (Date.now() - typed > TYPING || steps.some((s) => s.send)) return begin();   // a send does not take the page away
    thaw();
    ask(t("web.dive.typing"), t("web.dive.typing_more"), begin);
    if (more) Object.assign(question, { no: more.over, a: more.a });   // not to be done after all: nobody waits for the model either
  }
  // "… send" at the end of the dictated words: they are all in the field, the word goes only by the person's answer
  function glued(put) {
    let done = false;
    const extra = words.glued(put.text);
    return { id: "write", name: put.name, text: put.text, check: () => done, undo: () => "undone",
      run() {
        done = true;
        setTimeout(() => {
          if (!on) return;
          ask(t("web.dive.glued"), t("web.dive.glued_more"), () => {
            if (S.drafts[put.name] !== put.text) return tell("page_changed");
            const cut = without(put.text, extra);
            runner.start([{ ...acts.write(put.name, cut), guard: () => S.drafts[put.name] === put.text, undo: () => "kept" }]);
            draft = { name: put.name, text: cut };
          });
          question.glued = true;
        });
      } };
  }
  // "put it back as it was": all the hub has done by the last request; it has done nothing — to where the person was before
  function takeBack(text) {
    const r = undo();
    if (passing.view()) return;
    if (!r?.undone.length && !r?.cannot.length && !r?.kept.length && request(text)?.do === "back") obeyed({ do: "back" }, text);
  }
  function undo() {
    question = null; held = null; forget();
    const passed = passing.stop();   // the words on their way are what was asked for last
    if (runner.busy()) runner.stop();
    if (passed) return null;
    const r = runner.undo();
    say({ line: r ? undone(t, r) : t("web.dive.nothing") });
    return r;
  }

  // --- the person's own hand on the page: the hub lets go at once, and their press goes on as usual
  function hand(e) {
    if (cloud.owns(e.target)) return;
    if (e.type === "keydown") {
      if (MODIFIERS.has(e.key) || e.key === "Escape") return;
      typed = Date.now();
    }
    hands = Date.now();
    if (e.type === "keydown") unguard();
    // the page is theirs: what is being done on it ends. A question goes on being answered, whatever they press or scroll
    if (runner.busy() || [...asked.values()].some((a) => a.acted || a.led)) stop();
  }
  // a click of the person's own starts what is theirs; a scroll starts nothing: what a press by voice still writes stays guarded
  function click(e) { if (e.isTrusted && !cloud.owns(e.target)) unguard(); }
  // Esc takes the hands off the page and drops the words being said; with nothing to stop it is the page's own (main.js
  // keeps it from stopping a session's turn or closing a card while the strip is on)
  function esc(e) {
    if (e.key !== "Escape") return;
    // what has been said and not done yet is dropped first: the answer that stands there can wait for the next Esc
    if (!(runner.busy() || passing.busy() || talking || owed() || asked.size || question || join.waits)) { if (cloud.dismiss()) { e.preventDefault(); e.stopImmediatePropagation(); } return; }
    e.preventDefault(); e.stopImmediatePropagation();
    stop();
  }
  const MUTE = "again";   // off with nothing to say of it, and the words on their way are kept: a new start, the page is leaving
  const HANDS = ["pointerdown", "wheel", "touchmove", "keydown"];
  // only while it can be seen: another tab, a minimised window — nothing is heard, back here it goes on
  // (the page is drawn though its tab is behind while the little window over the other programs shows it: unseen.js)
  const seen = () => {
    const away = attached.some((p) => p.seen?.());
    document.documentElement.toggleAttribute("data-hub-watched", away);
    mic.hear(document.visibilityState === "visible" || away);
  };
  function awake() { clearTimeout(idle); idle = setTimeout(() => turn(false, "quiet"), IDLE); }

  // another session is open: the plate names it, once the page has drawn it
  const moved = () => { for (const ms of [0, 300, 1200]) setTimeout(draw, ms); };
  const leave = () => turn(false, MUTE);   // the tab closes or loads anew: the microphone and the conversation go with it

  function up() {
    first = true;
    going.add(leave);
    addEventListener("hashchange", moved);
    addEventListener("keydown", esc, true);
    addEventListener("click", click, true);
    for (const k of HANDS) addEventListener(k, hand, { capture: true, passive: true });
    document.addEventListener("visibilitychange", seen);
    cloud.on();
  }
  function down(own) {
    // the voice that goes off by itself is no hand on the page: the guard stands its time, and a click still lifts it
    if (own) unguard();
    setTimeout(() => on || removeEventListener("click", click, true), own ? 0 : GUARD);
    going.delete(leave);
    removeEventListener("hashchange", moved);
    removeEventListener("keydown", esc, true);
    for (const k of HANDS) removeEventListener(k, hand, { capture: true });
    document.removeEventListener("visibilitychange", seen);
    document.documentElement.removeAttribute("data-hub-watched");
    cloud.off();
  }
  function shut() { clearTimeout(leaving); if (on) turn(false); else { passing.clear(); cloud.off(); } }
  // off: the word on the plate, the reason in the bubble
  const off = (v) => cloud.show({ text: v.word, sign: v.sign, mode: v.mode, note: v });
  // the microphone is off and the plate says why, with the way to turn it on again; it stands until its cross is pressed
  let leaving = 0;
  function why(code, left = []) {
    cloud.on();
    plate.clear();
    const v = trouble(t, code, { again: () => turn(true) });
    off({ ...v, more: [v.more, ...left.map((x) => `\u00ab${x}\u00bb`)].filter(Boolean).join(" ") });
    clearTimeout(leaving);
    if (code === "quiet") leaving = setTimeout(function go() { if (on) return; if (Date.now() - typed < TYPING) { leaving = setTimeout(go, TYPING); return; } cloud.off(); }, 10_000);
  }

  async function turn(next, code = "") {
    if (next === on) return;
    on = next;
    document.documentElement.classList.toggle("dive-on", on);   // Esc is the voice's own only while it is on (dialogs.js voiceOn)
    changed(on);
    soon.reset();
    const mine = ++round;
    clearTimeout(leaving);
    if (!on) {
      runner.stop(); runner.rest(); plate.clear(); clearTimeout(idle); clearTimeout(silent);
      forget(); const left = code ? passing.leave() : passing.clear() || []; spokenAt = memo = null; held = null; before = []; question = null; note = null; heard = ""; talking = false; doubt = ""; begun = []; draft = null; closed = no; seenIt(); hushed(); stood = null; apart(); clearTimeout(cold);
      book.turned(false, code && code !== MUTE ? code : "asked");
      mic.stop();
      for (const p of attached) p.off?.();
      down(!code);
      if (code && code !== MUTE) why(code, left);
      return;
    }
    up();
    cloud.show({ text: t("web.dive.connecting"), sign: "dots", mode: "listening" });
    let bad = "failed";
    try { bad = await mic.start(); } catch {}
    if (mine !== round) return;   // turned off meanwhile, or off and on again
    if (bad) return turn(false, bad === "off" ? "" : bad);
    book.turned(true);
    awake(); seen(); draw(); passing.again();
  }

  const dive = { t, hub, acts, tell, redraw: draw, beginnings: () => starts, heardUntil: () => mic.until?.() ?? performance.now(), fieldFree, runner, cloud, say, ask, run, stop, undo, turn, pick, seen, named, words, context, get on() { return on; }, get draft() { return draft; },
    // sessions whose name is in the words, by the list's own names
    names: (text) => { const p = ` ${plain(text)} `; return (S.snap?.sessions || []).map((s) => s.name).filter((n) => p.includes(` ${plain(n)} `)); },
    hear: { speech, live, final, call: (e) => loop.call(asked.get(e.no), e), part: (e) => loop.part(asked.get(e.no), e.text), answer: (e) => loop.answer(asked.get(e.no), e) } };   // what the ears call: a test speaks through it
  const attached = [];
  // what pass.js asks of the page; whom — the address alone (the probes)
  Object.assign(dive, { same, speaking: () => talking, noisy: () => !!mic.noisy?.(), whom: (text) => (words.stops(text) && !longer(text) ? "" : kindOf(text) ? "" : goesTo(text)),
    over(a, how) { spoke = turnOf = Date.now(); if (a.entry) book.close(a.entry, how); },
    passTo(text, to, id = "") { passOn(text, to, { live: "", final: true, rung: true, byHand: true, entry: book.text(text, "insisted"), ...(id ? { id } : {}) }); draw(); },
    kept(d, why) { draft = d; say({ line: why, more: `${t("web.dive.send_ready", { name: named(d.name) })}. ${t(sendable() ? "web.dive.send_how" : "web.dive.send_press")}`, stay: true }); } });
  const passing = createPass(dive);
  attached.push(...parts.map((attach) => attach(dive, hub)));
  return dive;
}

export let dive = null;
export default async function register(hub) {
  let key = null;
  dive = createDive(hub, { parts: [attachSend, remarks], changed: () => key && setLiveKey(key) });
  // a machine where it cannot start still has the button when the reason is the person's to mend (a sign-in, Codex itself)
  let can = { ok: false, why: "failed" };
  try { can = await (await fetch("/api/dive")).json(); } catch { return; }
  if (!can.ok && can.why === "no_ears") return;
  // switched off in Settings, the page reloads without the plugin: the button, the strip and the microphone go with it
  setLiveKey(key = { label: hub.t("web.dive.key"), icon: "wave", press: () => dive.turn(!dive.on), on: () => dive.on });
}
