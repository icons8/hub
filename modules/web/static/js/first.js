// The first run of a new hub (core/firstrun.py: the snapshot's first_run). On an empty feed the hub asks what to do first:
// ready tasks, each with the character that will take it, and the sign-in. A press raises that helper at once (POST
// /api/first/task): the character moves from the screen into the feed, waits for the sign-in there, works, and its reply is
// an ordinary message. The person's own words go to the hub, which waits by itself.
// The rows of helpers (a session with in_feed) stand in the feed of any hub that began so, also after its first run; a hub
// that did not has none of this: every function here gives nothing then.
import { el } from "./dom.js";
import { banner, newClientId, post } from "./api.js";
import { S, isRunner, msgOf, msgState, render, sessionOf } from "./state.js";
import { t } from "./i18n.js";
import { keyOf } from "./feed.js";
import { pickFiles } from "./attachments.js";
import { boxes } from "./boxes.js";
import { renderSetup, setupActs, setupBar, setupNow } from "./setup.js";
import { face, faceOf, updateWho, whoRow } from "./firstface.js";
import { signBlock, signNeeded, troubleActs } from "./firstsign.js";
import { firstPlug } from "./firstplug.js";
import { landed, lift, guard } from "./firstmove.js";
import { howLink } from "./how.js";

export { renderSetup, setupBar };   // main.js takes both from here
export { troubleCard } from "./trouble.js";   // fills firstPlug as it loads
export const newHub = () => !!S.snap?.first_run;
export const firstOn = () => !!S.snap?.first_run?.on;
const ICONS = { disk: "🕵", downloads: "🧩", document: "🔍" };
const far = () => !!setupNow() && !setupActs.here();
const machine = () => ({ name: setupNow()?.machine || "" });
const words = {   // the row's words, what the helper is told, its line of work
  disk: () => [far() ? t("web.first.task_disk_remote", machine()) : t("web.first.task_disk"),
    far() ? t("web.first.ask_disk_remote", machine()) : t("web.first.ask_disk"), t("web.first.work_disk")],
  downloads: () => [t("web.first.task_downloads"), t("web.first.ask_downloads"), t("web.first.work_downloads")],
  document: () => [t("web.first.task_document"), t("web.first.ask_document"), t("web.first.work_document")],
};
const kindOf = (s) => Object.keys(ICONS).find((k) => ICONS[k] === s.icon && s.name.replace(/-\d+$/, "") === k);

