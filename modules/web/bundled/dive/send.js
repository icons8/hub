// Sending by voice: the draft the voice put, to its own open session, by the separate phrase "send" and a second and a half
// to take it back. Everything it needs is checked again when the time is over; the core checks where the words go
// (core/spoken.py) and marks them as said aloud.
import { S } from "/static/js/state.js";
import { newClientId, receiptOf, sendMessage } from "/static/js/api.js";
import { boxes } from "/static/js/boxes.js";
import { sendSig } from "/static/js/composer.js";
import { unsent } from "/static/js/drafts.js";
import * as mention from "/static/js/mention.js";

const WAIT = 1500;      // ms the send can be taken back; any sound of speech does it, and a press on the plate
const HEARD = 150;      // ms of sound past that time that must be looked through before the request goes
const LATE = 500;       // ms to wait for that sound: later or lost — not sent
const TELL = 10_000;    // ms to learn whether it has arrived
const nap = (ms) => new Promise((r) => setTimeout(r, ms));

// the time a step that sends can be stopped: any sound of speech does it, and a press on the plate. step.deaf — what sounded at
// its very end is not known
export async function countdown(dive, step) {
  for (let from = performance.now(); performance.now() - from < WAIT;) {
    if (!dive.runner.busy()) return;
    await nap(40);
  }
  const end = performance.now();
  while (dive.heardUntil() < end + HEARD && performance.now() < end + LATE) await nap(20);
  step.deaf = dive.heardUntil() < end + HEARD;
}

export function attachSend(dive) {
  let sent = null;   // the last request whose fate is not known: { name, text, id }

  // the draft's own pictures (remarks, shots.js), all of them and nothing else attached
  const same = (a = [], b = []) => a.length === b.length && a.every((f, i) => f === b[i]);
  const again = (d) => sent?.name === d.name && sent.text === d.text && same(sent.files, d.files);
  const mine = (d) => S.cur?.name === d.name && S.drafts[d.name] === d.text && same(S.pending[d.name], d.files) && (d.files || []).every((f) => f.meta)
    && S.replyTarget?.view !== d.name && S.cardAim?.view !== d.name;
  function emptied(d) {
    if (S.drafts[d.name] !== d.text) return;
    delete S.dictated[d.name];
    S.drafts[d.name] = "";
    S.pending[d.name] = (S.pending[d.name] || []).filter((f) => !d.files?.includes(f));
    boxes.get(d.name)?.refresh();
  }
  // true — arrived, false — refused, null — still not known; sent.lost — the core has never heard of it
  async function fate(d, id, ms) {
    for (const end = performance.now() + ms; ;) {
      const { receipt } = await receiptOf(d.name, id);
      if (sent) sent.lost = receipt === "unknown";
      if (receipt === "accepted") return true;
      if (receipt === "refused") return false;
      if (performance.now() > end) return null;
      await nap(700);
    }
  }

  function step(d) {
    // the same words again go under the same number: whatever became of the first request, the core keeps one message
    const id = again(d) ? sent.id : newClientId(), at = dive.spoke();
    let result = false;
    return { id: "send", name: d.name, text: d.text, send: true, message: id, target: () => document.querySelector("#main form.composer .send"),
      // the plate shows the stop sign meanwhile; the light and the pointer already stand on the button
      hold() { return countdown(dive, this); },
      guard() { return !this.deaf && dive.spoke() === at && mine(d); },
      async run() {
        this.asking = true; dive.redraw();
        sent = { ...d, id }; result = null;
        const body = { session: d.name, text: d.text, client_id: id, ...(d.files?.length ? { attachments: d.files.map((f) => f.meta) } : {}) };
        // until its fate is known the words stand in the field: the button sends them under the same number, one message
        unsent.set(d.name, { sig: sendSig(body), client_id: id });
        const r = await sendMessage({ ...body, spoken: "sent", said: { field: true } });
        result = r.receipt === "accepted" ? true : r.receipt === "refused" ? false : await fate(d, id, TELL);
        this.asking = false;
        if (result !== null && unsent.get(d.name)?.client_id === id) unsent.delete(d.name);
        if (result === false) { this.why = r.error || ""; sent = null; }
        if (result === true) { emptied(d); sent = null; }
      },
      check: () => result };
  }

  return {
    ready: () => (S.snap?.features || []).includes("message.spoken"),
    async send(d) {
      if (!mine(d)) return dive.tell("nothing_to_send");
      if (mention.list(d.name).length) return dive.tell("send_press");   // cards picked on the board go with the button's message
      if (again(d) && !sent.lost) {   // went a moment ago: only asked about
        const got = await fate(d, sent.id, 0);
        if (got === true) { emptied(d); sent = null; return dive.tell("sent", { name: d.name }); }
        if (got === false) { sent = null; return dive.tell("send_not_line"); }
        if (sent.lost) return dive.tell("send_not_line");
        return dive.tell("send_unknown_line", { name: d.name });
      }
      return dive.run([step(d)]);
    },
  };
}
