// What the voice asks of the core for a session with a line of its own (decide.js "act"): what stops something or puts it away.
// It stands on the plate first, as words do (hold.js), and "Cancel" or "no" keeps it back. The page's own buttons for these are
// not named to the model: this line is the only way, whatever is on the screen.
import { S, isRunner } from "/static/js/state.js";
import { post } from "/static/js/api.js";
import { t } from "/static/js/i18n.js";
import { memberOf } from "/static/js/who.js";
import { stopTaskLabel } from "/static/js/roles.js";
import { find } from "./reply.js";

const cap = (s) => s.charAt(0).toLocaleUpperCase() + s.slice(1);
const row = (name) => (S.snap?.sessions || []).find((s) => s.name === name);
// a message of the person's own that waits in the queue of a session: the last one
function queued(name) {
  const own = (S.snap?.timelines?.[name] || []).filter((i) => i.kind === "in" && i.id && memberOf(i) === null && (!i.sender || i.sender === ":owner"));
  return own.findLast((i) => { const m = S.snap?.messages?.[i.id]; return m?.state === "queued" && m.removable !== false; });
}
const running = (name) => { const s = row(name); return s && ["busy", "dialog"].includes(s.state) ? { state: s.state, since: s.since } : null; };
const turn = (name, session, path, label) => ({ name, text: label, go: () => post(path, { session }), over: () => !row(session) });
const DO = {
  // that very turn: one that has ended meanwhile needs no stop, and the next one is not what they meant
  interrupt(name) {
    const now = running(name);
    return now ? { ...turn(name, name, "/api/interrupt", t("web.main.stop_turn")), over: () => { const s = running(name); return !s || (s.state === now.state && s.since !== now.since); } } : { why: "no turn of it is running" };
  },
  // an executor with its task is stopped: its work stays in its branch, a message wakes it
  sleep: (name) => (isRunner(row(name)) ? turn(name, name, "/api/session/stop", stopTaskLabel()) : turn(name, name, "/api/session/close", t("web.main.sleep"))),
  compact: (name) => ({ ...turn(name, name, "/api/session/compact", t("web.cmd.compact_hint")), label: cap(t("web.cmd.compact_hint")) }),
  unqueue(name) {
    if (!S.snap?.timelines?.[name]) return { why: "its messages are not on this page yet: open it, look, then ask again" };
    const it = queued(name);
    return it ? { ...turn(name, name, "", `${t("web.strip.remove")}: ${it.text}`), label: t("web.strip.remove"), go: () => post("/api/queue/cancel", { session: name, id: it.id }), over: () => S.snap?.messages?.[it.id]?.state !== "queued" }
      : { why: "no message of theirs waits in its queue" };
  },
};
// what - interrupt | sleep | compact | unqueue, dismiss (a card), away, restart (the hub); whom - the session (a card for dismiss, hours for away).
// → { name, text, label?, go() - the request, over() - there is nothing left to do it to } or { why } - it cannot be, for the model
// known - the cards that were there when it was said: another that came since is not the one they meant
export function asked(what, whom, known = null) {
  if (what === "restart") return { name: "", text: t("web.updates.restart_hub"), label: t("web.updates.restart_hub"), go: () => post("/api/restart", { parts: [] }), over: () => false };
  if (what === "away") {
    const hours = whom ? Number(whom.replace(",", ".")) : null;
    return whom && !(hours > 0) ? { why: "the hours are a number" } : { name: "", text: [t("web.away.go"), whom && `${whom} ${t("web.away.unit_hours")}`].filter(Boolean).join(", "), label: t("web.away.go"), go: () => post("/api/away", hours ? { hours } : {}), over: () => false };
  }
  if (what === "dismiss") {
    const card = find(whom);
    if (card && known && !known.has(card.rid)) return { why: "the card has changed since they spoke: read them the new one" };
    return card ? { rid: card.rid, name: card.name, text: t("web.cards.close_label"), label: t("web.cards.box_close"), go: () => post("/api/question/dismiss", { session: card.name, request_id: card.rid }), over: () => find(whom)?.rid !== card.rid } : { why: "there is no such card" };
  }
  return !DO[what] ? { why: "there is no such thing to ask" } : !row(whom) ? { why: "there is no such session" } : DO[what](whom);
}
