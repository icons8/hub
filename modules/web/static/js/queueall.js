// "Send all" of the queue above the field: one press gives a busy session everything that waits for it and may go into its
// turn, folded rows too — the same insertion as "Send now" of each row (POST /api/inject), one after another in the
// queue's order. The turn is not interrupted and no turn is started: Claude Code reads the lines together at its next
// step. The core inserts a message only out of the queue, so none goes twice; when the turn ends midway the rest stays in
// the queue and goes from there. A task, a schedule job and a command go only with a turn of their own: they stay.
import { btn, el } from "./dom.js";
import { msgOf, render } from "./state.js";
import { post } from "./api.js";
import { t } from "./i18n.js";

const WAIT = 20000;        // the core refuses an insertion silently: what still stands in the queue after this did not go
const presses = new Map();   // session → {ids, removed, busy, left, error}: rows are rebuilt on every snapshot, the press is not
// what of a press still stands: not a row "Remove" was pressed on meanwhile (strip.js keeps it queued while it may be undone)
const waiting = (p) => p.ids.filter((id) => (msgOf(id) || {}).state === "queued" && !p.removed(id));
const said = (p) => p?.error || (p?.left ? t("web.strip.all_left", { count: waiting(p).length }) : "");

// is there a button, and in what state; "" — none: fewer than two rows may go now
export function allSig(s, rows) {
  const p = presses.get(s.name);
  // a press is of its turn: over with it, but not while the session asks with a card (dialog), the turn goes on after it
  if (p && (!["busy", "dialog"].includes(s.state) || !waiting(p).length)) presses.delete(s.name);
  const now = presses.get(s.name), shown = rows.length > 1 || (rows.length && said(now));   // one left after a refusal: it is said, the row has its own button
  return s.state === "busy" && shown ? `|all${!!now?.busy}${said(now)}` : "";
}

async function sendAll(s, ids, removed) {
  if (presses.get(s.name)?.busy) return;
  const p = { ids, removed, busy: true, left: false, error: "" };
  const end = (got) => { if (presses.get(s.name) === p) { Object.assign(p, { busy: false }, got); render(); } };
  presses.set(s.name, p);
  render();
  for (const id of ids) {
    if (presses.get(s.name) !== p) return;   // the turn ended: the rest goes from the queue
    if (!waiting(p).includes(id)) continue;   // gone by itself or removed meanwhile
    const r = await post("/api/inject", { session: s.name, id });
    if (r.error) return end({ error: r.error });
  }
  setTimeout(() => end({ left: true }), WAIT);
}

// the nodes for the last line of the queue (on a phone for its one row): what did not go, and the button
export function allSend(s, rows, removed) {
  if (!allSig(s, rows)) return [];
  const p = presses.get(s.name), b = btn(t("web.strip.send_all"), () => sendAll(s, rows.map((x) => x.id), removed));
  b.classList.add("strip-all");
  b.title = t("web.strip.send_all_hint");
  if (p?.busy) b.disabled = true;
  const text = said(p);
  if (!text) return [b];
  const note = el("span", "strip-all-error", text);
  note.setAttribute("role", "status");
  note.title = text;
  return rows.length > 1 ? [note, b] : [note];
}
