// Voice control of the hub (specs d4041261, d4704025): the person speaks, and the hub is run for them without their hands.
// Experimental: off until turned on in Settings → Plugins (default_off), and only in a build that has the ears
// (GET /api/dive); the microphone is turned on only by the person's press.
//
// One model holds one conversation while the microphone is on (modules/voice/talk.py): it has the whole hub in words before
// it, hears every phrase with the screen of that moment (screen.js) and answers with lines (decide.js) that are done here one
// after another: what it tells the person grows on the plate as it comes, a session or a place is opened, a button pressed,
// the person's words carried to the session they are for. The model decides; the page only does, and checks that what is
// named is here. Without the model only what must act at once is done: "stop", "send", "undo", "off" said alone (phrases.js).
// Nothing said is lost: words that did not go stand on the plate with one press that sends them. The page never shows the
// model a secret.
import { acts, fieldFree } from "/static/js/pageacts.js";
import { boxes } from "/static/js/boxes.js";
import { go } from "/static/js/dialogs.js";
import { S } from "/static/js/state.js";
import { setLiveKey } from "/static/js/livekey.js";
import { newClientId, post, receiptOf, sendMessage } from "/static/js/api.js";
import { going, keep as keepDraft, unsent as tried } from "/static/js/drafts.js";
import { sendSig } from "/static/js/composer.js";
import { createCloud, reads } from "./cloud.js";
import { createEars } from "./ears.js";
import { attachErrands } from "./errands.js";
import { attachWatch } from "./follow.js";
import { WAIT, createHold, waiting } from "./hold.js";
import { tabSends } from "./waitview.js";
import { GUARD, freely, keptBy, reason as refusal, release as unguard, waits as writes } from "./guard.js";
import { heldOf } from "./held.js";
import { parse, told } from "./decide.js";
import { asked as asking_, own as pressed, passage } from "./deeds.js";
import { doing, hubName, opening, reader, session } from "./intents.js";
import { again, createPhrases, holds, madeOf, plain } from "./phrases.js";
import { asked } from "./asks.js";
import { attachPoints } from "./points.js";
import { attachReply } from "./reply.js";
import { createRunner } from "./plan.js";
import { createScreen, shown as onScreen } from "./screen.js";
import { attachSend } from "./send.js";
import { attach as remarks } from "./shots.js";
import { NAME, outcome, undone } from "./words.js";
import { createStart } from "./start.js";
import { refusedBy, trouble } from "./why.js";

const MODIFIERS = new Set(["Shift", "Control", "Alt", "Meta", "CapsLock", "Fn"]);
const LOOK = 120;            // ms the light stands on the target before the step, so that the eye finds it: the pointer lands over what is done already
const POINT = 6000;          // ms the light stands on what is the person's own press
const LATER = 2500;          // ms a control may take to come after what the same answer has opened
const PASSES = 30_000;       // ms the page may take to ask its "are you sure" after a press: it reads the rights of a plugin first
const LOOKS = 3;             // times a phrase is given to the model anew with the screen as its lines have made it
const SILENT = 37_000;       // ms the text of a sound is waited for when the ears do not say how long they take (they tell of every sound, in time of their own)
const ANSWER = 32_000;       // ms the model may be silent about a phrase (the server ends a stuck one sooner)
const JUST = 5000;           // ms after a stop: a "stop" said once more is not a new phrase
const WHOLE = 2500;          // ms after the voice with nothing added: a phrase the model waits the end of is whole
const FRESH = 60_000;        // ms the last thing done is still what "undo" is about
const TALK = 40;            // phrases of the talk a message written by the model may be made of
const GIST = 70;             // characters of such a message the plate shows after the name of the session it went to
const MORE = new Set(["pass", "send", "undo", "ok", "none", "more", "off"]);   // what a phrase said after "turn off" may do to what is still to leave
const GIVES = 9;            // words: a longer phrase said while remarks are gathered is one more of them
// a target past the edge comes to the middle, where the eye is; one that is seen whole stays where it is
function shownWhole(n) {
  const was = n.getBoundingClientRect();
  n.scrollIntoView({ block: "nearest" });
  if (Math.abs(n.getBoundingClientRect().top - was.top) > 1) n.scrollIntoView({ block: "center" });
}
const nap = (ms) => new Promise((r) => setTimeout(r, ms));

