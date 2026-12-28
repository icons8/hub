// An answer to a session's question card, given by voice (spec d4704025, section 5): the model names the card and what is
// chosen (decide.js "answer"), the page gives it as the person's own word (POST /api/answer, spoken: "voice"). What goes waits
// a second and a half first (send.js countdown): any sound, a press or Esc stops it, and then the card is looked at once more.
// A card of several questions gets an answer to each. Only on a core that takes words said by voice for the owner's (the
// feature "message.voice"); on an earlier one, and for a permission or a tool, the card is opened and the person presses.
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
// what the person has typed in the card's own fields and not sent: an answer by voice is what they said, so these words do
// not go with it, and they are not lost with the card either (main.js puts them into the session's message field)
export function typed(c) {
  const at = document.querySelector(`[data-key="${CSS.escape(`card:${c.name}:req:${c.rid}`)}"]`), f = at?.matches("form") ? at : at?.querySelector("form");
  return c.asks.map((_, i) => (f?.elements[`other${i}`]?.value || "").trim()).filter(Boolean).join("\n");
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
  function step(card, answers, said = null) {
    const text = Object.values(answers).join("; ");
    const at = dive.spoke(), body = { session: card.name, request_id: card.rid, answers, spoken: "voice", client_id: newClientId(), ...(said ? { said } : {}) };
    let result = false;
    return { id: "reply", name: card.name, text, said: text.length > SHOWN ? `${text.slice(0, SHOWN)}\u2026` : text, send: true,
      target: () => document.querySelector(`[data-key="${CSS.escape(`card:${card.name}:req:${card.rid}`)}"]`) || document.querySelector("#main form.composer"),
      hold() { return countdown(dive, this); },
      guard() { return open(card) && !this.deaf && dive.spoke() === at; },   // words said since take it away; a sound alone does not
      async run() {
        this.asking = true; result = null; dive.redraw();
        result = verdict(await post("/api/answer", body)) ?? await fate(body);
        this.asking = false;
      },
      check: () => result };
  }
  // the answer to one question: an option's own text, or the person's words; null — the card has no such option
  function one(q, part, text) {
    const options = q.options || [];
    if (part.own) return q.options_only === true ? null : text;
    if (!part.picks.length || part.picks.some((n) => !options[n - 1]) || (part.picks.length > 1 && !q.multiSelect)) return null;
    return part.picks.map((n) => options[n - 1].label).join(", ");
  }
  return {
    // got — the model's line { card, parts: [{ picks: [numbers] } | { own: true }] }, a part a question; text — the phrase as
    // it was said, said — the numbers of its phrases: an answer in words is theirs, never the model's
    // known — the cards that were there when the phrase was said
    // → { name, step } — it goes; { name, why } — the card is there, but the answer is the person's own press: why, for the model
    reply(got, text, said, known) {
      const card = find(got.card);
      if (!card) return null;
      // another card has taken its place since the phrase was said: "the first" was about the one before
      if (known && !known.has(card.rid)) return { name: card.name, why: "the card has changed since they spoke: read them the new one" };
      if (!(S.snap?.features || []).includes("message.voice")) return { name: card.name, why: "this hub does not take an answer by voice yet" };
      if (got.parts.length !== card.asks.length) return { name: card.name, why: `the card has ${card.asks.length} questions: an answer to each is needed, in their order` };
      const given = card.asks.map((q, i) => one(q, got.parts[i], text));
      if (given.includes(null)) return { name: card.name, why: "the card has no such option, or takes only one of them" };
      // words of their own go with the phrases they were said in: the server compares them
      return { name: card.name, card, step: step(card, Object.fromEntries(card.asks.map((q, i) => [q.question, given[i]])), got.parts.some((x) => x.own) ? said : null) };
    },
  };
}