// ---- the first screen
const asked = {};   // task -> the id of its request while nobody knows what became of it: a press again is the same request
let going = "";   // the task pressed: its row does not take a second press until its helper is in the snapshot
async function start(key, node) {
  if (going) return;
  going = key;
  lift(node.closest(".first-start"));
  const body = { key, text: words[key]()[1], client_id: asked[key] ||= newClientId() };
  let r = await post("/api/first/task", body);
  if (r.status === 0) r = await post("/api/first/task", body);   // no answer: the same request again is the same task
  const come = !r.error && await seen(r.data?.session);
  going = "";
  if (come || r.status >= 400 && r.status < 500) delete asked[key];
  if (!come) banner(r.error || r.data?.text || t("web.api.no_answer"));
  render();
}
// its session is in the snapshot: the core has taken the task (an answer "queued" says only that it was asked)
const seen = (name) => comes(() => !!name && !!sessionOf(name)?.in_feed);
async function comes(test, ms = 20000) {
  for (const end = Date.now() + ms; Date.now() < end; await new Promise((ok) => setTimeout(ok, 100))) if (test()) return true;
  return false;
}
export function taskRow(faces, title, sub, press) {
  const b = el("button", "first-task"), w = el("span", "first-words"), f = el("span", "first-faces");
  b.type = "button";
  f.append(...faces);
  w.append(el("span", "first-do", title));
  if (sub) w.append(el("small", null, sub));
  b.append(f, w);
  b.addEventListener("click", () => press(b));
  return b;
}
export function firstTasks(names) {
  const list = el("div", "first-tasks");
  list.setAttribute("role", "group");
  list.setAttribute("aria-label", t("web.first.head"));
  for (const n of names) {
    if (n === "resume") { const r = firstPlug.resumeTask(); if (r) list.append(r); continue; }
    if (words[n]) list.append(taskRow([face(ICONS[n])], words[n]()[0], "", (b) => (n === "document" ? pickDocument() : start(n, b))));
  }
  return list;
}
// a document: the file and the words go into the field, the person sends them
function pickDocument() {
  const s = S.cur;
  if (!s) return;
  pickFiles(s.name);
  document.getElementById("file-input").dataset.words = "1";   // of this choice alone: every other one clears it (attachments.js)
}
document.getElementById("file-input")?.addEventListener("change", (e) => {
  if (e.target.dataset.words && e.target.files.length) offer(e.target.dataset.for, words.document()[1]);
  delete e.target.dataset.words;
}, true);
function offer(name, text) {
  const now = (S.drafts[name] || "").trim();
  if (now !== text) S.drafts[name] = now ? `${now}\n${text}` : text;
  const box = boxes.get(name);
  if (box?.ta) { box.ta.value = S.drafts[name]; box.refresh?.(); box.ta.focus(); }
}
// words from the field that hold the ready words of a document, with its file: the document's helper takes them, not the hub
const documents = new Set();   // the ids that went there: one sent again goes there too, whatever came meanwhile
export async function takesSend(body) {
  if (!documents.has(body.client_id) && (!firstOn() || !(body.attachments || []).length || sessionOf(body.session)?.kind !== "hub" || body.quote || body.card
      || !String(body.text || "").includes(words.document()[1]))) return null;
  documents.add(body.client_id);
  lift(document.querySelector(".first-start"));
  const r = await post("/api/first/task", { key: "document", text: body.text, attachments: body.attachments, client_id: body.client_id });
  if (!r.error && await seen(r.data?.session)) return { ok: true, receipt: "accepted", client_id: body.client_id, data: r.data };
  // no answer, or none from the core: it may have arrived, the same words sent again are the same task (client_id)
  return { ok: false, receipt: r.error && r.status >= 400 && r.status < 500 ? "refused" : "unknown", client_id: body.client_id, error: r.error || t("web.api.no_answer") };
}
// anything said in the feed: the core's service rows (a process that came back after a restart) are no conversation
const CALM = new Set(["created", "resumed", "reconciled"]);
const calm = (it) => it.aside || it.kind === "sys" && !it.error && CALM.has(it.code);
export const saidIn = (items) => (firstOn() ? items.some((it) => !calm(it) && it.kind !== "sys") : items.length > 0);
let screen = null, screenSig = "";
export function askFirst(s) {
  if (!firstOn() || s.kind !== "hub") return null;
  if (firstPlug.resumeRows(true).length) return Object.assign(el("div"), { hidden: true });   // they stand in the feed: neither the screen nor "no messages yet"
  const resume = firstPlug.resumeTask(), names = resume ? ["resume", "disk", "document"] : ["disk", "downloads", "document"];
  const sig = JSON.stringify([document.documentElement.className, far(), machine(), resume?.outerHTML || "", going]);
  if (sig !== screenSig || !screen) {
    const had = screen?.contains(document.activeElement);
    screen = el("section", "first-start");
    screen.dataset.key = "first-start";
    screen.append(el("h1", null, t("web.first.head")), el("p", "first-sub", far() ? t("web.first.sub_remote", machine()) : t("web.first.sub")), firstTasks(names), howLink());
    if (going) for (const b of screen.querySelectorAll(".first-task")) b.disabled = true;
    screenSig = sig;
    if (had) screen.tabIndex = -1;
  }
  const sign = signNeeded() ? signBlock(true) : null;
  if (sign && sign.parentNode !== screen) screen.append(sign);
  else if (!sign) screen.querySelector(".first-sign")?.remove();
  return screen;
}

// ---- the feed: whoever waits, works
const rows = new Map();   // key -> the node of a "who" row
const open = (name) => (S.snap.delegations || []).find((d) => d.session === name && ["working", "waiting-owner"].includes(d.state));
const asks = (s, hub) => (s.pending || []).length > 0 && (sessionOf(hub)?.shown || []).some((a) => a.session === s.name);

