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
import { newClientId, receiptOf, sendMessage } from "/static/js/api.js";
import { going } from "/static/js/drafts.js";
import { createCloud, reads } from "./cloud.js";
import { createEars } from "./ears.js";
import { attachErrands } from "./errands.js";
import { attachWatch } from "./follow.js";
import { GUARD, release as unguard } from "./controls.js";
import { parse, told } from "./decide.js";
import { back, hubName, opening, pressing, reader, session } from "./intents.js";
import { createPhrases, madeOf, plain } from "./phrases.js";
import { attachReply } from "./reply.js";
import { createRunner } from "./plan.js";
import { createScreen, shown as onScreen } from "./screen.js";
import { attachSend } from "./send.js";
import { attach as remarks } from "./shots.js";
import { NAME, outcome, undone } from "./words.js";
import { createStart } from "./start.js";
import { trouble } from "./why.js";

const MODIFIERS = new Set(["Shift", "Control", "Alt", "Meta", "CapsLock", "Fn"]);
const LOOK = 150;            // ms the light stands on the target before the step, so that the eye finds it
const SILENT = 37_000;       // ms the text of a sound is waited for when the ears do not say how long they take (they tell of every sound, in time of their own)
const ANSWER = 32_000;       // ms the model may be silent about a phrase (the server ends a stuck one sooner)
const JUST = 5000;           // ms after a stop: a "stop" said once more is not a new phrase
const WHOLE = 2500;          // ms after the voice with nothing added: a phrase the model waits the end of is whole
const FRESH = 60_000;        // ms the last thing done is still what "undo" is about
const TALK = 40;            // phrases of the talk a message written by the model may be made of
const GIST = 70;             // characters of such a message the plate shows after the name of the session it went to
const GIVES = 9;             // words: a longer phrase said while remarks are gathered is one more of them
const nap = (ms) => new Promise((r) => setTimeout(r, ms));

