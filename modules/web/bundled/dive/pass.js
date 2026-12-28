// Passing the person's words on: what they say with a session open is said to that session, and goes to it as a message
// without asking any model. The plate names who gets it while a ring of a second and a half runs: a word, a press on the plate
// or Esc stops it. It goes by the finished text, not by the live words; when that does not come, or the message does not get
// there, the words stay in the session's field or on the plate: nothing that was said is lost. The core checks where they go
// (core/spoken.py). It has a line of its own, apart from the steps of the page (plan.js): several may be on their way.
import { S } from "/static/js/state.js";
import { newClientId, receiptOf, sendMessage } from "/static/js/api.js";
import { boxes } from "/static/js/boxes.js";
import { keep as keepDraft } from "/static/js/drafts.js";
import { glue } from "./join.js";
import { plain } from "./phrases.js";
import { NAME } from "./words.js";

const RING = 1500;      // ms the words can be stopped
const TEXT = 6000;      // ms after the voice the finished text is waited for
const KNOCK = 900;      // ms after a sound: no word has come of it, the ring runs anew
const SPEECH = 2000;    // ms the words wait for somebody who speaks to say "wait"; talk nearby may go on for long
const HEARD = 150, LATE = 500;   // ms of sound past the ring that must be looked through before the words go; to wait for that
const SLOW = 5000, TELL = 20_000;   // ms without an answer of the hub: the plate says that it is being checked; it is given up
const STAND = 4000;     // ms the plate says what has come of it
const KEPT = 60_000;    // ms words that did not go stand on the plate beside those after them
const nap = (ms) => new Promise((r) => setTimeout(r, ms));

export const hubName = () => (S.snap?.sessions || []).find((s) => s.kind === "hub" || (s.system && s.name === "hub"))?.name || "";
// who reads what is said to a session: an executor's lead, whoever raised one that has handed in its work, else itself
export function reader(name) {
  const s = (S.snap?.sessions || []).find((x) => x.name === name);
  return s?.relay || (s?.retired && s.raised_by) || name;
}
// how much of the words of one text is in the other
export function shared(a, b) {
  const A = new Set(plain(a).split(" ")), B = new Set(plain(b).split(" "));
  return [...A].filter((w) => B.has(w)).length / Math.max(A.size, B.size, 1);
}

