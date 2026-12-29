// Errands of voice control on the plate (kept.js), on the page: the plate tells that an errand is done, will not be done,
// waits for the person or has stalled - once, in silence, the newest alone; when the voice is turned on, what has changed
// meanwhile in one line. The name on the plate opens the session that has the errand; one that has stalled can be given to
// the hub by the press under it.
// The list (errandlist.js, errands.css): the line "Errands: 3, done 1" is a press that opens every errand the core keeps
// under the plate, and closes it again. It opens by that press or by the person's word ("show my errands"), and while it
// is open the plate's next word waits (main.js), but for one that wants the person now. The card's cross and Esc close it.
import { S } from "/static/js/state.js";
import { post } from "/static/js/api.js";
import { go, goCard } from "/static/js/dialogs.js";
import { hubName } from "./intents.js";
import { listNode, row } from "./errandlist.js";
import { createKept } from "./kept.js";

const EVERY = 1000;   // ms between two looks at the errands
const HEAD = 80;      // characters of the person's words on the plate
const LINE = { done: "web.dive.errand_done", dropped: "web.dive.errand_dropped", waiting: "web.dive.errand_waits", stalled: "web.dive.errand_stalled" };
const COUNT = { done: "web.dive.errand_n_done", dropped: "web.dive.errand_n_dropped", waiting: "web.dive.errand_n_waiting", stalled: "web.dive.errand_n_stalled" };
const ON = ["open", "waiting", "stalled"];   // not over yet: the first number of the line
const short = (text) => { const s = String(text || "").trim().split("\n")[0]; return s.length > HEAD ? `${s.slice(0, HEAD).replace(/\s+\S*$/, "")}\u2026` : s; };

