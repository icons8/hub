// Sending by voice: what stands in the field of a session, by the separate phrase "send". It stands on the plate first
// (hold.js), and everything it needs is checked again when it leaves; the core checks where the words go (core/spoken.py)
// and marks them as said aloud.
import { S } from "/static/js/state.js";
import { newClientId, receiptOf, sendMessage } from "/static/js/api.js";
import { boxes } from "/static/js/boxes.js";
import { sendSig } from "/static/js/composer.js";
import { unsent } from "/static/js/drafts.js";
import * as mention from "/static/js/mention.js";

const TELL = 10_000;    // ms to learn whether it has arrived
const nap = (ms) => new Promise((r) => setTimeout(r, ms));

export function attachSend(dive) {
  let sent = null;   // the last request whose fate is not known: { name, text, id }

  // the draft's own pictures (remarks, shots.js), all of them and nothing else attached
  const same = (a = [], b = []) => a.length === b.length && a.every((f, i) => f === b[i]);
  const again = (d) => sent?.name === d.name && sent.text === d.text && same(sent.files, d.files);
  // the field is as it was when they said "send" (the plate says whose it is: the session need not be on the screen any more)
  const mine = (d) => S.drafts[d.name] === d.text && same(S.pending[d.name], d.files) && (d.files || []).every((f) => f.meta)
    && S.replyTarget?.view !== d.name && S.cardAim?.view !== d.name && !mention.list(d.name).length;   // cards picked on the board go with the button's message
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
    const id = again(d) ? sent.id : newClientId();
    let result = false;
    return { id: "send", name: d.name, text: d.text, send: true, swift: true, message: id, target: () => document.querySelector("#main form.composer .send"),
      guard: () => mine(d),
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
    // why what stands in the field cannot be sent by voice: a word of the plate's, "" - it can
    bar(d) {
      if (!(S.snap?.features || []).includes("message.spoken")) return "send_press";
      if (mention.list(d.name).length) return "send_press";
      return mine(d) ? "" : "nothing_to_send";
    },
    mine,
    async send(d) {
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