let halted = { sig: "", node: null };   // one node while the words are the same: a press is not lost to a snapshot
function stopped(s, x) {
  const sig = JSON.stringify([s.name, x]);
  if (halted.sig !== sig) halted = { sig, node: troubleActs(x.acts, s.engine === "codex") };
  return halted.node;
}
// it waits for the sign-in: the core says so (signin), or has not looked yet; signed in already - it is on its way up
// refused by the service (core/trouble.py): it waits for another sign-in
const refused = (s) => ["plan", "auth"].includes(s.trouble?.kind);
const waitsSign = (s) => ((s.signin || s.state === "starting") && signNeeded() !== false) || (refused(s) && signNeeded() === true);
function helperRow(s, hub, waits) {
  const kind = kindOf(s), trouble = waitsSign(s) ? null : firstPlug.sessionTrouble(s), o = { key: `first-who:${s.name}`, faces: [faceOf(s.name)], name: s.name };
  if (trouble) return { ...o, state: "wait", note: trouble.text, body: trouble.acts?.length ? stopped(s, trouble) : null };
  const came = s.state === "busy" || s.state === "dialog";
  if (waitsSign(s)) return { ...o, state: "wait", waits };
  // beside one the service refused: the core says it waits, before the page has asked again how the sign-in stands
  const beside = s.signin && S.snap.sessions.find((x) => refused(x) && x.engine === s.engine), why = beside && firstPlug.sessionTrouble(beside);
  if (beside) return { ...o, state: "wait", note: why?.kind === "net" ? why.text : t("web.first.wait_too") };
  const recap = came && s.recap && s.recap.ts >= s.since ? s.recap.text : "";
  return { ...o, state: "work", line: recap || (kind ? words[kind]()[2] : firstPlug.workLine(s) || t(came ? "web.main.working" : "web.main.starting")), since: came ? s.since : 0 };
}
// the hub's own words before the sign-in: it waits itself
const heldWords = (it) => firstOn() && it.kind === "in" && !it.sender && !it.in_feed && msgState(it) === "queued" && signNeeded() === true;

// what the feed of the hub gets: the rows of `nodes` in order, each "who" after the last row that is about it
let drawn = [];   // the entries of the feed as they were drawn last
export function withFirst(s, nodes, items) {
  drawn = items;
  if (!newHub() || s.kind !== "hub") return nodes;
  if (!saidIn(items)) {   // under the screen only what the person has to know: the hub's process that does not come up
    const keys = new Set(items.filter((it) => !calm(it)).map(keyOf));
    return [...nodes.filter((n) => !firstOn() || keys.has(n.dataset?.key)), ...firstPlug.resumeRows(true)];
  }   // the snapshot is a moment ahead of the feed: the screen still stands
  const sessions = S.snap.sessions || [], out = [...nodes], used = new Set();
  const at = (test) => { const keys = new Set(items.filter(test).map(keyOf)); return out.findLastIndex((n) => keys.has(n.dataset?.key)); };
  const list = [];
  for (const x of sessions) {
    const mine = x.in_feed === s.name, crew = !mine && isRunner(x) && x.raised_by === s.name && x.status === "working";
    const said = items.filter((it) => it.kind === "reply" && it.from === x.name).length, had = rows.get(`first-who:${x.name}`);
    // the snapshot says "answered" a moment before the reply's row is here: whoever worked stays till it comes
    const late = mine && !open(x.name) && !!had && had.__said === said && Date.now() - had.__at < 3000;
    if (!crew && !(mine && (open(x.name) || x.trouble)) && !late || asks(x, s.name)) continue;
    list.push({ said: late ? null : said, i: mine ? at((it) => it.in_feed === x.name || it.from === x.name || it.session === x.name) : -1, make: (w) => helperRow(x, s.name, w) });
  }
  // the hub's own turn was refused: it says so itself, with the ways to sign in
  const held = items.filter(heldWords), stuck = refused(s) && !held.length;
  if (stuck) list.push({ i: -1, make: () => ({ ...helperRow(s, s.name), key: "first-who:hub", name: t("web.who.hub") }) });
  if (held.length) list.push({ i: at((it) => it === held.at(-1)), make: (w) => ({ key: "first-who:hub", faces: [faceOf(s.name)], name: t("web.who.hub"), state: "wait", waits: w }) });
  list.sort((a, b) => (a.i < 0 ? 1e9 : a.i) - (b.i < 0 ? 1e9 : b.i));
  let first = true, shift = 0;
  for (const x of list) {
    const o = x.make();
    if (o.state === "wait" && !o.note) {   // one sign-in, at the first who waits
      if (first) o.body = signBlock(false); else o.note = t("web.first.wait_too");
      first = false;
    }
    const n = rows.get(o.key);
    rows.set(o.key, n ? updateWho(n, o) : whoRow(o));
    used.add(o.key);
    if (x.said != null) Object.assign(rows.get(o.key), { __said: x.said, __at: Date.now() });
    out.splice(x.i < 0 ? out.length : x.i + 1 + shift++, 0, rows.get(o.key));
  }
  for (const k of rows.keys()) if (!used.has(k)) rows.delete(k);
  out.push(...firstPlug.resumeRows());
  return out;
}

