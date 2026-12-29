// "Continue where you left off" of the first run (core/resume.py: the snapshot's `resume`). The ready row on the first screen
// names the service whose conversations will be read and who goes through them; the press sends that name, so a hub that went
// over to the other service meanwhile reads nothing. Until the reading is over the feed of the core has no row of it: the
// person's words and the characters that read stand here. The card itself is js/resumecard.js.
import { el } from "./dom.js";
import { banner, post } from "./api.js";
import { S, render } from "./state.js";
import { t } from "./i18n.js";
import { item as feedItem } from "./feed.js";
import { firstOn, firstTasks, taskRow } from "./first.js";
import { face, updateWho, whoRow } from "./firstface.js";
import { lift } from "./firstmove.js";
import { loaded } from "./timeline.js";
import { firstPlug } from "./firstplug.js";

const READERS = ["🏗", "✉"];   // the first two of core/resume.ICONS: they read, then take the first two matters
const GO_ON = { claude: t("web.resume.go_on_claude"), codex: t("web.resume.go_on_codex") };
const READING = { claude: t("web.resume.reading_claude"), codex: t("web.resume.reading_codex") };
const now = () => S.snap?.resume || {};
let sent = "";   // the service of a press the snapshot does not show yet

async function press(row) {
  if (sent) return;
  sent = now().offer;
  row.disabled = true;
  lift(row.closest(".first-start"));
  const r = await post("/api/resume", { service: sent });
  sent = "";
  if (r.error) banner(r.error);
  render();
}

export function resumeTask() {
  const service = now().offer;
  if (!service) return null;
  const row = taskRow(READERS.map((i) => face(i)), t("web.resume.go_on"), GO_ON[service], press);
  row.classList.add("main");
  row.disabled = sent === service;
  return row;
}

const rows = new Map();   // key -> the node: made once, or its breathing would start anew with every snapshot
function who(o) {
  const n = rows.get(o.key);
  rows.set(o.key, n ? updateWho(n, o) : whoRow(o));
  return o.key;
}
function keep(key, sig, make) {
  if (rows.get(key)?.dataset.sig !== sig) { const n = make(); n.dataset.key = key; n.dataset.sig = sig; rows.set(key, n); }
  return key;
}

// the person's words: the page's own row until the core's is in the feed
function words(r) {
  const said = { kind: "in", id: `m${r.run}`, seq: r.run, ts: r.since, text: t("web.resume.go_on"), attachments: [], channel: "web", sender: null, from: { kind: "owner" } };
  return keep(`resume-said:${r.run}`, "", () => feedItem(said));
}
function reading(r) {
  return [words(r),
    who({ key: `resume-read:${r.run}`, faces: READERS.map((i) => face(i)), state: "read", line: READING[r.service], since: r.since, note: t("web.resume.reading_note") })];
}
// nothing found, not read, or the hub works through the other service now: what to begin with instead
const INSTEAD = { none: ["disk", "downloads"], failed: ["resume", "disk", "downloads"], changed: ["resume", "disk", "downloads"], expired: ["resume", "disk", "downloads"] };
function instead(r) {
  if (!firstOn() || !INSTEAD[r.state]) return [];
  const make = () => { const n = el("div", "resume-tasks"); n.append(firstTasks(INSTEAD[r.state])); return n; };
  const fresh = make();
  return [keep(`resume-tasks:${r.run}`, fresh.innerHTML, () => fresh)];
}
// a chosen matter that has no session yet: it waits for the one before it in the same folder, or is just about to start
const waits = (r) => (r.deals || []).map((d, n) => d.state === "wait" && who({ key: `resume-deal:${r.run}:${n}`, faces: [face(d.icon)], name: d.name,
  ...("after" in d ? { state: "queue", note: t("web.resume.same_wait", { folder: d.label }) } : { state: "work", line: t("web.resume.first_check") }) })).filter(Boolean);

// bare: nothing is in the feed of the core yet. The snapshot may say "the card is here" a moment before the feed has the row
export function resumeRows(bare) {
  const r = now(), keys = !r.run || !S.cur || !loaded(S.cur.name) ? [] : [...(r.state === "reading" ? reading(r) : [...(bare ? [words(r)] : []), ...instead(r)]), ...waits(r)];
  for (const k of rows.keys()) if (!keys.includes(k)) rows.delete(k);
  return keys.map((k) => rows.get(k));
}
// the line of work of a matter's session until it says what it does
export const resumeLine = (s) => ((now().deals || []).some((d) => d.session === s.name) ? t("web.resume.first_check") : "");
Object.assign(firstPlug, { resumeTask, resumeRows, workLine: resumeLine });
