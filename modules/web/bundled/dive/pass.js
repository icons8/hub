// Passing the person's words on: what they say with a session open is said to that session, and goes to it as a message
// without asking any model. The plate names who gets it while a ring of a second and a half runs: a word, a press or Esc
// stops it. It goes by the finished text, not by the live words; when that does not come, or the message is refused, the
// words stay in the session's field: nothing that was said is lost. The core checks where they go (core/spoken.py).
import { S } from "/static/js/state.js";
import { newClientId, receiptOf, sendMessage } from "/static/js/api.js";
import { boxes } from "/static/js/boxes.js";

const RING = 1500;      // ms the words can be stopped
const TEXT = 6000;      // ms after the voice the finished text is waited for
const KNOCK = 900;      // ms after a sound: no word has come of it, the ring runs anew
const HEARD = 150, LATE = 500;   // ms of sound past the ring that must be looked through before the words go; to wait for that
const SLOW = 5000, TELL = 20_000;   // ms without an answer of the hub: the plate says that it is being checked; it is given up
const nap = (ms) => new Promise((r) => setTimeout(r, ms));

export const hubName = () => (S.snap?.sessions || []).find((s) => s.kind === "hub" || (s.system && s.name === "hub"))?.name || "";
// who reads what is said to a session: an executor's lead, whoever raised one that has handed in its work, else itself
export function reader(name) {
  const s = (S.snap?.sessions || []).find((x) => x.name === name);
  return s?.relay || (s?.retired && s.raised_by) || name;
}

export function createPass(dive) {
  const { t } = dive;
  let kept = null;   // the words left in a field: { name, text }
  const later = (what) => setTimeout(what);   // once the plan has ended: what its end says does not cover it
  const mine = () => kept && S.drafts[kept.name] === kept.text;
  // their text has come after all, and they go
  function empty(text) { if (!kept || !dive.same(kept.text, text)) return; if (mine()) { S.drafts[kept.name] = ""; delete S.dictated[kept.name]; boxes.get(kept.name)?.refresh(); } kept = null; }

  // it did not go: the words are in the session's field, or on the plate with a press when there is no place for them there
  function keep(a, why) {
    const name = a.asked;
    if (S.cur?.name === name && dive.fieldFree(name)) {
      dive.acts.write(name, a.text).run();
      kept = { name, text: a.text };
      return dive.kept(kept, why);
    }
    dive.say({ line: `${why}: \u00ab${a.text}\u00bb`, stay: true, long: true, press: () => dive.passTo(a.text, a.asked), label: t("web.dive.to_name", { name: a.asked }) });
  }
  async function fate(a, id, ms) {
    for (const end = performance.now() + ms; ;) {
      const { receipt } = await receiptOf(a.to, id);
      if (receipt === "accepted") return true;
      if (receipt === "refused") return false;
      if (performance.now() > end) return null;
      await nap(700);
    }
  }

  // a: { text, asked — the session it was said to, to — who gets it, final — the finished text has come, off — nobody wants it any
  // more, rung — the ring is over or was not needed, ended() — when the voice ended }
  function step(a) {
    const id = newClientId();
    let result = false;
    const over = () => a.off || !dive.runner.busy();
    const ring = (part) => dive.cloud.root.style.setProperty("--dive-ring", `${Math.min(100, part * 100)}%`);
    // somebody speaks: until it turns out that no word was said, or that it was something else
    async function still() {
      while (!over() && dive.speaking()) await nap(40);
      for (const end = performance.now() + KNOCK; !over() && !dive.speaking() && performance.now() < end;) await nap(40);
    }
    async function rung() {
      const at = dive.beginnings();
      for (let from = performance.now(), past = 0; past < RING && !a.rung; past = performance.now() - from) {
        if (over()) return;
        if (dive.speaking() || dive.beginnings() !== at) { ring(0); return still(); }
        ring(past / RING);
        await nap(40);
      }
      a.rung = true;
      ring(1);
    }
    const self = { ring: true, swift: true, get id() { return a.to === hubName() ? "pass_hub" : "pass"; }, get name() { return a.to; }, target: () => null, get gone() { return a.off; },
      // the hub instead, with no second ring: the hand has said so
      aside: () => (a.to === hubName() || a.went ? null : { label: t("web.dive.rather_hub"), press() { a.to = a.asked = hubName(); a.rung = true; dive.redraw(); } }),
      async hold() {
        while (!over() && !a.rung) await rung();
        while (!over() && !a.final && (dive.speaking() || Date.now() - a.ended() < TEXT)) await nap(40);
        while (!over() && dive.speaking() && !a.final) await nap(40);
        const end = performance.now();
        while (!over() && dive.heardUntil() < end - HEARD && performance.now() < end + LATE) await nap(20);
      },
      guard: () => !a.off,
      async run() {
        if (!a.final) return dive.passed(a, null), void later(() => keep(a, t("web.dive.half_heard")));
        a.went = true; result = null; empty(a.text);
        const slow = setTimeout(() => { this.asking = true; dive.redraw(); }, SLOW);
        const text = a.to === a.asked ? a.text : `${a.text}\n\n(${t("web.dive.said_at", { name: a.asked })})`;
        const r = await sendMessage({ session: a.to, text, client_id: id, spoken: "sent" });
        result = r.receipt === "accepted" ? true : r.receipt === "refused" ? false : await fate(a, id, TELL);
        clearTimeout(slow); this.asking = false;
        dive.passed(a, result);
        if (result === false) later(() => keep(a, r.error || t("web.dive.send_not_line")));
        // the words that went are not those the plate decided by: they are shown
        else if (result && a.live && !dive.same(a.live, a.text)) later(() => dive.say({ line: `\u00ab${a.text}\u00bb`, long: true }));
      },
      check: () => result };
    return self;
  }
  return { step };
}
