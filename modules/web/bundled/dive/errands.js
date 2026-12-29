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

  // the core is told that this page has told of the change: "already" - another one has said so; "failed" - no answer (the
  // network, the server: it is said again); "refused" - the core will not take it, and saying it again every second is no use
  async function mark(id, rev, turn = round) {
    const r = await post("/api/errand", { id, do: "shown", rev });
    return turn !== round || r.data?.already ? "already" : !r.error ? "ok" : !r.status || r.status >= 500 ? "failed" : "refused";
  }
  function one(e) {
    const name = dive.named(e.to), words = short(e.text), came = e.state === "waiting" ? "" : short(e.result);
    const line = [`${dive.t(LINE[e.state], { name })}: ${words}`, came].filter(Boolean).join(". ");
    const hub = e.to === hubName();
    // one that has stalled: the hub takes it over; the hub itself stalled - it is opened
    const press = e.state !== "stalled" ? {} : hub ? { press: () => go(e.to), label: dive.t("web.dive.errand_open_hub") }
      : { press: () => give(e.id, line), label: dive.t("web.dive.errand_to_hub") };
    dive.happened(`the errand ${e.id} (${words}) with ${e.to}: ${e.state}${came ? `, ${came}` : ""} - the plate has told the person`);
    return { line, more: "", stay: true, ...press };
  }
  // "Give to the hub": the line goes when the core has taken it; refused, it stays with its press and says why
  async function give(id, line) {
    const mine = news, r = await post("/api/errand", { id, do: "hub" });
    if (news !== mine || !mine) return;
    if (r.error) mine.note = { ...mine.note, line: `${line}. ${r.error}` }; else news = null;
    dive.redraw();
  }
  function many(n, away) {
    const parts = Object.keys(COUNT).filter((k) => n[k]).map((k) => dive.t(COUNT[k], { n: n[k] }));
    dive.happened(`errands that changed ${away ? "while the voice was off" : "just now"}: ${Object.entries(n).map(([k, v]) => `${k} ${v}`).join(", ")} - the plate has told the person`);
    return { line: `${dive.t(away ? "web.dive.errand_away" : "web.dive.errands")}: ${parts.join(", ")}`, more: "", stay: true };
  }
  function tell(x, keys) {
    if (news && !news.seen) return kept.lost(keys);   // the one before it has not stood on the plate yet: this one comes at the next look
    dive.clear();
    dive.only?.(self);   // one news at a time, the newest
    news = { note: x.one ? one(x.one) : many(x.many, x.away), seen: false, keys, waits: x.one?.state === "waiting" ? x.one.id : "" };
    dive.redraw();
  }
  const kept = createKept({ rows, mark, tell, awaited: (name) => !!dive.awaited?.(name), working: (name) => of(name)?.status === "working" });
  // in silence: not over the person's words, and not while something of theirs is being done
  function look() {
    // "maps waits for you" is news while it waits: the card answered, the line goes by itself
    if (news?.waits && rows().find((e) => e.id === news.waits)?.state !== "waiting") { news = null; dive.redraw(); }
    if (!dive.engaged()) kept.look();
  }
  const drop = () => { if (news && !news.seen) kept.lost(news.keys); news = null; };

  const self = {
    on() {
      if (!(S.snap?.features || []).includes("errands")) return;   // a hub that keeps none
      kept.look(true);
      timer ||= setInterval(look, EVERY);
    },
    // the window has shown this session's answer to these messages, or the plate has told of it (follow.js)
    told: (name, what) => kept.told(name, what),
    hush() { if (news?.seen) news = null; },   // another news has come over the one that was read here
    news(free) {
      if (!news) return null;
      if (free) {
        if (!news.seen) { news.seen = true; kept.shown(news.keys); }   // it stands on the plate now: the core is told so
        return news.note;
      }
      if (news.seen) news = null;
      return null;
    },
    read() { const had = !!news; drop(); return had; },
    off() { clearInterval(timer); timer = 0; drop(); round += 1; kept.clear(); },
  };
  return self;
}