// ---- "Remove": only while nothing has started; the words and the files go back into the field
const waiting = (it) => (heldWords(it) ? "hub" : it.kind === "in" && it.in_feed && !!sessionOf(it.in_feed) && waitsSign(sessionOf(it.in_feed))
  && !!open(it.in_feed) ? it.in_feed : "");
async function remove(it, who) {
  const name = S.cur.name;   // another chat may be opened while the core decides
  const r = await post("/api/first/drop", who === "hub" ? { id: it.id } : { session: who });
  // the core has not decided yet: the words come back only once they are really taken back, or two would do one task
  const gone = !r.error && (!r.data?.queued || await comes(() => (who === "hub" ? msgState(it) === "failed" : !sessionOf(who))));
  if (!gone) { banner(r.error || t("web.api.no_answer")); render(); return; }
  const now = (S.drafts[name] || "").trim(), files = (it.attachments || []).filter((f) => f.path);
  S.drafts[name] = [it.text === "(attachments)" ? "" : it.text, now].filter(Boolean).join("\n");
  S.pending[name] = [...files.map((f, i) => ({ key: `back-${it.id}-${i}`, name: f.name, size: f.size || 0, meta: f, label: f.label || null, preview: null, text: null })), ...(S.pending[name] || [])];
  const box = boxes.get(name);
  if (box?.ta) { box.ta.value = S.drafts[name]; box.refresh?.(); }
  render();
  if (S.cur?.name === name) box?.ta?.focus();
}
// taken back: no row of it (its message stays in the core as one that never went)
export const takenBack = (it) => newHub() && it.kind === "in" && !it.sender && msgState(it) === "failed" && msgOf(it.id)?.reason === "removed by owner";
// words that wait for the sign-in are in the feed, not in the strip over the field
export const inFeedNow = (it) => heldWords(it);

// the core says something else of the sign-in (it is there, it is lost): the page's own look at it is old, it asks at once
let sign = "";
function askAgain() {
  if (!firstOn()) return;
  const now = `${!!S.snap.first_run.signed}${S.snap.sessions.filter((s) => s.signin).length}`;
  if (sign && now !== sign) setupActs.load();
  sign = now;
}

// after a redraw: the marks on the person's waiting words, the root's state for the styles, the motion
export function firstDrawn(s) {
  const root = document.documentElement, f = document.querySelector("main .feed-inner");
  const on = s?.kind === "hub" && !!f?.querySelector(".first-start");
  if (on) root.dataset.first = "start"; else delete root.dataset.first;
  askAgain();
  setupActs.band(true);   // the band says what the sign-in here does not, and all of it on another screen
  if (!f || !newHub() || s?.kind !== "hub") return;
  for (const it of drawn) {
    if (it.kind !== "in" || it.sender) continue;
    const who = waiting(it), n = f.querySelector(`:scope > [data-key="${CSS.escape(keyOf(it))}"]`), had = n?.querySelector(".first-drop");
    if (!n || !!who === !!had) continue;
    n.classList.toggle("first-held", !!who);
    if (!who) { had.remove(); continue; }
    const b = el("button", "first-drop", t("web.first.drop"));
    b.type = "button";
    b.addEventListener("click", () => remove(it, waiting(it)));
    (n.querySelector(".b") || n).append(b);
  }
  landed(f);
}
S.inFeed = inFeedNow;       // state.js and strip.js ask it: they are loaded by this module
S.takenBack = takenBack;
let knew = null;
addEventListener("hub-setup", () => { const now = `${signNeeded()}${far()}${machine().name}`; if (now !== knew) { knew = now; if (newHub()) render(); } });
guard(firstOn);