export function createDive(hub, { ears = createEars, parts = [attachSend, attachReply, attachPoints, attachWatch, attachErrands], changed = () => {}, swap, wait = WAIT } = {}) {   // swap — ms a press on a new answer does nothing (cloud.js); a test presses at once. wait - ms what leaves stands on the plate (hold.js)
  const t = hub.t, own = createPhrases(t);
  // spoke — speeches that had words in them
  let on = false, talking = false, round = 0, starts = 0, spoke = 0, quiet = 0;
  let owed = 0;                // sounds whose text has not come yet: the ears tell the text of every sound, in their order
  let no = 0, closed = 0;      // phrases; those up to the last stop are closed: whatever is answered about them is not done
  let unsure = 0;              // phrases up to this one were followed by a sound that was not made out: nothing leaves by them without a press
  let dull = 0;                // sounds in a row that had nothing of a voice in them: the microphone hears the person muffled
  let ending = 0, unended = null;   // the wait for the end of a phrase the model took for broken off, and the phrase that waits
  let plate = "", plateAt = 0;  // what the plate said last, for the owner's trace of the talk, and since when it stands
  const asks = new Map();      // phrase number → { no, text, acc — the answer so far, acts, at — lines done, facts, kinds, done }
  let chain = Promise.resolve();   // the lines of the answers, done one after another
  let note = null, shownNo = 0;    // what stands under the plate; the phrase it answers
  // what is about to leave the page stands on the plate first, and waits while the person goes on speaking: their next words may
  // add to it or take it back (hold.js). no - the phrase it comes from, a - the answer to it, name, text - for whom and what:
  // { kind: "pass", to, said, gist, errand } — words for a session; { kind: "answer", card, step } — an answer to a card;
  // { kind: "send", d } — what stands in the field; { kind: "ask", go, over, label } — something asked of the core (asks.js), or what a
  // press was about to write (held.js: drop - the page is told that it did not go); moved - they have asked for another place since: the window stays there
  const hold = createHold({ go: depart, changed: () => { draw(); if (!hold.busy()) for (const p of attached) p.settled?.(); bye(); }, wait, grace: swap, over: (h) => (h.kind === "answer" ? !h.step.open() : h.kind === "ask" ? h.over() : h.kind === "send" && !sender()?.mine(h.d)), dropped: gone,
    // the time to read it runs while nobody speaks, nothing they said since is with the model, and nothing else is being done
    ready: (h) => !speaking() && !unended && !runner.busy() && !h.opening && !pending(h.no), heard: () => mic.until?.() ?? performance.now() });
  let carry = null;            // a phrase that broke off, as the model read it: { text, no, said }
  let did = [];                // what became of the model's lines: told to it with the next phrase
  let passed = null;           // the words that went last: { to, at }
  const unsent = [];           // words that did not go: { text, to, why, id }. They stay until sent or taken away by their own cross
  const talked = [];           // the phrases of this talk, by their numbers, without those taken for talk nearby: what the model writes for a session is made of them
  // what became of a phrase of the talk: it went to a session ({ to }: a message for another one is not made of it), it was
  // taken back ({ by }: only the answer that took it back may give it to another) or stopped ({}: no message is made of it).
  // The core takes the phrases a message names for the person's word in it, so one that was for somebody else, or for nobody, is not named
  const fate = new Map();
  // (one that went already is not said again behind another message, to the same session either: it has had its message)
  const free = (n, a) => { const w = fate.get(n); return !w || w.by === a.no; };
  const worded = new Map();    // phrase → its text, of the phrases of the talk
  let offSoon = 0;             // they asked to be turned off, and something of theirs is still to leave: the phrase they asked it by
  let hands = 0;               // presses and keys of the person's own: a window that opens after one is theirs
  let doer = null;             // the answer whose line is being done on the page: what its press writes is told of with it
  let lastAsk = null;          // what was asked of the core last (asks.js): { what, at }
  let silent = 0, sending = 0, stoppedAt = 0, doneAt = 0, draft = null;
  const named = (name) => NAME + name + NAME;
  const waits = new Map();     // plan number → who waits for its end

  const runner = createRunner({
    async approach(step) {
      const target = step.target?.();
      if (!step.swift && target) shownWhole(target);   // (a row of the list past its edge is not brought there for the pointer alone)
      if (cloud.aim(target, { hold: true })) await nap(LOOK);
    },
    changed(st) {
      if (["done", "stopped"].includes(st.mode)) { waits.get(st.no)?.(st); waits.delete(st.no); if (st.mode === "done") doneAt = Date.now(); }
      // the plans that waited behind it are dropped with it (plan.js): whoever waits for one of them is told, or nothing more is done
      if (st.mode === "stopped") for (const [n, ok] of [...waits]) { waits.delete(n); ok({ mode: "stopped", why: "asked", results: [] }); }
      draw();
    },
  });
  const cloud = createCloud({ el: hub.el, t, onStop: halt, onGo: () => hold.send(true), onKeep: keepBack, onHold: (yes) => hold.read(yes), onClose: shut, onName: pick, onRead: read,...(swap === undefined ? {} : { swap }) });
  const mic = ears({ speech, final, missed, part: (e) => heard(e, false), line: (e) => heard(e, true), over: (why) => turn(false, why), level: (v) => cloud.level(v),
    ears: (e) => { const why = refusedBy(t, e.why); say({ line: e.name ? t("web.voicehelp.cloud_stand_in", { why, name: e.name }) : why, aside: true }); },
    granted: () => { if (on) cloud.show({ sign: "dots", mode: "thinking", act: false, note: null }); } });
  // the plate keeps its place on the page from its first step, not from the moment it listens: the list would jump when it does
  const lift = (yes) => document.documentElement.classList.toggle("dive-up", yes);
  const start = createStart({ t, show: step, listen: () => turn(true), refused: (code) => why(code, []), lang: () => document.documentElement.lang || "en" });
  const gathers = () => attached.some((x) => x.notes?.());   // a list of remarks is being said (shots.js)
  const screen = createScreen({ gathers });
  const pending = (after = closed) => [...asks.values()].some((a) => a.no > after && a.no > closed && !a.done);
  const unanswered = () => [...asks.values()].some((a) => a.no > closed && !a.done && !a.whole);   // still with the model
  const sender = () => attached.find((p) => p.send);
  const busy = () => runner.busy() || sending > 0 || hold.busy() || pending() || !!unended;
  // the person is speaking, or has spoken and the text has not come: what they say may add to the words that wait, or take them back
  const speaking = () => talking || owed > 0;

  // --- the plate: the sign, and what the hub tells under it
  function draw() {
    if (!on) return;
    // (what waits with its time standing is no action: the wave says that they are heard, "stop" that it goes)
    const leaves = hold.head() || hold.leaving, stands = !!hold.head() && leaves.runs === false, acting = !stands && (runner.busy() || sending > 0 || !!leaves), thinking = pending() && !stands, voice = talking;
    // what is about to leave: to whom and what goes, in the very words that go, under what the same answer has told
    const going_ = leaves ? standing(leaves, leaves === hold.leaving) : null;
    // a session has answered what was passed to it (follow.js): said when nothing else stands there
    // a list the person has opened under the plate (errands.js) stays until they close it: the plate's next word waits for
    // that, but for one that wants them now - what is about to be sent, a word that asks them to say it again
    const held = !going_ && !note?.asks && attached.find((p) => p.holds?.());
    const told_ = going_ || (held ? held.news(true) : null) || note || tidings(!going_ && !note) || leftover();
    const shown = told_ && !told_.grows ? [told_.line, told_.more, told_.label && `[${told_.label}]`].filter(Boolean).join(" | ") : "";
    if (shown !== plate) { plate = shown; plateAt = performance.now(); if (shown) mic.trace?.({ k: "plate", text: shown.replaceAll(NAME, "") }); }
    // the sign: it acts; it hears them (also while an earlier phrase is still with the model); it thinks; it listens
    const view = { mode: acting || stands ? (leaves ? "sending" : "acting") : thinking ? "thinking" : told_ ? "answer" : "listening",
      sign: acting ? "stop" : voice ? "wave" : thinking ? "dots" : "wave", act: acting, voice, note: told_ };
    cloud.show(view);
    for (const p of attached) p.show?.({ ...view, word: "", line: told_?.line || "", more: told_?.more || "", press: told_?.tally ? null : told_?.press, label: told_?.label, stay: told_?.stay, wait: told_?.wait });
  }
  // the news of the parts: one of them is said, and only that one is taken for said (each part marks it so when it is asked)
  function tidings(free) {
    let got = null;
    for (const p of attached) got ||= p.news?.(free);
    return got;
  }
  // sent - its request is on the way: the words stand, there is nothing to press any more
  function standing(h, sent) {
    const name = named(h.to || h.name), line = h.kind === "answer" ? t("web.dive.wait_answer", { name, text: h.text }) : h.to || h.name ? `${name}: ${h.text}` : h.text;
    const pictures = h.d?.files.length ? t("web.dive.shot_sending", { n: h.d.files.length }) : "";
    const told = [...(note && h.a && shownNo === h.no ? [note.line, note.more] : []), pictures].filter(Boolean).join(". ").replaceAll(NAME, "");
    return { line, more: "", stay: true, wait: { id: h.id, line, told, text: h.text, go: h.kind === "ask" ? h.label || h.text : "", mark: h.mark, left: h.left, all: hold.all, runs: h.runs !== false, asks: h.asks, gone: sent } };
  }
  // a line of the hub's own; stay — it stands until the next one; press — one button under it; aside — nobody asked for it
  // now: it covers nothing that waits for a press
  function say({ line, more = "", stay = false, press = null, label = "", aside = false, asks = false }) {   // asks - it asks the person for something: no news takes it away
    if (aside && (note?.press || runner.busy() || hold.busy())) return;
    note = { line, more, stay, press, label, asks, brief: !press && !stay && !more }; shownNo = 0;   // brief — a word of the hub's own that goes by itself
    draw();
  }
  const tell = (key, args = {}) => say({ line: t(`web.dive.${key}`, { ...args, ...(args.name ? { name: named(args.name) } : {}) }) });
  // what stood under the plate has been read or taken away: the words that did not go come back, until their own cross
  // (a list that stands open under the plate is what the cross closes: a word that waits behind it has not been seen yet)
  function read() {
    if (!on) return shut();
    const list = attached.find((p) => p.holds?.());
    if (list) list.read(); else if (note) note = null; else if (!attached.some((p) => p.read?.())) unsent.shift();
    runner.rest(); draw();
  }
  // the sessions a text names, each a press that opens it
  function link(text) {
    const at = (said, name) => { const low = said.toLowerCase(), n = name.toLowerCase(); for (let i = low.indexOf(n); i >= 0; i = low.indexOf(n, i + 1)) if (!/[\p{L}\p{N}_-]/u.test(low[i - 1] || "") && !/^(?:[\p{L}\p{N}_]|-[\p{L}\p{N}])/u.test(low.slice(i + n.length))) return i; return -1; };
    const names = (S.snap?.sessions || []).filter((s) => s.state !== "removed" && s.name.length > 2).map((s) => [at(text, s.name), s.name]).filter(([i]) => i >= 0).sort((x, y) => x[0] - y[0]);
    let out = "", rest = text;
    for (const [, n] of names) { const i = at(rest, n); if (i < 0) continue; out += rest.slice(0, i) + named(rest.slice(i, i + n.length)); rest = rest.slice(i + n.length); }
    return out + rest;
  }
  // what the model tells about a phrase, and what was done by its lines
  function show(a, saying = "") {
    const text = told(a.acts, saying), facts = a.facts.join(". ");
    if (!text && !facts) return draw();
    shownNo = a.no;
    note = { line: text ? link(text) : facts, more: text ? facts : "", grows: !a.done, stay: false, brief: !text };
    draw();
  }
  function fact(a, line) { a.facts.push(line); show(a); }
  // nothing said is lost: the words stand under the plate, one press sends them to the session they were for. why — only
  // when it tells what to do about it (the core has refused them, the session is gone). The press is the person's own: the
  // words go as by the field's button, also when the core does not take them by voice
  // errand - the one the words add to: the press under them sends them to whoever has it then, under its number
  // by - the answer that took them back
  function keep(text, to, why = "", id = newClientId(), errand = "", by = 0) {
    unsent.push({ text, to: reader(to || onScreen() || hubName()), guess: !to, why, id, errand: errand || "", by });
    draw();
  }
  function leftover() {
    const u = unsent[0];
    if (!u) return null;
    if (u.errand) u.to = (S.snap?.errands || []).find((e) => e.id === u.errand)?.to || u.to;   // it may have been given over meanwhile
    return { line: [u.why, t("web.dive.not_sent", { text: u.text })].filter(Boolean).join(". "), more: "", stay: true,
      ...(u.to ? { press: () => { unsent.splice(unsent.indexOf(u), 1); chain = chain.then(() => { unguard(); return pass(u.text, u.to, null, u.id, null, "", u.errand); }); draw(); }, label: t(u.to === hubName() ? "web.dive.to_hub" : "web.dive.to_name", { name: u.to }) } : {}) };
  }

  // --- hearing
  // The ears tell when a sound begins and ends, and then its text: of every sound, in their order, "" when it had no words.
  function speech(start) {
    clearTimeout(silent);
    if (start) {
      clearTimeout(ending);   // they go on: the end of the phrase the model waits for is coming
      talking = true; starts += 1; owed += 1;
      runner.freeze();   // what is being done waits for the end of the sound (plan.js)
      hold.look();       // ... and the time of what is about to leave stands
      for (const p of attached) p.speech?.(true);
      return draw();
    }
    talking = false; quiet = Date.now();
    for (const p of attached) p.speech?.(false);
    // the ears tell of every sound within their own time; one they never told of was not made out, it is no silence
    // (that end is final: its text, should it still come, is dropped by the ears)
    silent = setTimeout(() => { mic.lose?.(); missed(true); }, mic.patience ? mic.patience() + 2000 : SILENT);
    draw();
  }
  // A sound was not made out (the recognition failed, or its text never came): nobody knows what was said, and it may have been
  // a "no". What waited to leave does not go by itself any more: it stands on the plate until their press or their word, and
  // what the model still answers about the phrases before it is treated the same. With nothing waiting the plate asks to say it
  // again. all - every sound still owed its text. text - the beginning of a long speech that was made out before its end
  // failed: nobody knows how it ended, so nothing is done by it - it stands under the plate with its press, not lost.
  // why "muffled" - the sound had nothing of a voice's consonants in it: said again it will not be made out either. Two such
  // in a row, and the plate says the one thing that helps: the microphone hears them muffled, and which microphone it is
  function missed(all = false, text = "", why = "") {
    owed = all === true ? 0 : Math.max(0, owed - 1);
    if (!on) return;
    if (!owed && !talking) clearTimeout(silent);
    unsure = no;
    runner.words();
    hold.ask();
    did.push(`a phrase of the person was not made out and is lost${hold.busy() ? "" : ": they are asked to say it again"}`);
    mic.trace?.({ k: "missed" });
    shelveBegun();   // it may have been the end of a phrase the model waits for: its beginning is not lost
    if (plain(text)) keep(text, "");
    runner.thaw();
    dull = why === "muffled" ? dull + 1 : 0;
    if (hold.head()) return draw();   // the words that wait are not covered: they say themselves that the last ones were not made out
    say(dull > 1 ? { line: [t("web.dive.mic_muffled"), mic.device?.()].filter(Boolean).join(": "), stay: true, asks: true } : { line: t("web.dive.not_heard"), asks: true });
  }
  // the person is silent and no text is owed: what waited for the end of their words goes on
  function settle() {
    if (talking) return;
    owed = 0;
    runner.thaw();
    draw(); bye();
  }
  // unsure — a voice sounded and no words came of it: a cough, a sigh, a click. It takes nothing away: the request they had
  // just said was dropped by it, and they said it all again. What waits to leave stands before their eyes with its "Cancel",
  // and a short "no" the recognition has lost is said once more (hold.js leaves the time for it)
  function final(text, unsure = false) {
    text = String(text || "").trim();
    mic.trace?.({ k: "heard", text, ...(unsure && !text ? { why: "no words" } : {}) });
    taken(text);
    if (unended && !speaking()) arm();   // a cough, or a word the page did itself: the phrase the model waits the end of still waits
  }
  function taken(text) {
    owed = Math.max(0, owed - 1);
    const last = !owed && !talking;
    if (last) clearTimeout(silent);
    if (!plain(text)) { if (last) settle(); return; }   // a cough, a door: what it held goes on
    spoke += 1; dull = 0;
    runner.words();   // words: a send still to be made is theirs no more
    const kind = own.exact(text);
    // the words that wait on the plate: "send" and "cancel" are its two buttons said aloud. (with a phrase of theirs still with
    // the model a "no" may be about that one: the model tells; one it has answered is only being done, and that may take long)
    if (hold.head() && kind === "send") { settle(); return void hold.send(); }
    if (hold.head() && (kind === "undo" || (kind === "no" && !unanswered()))) { settle(); return void keepBack(); }
    if (kind === "stop" && (busy() || Date.now() - stoppedAt < JUST)) { if (busy()) stop(); return draw(); }
    if (kind === "off") return turn(false);
    hold.words();   // what they said may add to what waits, or take it back: its time begins anew after that
    if (kind === "send" && field()) { settle(); return sending_(); }
    // "show my errands": their list comes up under the plate (errands.js); with none to list the model says so
    if (kind === "errands" && attached.some((part) => part.place?.("errands"))) { did.push("the person asked for the list of their errands: it is open under the plate"); return settle(); }
    if (kind === "undo" && Date.now() - doneAt < FRESH) { runner.thaw(); return undo(); }
    const p = { no: no + 1, text, at: Date.now() };
    for (const part of attached) {
      const got = part.phrase?.(p);
      if (got === true) return settle();
      if (Array.isArray(got)) { settle(); return void run(got); }
    }
    // a list of remarks is being said: what the page has not read as something else is the next of them, at once. A short
    // phrase that names a session may hand the list over or ask for something else: the model tells
    const next = gathers() && !(plain(text).split(" ").length <= GIVES && dive.names(text).length) && planned([["note", "", text]], text);
    if (next) { settle(); return void run(next); }
    ask(text);
  }

  // --- the model: a phrase with the screen of now; its answer comes a piece at a time (part), then whole (line)
  // cards - those that were there when it was said; file - the mark of a file the hub has read for this phrase
  function ask(text, cards = new Set((S.snap?.sessions || []).flatMap((s) => (s.pending || []).map((r) => r.request_id))), file = "") {
    clearTimeout(ending); unended = null;   // words: the end of the phrase that waited, or the phrase asked anew
    const a = { no: ++no, text, run: mic.run?.() || "", acc: "", whole: false, why: "", told: [...waiting(hold.items), ...did.splice(0)], acts: [], at: 0, facts: [], kinds: [], done: false,
      from: Date.now(), voice: quiet, wait: quiet ? Math.max(0, Date.now() - quiet) : 0, first: 0,
      cards };
    asks.set(a.no, a);
    talked.push(a.no); worded.set(a.no, text);
    runner.thaw();
    draw();
    setTimeout(() => lost(a, "slow"), ANSWER);
    mic.ask(a.no, text, { screen: screen.rows(), did: a.told }, file).then((r) => { if (r?.error) lost(a, r.data?.why || "failed"); }, () => lost(a, "failed"));
    return a;
  }
  function heard({ no: n, text = "", why }, whole) {
    const a = asks.get(n);
    if (!a || a.done) return;
    if (whole && why && !text) a.why = why; else a.acc = whole ? text : a.acc + text;
    a.whole ||= whole;
    a.first ||= Date.now();
    take(a);
  }
  // what has come of the answer so far is done
  function take(a) {
    if (a.done) return;
    if (a.why) return lost(a, a.why);   // it broke off: what was done of it stays done, the rest is not guessed
    const whole = a.whole;
    if (a.no <= closed) { if (whole) finish(a, "stopped"); return; }
    const got = parse(a.acc, whole);
    a.acts = got.acts;
    for (; a.at < got.acts.length; a.at += 1) {
      const x = got.acts[a.at];
      a.kinds.push(x.do);
      if (a.no > offSoon && !MORE.has(x.do)) offSoon = 0;   // they go on with the talk: it stays on
      if (x.do !== "say") chain = chain.then(() => perform(a, x)).catch(() => {});
    }
    show(a, got.saying);
    if (whole) chain = chain.then(() => ended(a)).catch(() => {});
  }
  // The model waits for the end of a phrase ("..."), and the wait has an end: the person has said nothing more for WHOLE ms
  // after their voice - the phrase is whole as it stands, and the model is asked about it once more, told so. A phrase said to
  // the hub always ends in an answer or a deed that can be seen
  function awaited(a) { unended = a; arm(); }
  function arm() {
    clearTimeout(ending);
    if (unended) ending = setTimeout(whole, Math.max(0, WHOLE - (Date.now() - quiet)));
  }
  function whole() {
    const a = unended;
    if (!on || !a || speaking()) return;   // they speak: the text of that sound is the end itself, or the wait begins anew after it
    unended = null;
    if (carry?.no !== a.no || a.no <= closed) return;
    const text = carry.text;
    carry = null;
    did.push("nothing was added to the phrase you waited the end of: it is whole as it stands, here it is again");
    if (talked.includes(a.no)) talked.splice(talked.indexOf(a.no), 1);   // the phrase of the talk is the one asked now, once
    ask(text, a.cards).whole_ = true;   // the cards are those that were there when it was said: one that came since gets no answer by it
  }
  // the beginning of a phrase whose end will not come by itself (a stop, a sound that was not made out): under the plate
  function shelveBegun() {
    const text = unended && carry?.no === unended.no ? carry.text : "";
    clearTimeout(ending); unended = null;
    if (text) { carry = null; keep(text, ""); }
  }
  // every line of an answer has been done
  async function ended(a) {
    if (a.done) return;
    if (!a.kinds.includes("more") && carry && carry.no < a.no) carry = null;
    if (a.no > closed && !a.kinds.length) keep(saidOf(a), "");   // it has answered nothing at all
    if (a.no > closed && a.unread && !a.kinds.includes("say")) fact(a, t("web.dive.read_failed"));   // a file it could not have, and no word about it
    const k = a.kinds;
    if (k.length && k.every((x) => x === "none") && talked.includes(a.no)) talked.splice(talked.indexOf(a.no), 1);   // talk nearby: no message is made of it
    finish(a, a.no <= closed ? "stopped" : k.includes("pass") ? "passed" : k.includes("say") ? "answer" : k.every((x) => x === "none") ? "not_mine" : k.every((x) => x === "ok") ? "nothing" : k.includes("more") ? "more" : "done");
  }
  function finish(a, how) {
    if (a.done) return;
    a.done = true; asks.delete(a.no);
    for (const p of attached) p.settled?.();   // (follow.js: the window goes where the words went, now that the phrase is done)
    // seen — from the end of the voice to the first word of the answer on the plate: what the person waits
    mic.log?.({ k: "phrase", n: a.no, len: a.text.length, wait: a.wait, ms: Date.now() - a.from, first: a.first ? a.first - a.from : 0, seen: a.first && a.voice ? Math.max(0, a.first - a.voice) : 0,
      how, kind: a.kinds.slice(0, 3).join(",") });
    if (shownNo === a.no && note) show(a); else draw();
    bye();
  }
  // "turn off": what waits to leave goes first, and what they add to it; what will not go without a press does not keep the
  // microphone on - it lies down in the field (laid)
  // (looked at once what goes on now has been done to its end: it is called from the middle of it)
  function bye() { if (offSoon) setTimeout(out); }
  function out() {
    if (!offSoon || !on || speaking() || unended || pending() || sending || hold.leaving || hold.items.some((h) => !h.asks || h.free)) return;
    turn(false);
  }
  // the answer about a phrase did not come, or broke off. Nothing of it was done — its words stand under the plate, a press
  // passes them on; a line of it was done already (the words went, a session was opened) — they are not offered a second time
  function lost(a, code) {
    if (a.done || asks.get(a.no) !== a) return;
    mic.drop?.(a.no);
    const stopped = a.no <= closed, acted = a.kinds.length > 0;
    finish(a, stopped ? "stopped" : "lost");
    if (!stopped && !acted) keep(saidOf(a), "", ["failed", "slow", "over"].includes(code) ? "" : reason(code));
  }
  const reason = (code) => { const key = `web.dive.why_${code}`, line = t(key); return line === key ? t("web.dive.why_network") : line; };
  // the phrase as it was said, with the piece before it when that one broke off
  const cut = (a) => (carry && carry.no === a.no - 1 && !a.anew_ ? carry : null);
  const saidOf = (a) => (cut(a) ? `${carry.text} ${a.text}` : a.text);
  // the phrases the words of an answer come from: the server compares them with what was said (modules/voice/heard.py)
  const from = (a) => ({ run: a.run, no: [...(cut(a)?.said.no || []), a.no] });

  // --- doing a line
  async function perform(a, x) {
    if (a.no <= closed || a.left) return;   // (left - the phrase is asked anew: with a file, or with the screen as it is now)
    if (x.do === "pass") return passing(a, x);
    if (x.do === "more") {
      // asked once more as a whole phrase, it waits for its end again: the words stand under the plate, nothing is silent
      if (a.whole_) { a.kinds = a.kinds.filter((k) => k !== "more"); return; }
      // what they said after it was not made out, and may have been its end: asked again it would be a new phrase and leave by
      // itself. Its beginning stands under the plate
      if (a.no <= unsure) { a.kinds = a.kinds.filter((k) => k !== "more"); return; }
      carry = { text: saidOf(a), no: a.no, said: from(a) };
      // what they said next is with the model already: it is the end itself (not an earlier phrase asked anew, nor one that failed)
      const next = asks.get(a.no + 1);
      return next && !next.anew_ ? undefined : awaited(a);
    }
    if (x.do === "ok" || x.do === "none") return;
    // a list of remarks is being said: the model tells which phrase is the next of them, and whom the list is handed to
    if (x.do === "note") { const steps = planned([["note", "", a.text]], a.text); if (steps) await run(steps); else did.push("note: no remarks are being gathered"); return; }
    if (x.do === "undo") return undo(a);
    if (x.do === "read") return reading(a, x);
    if (x.do === "send") return sending_(a);
    if (x.do === "answer") {
      const key = `answer\n${x.card}\n${JSON.stringify(x.parts)}`;
      if ((a.went ||= new Set()).has(key)) return;   // the same line twice in one answer is one answer
      a.went.add(key);
      return answering(a, x);
    }
    if (x.do === "act") return asking(a, x);
    if (x.do === "off") { offSoon = a.no; return; }   // (once all of this answer is done: bye)
    if (x.do === "look") { await screen.calm(); if (a.no > closed && !anew(a)) fact(a, t("web.dive.nothing")); return; }
    const what = [x.do === "fold" && x.open ? "unfold" : x.do === "press" && x.want !== null ? "switch" : x.do, x.id || x.title || x.words || x.list || x.field || x.at || x.to || ""].join(" ").trim();
    let got = doing(x);
    // what the lines before have opened may still be drawn
    for (const end = Date.now() + LATER; !got && a.moved && Date.now() < end; got = doing(x)) { await nap(100); if (a.no <= closed) return; }   // (stopped meanwhile)
    if (!got?.steps) {   // the model reads what there is and says it better, once; then the plate says that nothing was done
      did.push(got?.many ? `${what}: several fit it: ${got.many.slice(0, 12).join("; ")}. Name one of them` : `${what}: there is no such thing here`);
      if (a.kinds.some((k) => ["pass", "send", "answer"].includes(k))) return;   // words of this phrase are on their way: it is not said to the model once more
      if (!a.missed && anew(a, { missed: true })) return;
      return fact(a, t("web.dive.nothing"));
    }
    for (const s of got.steps) if (["open", "view", "back", "close"].includes(s.id)) s.swift = true;
    // they have asked to be elsewhere: the window does not go after the words that wait (a scroll, a press ask for no other place)
    const were = ["open", "back"].includes(x.do) ? [...hold.items, ...(hold.leaving ? [hold.leaving] : [])].map((h) => [h, !!h.moved]) : [];
    for (const [h] of were) h.moved = got.about !== (h.to || h.name);
    const before = asking_(), was = hands;
    doer = a;
    const st = await through(a, await ran(got.steps), before), ok = st.mode === "done", refused = st.results.find((r) => r.step.refused), end_ = st.results.at(-1)?.step;
    if (!ok) for (const [h, was] of were) h.moved = was;
    a.moved ||= ok && ["open", "menu", "press", "fold", "back"].includes(x.do);
    const to = (refused || st.results.at(-1))?.step.shown?.();
    if (to) { shownWhole(to); cloud.aim(to, refused ? { stay: POINT } : {}); }
    if (ok && (end_.held || hold.items.some((h) => h.deed && h.deed === end_.deed))) return;   // it stands on the plate: what comes of it is told then (askNow)
    const same = ok && end_.same, site = refused?.step.refused === "outside", left = !ok && !refused && (end_?.stood || end_?.why || "");
    if (ok && document.querySelector("#confirm-dlg[open]") && !before.size && hands === was) {   // the page asks for something to be filled in
      did.push(`done: ${what}: a window has opened that waits for something to be written or chosen, the screen shows it`);
      if (anew(a)) return;
    }
    did.push(same ? `${what}: it is so already, nothing was pressed` : ok ? `done: ${what}` : refused ? `${what}: ${site ? "it opens another site, and only the person's own press does that" : "only the person's own press can do this"}: it is shown to them` : `not done: ${what}${left ? `: ${left}` : ""}`);
    if (end_?.stood && !a.missed && anew(a, { missed: true })) return;
    if (a.no > closed) fact(a, refused ? t(site ? "web.dive.press_site" : "web.dive.press_only") : same ? t("web.dive.nothing") : [lineOf(st), end_?.why].filter((x, i) => x && (!i || left)).join(". "));
  }
  // what the page asks once more before it does it is gone through: the plate asks already (deeds.js passage)
  async function through(a, st, before) {
    st = await landed(a, st);
    const from = st.results.at(-1)?.step.about, end = Date.now() + PASSES, was = hands;
    for (let last = !from; st.mode === "done" && a.no > closed && on && hands === was;) {
      const next = from && passage(before, from, t("web.dive.stopped"));
      if (next) { before = asking_(); st = await landed(a, await ran([next])); last = false; continue; }
      if (last || Date.now() > end) break;
      last = !writes();   // (its answer is in: the page draws what it asks in a moment)
      await nap(last ? 60 : 100);
    }
    return st;
  }
  // the hub has not answered the press within the time a step has (it reads the rights of a plugin first): what became of it is known
  // by the answer
  async function landed(a, st) {
    const last = st.results.at(-1), s = last?.step;
    if (st.mode === "done" || !s?.about || !s.ran || s.refused || !writes()) return st;
    for (const end = Date.now() + PASSES, was = hands; writes() && Date.now() < end && a.no > closed && on && hands === was;) await nap(100);
    const ok = s.check();
    s.why ||= refusal();
    return ok === null ? st : { ...st, mode: ok ? "done" : "stopped", results: st.results.map((r) => (r === last ? { ...r, result: ok ? "done" : "not" } : r)) };
  }
  // a press of the voice was about to write what the same control does not take back: onto the plate with it
  function keptOn(deed, write) {
    const a = doer, mine = hold.items.find((h) => h.deed === deed);
    if (!on || deed.off || (a && a.no <= closed)) return write.drop();
    if (mine) { mine.more(write); return hold.grown(mine, mine.asks); }
    const h = heldOf(deed, write), same = hold.items.find((x) => x.asked && x.asked === h.asked);   // (said once more, it is one)
    same?.drop();
    hold.add({ kind: "ask", no: a?.no ?? no, a, asks: !!a && a.no <= unsure, ...h }, same);
  }
  // the phrase goes to the model once more, with the screen as it is now: what this answer has done stays done, what stands
  // after this line is not. why - what is kept with it. false - it has been given often enough
  function anew(a, why = {}) {
    if ((a.looks || 0) >= LOOKS) return false;
    a.left = true;
    askedAnew(a, { looks: (a.looks || 0) + 1, ...why });
    return true;
  }
  function askedAnew(a, more, file = "") {
    if (talked.includes(a.no)) talked.splice(talked.indexOf(a.no), 1);   // the phrase of the talk is the one asked now, once
    const { looks, missed, moved, reads, read_, went } = a, next = Object.assign(ask(saidOf(a), a.cards, file), { looks, missed, moved, reads, read_, went, anew_: true }, more);
    // what they said after this phrase was not made out: asked anew it is a new phrase, and nothing leaves by it by itself
    if (a.no <= unsure) unsure = next.no;
  }
  // an answer to a question card: given as the person's word where the hub takes it so, else the card is opened for their press.
  // Another answer to the same card takes the place of the one that waits: "the first... no, the second"
  async function answering(a, x) {
    const can = attached.map((p) => p.reply?.(x, saidOf(a), from(a), a.cards)).find(Boolean), at = can?.name === onScreen() ? null : opening(x.card);
    if (!can) { did.push(`answer ${x.card}: there is no such card`); return; }
    const h = can.step && { kind: "answer", no: a.no, a, card: x.card, name: can.name, text: can.step.text, step: can.step, opening: !!at, asks: a.no <= unsure };
    if (h) hold.add(h, hold.items.find((o) => o.kind === "answer" && o.step.rid === can.step.rid));
    for (const s of at?.steps || []) s.swift = true;
    const st = at && await ran(at.steps);   // the card is on the screen while its answer waits
    if (h) { h.opening = false; return; }
    did.push(`the card of ${can.name} is open, the person presses the answer: ${can.why}`);
    if (a.no > closed) fact(a, [st ? lineOf(st) : "", t("web.dive.press_only")].filter(Boolean).join(". "));
  }
  // something of the core's for a session: it stands on the plate and goes as words do
  function asking(a, x) {
    const whom = ["dismiss", "away", "restart"].includes(x.what) ? x.whom : session(x.whom) || (x.whom ? "" : onScreen()), what = `act ${x.what} ${x.whom || whom}`.trim(), got = asked(x.what, whom, a.cards);
    if ((a.went ||= new Set()).has(what)) return;
    a.went.add(what);
    if (got.why) { did.push(`${what}: ${got.why}`); if (a.no > closed && !a.kinds.includes("say")) fact(a, t("web.dive.nothing")); return; }
    hold.add({ kind: "ask", no: a.no, a, what, asks: a.no <= unsure, ...got }, hold.items.find((h) => h.what === what));   // (said once more, it is one)
  }
  async function askNow(h) {
    const r = await freely(() => h.go()), ok = !r?.error;   // it has stood on the plate for their "no"; a press's own request is let go by itself (held.js)
    if (ok && !h.deed) lastAsk = { what: h.what, at: Date.now() }; else if (ok) doneAt = Date.now();   // (a switch of the page goes back by itself: runner.undo)
    if (r?.data?.queued) { did.push(`${h.what}: the hub has it and has not decided yet`); return came(h.a, r.data.text || t("web.dive.press_unknown", { name: h.label || h.text })); }
    did.push(ok ? `done: ${h.what}` : `not done: ${h.what}: ${r.error}`);
    came(h.a, ok ? outcome(t, [{ id: "press", result: "done", step: { id: "press", name: h.label || h.text } }]) : [t("web.dive.press_not", { name: h.label || h.text }), r.error].join(". "));
  }
  const lineOf = (st) => (st.why === "changed" ? t("web.dive.page_changed") : st.results.length ? outcome(t, st.results) : t("web.dive.stopped"));
  async function give(h) {
    const st = await ran([h.step]), given = st.mode === "done";
    mic.trace?.({ k: given ? "answered" : "not answered", to: h.name, text: h.text });
    did.push(given ? `answered the card of ${h.name}: ${h.text}` : `the card of ${h.name} was not answered`);
    came(h.a, lineOf(st));
  }
  // what became of something that stood on the plate: with the answer it comes from while that one is read, else by itself
  function came(a, line) {
    if (!a || a.no <= closed) return say({ line });
    if (!a.done || (note && shownNo === a.no)) return fact(a, line);
    a.facts.push(line);
    say({ line: a.facts.join(". ") });
    shownNo = a.no;
  }
  function ran(steps) {
    return new Promise((ok) => { waits.set(runner.start(steps), ok); if (!talking) runner.thaw(); });
  }
  const planned = (steps, text) => attached.map((x) => x.plan?.(steps, text)).find(Boolean);
  // steps asked for by a part (the send, the remarks): what came of them is told when they end
  async function run(steps) {
    note = null;
    const st = await ran(steps), last = st.results.at(-1);
    if (!on) return;
    const own_ = st.mode === "done" && last?.step.told?.();
    if (last?.id === "collect" && st.mode === "done") draft = { name: last.step.name, text: S.drafts[last.step.name], files: [...(S.pending[last.step.name] || [])] };
    say(own_ ? { stay: true, ...own_ } : { line: lineOf(st) });
    return st;
  }

  // The model asks for a file a feed names or the screen shows ("open that file and tell me what is in it"): the hub finds
  // and reads it as "Files" would open it (modules/web/diveread.py) and keeps its text for the model; the page says the
  // phrase to the model once more, naming the file by the mark the hub gave for it - that phrase alone goes with the file.
  // No tab is opened: the page would leave the screen, and the microphone hears only while it is seen. A file not found
  // may be asked for once more (the model corrects the path); what is refused after that is told on the plate, never silent
  async function reading(a, x) {
    const tried = a.reads || 0;
    if (a.read_ || tried > 1) {   // refused: the phrase is not asked anew, so what stands after it in this answer is done
      did.push(`read ${x.path}: ${a.read_ ? "one file a phrase, and its text has been given to you" : "not found twice: tell the person so"}`);
      a.unread = true;   // with nothing said in this answer, the plate says so (ended)
      return;
    }
    a.left = true;   // what stands after it in this answer is not done: the phrase is asked anew, and its answer says the rest
    // a name without its folder is looked for in the folder of the session the model named ("the readme of billing" while
    // maps is on the screen), then in that of the session on the screen, then in those of the others, the newest first
    const all = (S.snap?.sessions || []).filter((s) => s.cwd), first = [x.id && session(x.id), onScreen()].map((name) => all.find((s) => s.name === name));
    const cwd = [...new Set([...first, ...all.filter((s) => !first.includes(s)).sort((m, n) => (n.since || 0) - (m.since || 0))].filter(Boolean).map((s) => s.cwd))];
    const got = (await mic.read?.(x.path, cwd).catch(() => null))?.data;
    if (a.no <= closed) return;
    did.push(got?.ok ? `read ${got.place || got.name}: its text is given to you below${got.cut ? ", its beginning only" : ""}`
      : `read ${x.path}: ${{ binary: "it is not a text", folder: "it is a folder", keys: "it is a file of keys: such files are not read to you" }[got?.why] || "there is no such file that Files opens"}`);
    askedAnew(a, { read_: !!got?.ok, reads: tried + 1 }, got?.ok ? got.file : "");
  }

  // --- the person's words for a session: whole, as they were said
  async function passing(a, x) {
    // A plain phrase goes as it was said. What the model writes itself - one whole message of what was talked over - goes as
    // it wrote it, and names the phrases of the talk it is made of: the server sends them along, and only what the person said
    // counts as their word (modules/voice/heard.py). The plate says to whom it went and how it begins
    // (a part of the phrase, word for word, is theirs too: the plate does not say their own words back to them)
    // more words about an errand ("add the costs", "no need any more", "no, it is not done") go to whoever has it now, under its number
    const more = x.errand ? (S.snap?.errands || []).find((e) => e.id === x.errand) : null;
    const named_ = x.errand ? more?.to : session(x.id), text = (x.words || saidOf(a)).trim(), written = !!x.words && !plain(saidOf(a)).includes(plain(x.words));
    const to = more ? more.to : named_ ? reader(named_) : "";   // an executor's lead reads what is said to it (the core sends such words nowhere else)
    // ... those it is made of (phrases.js madeOf), not the whole talk: a question to the voice itself, "no, never mind" and
    // what went before are no words behind this message
    const talk = talked.filter((n) => n <= a.no).map((n) => ({ no: n, text: n === a.no ? saidOf(a) : worded.get(n) || "", gone: !free(n, a) }));
    const said = written ? { run: a.run, no: madeOf(text, talk, a.no).slice(-TALK) } : from(a);
    const gist = written ? (text.length > GIST ? `${text.slice(0, GIST).replace(/\s+\S*$/, "")}\u2026` : text) : "";
    const list = gathers() && named_ && !x.errand && planned([["collect", named_]], a.text);   // (words about an errand go as they are: the remarks stay)
    if (list) return run(list);
    if (!named_) { did.push(x.errand ? `add ${x.errand}: there is no such errand, the words were not sent` : `pass ${x.id}: there is no such session, the words were not sent`); return keep(text, ""); }
    const line = `${to}\n${more?.id || ""}\n${text}`;   // (an errand each: "cancel both" is two messages to one session)
    if ((a.went ||= new Set()).has(line)) return;   // the same line twice in one answer is one message
    a.went.add(line);
    for (const n of said.no) fate.set(n, { to, by: a.no });   // these phrases are this session's now; the same answer may hand them to one more ("let maps and billing do it")
    // said after the words that wait for the same session: one message. (two lines of one answer are two)
    const h = hold.items.filter((o) => o.kind === "pass" && o.to === to && o.errand === more?.id && o.a !== a).at(-1);
    if (!h) return hold.add({ kind: "pass", key: newClientId(), no: a.no, a, to, text, said, gist, errand: more?.id, asks: a.no <= unsure });   // (what they said after this phrase was not made out)
    // (the same thing said again takes its place, it is not said twice: "why has it not gone?" - and the model passed it once more)
    const anew = holds(text, h.text);
    h.text = anew ? text : `${h.text} ${text}`; h.a = a; h.no = a.no; h.gist = anew ? gist : h.gist || gist;
    h.said.no = [...new Set([...h.said.no, ...said.no])].sort((m, n) => m - n).slice(-TALK);
    hold.grown(h, a.no <= unsure);
  }
  // its time is over, or they have let it go
  function depart(h) {
    if (h.kind === "pass") return pass(h.text, h.to, h.a, h.key, h.said, h.gist, h.errand, h).catch(() => keep(h.text, h.to, "", h.key, h.errand));
    return h.kind === "answer" ? give(h) : h.kind === "ask" ? askNow(h) : sendField(h);
  }
  // it has nowhere to go any more: the card is closed, by their own hand most often; the field has other words in it
  function gone(h) {
    did.push(h.kind === "answer" ? `the answer to the card of ${h.name} was not given: the card is closed` : h.kind === "ask" ? `${h.what}: there is nothing left to do it to` : `what stood in the field of ${h.name} was not sent: it is not there any more, or is another text`);
    if (h.kind === "send" && plain(S.drafts[h.name] || "")) tell("send_not_line");
  }
  // said - the phrases they come from; null - the person has read them on the plate and pressed
  // gist - how a message the model wrote begins: the plate says it after the name
  // errand - the one these words add to; without it they are a new one, on a hub that keeps errands (core/errands.py):
  // what the person told a session by voice stays open until that session closes it
  async function pass(text, to, a, id = newClientId(), said, gist = "", errand = "", h = null) {
    const kept = errand ? { errand } : (S.snap?.features || []).includes("errands") ? { errand: true } : {};
    let ok = null, why = "";
    sending += 1; draw();
    try {
      // by their press the words are a draft they sent themselves: more about an errand still goes under its number
      const r = await sendMessage({ session: to, text, client_id: id, ...(said ? { spoken: "sent", said, ...kept } : { spoken: "draft", ...(errand ? { errand } : {}) }) });
      ok = r.receipt === "accepted" ? true : r.receipt === "refused" ? false : null;
      why = r.error || "";
      for (let i = 0; ok === null && i < 8; i += 1) { await nap(700); const g = await receiptOf(to, id); ok = g.receipt === "accepted" ? true : g.receipt === "refused" ? false : null; }
    } finally { sending -= 1; }
    if (ok) {
      passed = { to, at: Date.now() }; did.push(errand ? `added to the errand ${errand}, which is with ${to}` : `passed to ${to}`);
      mic.trace?.({ k: "sent", to, text });
      // what did not go before and has been said again in these words went with them: it does not come up a second time
      // (to the same session, or by the answer that took it back from another; any, when nobody knew yet whom it was for)
      const his = (x) => x.guess || (x.to === to && x.errand === (errand || "")) || (h && x.by === h.no);
      for (const u of unsent.filter((x) => his(x) && again(text, x.text))) unsent.splice(unsent.indexOf(u), 1);
      came(a, [t("web.dive.sent", { name: named(to) }), gist].filter(Boolean).join(": "));
      for (const p of attached) p.passed?.(to, id, !!h?.moved);   // the window goes where the words went (follow.js)
      return;
    }
    did.push(`not passed to ${to}${why ? `: ${why}` : ""}`);
    mic.trace?.({ k: "not sent", to, text, why });
    keep(text, to, why, id, errand);   // the same words again go under the same number: one message
  }
  // what is written in the field of the open session, by hand or by voice, goes by the send's own rules (send.js)
  const field = () => { const name = onScreen(), text = S.drafts[name]; return name && plain(text || "") ? { name, text, files: [...(S.pending[name] || [])] } : null; };
  function sending_(a = null) {
    // words of an earlier phrase wait on the plate: it is them that "yes, send it" is about
    const before = hold.items.filter((h) => a && h.no < a.no);
    if (before.length) { did.push("send: let go what waited on the plate"); return hold.release(before); }
    const d = field(), bar = d ? sender()?.bar(d) ?? "send_press" : "nothing_to_send", kin = hold.items.find((h) => h.kind === "send" && h.name === d?.name);
    if (bar) { did.push(d && bar === "send_press" ? "send: this hub does not send by voice yet, the person presses Send" : "send: the field is empty"); return tell(bar); }
    if (kin?.a !== a || !kin) hold.add({ kind: "send", no: a?.no ?? no, a, name: d.name, text: d.text, d, asks: !!a && a.no <= unsure }, kin);
  }
  async function sendField(h) {
    const d = h.d;
    draft = d;
    const st = await sender().send(d);
    did.push(st?.mode === "done" ? `sent what stood in the field of ${d.name}` : `what stands in the field of ${d.name} was not sent`);
    if (st?.mode === "done") for (const p of attached) p.passed?.(d.name, st.results.at(-1)?.step.message || "", !!h.moved);
  }

  // --- stopping and taking back
  // the press on the sign, and Esc: what waits on the plate is kept back, the one that is read now; else all is stopped
  function halt() { if (!hold.head() || pending() || runner.busy() || !keepBack()) stop(); }
  function stop() {
    const was = busy(), kept = dropped().filter((h) => h.kind === "pass");
    for (const n of [...kept.flatMap((h) => h.said.no),...[...asks.values()].filter((a) => a.no > closed && !a.done).map((a) => a.no), ...(unended ? [unended.no] : [])]) fate.set(n, {});
    shelveBegun();
    closed = no; offSoon = 0; stoppedAt = Date.now(); carry = null;
    for (const a of asks.values()) mic.drop?.(a.no);
    runner.stop();
    for (const ok of [...waits.values()]) ok({ mode: "stopped", why: "asked", results: [] });
    waits.clear();
    if (was) did.push("the person said stop: what was not done yet is dropped");
    for (const h of kept) keep(h.text, h.to, "", undefined, h.errand);
    if (sending) return say({ line: t("web.dive.too_late") });
    if (was) say({ line: t("web.dive.stopped") }); else draw();
  }
  const dropped = () => { const all = hold.clear(); for (const h of all) h.drop?.(); return all; };
  // what stands on the plate is kept back, by its "Cancel", Esc or a word: → true. The rest that waits comes up after it
  function keepBack() {
    const h = hold.take();
    if (h) { mic.trace?.({ k: "kept back", to: h.to || h.name, text: h.text }); back_(h); bye(); }
    return !!h;
  }
  // a - the answer that took it back: its phrases may be given to another. The words may still be sent by the press
  function back_(h, a = null, several = false) {
    h.drop?.();
    did.push(h.kind === "pass" ? `the words for ${h.to} were taken back before they left` : h.kind === "answer" ? `the answer to the card ${h.card} was taken back before it went` : h.kind === "ask" ? `${h.what} was taken back before it was done` : "the send was taken back before it went");
    if (h.kind !== "pass") { const line = t(h.kind === "answer" ? "web.dive.wait_kept" : h.kind === "ask" ? "web.dive.stopped" : "web.dive.send_not_line"); return a && a.no > closed ? fact(a, line) : say({ line }); }
    for (const n of h.said.no) fate.set(n, a ? { by: a.no } : {});
    // something else comes up at once, or the voice goes off: these stay until they are sent or taken away
    if (a || offSoon || several || hold.busy()) return keep(h.text, h.to, "", undefined, h.errand, a?.no || 0);
    const press = () => { note = null; chain = chain.then(() => { unguard(); return pass(h.text, h.to, null, undefined, null, "", h.errand); }); draw(); };
    say({ line: t("web.dive.not_sent", { text: h.text }), press, label: t(h.to === hubName() ? "web.dive.to_hub" : "web.dive.to_name", { name: h.to }) });
  }
  // of these only going away has a way back
  function unask(line) {
    const { what } = lastAsk;
    lastAsk = null;
    if (!what.startsWith("act away")) { did.push(`undo: ${what} cannot be taken back`); return line(t("web.dive.nothing")); }
    freely(() => post("/api/owner/back", {})).then((r) => { did.push(r.error ? `undo: not done: ${r.error}` : "undone: they are back"); line(r.error || t("web.dive.undo_done")); });
  }
  function undo(a = null) {
    const line = (text) => (a && a.no > closed ? fact(a, text) : say({ line: text }));
    if (hold.items.length) { const all = hold.clear(); return all.forEach((h) => back_(h, a, all.length > 1)); }   // by the model: "no, don't" is about all that waits
    if (runner.busy()) runner.stop();
    doer = a;
    // what the core has done by their word is newer than the last change of the page: that one is not what they mean
    if (lastAsk && lastAsk.at > doneAt && Date.now() - lastAsk.at < FRESH) return unask(line);
    const r = runner.undo();
    if (r && hold.items.length) { did.push("undo: what takes it back stands on the plate, it is not done yet"); draw(); return r; }   // (the engine turned off again waits: askNow tells)
    if (r) { did.push("undone"); line(undone(t, r)); return r; }
    if (passed && Date.now() - passed.at < FRESH) { did.push(`undo: the words for ${passed.to} have gone and cannot be taken back`); return line(t("web.dive.undo_cannot")); }
    did.push("undo: there was nothing to take back");
    line(t("web.dive.nothing"));
  }

  // --- the person's own hand on the page: the hub lets go at once, and their press goes on as usual
  function hand(e) {
    if (pressed.has(e) || cloud.owns(e.target)) return;   // (a key the voice itself has pressed is no hand)
    if (e.type === "keydown") { if (MODIFIERS.has(e.key) || e.key === "Escape") return; unguard(); }
    if (["pointerdown", "keydown"].includes(e.type)) hands += 1;
    for (const p of attached) p.hand?.(e.type);
    if (runner.busy()) stop();
    // a press in the card itself: they answer it by hand
    const h = hold.head();
    const card = h?.kind === "answer" ? h.step.card() : h?.rid ? document.querySelector(`[data-ask="${CSS.escape(h.rid)}"]`) : null;
    if (["pointerdown", "keydown"].includes(e.type) && card?.contains(e.target)) keepBack();
  }
  // a click of the person's own starts what is theirs; a scroll starts nothing: what a press by voice still writes stays guarded
  function click(e) { if (e.isTrusted && !cloud.owns(e.target)) unguard(); }
  // Esc takes the hands off the page and drops what is being done; with nothing to stop it takes the answer away
  // Tab lets go what waits on the plate, where it is not the key of the field the person is in (waitview.js)
  function keys(e) {
    const h = hold.head(), tab = !!h && tabSends(e, h.text);
    if (e.isComposing || (e.key === "Escape" ? pressed.has(e) : !tab)) return;   // (an Esc the voice itself has pressed closes a menu, no more)
    if (!tab && !busy() && !talking) { if (cloud.dismiss()) { e.preventDefault(); e.stopImmediatePropagation(); } return; }
    e.preventDefault(); e.stopImmediatePropagation();
    if (!tab) halt(); else if (!e.repeat) hold.send(true);
  }
  const MUTE = "again";   // off with nothing to say of it: the page is leaving
  const HANDS = ["pointerdown", "wheel", "touchmove", "keydown"];
  // only while it can be seen: another tab, a minimised window — nothing is heard, back here it goes on
  // (the page is drawn though its tab is behind while the little window over the other programs shows it)
  const seen = () => {
    const away = attached.some((p) => p.seen?.());
    document.documentElement.toggleAttribute("data-hub-watched", away);
    mic.hear(document.visibilityState === "visible" || away);
  };
  const moved = () => { for (const p of attached) p.went?.(); for (const ms of [0, 300, 1200]) setTimeout(draw, ms); };
  const leave = () => turn(false, MUTE);   // the tab closes or loads anew: the microphone and the conversation go with it
  function pick(name) { go(name); }

  function up() {
    going.add(leave);
    keptBy(keptOn);
    addEventListener("hashchange", moved);
    addEventListener("keydown", keys, true);
    addEventListener("click", click, true);
    for (const k of HANDS) addEventListener(k, hand, { capture: true, passive: true });
    document.addEventListener("visibilitychange", seen);
    lift(true); cloud.on();
  }
  function down(own_) {
    // the voice that goes off by itself is no hand on the page: the guard stands its time, and a click still lifts it
    if (own_) unguard(false);
    // (their next click or key is theirs all the same: what they send right after is no write of the voice)
    const key = (e) => { if (e.isTrusted) unguard(); };
    addEventListener("keydown", key, true);
    setTimeout(() => { removeEventListener("keydown", key, true); if (!on) removeEventListener("click", click, true); }, GUARD);
    going.delete(leave);
    removeEventListener("hashchange", moved);
    removeEventListener("keydown", keys, true);
    for (const k of HANDS) removeEventListener(k, hand, { capture: true });
    document.removeEventListener("visibilitychange", seen);
    document.documentElement.removeAttribute("data-hub-watched");
    cloud.off(); lift(false);
  }
  // the plate's cross. While nothing listens it only closes the plate: a download behind it goes on (start.js)
  function shut() { if (on) turn(false); else { start.close(); cloud.off(); lift(false); } }
  // the voice goes off: the words that have not gone — those that waited for the end of the speech, those still with the
  // model, those that stood under the plate — lie down in the field of the session they were for, as a draft. → those that
  // found no free field
  function laid() {
    const all = [...unsent.splice(0), ...dropped().filter((h) => h.kind === "pass"),
      ...(unended && carry?.no === unended.no ? [{ text: carry.text, to: reader(onScreen() || hubName()) }] : []),   // a phrase whose end was waited for
      ...[...asks.values()].filter((a) => a.no > closed && !a.done && !a.kinds.length).map((a) => ({ text: saidOf(a), to: reader(onScreen() || hubName()) }))];
    const by = new Map(), ids = new Map(all.filter((x) => typeof x.id === "string").map((x) => [`${x.to}\n${x.text}`, x.id]));
    for (const x of all) by.set(x.to, [...(by.get(x.to) || []), x.text]);
    const out = [];
    for (const [name, texts] of by) {
      const text = texts.join(" ");
      if (!name || (boxes.get(name) ? !fieldFree(name) : plain(S.drafts[name] || ""))) { out.push(text); continue; }
      keepDraft(name);   // (a field that has not been drawn on this page is not kept by itself: a reload would take the words)
      S.drafts[name] = text;
      // the hub may still have them, though it has not said so: sent from the field they go under the same number, one message
      const id = texts.length === 1 && ids.get(`${name}\n${text}`);
      if (id) tried.set(name, { sig: sendSig({ session: name, text }), client_id: id });
      if (boxes.get(name)) { S.dictated[name] = text; boxes.get(name).refresh(); }
    }
    return out;
  }
  // off by the person's own press, and some words found no field: the plate stays to say so
  function aside(left) {
    lift(true); cloud.on();
    cloud.show({ sign: "mute", mode: "off", act: false, note: { line: left.map((x) => t("web.dive.not_sent", { text: x })).join(" "), stay: true } });
  }
  // the microphone is off and the plate says why, with the way to turn it on again; it stands until its cross is pressed.
  // Words that had not gone stand there too. Nothing hears on the hub (the model is not there, or went in the middle of the
  // talk): the steps that bring it (start.js), with those words over them
  function why(code, left) {
    const words = left.map((x) => t("web.dive.not_sent", { text: x }));
    if (code === "model" || code === "no_voice") return start.begin(words);
    lift(true); cloud.on();
    const v = trouble(t, code, { again: begin });
    cloud.show({ sign: "mute", mode: "off", act: false, note: { line: [v.line, ...words].join(". "), more: v.more, press: v.press, label: v.label, stay: true, small: !!v.small && !words.length } });   // the words stand in the line: a press takes the place of what is under it
  }
  // a step before the voice listens (start.js): one line that changes in its place, and the one press of the step
  function step(v) {
    lift(true); cloud.on();
    cloud.show({ sign: "mute", mode: "off", act: false, note: { line: v.line, more: "", press: v.press, label: v.label, stay: true, small: true, step: v.step, aloud: v.aloud } });
  }
  // the press on the voice's key: the microphone - or, where nothing hears on the hub yet, the steps that bring the model.
  // What a download would not mend is said before it is offered
  function begin() {
    if (on) return;
    if (!start.wanted()) return turn(true);
    const no = !window.isSecureContext ? "https" : !navigator.mediaDevices?.getUserMedia || !window.AudioContext || !window.AudioWorkletNode ? "browser" : "";
    if (no) return why(no, []);
    start.begin();
  }

  async function turn(next, code = "") {
    if (next === on) return;
    on = next;
    document.documentElement.classList.toggle("dive-on", on);   // Esc is the voice's own only while it is on (dialogs.js voiceOn)
    changed(on);
    const mine = ++round;
    if (!on) {
      const left = laid();
      closed = unsure = no; offSoon = 0; carry = null; note = null; talking = false; owed = 0; dull = 0; did = []; draft = null; plate = ""; clearTimeout(silent); clearTimeout(ending); unended = null;
      for (const a of [...asks.values()]) finish(a, "off");
      runner.stop(); runner.rest();
      for (const ok of [...waits.values()]) ok({ mode: "stopped", why: "asked", results: [] });
      waits.clear();
      screen.stop(); mic.log?.({ k: "off", how: code && code !== MUTE ? code : "asked" }); mic.stop();
      for (const p of attached) p.off?.();
      down(!code);
      if (code && code !== MUTE) why(code, left);
      else if (left.length && code !== MUTE) aside(left);
      if (code !== MUTE && code !== "model") fresh();   // what the next press finds: the microphone, or a model to download first
      return;
    }
    start.close();
    up(); screen.start();
    // while the browser asks about the microphone nothing is heard: the crossed microphone. Given (the ears say so) - the
    // dots, until the hub has answered: the microphone is open, and the wave would promise that words are heard already
    cloud.show({ sign: "mute", mode: "off", act: false, note: null });
    let bad = "failed";
    try { bad = await mic.start(); } catch {}
    if (mine !== round) return;   // turned off meanwhile, or off and on again
    if (bad) return turn(false, bad === "off" ? "" : bad);
    mic.log?.({ k: "on" });
    seen(); draw();
    for (const p of attached) p.on?.();   // (errands.js: what has changed while the voice was off)
  }

  // whether the hub has what hears, asked ahead of the press: the microphone is asked for inside the press itself, with no
  // wait for the network before it - a phone gives it only so
  const fresh = () => fetch("/api/dive").then((r) => r.json()).then((can) => start.know(can), () => {});
  const dive = { t, hub, acts, tell, say, run, stop, undo, turn, begin, know: (can) => start.know(can), pick, seen, named, fieldFree, runner, cloud, screen, redraw: draw,
    // the person speaks, something of theirs is being done, they say their remarks about this screen, or read a list they opened
    engaged: () => busy() || speaking() || gathers() || attached.some((p) => p.holds?.()),
    happened: (line) => { did.push(line); },   // what the model is told with the next phrase
    // the news of the parts, one at a time: `who` has a new one, the others' give way; a session's answer has been shown or
    // told of (follow.js) - whoever has the same news keeps it to itself (errands.js); its answer is still waited for
    only: (who) => { for (const p of attached) if (p !== who) p.hush?.(); },
    told: (name, what) => { for (const p of attached) p.told?.(name, what); },
    awaited: (name) => attached.some((p) => p.awaits?.(name)),
    // a line that waits for nothing and has been told to its end gives way to a news; not one that stands behind an open list,
    // unseen
    clear: () => { if (note && !note.press && !note.grows && !note.asks && !attached.some((p) => p.holds?.())) note = null; },
    // the word that stands under the plate has not had the time any word has to be read (cloud.js)
    reading: () => !!plate && performance.now() - plateAt < reads(plate.length),
    beginnings: () => starts, spoke: () => spoke,
    // sessions whose name is in the words, by the list's own names
    names: (text) => { const p = ` ${plain(text)} `; return (S.snap?.sessions || []).map((s) => s.name).filter((n) => p.includes(` ${plain(n)} `)); },
    halt, keys, keepBack, go: () => hold.send(true),   // the small window has the same keys and buttons (pip.js)
    get on() { return on; }, get draft() { const h = hold.head() || hold.leaving; return h ? h.d || null : draft; },
    hear: { speech, final, missed, part: (e) => heard(e, false), line: (e) => heard(e, true) } };   // what the ears call: a test speaks through it
  const attached = parts.map((attach) => attach(dive, hub));
  return dive;
}

export let dive = null;
export default async function register(hub) {
  let key = null;
  dive = createDive(hub, { parts: [attachSend, attachReply, remarks, attachPoints, attachWatch, attachErrands], changed: () => key && setLiveKey(key) });
  // a machine where it cannot start still has the button when the reason is the person's to mend (a sign-in, Codex itself)
  let can = { ok: false, why: "failed" };
  try { can = await (await fetch("/api/dive")).json(); } catch { return; }
  if (!can.ok && can.why === "no_ears") return;
  // switched off in Settings, the page reloads without the plugin: the button, the strip and the microphone go with it
  dive.know(can);
  setLiveKey(key = { label: hub.t("web.dive.key"), icon: "wave", press: () => (dive.on ? dive.turn(false) : dive.begin()), on: () => dive.on });
}