// dive: { t, same, say, redraw, cloud, acts, fieldFree, speaking(), beginnings(), heardUntil(), noisy(), kept(draft, why), over(a, how) }
export function createPass(dive) {
  const { t } = dive;
  let line = [], last = null, fade = 0, kept = null, lost = [], gone = null;   // last — what the plate says of the one that is over; kept — the words left in
  // a field, lost — those that are only on the plate, gone — the last ones that have arrived

  // --- the words, one after another: { text, live, head, asked — the session they were said to, to — who gets them, final — the
  // finished text has come, rung — the time to stop them is over, went, off — nobody wants them sent }
  const first = () => line.find((a) => !a.off);
  const waiting = () => line.filter((a) => !a.off && !a.went), nearly = 0.34;   // that share of the words is the same: it is their text
  function begin(more) {
    const a = { live: "", head: "", id: newClientId(), final: false, rung: false, went: false, off: false, asking: false, shown: Date.now(), speech: dive.beginnings(), ...more };
    a.to = reader(a.asked);
    line.push(a);
    tell(null);
    if (line.length === 1) go();
    return a;
  }
  async function go() {
    while (line.length) {
      try { await one(line[0]); } catch { if (!line[0].off) keep(line[0], t("web.dive.send_not_line")); }
      line.shift();
      dive.redraw();
    }
  }
  function tell(view) {
    clearTimeout(fade);
    last = view;
    if (view) fade = setTimeout(() => tell(null), STAND);
    dive.redraw();
  }

  const ring = (part) => dive.cloud.root.style.setProperty("--dive-ring", `${Math.min(100, part * 100)}%`);
  async function time(a) {
    const at = dive.beginnings();
    for (let from = performance.now(), past = 0; past < RING && !a.rung; past = performance.now() - from) {
      if (a.off) return;
      if (a.held) { const at_ = performance.now(); while (a.held && !a.off && !a.rung) await nap(30); from += performance.now() - at_; continue; }   // the finger is on "to the hub"
      if (dive.speaking() || dive.beginnings() !== at) {
        // somebody speaks: the words wait until it turns out that no word was said, or that it was something else
        ring(0);
        while (!a.off && dive.speaking()) await nap(40);
        for (const end = performance.now() + KNOCK; !a.off && !dive.speaking() && performance.now() < end;) await nap(40);
        return;
      }
      ring(past / RING);
      await nap(40);
    }
    a.rung = true;
    ring(1);
  }
  async function one(a) {
    dive.redraw();
    while (!a.off && !a.rung) await time(a);
    while (!a.off && !a.final && (dive.speaking() || Date.now() - a.ended() < TEXT)) await nap(40);
    if (a.off) return;
    if (!a.final) return keep(a, t("web.dive.half_heard"));
    // the model reads them meanwhile: talk nearby and what the screen answers go nowhere (main.js judged)
    while (!a.off && !a.byHand && !a.sure && a.judge && Date.now() < a.judge) await nap(30);
    for (const end = performance.now() + SPEECH; !a.off && dive.speaking() && performance.now() < end;) await nap(40);
    // a "wait" said just now must have been heard before the words go
    const now = performance.now();
    while (!a.off && dive.heardUntil() < now - HEARD && performance.now() < now + LATE) await nap(20);
    while (a.held && !a.off && !a.byHand) await nap(30);   // the finger is still on "to the hub"
    if (a.off) return;
    if (!a.byHand && (dive.noisy() || dive.heardUntil() < now - HEARD)) return keep(a, t("web.dive.send_press"));
    await send(a);
  }
  async function send(a) {
    a.went = true;
    const slow = setTimeout(() => { a.asking = true; dive.redraw(); }, SLOW);
    dive.redraw();
    const text = a.to === a.asked ? a.text : `${a.text}\n\n(${t("web.dive.said_at", { name: a.asked })})`;
    const r = await sendMessage({ session: a.to, text, client_id: a.id, spoken: "sent" });
    const got = r.receipt === "accepted" ? true : r.receipt === "refused" ? false : await fate(a);
    clearTimeout(slow);
    if (got === false) return keep(a, r.error || t("web.dive.send_not_line"));
    dive.over(a, got ? "done" : "lost");
    // the same words again go under the same number: the core keeps one message
    if (got === null) return show(a, words(a, "unknown"), a.id);
    if (kept && dive.same(kept.text, a.text)) empty();
    gone = { text: a.text, to: a.asked, line: words(a, "done"), at: Date.now() };
    tell({ mode: "answer", line: words(a, "done") });
    // the words that went are not those the plate decided by: they are shown
    if (a.live && !dive.same(a.live, a.text)) dive.say({ line: `\u00ab${a.text}\u00bb`, long: true });
  }
  // true — arrived, false — refused, null — not known
  async function fate(a) {
    for (const end = performance.now() + TELL; ;) {
      const { receipt } = await receiptOf(a.to, a.id);
      if (receipt === "accepted") return true;
      if (receipt === "refused") return false;
      if (performance.now() > end) return null;
      await nap(700);
    }
  }
  // it did not go: the words are in the session's field, or on the plate with a press when there is no place for them there
  function keep(a, why) {
    a.off = true;
    dive.over(a, "lost");
    const name = a.asked;
    if (!dive.on) return void (put(name, a.text) || leftover(a.text, name, why));   // the voice has gone off meanwhile
    if (S.cur?.name !== name || !dive.fieldFree(name)) return show(a, why);
    dive.acts.write(name, a.text).run();
    kept = { name, text: a.text };
    dive.kept(kept, why);
  }
  // into the free field of a session that is there, drawn or not: its draft outlives a reload of the page
  function put(name, text) {
    if (!(S.snap?.sessions || []).some((s) => s.name === name && s.state !== "removed") || !dive.fieldFree(name)) return false;
    keepDraft(name);
    S.drafts[name] = S.dictated[name] = text;
    boxes.get(name)?.refresh();
    return true;
  }
  const leftover = (text, to, why, id = "") => { lost.push({ text, to, id, why, at: Date.now(), left: !dive.on }); };   // left — the voice was off: to be offered when it is on
  // one press passes on all that is there: the words of the second one do not take the place of the first
  function show(a, why, id = "") {
    lost = lost.filter((x) => x.left || (Date.now() - x.at < KEPT && x.why === why && x.to === a.asked));
    leftover(a.text, a.asked, why, id);
    if (dive.on) offer(lost);
  }
  function offer(all) {
    const [{ why, to }] = all, one = all.every((x) => x.to === to);
    dive.say({ line: `${why}: ${all.map((x) => `\u00ab${x.text}\u00bb`).join(" ")}`, stay: true, long: true,
      press() { lost = []; for (const x of all) dive.passTo(x.text, x.to, x.id); }, label: one ? t(to === hubName() ? "web.dive.to_hub" : "web.dive.to_name", { name: to }) : t("web.dive.do_it") });
  }
  // the text of words that were put into a field has come after all, and they went: the field is empty again
  function empty() {
    if (S.drafts[kept.name] === kept.text) { S.drafts[kept.name] = ""; delete S.dictated[kept.name]; boxes.get(kept.name)?.refresh(); }
    kept = null;
  }

  const hush = () => { clearTimeout(fade); last = null; };
  const words = (a, end) => { const s = t(`web.dive.${a.to === hubName() ? "pass_hub" : "pass"}_${end}`, { name: NAME + a.to + NAME }); return s.charAt(0).toLocaleUpperCase() + s.slice(1); };
  return {
    begin,
    busy: () => waiting().length > 0,
    sending: () => line.some((a) => a.went),   // it cannot be stopped any more, and it is not known yet whether it has arrived
    pending: (but = null) => waiting().some((a) => a !== but),
    alive: (a) => !!a && !a.off && !a.went,
    // the words whose finished text this is: of those that wait for one the nearest to it; those said last may be written
    // quite otherwise, the ones before them may have lost their text
    match(text) {
      const now = dive.beginnings(), score = (a) => (dive.same(a.live, text) ? 2 : shared(a.live, text)) + (a.speech === now ? 0.5 : 0);
      const near = waiting().filter((a) => !a.final).map((a) => [score(a), a]).sort((x, y) => y[0] - x[0])[0];
      return near?.[0] >= nearly ? near[1] : null;
    },
    of: (entry) => line.find((a) => entry && a.entry === entry && !a.off) || null,
    newest: () => waiting().findLast((a) => !a.final) || null,
    // head — the part of the request before a pause whose text has come already
    text(a, text, entry) { Object.assign(a, { text: a.head ? glue(a.head, text) : text, entry, final: true }); if (entry) entry.act = a.shown; dive.redraw(); },
    // more of the same request, or something else, was said: these are not wanted
    cancel(a) { if (a && !a.went) a.off = true; },
    drop(but) { for (const a of waiting()) if (a !== but) { a.off = true; dive.over(a, "newer"); } },
    // the person's own stop → was there anything to stop
    stop() {
      const all = waiting();
      for (const a of all) { a.off = true; dive.over(a, "stopped"); }
      if (all.length) tell({ mode: "stopped", word: t("web.dive.stopped"), line: t("web.dive.stopped") });
      return all.length > 0;
    },
    // "send", said while they wait: the time to stop them is over. sure — it could be about nothing else: the last of them go
    // whatever the model makes of them
    hurry(sure) { const all = waiting(); for (const a of all) a.rung = true; if (sure && all.length) all.at(-1).sure = true; return all.length > 0; },
    // words that did not go anywhere: "send" sends them
    unsent: () => lost.some((x) => Date.now() - x.at < KEPT),
    // the words that session was given last, while it has said nothing since: "send" is about them
    gone: (name) => (gone?.to === name && !(S.snap?.timelines?.[name] || []).some((i) => ["out", "ask"].includes(i.kind) && i.ts * 1000 > gone.at) && !(S.snap?.sessions || []).find((s) => s.name === name)?.pending?.length ? gone : null),
    resend() { const all = lost.filter((x) => Date.now() - x.at < KEPT); lost = []; for (const x of all) dive.passTo(x.text, x.to, x.id); return all.length > 0; },
    // the voice goes off by itself: the words on their way are in their session's field; → those for which there is no place there
    leave() {
      const by = new Map();
      for (const a of waiting()) { by.set(a.asked, [...(by.get(a.asked) || []), a.text]); a.off = true; dive.over(a, "lost"); }
      hush();
      lost = lost.filter((x) => x.left || Date.now() - x.at < KEPT);   // those still on the plate too
      for (const x of lost) x.left = true;
      for (const [name, all] of by) if (!put(name, all.join(" "))) leftover(all.join(" "), name, t("web.dive.half_heard"));
      return lost.map((x) => x.text);
    },
    // the voice is on again: the words that had no place in a field are offered once more
    again() { const all = lost.filter((x) => x.left); for (const x of all) Object.assign(x, { left: false, at: Date.now() }); if (all.length) offer(all); },
    clear() { for (const a of waiting()) a.off = true; hush(); lost = []; },
    // for the plate, as words.js said() tells of the steps
    view() {
      const a = first(), as = (v) => ({ word: t("web.dive.answer"), sign: "wave", more: "", ...v });
      if (!a) return last && as(last);
      if (a.went) return as({ mode: a.asking ? "checking" : "sending", word: t("web.dive.sending"), sign: a.asking ? "dots" : "ring", line: words(a, a.asking ? "asking" : "doing") });
      const hub = hubName();
      return as({ mode: "sending", word: t("web.dive.sending"), sign: "ring", line: words(a, "doing"), act: true, ...(a.to === hub || !hub ? {} : { label: t("web.dive.rather_hub"), hold(on) { a.held = on; },
        // the hub instead, with no second ring: the hand has said so
        press() { Object.assign(a, { to: hub, asked: hub, rung: true, byHand: true }); dive.redraw(); } }) });
    },
  };
}