export function attachErrands(dive) {
  let news = null, timer = 0, round = 0;   // news - what the plate is to say: { note, seen }
  let open = false, entry = false;         // the list stands under the plate; closed again, its line alone does
  const gone = new Set();                  // errands the person has taken off the list: they go at once, the core follows
  const given = new Map();                 // ... and those given to the hub: the row says so at once
  const ul = listNode();
  let drawn = "";
  const of = (name) => (S.snap?.sessions || []).find((s) => s.name === name);
  // the errands as the list shows them: one given to the hub is with the hub, open, from that moment
  const rows = () => (S.snap?.errands || []).filter((e) => !gone.has(e.id))
    .map((e) => (given.has(e.id) && e.state === "stalled" ? { ...e, state: "open", to: hubName(), by: hubName(), since: given.get(e.id) } : e));

  // this page is the one that tells of the change, unless another one has said so first
  async function mark(id, rev, turn = round) {
    const r = await post("/api/errand", { id, do: "shown", rev });
    return turn === round && !r.error && !r.data?.already;
  }
  const give = (id) => { given.set(id, Date.now() / 1000); post("/api/errand", { id, do: "hub" }); };
  function one(e) {
    const name = dive.named(e.to), words = short(e.text), came = e.state === "waiting" ? "" : short(e.result);
    const line = [`${dive.t(LINE[e.state], { name })}: ${words}`, came].filter(Boolean).join(". ");
    const hub = e.to === hubName();
    // one that has stalled: the hub takes it over; the hub itself stalled - it is opened
    const press = e.state !== "stalled" ? {} : hub ? { press: () => go(e.to), label: dive.t("web.dive.errand_open_hub") }
      : { press: () => { give(e.id); self.read(); dive.redraw(); }, label: dive.t("web.dive.errand_to_hub") };
    dive.happened(`the errand ${e.id} (${words}) with ${e.to}: ${e.state}${came ? `, ${came}` : ""} - the plate has told the person`);
    return { line, more: "", stay: true, ...press };
  }
  // several at once, or what changed while the voice was off: one line, and its press opens the list
  function many(n, away) {
    const parts = Object.keys(COUNT).filter((k) => n[k]).map((k) => dive.t(COUNT[k], { n: n[k] }));
    dive.happened(`errands that changed ${away ? "while the voice was off" : "just now"}: ${Object.entries(n).map(([k, v]) => `${k} ${v}`).join(", ")} - the plate has told the person`);
    return { line: `${dive.t(away ? "web.dive.errand_away" : "web.dive.errands")}: ${parts.join(", ")}`, more: "", stay: true, brief: true, tally: true, press: () => toggle(true) };
  }
  function tell(x) {
    if (x.one && given.has(x.one.id)) return;   // the person has just given it to the hub themselves
    dive.clear();
    dive.only?.(self);   // one news at a time, the newest
    news = { note: x.one ? one(x.one) : many(x.many, x.away), seen: false };
    dive.redraw();
  }
  const kept = createKept({ rows: () => S.snap?.errands || [], mark, tell, awaited: (name) => !!dive.awaited?.(name), working: (name) => of(name)?.status === "working" });

  // --- the list
  // "Errands: 3, done 1": those not over yet, then how many are done and not done; nothing that is none
  function tally(all) {
    const n = (states) => all.filter((e) => states.includes(e.state)).length, done = n(["done"]), failed = n(["dropped"]);
    const parts = [n(ON) || "", done ? dive.t(COUNT.done, { n: done }) : "", failed ? dive.t(COUNT.dropped, { n: failed }) : ""].filter(Boolean);
    return `${dive.t("web.dive.errands")}: ${parts.join(", ")}`;
  }
  function fill(all) {
    const now = JSON.stringify(all.map((e) => [e.id, e.state, e.to, e.by, e.since, e.result, e.how, e.text]));
    if (now === drawn) return;
    drawn = now;
    ul.replaceChildren(...all.map((e) => row(e, dive.t, hubName())));
  }
  // the list, or its line alone; null - there is nothing to list
  function standing() {
    const all = rows();
    if (!all.length) { open = entry = false; return null; }
    if (open) fill(all);
    return { line: tally(all), more: "", stay: true, tally: true, press: () => toggle(!open), ...(open ? { list: ul } : { brief: true }) };
  }
  function toggle(to) {
    open = to; entry = !to; news = null; drawn = "";
    dive.only?.(self);
    dive.redraw();
  }
  ul.addEventListener("click", (e) => {
    e.stopPropagation();   // the plate's own presses are not these (cloud.js)
    const at = (cls) => e.target.closest(cls), li = at("li"), it = li && rows().find((x) => x.id === li.dataset.id);
    if (!it) return;
    if (at(".dive-drop")) {   // only forgets it: the work goes on. The row goes at once, the next "Remove" has the focus
      const next = (li.nextElementSibling || li.previousElementSibling)?.dataset.id;
      gone.add(it.id); post("/api/errand", { id: it.id, do: "forget" });
      dive.redraw();
      ul.querySelector(`li[data-id="${next}"] .dive-drop`)?.focus();
    } else if (at(".dive-next .dive-press") && it.to !== hubName()) {   // given to the hub: the row stays where it is
      give(it.id);
      dive.redraw();
      ul.querySelector(`li[data-id="${it.id}"] .dive-name`)?.focus();
    } else if (at(".dive-name") || at(".dive-next .dive-press")) {   // who does it, or the card it waits with; the list gives way to it
      if (it.state === "waiting" && it.card) goCard(it.to, it.card); else go(it.by || it.to);
      toggle(false);
    }
  });

  // in silence: not over the person's words, and not while something of theirs is being done
  function look() {
    for (const id of [...given.keys()]) if ((S.snap?.errands || []).find((e) => e.id === id)?.state !== "stalled") given.delete(id);
    if (open || !dive.engaged()) kept.look();   // (an open list is the person's own: its news waits under it)
    if (open || entry) dive.redraw();   // the rows are those of now
  }

  const self = {
    on() {
      if (!(S.snap?.features || []).includes("errands")) return;   // a hub that keeps none
      kept.look(true);
      timer ||= setInterval(look, EVERY);
    },
    told: (name) => kept.told(name),   // the window has shown this session's answer, or the plate has told of it (follow.js)
    hush() { news = null; entry = false; },   // another news has come (an open list stays: that news waits for it)
    holds: () => open && rows().length > 0,
    // "show my errands": the model opens the list by its name among the places
    place(id) { if (id !== "errands" || !rows().length) return false; toggle(true); return true; },
    news(free) {
      if (entry && !free) entry = false;   // something else has come over the line: it is gone, as a news that was said is
      if (open || entry) { const note = standing(); if (note) return note; }
      if (!news) return null;
      if (free) { news.seen = true; return news.note; }
      if (news.seen) news = null;
      return null;
    },
    read() { const had = !!news || open || entry; news = null; open = entry = false; return had; },
    off() { clearInterval(timer); timer = 0; news = null; open = entry = false; drawn = ""; round += 1; kept.clear(); gone.clear(); given.clear(); },
  };
  return self;
}
