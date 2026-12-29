// Errands of voice control on the plate (kept.js), on the page: the plate tells that an errand is done, will not be done,
// waits for the person or has stalled - once, in silence, the newest alone; when the voice is turned on, what has changed
// meanwhile in one line. The name on the plate opens the session that has the errand; one that has stalled can be given to
// the hub by the press under it.
import { S } from "/static/js/state.js";
import { post } from "/static/js/api.js";
import { go } from "/static/js/dialogs.js";
import { hubName } from "./intents.js";
import { createKept } from "./kept.js";

const EVERY = 1000;   // ms between two looks at the errands
const HEAD = 80;      // characters of the person's words on the plate
const LINE = { done: "web.dive.errand_done", dropped: "web.dive.errand_dropped", waiting: "web.dive.errand_waits", stalled: "web.dive.errand_stalled" };
const COUNT = { done: "web.dive.errand_n_done", dropped: "web.dive.errand_n_dropped", waiting: "web.dive.errand_n_waiting", stalled: "web.dive.errand_n_stalled" };
const short = (text) => { const s = String(text || "").trim().split("\n")[0]; return s.length > HEAD ? `${s.slice(0, HEAD).replace(/\s+\S*$/, "")}\u2026` : s; };

export function attachErrands(dive) {
  let news = null, timer = 0, round = 0;   // news - what the plate is to say: { note, seen }
  const rows = () => S.snap?.errands || [];
  const of = (name) => (S.snap?.sessions || []).find((s) => s.name === name);

  // this page is the one that tells of the change, unless another one has said so first
  async function mark(id, rev, turn = round) {
    const r = await post("/api/errand", { id, do: "shown", rev });
    return turn === round && !r.error && !r.data?.already;
  }
  function one(e) {
    const name = dive.named(e.to), words = short(e.text), came = e.state === "waiting" ? "" : short(e.result);
    const line = [`${dive.t(LINE[e.state], { name })}: ${words}`, came].filter(Boolean).join(". ");
    const hub = e.to === hubName();
    // one that has stalled: the hub takes it over; the hub itself stalled - it is opened
    const press = e.state !== "stalled" ? {} : hub ? { press: () => go(e.to), label: dive.t("web.dive.errand_open_hub") }
      : { press: () => { post("/api/errand", { id: e.id, do: "hub" }); self.read(); dive.redraw(); }, label: dive.t("web.dive.errand_to_hub") };
    dive.happened(`the errand ${e.id} (${words}) with ${e.to}: ${e.state}${came ? `, ${came}` : ""} - the plate has told the person`);
    return { line, more: "", stay: true, ...press };
  }
  function many(n, away) {
    const parts = Object.keys(COUNT).filter((k) => n[k]).map((k) => dive.t(COUNT[k], { n: n[k] }));
    dive.happened(`errands that changed ${away ? "while the voice was off" : "just now"}: ${Object.entries(n).map(([k, v]) => `${k} ${v}`).join(", ")} - the plate has told the person`);
    return { line: `${dive.t(away ? "web.dive.errand_away" : "web.dive.errands")}: ${parts.join(", ")}`, more: "", stay: true };
  }
  function tell(x) {
    dive.clear();
    dive.only?.(self);   // one news at a time, the newest
    news = { note: x.one ? one(x.one) : many(x.many, x.away), seen: false };
    dive.redraw();
  }
  const kept = createKept({ rows, mark, tell, awaited: (name) => !!dive.awaited?.(name), working: (name) => of(name)?.status === "working" });
  // in silence: not over the person's words, and not while something of theirs is being done
  const look = () => { if (!dive.engaged()) kept.look(); };

  const self = {
    on() {
      if (!(S.snap?.features || []).includes("errands")) return;   // a hub that keeps none
      kept.look(true);
      timer ||= setInterval(look, EVERY);
    },
    told: (name) => kept.told(name),   // the window has shown this session's answer, or the plate has told of it (follow.js)
    hush() { news = null; },           // another news has come
    news(free) {
      if (!news) return null;
      if (free) { news.seen = true; return news.note; }
      if (news.seen) news = null;
      return null;
    },
    read() { const had = !!news; news = null; return had; },
    off() { clearInterval(timer); timer = 0; news = null; round += 1; kept.clear(); },
  };
  return self;
}
