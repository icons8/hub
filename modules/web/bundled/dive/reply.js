// An answer to a session's question card, given by voice (spec d4704025, section 5): the model names the card and what is
// chosen (decide.js "answer"), the page gives it as the person's own word (POST /api/answer, spoken: "voice"). What goes waits
// a second and a half first (send.js countdown): any sound, a press or Esc stops it, and then the card is looked at once more.
// Only on a core that takes words said by voice for the owner's (the feature "message.voice"); on an earlier one, and for a card
// of several questions, a permission or a tool, the card is opened and the person presses.
import { S } from "/static/js/state.js";
import { newClientId, post } from "/static/js/api.js";
import { countdown } from "./send.js";

const TELL = 10_000;    // ms to learn whether it has arrived
const SHOWN = 80;       // characters of the answer in the plate's word about it
const nap = (ms) => new Promise((r) => setTimeout(r, ms));

// the question a line of the model is about: by its number, or by the name of its session
export function find(id) {
  for (const s of S.snap?.sessions || []) for (const p of s.pending || [])
    if (p.tool === "AskUserQuestion" && [p.qid, p.id, s.name].includes(id)) return { name: s.name, rid: p.request_id, asks: p.input?.questions || [] };
  return null;
}
const open = (c) => (S.snap?.sessions || []).find((s) => s.name === c.name)?.pending?.some((p) => p.request_id === c.rid);
// true — taken, false — refused, null — not known yet: no answer, or it is still in the hub's box
const verdict = (r) => (!r.error ? (r.data?.queued ? null : true) : r.status >= 400 && r.status < 500 ? false : null);

export function attachReply(dive) {
  // asked about under the same number, never given twice
  async function fate(body) {
    for (const end = performance.now() + TELL; performance.now() < end; await nap(700)) {
      const got = verdict(await post("/api/answer", body));
      if (got !== null) return got;
    }
    return null;
  }
  // said — the phrases an answer in the person's own words is made of: the server compares them with what was said
  // (modules/voice/heard.py); an option is the card's own text
  function step(card, answer, said = null) {
    const at = dive.beginnings(), body = { session: card.name, request_id: card.rid, answers: { [card.asks[0].question]: answer }, spoken: "voice", client_id: newClientId(), ...(said ? { said } : {}) };
    let result = false;
    return { id: "reply", name: card.name, text: answer.length > SHOWN ? `${answer.slice(0, SHOWN)}\u2026` : answer, send: true,
      target: () => document.querySelector(`[data-key="${CSS.escape(`card:${card.name}:req:${card.rid}`)}"]`) || document.querySelector("#main form.composer"),
      hold() { return countdown(dive, this); },
      guard() { return open(card) && !this.deaf && dive.beginnings() === at; },
      async run() {
        this.asking = true; result = null; dive.redraw();
        result = verdict(await post("/api/answer", body)) ?? await fate(body);
        this.asking = false;
      },
      check: () => result };
  }
  return {
    // got — the model's line { card, picks: [numbers] } or { card, own: true }; text — the phrase as it was said, said — the
    // numbers of its phrases: an answer in words is theirs, never the model's
    // → { name, step } — it goes; { name, why } — the card is there, but the answer is the person's own press: why, for the model
    reply(got, text, said) {
      const card = find(got.card);
      if (!card) return null;
      if (!(S.snap?.features || []).includes("message.voice")) return { name: card.name, why: "this hub does not take an answer by voice yet" };
      if (card.asks.length !== 1) return { name: card.name, why: "a card of several questions is answered by hand" };
      const q = card.asks[0], options = q.options || [];
      if (got.own) return q.options_only === true ? { name: card.name, why: "this card takes one of its options only" } : { name: card.name, step: step(card, text, said) };
      if (!got.picks.length || got.picks.some((n) => !options[n - 1]) || (got.picks.length > 1 && !q.multiSelect)) return { name: card.name, why: "the card has no such option, or takes only one" };
      return { name: card.name, step: step(card, got.picks.map((n) => options[n - 1].label).join(", ")) };
    },
  };
}