export function createDive(hub, { ears = createEars, parts = [attachSend, attachReply, attachWatch, attachErrands], changed = () => {}, swap } = {}) {   // swap — ms a press on a new answer does nothing (cloud.js); a test presses at once
  const t = hub.t, own = createPhrases(t);
  // spoke — speeches that had words in them
  let on = false, talking = false, round = 0, starts = 0, spoke = 0, quiet = 0;
  let owed = 0;                // sounds whose text has not come yet: the ears tell the text of every sound, in their order
  let no = 0, closed = 0;      // phrases; those up to the last stop are closed: whatever is answered about them is not done
  let unsure = 0;              // phrases up to this one were followed by a sound that was not made out: nothing leaves by them without a press
  let unheard = false;         // such a sound took a send away: the line about that send says so too
  let dull = 0;                // sounds in a row that had nothing of a voice in them: the microphone hears the person muffled
  let ending = 0, unended = null;   // the wait for the end of a phrase the model took for broken off, and the phrase that waits
  let plate = "", plateAt = 0;  // what the plate said last, for the owner's trace of the talk, and since when it stands
  const asks = new Map();      // phrase number → { no, text, acc — the answer so far, acts, at — lines done, facts, kinds, done }
  let chain = Promise.resolve();   // the lines of the answers, done one after another
  let note = null, shownNo = 0;    // what stands under the plate; the phrase it answers
  // what is about to leave the page waits while the person goes on speaking: their next words may add to it or take it back.
  // { kind: "pass", to, text, a, said } — words for a session; { kind: "answer", card, a, x } — an answer to a card;
  // { kind: "send", a } — what stands in the field
  let held = null;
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
  let silent = 0, sending = 0, stoppedAt = 0, doneAt = 0, draft = null;
  const named = (name) => NAME + name + NAME;
  const waits = new Map();     // plan number → who waits for its end

  const runner = createRunner({
    async approach(step) {
      const target = step.target?.();
      if (!target || step.swift) await cloud.aim(null);   // a place that opens is seen by itself
      else { target.scrollIntoView?.({ block: "nearest" }); await cloud.aim(target); await nap(LOOK); }
      await step.hold?.();
    },
    changed(st) {
      if (["done", "stopped"].includes(st.mode)) { waits.get(st.no)?.(st); waits.delete(st.no); if (st.mode === "done") doneAt = Date.now(); }
      draw();
    },
  });
  const cloud = createCloud({ el: hub.el, t, onStop: stop, onClose: shut, onName: pick, onRead: read, ...(swap === undefined ? {} : { swap }) });
  const mic = ears({ speech, final, missed, part: (e) => heard(e, false), line: (e) => heard(e, true), over: (why) => turn(false, why), level: (v) => cloud.level(v),
    granted: () => { if (on) cloud.show({ sign: "dots", mode: "thinking", act: false, note: null }); } });
  // the plate keeps its place on the page from its first step, not from the moment it listens: the list would jump when it does
  const lift = (yes) => document.documentElement.classList.toggle("dive-up", yes);
  const start = createStart({ t, show: step, listen: () => turn(true), refused: (code) => why(code, []), lang: () => document.documentElement.lang || "en" });
  const gathers = () => attached.some((x) => x.notes?.());   // a list of remarks is being said (shots.js)
  const screen = createScreen({ gathers });
  const pending = (after = closed) => [...asks.values()].some((a) => a.no > after && a.no > closed && !a.done);
  const busy = () => runner.busy() || sending > 0 || !!held || pending() || !!unended;
  // the person is speaking, or has spoken and the text has not come: what they say may add to the words that wait, or take them back
  const speaking = () => talking || owed > 0;

  // --- the plate: the sign, and what the hub tells under it
  function draw() {
    if (!on) return;
    const st = runner.state(), acting = runner.busy() || sending > 0, thinking = pending(), voice = talking;
    // while a send or an answer can still be stopped, the plate says to whom and what goes, in the very words that go
    const going_ = runner.busy() && st.step?.send ? { line: `${named(st.step.name)}: ${st.step.text || ""}`, more: "", stay: true } : null;
    // a session has answered what was passed to it (follow.js): said when nothing else stands there
    // a list the person has opened under the plate (errands.js) stays until they close it: the plate's next word waits for
    // that, but for one that wants them now - what is about to be sent, a word that asks them to say it again
    const held = !going_ && !note?.asks && attached.find((p) => p.holds?.());
    const told_ = going_ || (held ? held.news(true) : null) || note || attached.map((p) => p.news?.(!going_ && !note)).find(Boolean) || leftover();
    const shown = told_ && !told_.grows ? [told_.line, told_.more, told_.label && `[${told_.label}]`].filter(Boolean).join(" | ") : "";
    if (shown !== plate) { plate = shown; plateAt = performance.now(); if (shown) mic.trace?.({ k: "plate", text: shown.replaceAll(NAME, "") }); }
    // the sign: it acts; it hears them (also while an earlier phrase is still with the model); it thinks; it listens
    const view = { mode: acting ? (st.step?.send ? "sending" : "acting") : thinking ? "thinking" : told_ ? "answer" : "listening",
      sign: acting ? "stop" : voice ? "wave" : thinking ? "dots" : "wave", act: acting, voice, note: told_ };
    cloud.show(view);
    for (const p of attached) p.show?.({ ...view, word: "", line: told_?.line || "", more: told_?.more || "", press: told_?.press, label: told_?.label, stay: told_?.stay });
  }
  // a line of the hub's own; stay — it stands until the next one; press — one button under it; aside — nobody asked for it
  // now: it covers nothing that waits for a press
  function say({ line, more = "", stay = false, press = null, label = "", aside = false, asks = false }) {   // asks - it asks the person for something: no news takes it away
    if (aside && (note?.press || runner.busy())) return;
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
  function keep(text, to, why = "", id = newClientId(), errand = "") {
    unsent.push({ text, to: reader(to || onScreen() || hubName()), why, id, errand });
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
      runner.freeze();   // what is about to leave waits: words will take it away, a sound alone will not (plan.js)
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
  // a "no". What waited to leave does not go by itself: words for a session lie under the plate with their press, an answer to a
  // card and a send are not made, and what the model still answers about the phrases before it is treated the same. The plate
  // says so. all - every sound still owed its text. text - the beginning of a long speech that was made out before its end
  // failed: nobody knows how it ended, so nothing is done by it - it stands under the plate with its press, not lost.
  // why "muffled" - the sound had nothing of a voice's consonants in it: said again it will not be made out either. Two such
  // in a row, and the plate says the one thing that helps: the microphone hears them muffled, and which microphone it is
  function missed(all = false, text = "", why = "") {
    owed = all === true ? 0 : Math.max(0, owed - 1);
    if (!on) return;
    if (!owed && !talking) clearTimeout(silent);
    unsure = no;
    const took = runner.words(), h = held;
    held = null;
    if (h) shelve(h);
    else if (took) { unheard = true; did.push("what was about to be sent was not sent: what the person said then was not made out"); }
    did.push("a phrase of the person was not made out and is lost: they are asked to say it again");
    mic.trace?.({ k: "missed" });
    shelveBegun();   // it may have been the end of a phrase the model waits for: its beginning is not lost
    if (plain(text)) keep(text, "");
    runner.thaw();
    dull = why === "muffled" ? dull + 1 : 0;
    say(dull > 1 ? { line: [t("web.dive.mic_muffled"), mic.device?.()].filter(Boolean).join(": "), stay: true, asks: true } : { line: t("web.dive.not_heard"), asks: true });
  }
  // what would leave after a sound that was not made out
  function shelve(h) {
    if (h.kind === "pass") { did.push(`the words for ${h.to} were not sent: what the person said after them was not made out`); return keep(h.text, h.to); }
    did.push(h.kind === "answer" ? `the answer to the card ${h.card} was not given: what the person said after it was not made out` : "the send was not made: what the person said after it was not made out");
  }
  // the person is silent and no text is owed: what waited for the end of their words goes on
  function settle() {
    if (talking) return;
    owed = 0;
    runner.thaw();
    if (!pending()) chain = chain.then(flush);
    draw();
  }
  // unsure — a voice sounded and no words came of it: a cough, or a short word the recognition lost. While something waits to
  // leave it may have been a "no": it is a sound that was not made out, not a silence
  function final(text, unsure = false) {
    text = String(text || "").trim();
    mic.trace?.({ k: "heard", text, ...(unsure && !text ? { why: "no words" } : {}) });
    if (unsure && !plain(text) && (held || unended || pending() || (runner.busy() && runner.state().step?.send))) return missed();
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
    if (kind === "stop" && (busy() || Date.now() - stoppedAt < JUST)) { if (busy()) stop(); return draw(); }
    if (kind === "off") return turn(false);
    if (kind === "send" && field()) { settle(); return sendField(); }
    // "show my errands": their list comes up under the plate (errands.js); with none to list the model says so
    if (kind === "errands" && attached.some((part) => part.place?.("errands"))) { did.push("the person asked for the list of their errands: it is open under the plate"); return settle(); }
    if (kind === "undo" && (held || Date.now() - doneAt < FRESH)) { runner.thaw(); return undo(); }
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
    const a = { no: ++no, text, run: mic.run?.() || "", acc: "", whole: false, why: "", told: did.splice(0), acts: [], at: 0, facts: [], kinds: [], done: false,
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
    if (!speaking() && !pending(a.no)) await flush();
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
  }
  // the answer about a phrase did not come, or broke off. Nothing of it was done — its words stand under the plate, a press
  // passes them on; a line of it was done already (the words went, a session was opened) — they are not offered a second time
  function lost(a, code) {
    if (a.done || asks.get(a.no) !== a) return;
    mic.drop?.(a.no);
    const stopped = a.no <= closed, acted = a.kinds.length > 0;
    finish(a, stopped ? "stopped" : "lost");
    if (!stopped && !acted) keep(saidOf(a), "", ["failed", "slow", "over"].includes(code) ? "" : reason(code));
    // words of an earlier phrase may wait for this one: with nothing more to come they go
    if (held && !speaking() && !pending()) chain = chain.then(flush);
  }
  const reason = (code) => { const key = `web.dive.why_${code}`, line = t(key); return line === key ? t("web.dive.why_network") : line; };
  // the phrase as it was said, with the piece before it when that one broke off
  const cut = (a) => (carry && carry.no === a.no - 1 ? carry : null);
  const saidOf = (a) => (cut(a) ? `${carry.text} ${a.text}` : a.text);
  // the phrases the words of an answer come from: the server compares them with what was said (modules/voice/heard.py)
  const from = (a) => ({ run: a.run, no: [...(cut(a)?.said.no || []), a.no] });

  // --- doing a line
  async function perform(a, x) {
    if (a.no <= closed || a.left) return;   // (left - a file is being read for this phrase: it is asked anew)
    if (x.do === "pass") return passing(a, x);
    if (x.do === "more") {
      // asked once more as a whole phrase, it waits for its end again: the words stand under the plate, nothing is silent
      if (a.whole_) { a.kinds = a.kinds.filter((k) => k !== "more"); return; }
      // what they said after it was not made out, and may have been its end: asked again it would be a new phrase and leave by
      // itself. Its beginning stands under the plate
      if (a.no <= unsure) { a.kinds = a.kinds.filter((k) => k !== "more"); return; }
      carry = { text: saidOf(a), no: a.no, said: from(a) };
      return awaited(a);
    }
    if (x.do === "ok" || x.do === "none") return;
    // a list of remarks is being said: the model tells which phrase is the next of them, and whom the list is handed to
    if (x.do === "note") { const steps = planned([["note", "", a.text]], a.text); if (steps) await run(steps); else did.push("note: no remarks are being gathered"); return; }
    if (x.do === "undo") return undo(a);
    if (x.do === "read") return reading(a, x);
    if (x.do === "send") return holding(a, { kind: "send", a });
    // another answer to the same card takes the place of the one that waits: "the first... no, the second"
    if (x.do === "answer") {
      const key = `answer\n${x.card}\n${JSON.stringify(x.parts)}`;
      if ((a.went ||= new Set()).has(key)) return;   // the same line twice in one answer is one answer
      a.went.add(key);
      return holding(a, { kind: "answer", card: x.card, a, x }, held?.kind === "answer" && held.card === x.card);
    }
    if (!speaking()) await flush();   // what waits to leave goes before anything else is done; not while the person may still take it back
    if (x.do === "off") return turn(false);
    const got = x.do === "open" ? opening(x.id) : x.do === "back" ? back() : x.do === "press" ? pressing(x.title, x.want)
      : x.do === "find" ? { steps: [acts.find(x.words)] } : { steps: [acts.scroll(x.to)] };
    const what = [x.do, x.id || x.title || x.words || x.to || ""].join(" ").trim();
    if (!got) { did.push(`${what}: there is no such thing here`); return; }
    for (const s of got.steps) if (["open", "view", "back", "close", "scroll"].includes(s.id)) s.swift = true;
    const st = await ran(got.steps);
    const ok = st.mode === "done", refused = st.results.find((r) => r.step.refused);
    did.push(ok ? `done: ${what}` : refused ? `${what}: only the person's own press can do this` : `not done: ${what}`);
    if (a.no > closed) fact(a, refused ? t("web.dive.press_only") : lineOf(st));
  }
  // an answer to a question card: given as the person's word where the hub takes it so, else the card is opened for their press
  async function answering(a, x) {
    const can = attached.map((p) => p.reply?.(x, saidOf(a), from(a), a.cards)).find(Boolean), at = can?.name === onScreen() ? null : opening(x.card);
    if (!can) { did.push(`answer ${x.card}: there is no such card`); return; }
    for (const s of at?.steps || []) s.swift = true;
    const steps = [...(at?.steps || []), ...(can.step ? [can.step] : [])];
    const st = steps.length ? await ran(steps) : { mode: "done", results: [] };
    const given = !!can.step && st.mode === "done";
    if (can.step) mic.trace?.({ k: given ? "answered" : "not answered", to: can.name, text: can.step.text });
    did.push(given ? `answered the card of ${can.name}: ${can.step.text}` : can.step ? `the card of ${can.name} was not answered` : `the card of ${can.name} is open, the person presses the answer: ${can.why}`);
    if (a.no > closed) fact(a, can.step ? toldOf(st) : [steps.length ? lineOf(st) : "", t("web.dive.press_only")].filter(Boolean).join(". "));
  }
  const lineOf = (st) => (st.why === "changed" ? t("web.dive.page_changed") : st.results.length ? outcome(t, st.results) : t("web.dive.stopped"));
  // ... and when a sound that was not made out took its send away, the plate says both
  function toldOf(st) {
    const why = unheard && st.mode !== "done" ? t("web.dive.not_heard") : "";
    unheard = false;
    return [lineOf(st), why].filter(Boolean).join(". ");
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
    say(own_ ? { stay: true, ...own_ } : { line: toldOf(st) });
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
    if (talked.includes(a.no)) talked.splice(talked.indexOf(a.no), 1);   // the phrase of the talk is the one asked now, once
    const again = ask(saidOf(a), a.cards, got?.ok ? got.file : "");
    again.read_ = !!got?.ok; again.reads = tried + 1;
    // what they said after this phrase was not made out: asked anew it is a new phrase, and nothing leaves by it by itself
    if (a.no <= unsure) unsure = again.no;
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
    if (held?.kind === "pass" && held.to === to && held.errand === more?.id) {
      held.text = `${held.text} ${text}`; held.a = a; held.gist ||= gist;
      held.said.no = [...new Set([...held.said.no, ...said.no])].sort((m, n) => m - n).slice(-TALK);
      return gone(a);
    }
    return holding(a, { kind: "pass", to, text, a, said, gist, errand: more?.id });
  }
  // it leaves when the person is silent and nothing of theirs is still to be read: what they say meanwhile may add to it or
  // take it back. instead — it takes the place of what waits (another answer to the same card)
  async function holding(a, what, instead = false) {
    if (a.no <= unsure) return shelve(what);   // what they said after this phrase was not made out
    if (!instead) await flush();
    held = what;
    return gone(a);
  }
  async function gone(a) { if (!speaking() && !pending(a.no)) await flush(); }
  async function flush() {
    const h = held;
    held = null;
    if (h?.kind === "pass") await pass(h.text, h.to, h.a, undefined, h.said, h.gist, h.errand);
    else if (h?.kind === "answer") await answering(h.a, h.x);
    else if (h) await sendField();
  }
  // said - the phrases they come from; null - the person has read them on the plate and pressed
  // gist - how a message the model wrote begins: the plate says it after the name
  // errand - the one these words add to; without it they are a new one, on a hub that keeps errands (core/errands.py):
  // what the person told a session by voice stays open until that session closes it
  async function pass(text, to, a, id = newClientId(), said, gist = "", errand = "") {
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
      const line = [t("web.dive.sent", { name: named(to) }), gist].filter(Boolean).join(": ");
      if (a && a.no > closed && !a.done) fact(a, line); else say({ line });   // an answer read long ago is not shown again for it
      for (const p of attached) p.passed?.(to, id);   // the window goes where the words went (follow.js)
      return;
    }
    did.push(`not passed to ${to}${why ? `: ${why}` : ""}`);
    mic.trace?.({ k: "not sent", to, text, why });
    keep(text, to, why, id, errand);   // the same words again go under the same number: one message
  }
  // what is written in the field of the open session, by hand or by voice, goes by the send's own rules (send.js)
  const field = () => { const name = onScreen(), text = S.drafts[name]; return name && plain(text || "") ? { name, text, files: [...(S.pending[name] || [])] } : null; };
  async function sendField() {
    const d = field(), by = attached.find((p) => p.send);
    if (!d) { did.push("send: the field is empty"); return tell("nothing_to_send"); }
    if (!by?.ready()) { did.push("send: this hub does not send by voice yet, the person presses Send"); return tell("send_press"); }
    draft = d;
    const st = await by.send(d);   // the next line waits for it: its second and a half to be taken back, and the core's answer
    did.push(st?.mode === "done" ? `sent what stood in the field of ${d.name}` : `what stands in the field of ${d.name} was not sent`);
    if (st?.mode === "done") for (const p of attached) p.passed?.(d.name, st.results.at(-1)?.step.message || "");
  }

  // --- stopping and taking back
  function stop() {
    const h = held, was = busy();
    for (const n of [...(h?.kind === "pass" ? h.said.no : []), ...[...asks.values()].filter((a) => a.no > closed && !a.done).map((a) => a.no), ...(unended ? [unended.no] : [])]) fate.set(n, {});
    shelveBegun();
    closed = no; held = null; stoppedAt = Date.now(); carry = null;
    for (const a of asks.values()) mic.drop?.(a.no);
    runner.stop();
    for (const ok of [...waits.values()]) ok({ mode: "stopped", why: "asked", results: [] });
    waits.clear();
    if (was) did.push("the person said stop: what was not done yet is dropped");
    if (h?.kind === "pass") keep(h.text, h.to);
    if (sending) return say({ line: t("web.dive.too_late") });
    if (was) say({ line: t("web.dive.stopped") }); else draw();
  }
  function undo(a = null) {
    const line = (text) => (a && a.no > closed ? fact(a, text) : say({ line: text }));
    if (held) {
      const h = held;
      held = null;
      if (h.kind === "pass") {
        for (const n of h.said.no) fate.set(n, a ? { by: a.no } : {});
        did.push(`the words for ${h.to} were taken back before they left`);
        return keep(h.text, h.to);
      }
      did.push(h.kind === "answer" ? `the answer to the card ${h.card} was taken back before it went` : "the send was taken back before it went");
      return line(t("web.dive.stopped"));
    }
    if (runner.busy()) runner.stop();
    const r = runner.undo();
    if (r) { did.push("undone"); line(undone(t, r)); return r; }
    if (passed && Date.now() - passed.at < FRESH) { did.push(`undo: the words for ${passed.to} have gone and cannot be taken back`); return line(t("web.dive.undo_cannot")); }
    did.push("undo: there was nothing to take back");
    line(t("web.dive.nothing"));
  }

  // --- the person's own hand on the page: the hub lets go at once, and their press goes on as usual
  function hand(e) {
    if (cloud.owns(e.target)) return;
    if (e.type === "keydown") { if (MODIFIERS.has(e.key) || e.key === "Escape") return; unguard(); }
    for (const p of attached) p.hand?.(e.type);
    if (runner.busy()) stop();
  }
  // a click of the person's own starts what is theirs; a scroll starts nothing: what a press by voice still writes stays guarded
  function click(e) { if (e.isTrusted && !cloud.owns(e.target)) unguard(); }
  // Esc takes the hands off the page and drops what is being done; with nothing to stop it takes the answer away
  function esc(e) {
    if (e.key !== "Escape") return;
    if (!busy() && !talking) { if (cloud.dismiss()) { e.preventDefault(); e.stopImmediatePropagation(); } return; }
    e.preventDefault(); e.stopImmediatePropagation();
    stop();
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
    addEventListener("hashchange", moved);
    addEventListener("keydown", esc, true);
    addEventListener("click", click, true);
    for (const k of HANDS) addEventListener(k, hand, { capture: true, passive: true });
    document.addEventListener("visibilitychange", seen);
    lift(true); cloud.on();
  }
  function down(own_) {
    // the voice that goes off by itself is no hand on the page: the guard stands its time, and a click still lifts it
    if (own_) unguard();
    setTimeout(() => on || removeEventListener("click", click, true), own_ ? 0 : GUARD);
    going.delete(leave);
    removeEventListener("hashchange", moved);
    removeEventListener("keydown", esc, true);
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
    const all = [...unsent.splice(0), ...(held?.kind === "pass" ? [{ text: held.text, to: held.to }] : []),
      ...(unended && carry?.no === unended.no ? [{ text: carry.text, to: reader(onScreen() || hubName()) }] : []),   // a phrase whose end was waited for
      ...[...asks.values()].filter((a) => a.no > closed && !a.done && !a.kinds.length).map((a) => ({ text: saidOf(a), to: reader(onScreen() || hubName()) }))];
    const by = new Map();
    for (const x of all) by.set(x.to, [...(by.get(x.to) || []), x.text]);
    const out = [];
    for (const [name, texts] of by) {
      const text = texts.join(" ");
      if (name && boxes.get(name) && fieldFree(name)) { S.drafts[name] = S.dictated[name] = text; boxes.get(name).refresh(); } else if (name && !boxes.get(name) && !plain(S.drafts[name] || "")) S.drafts[name] = text; else out.push(text);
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
      closed = unsure = no; held = null; carry = null; note = null; talking = false; owed = 0; dull = 0; did = []; draft = null; plate = ""; clearTimeout(silent); clearTimeout(ending); unended = null;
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
    beginnings: () => starts, spoke: () => spoke, heardUntil: () => mic.until?.() ?? performance.now(),
    // sessions whose name is in the words, by the list's own names
    names: (text) => { const p = ` ${plain(text)} `; return (S.snap?.sessions || []).map((s) => s.name).filter((n) => p.includes(` ${plain(n)} `)); },
    get on() { return on; }, get draft() { return draft; },
    hear: { speech, final, missed, part: (e) => heard(e, false), line: (e) => heard(e, true) } };   // what the ears call: a test speaks through it
  const attached = parts.map((attach) => attach(dive, hub));
  return dive;
}

export let dive = null;
export default async function register(hub) {
  let key = null;
  dive = createDive(hub, { parts: [attachSend, attachReply, remarks, attachWatch, attachErrands], changed: () => key && setLiveKey(key) });
  // a machine where it cannot start still has the button when the reason is the person's to mend (a sign-in, Codex itself)
  let can = { ok: false, why: "failed" };
  try { can = await (await fetch("/api/dive")).json(); } catch { return; }
  if (!can.ok && can.why === "no_ears") return;
  // switched off in Settings, the page reloads without the plugin: the button, the strip and the microphone go with it
  dive.know(can);
  setLiveKey(key = { label: hub.t("web.dive.key"), icon: "wave", press: () => (dive.on ? dive.turn(false) : dive.begin()), on: () => dive.on });
}
