// The header of a chat: the name with the state, the chips, the buttons and the "More" menu, and one thin line of facts under
// them. Drawn by parts (parts.js): what is the same after a snapshot is not built, what changed changes in place.
import { ago, avatarNode, dayTime, el, elapsed, icon, kit } from "./dom.js";
import { S, crewNote, crewOf, isRunner, render, renderPane, sessionLabel, sessionName, sessionOf, setCompact } from "./state.js";
import { banner, post } from "./api.js";
import { boardChoices, boardOpen } from "./boards.js";
import { calm } from "./calmlist.js";
import { askTrain, interrupt, lifeItems, STOPPABLE, stopExecutor, stoppedExecutor, stopping, stoppingExecutor } from "./dialogs.js";
import { sessionActions, slotNodes } from "./ext.js";
import { isOpen as searching, toggle as toggleSearch } from "./feedsearch.js";
import { iconButton } from "./groups.js";
import { t } from "./i18n.js";
import { moreMenu } from "./menu.js";
import { modelTitle } from "./modelpicker.js";
import { box, drawParts, given, on, part } from "./parts.js";
import { agentWord, labelOf, rolesOn, stopTaskLabel, taskOf, taskStatus, taskWord, TASK_LOOK } from "./roles.js";
import { inTime, jobOf } from "./schedule.js";
import { avatar, awayTitle } from "./sidebar.js";
import { goBack } from "./swipeback.js";
import { viewItems } from "./viewswitch.js";

const HEAD_CHIPS = 2;   // no more than two chips in the header
const now = (name) => sessionOf(name) || S.cur;   // an action works on the session as it is when it is pressed
const button = (cls, name, act, iconName, label = "") => {
  const b = el("button", "btn " + cls);
  b.type = "button";
  if (iconName) b.append(icon(iconName));
  if (label) b.append(document.createTextNode(label));
  return on(b, "click", name, act);
};
const drawnIcon = (name) => String(kit.icons?.[name] || "");   // a theme's own picture of an icon: it can come after the theme

// --- the name and the state
const back = () => {
  const b = button("quiet back", "back", () => { if (!goBack("#/sessions")) location.hash = "#/sessions"; });
  b.textContent = t("web.nav.all_sessions");
  return b;
};
// the session icon (as in the list: its own, the previous one or the kind's) sits next to the name; a click opens the palette (js/groups.js)
function title({ label, name, icon: ic }) {
  const h = el("h2", null, label);
  h.title = name;
  if (ic) h.prepend(iconButton(avatarNode(ic, "avatar head-av"), name), document.createTextNode(" "));
  return h;
}
function pillFacts(s, of, crewN) {
  // idle while its executors work — shown in the "working" color; a mini-hub already writes "waiting for executors · N" (core)
  // crew: the core's line is not the plain state word ("executor queued", "waits for you: spec"), Clean keeps it
  const f = { text: (labelOf(s) || "") + crewNote(s, crewN), s: crewN ? "busy" : s.state, crew: !!s.label_crew };
  if (s.stopped && s.state === "asleep") {   // stopped at once (owner, hub): not "handed in", and not an error
    f.text = s.stopped.by === "owner" ? t("web.main.stopped_you", { at: dayTime(s.stopped.ts) })
      : t("web.main.stopped_by", { name: sessionName(s.stopped.by), at: dayTime(s.stopped.ts) });
    f.s = "stopped";
  }
  if (s.compacting && ["idle", "busy"].includes(s.state)) { f.text = t("web.sidebar.compacting"); f.s = "busy"; }   // not "idle": its conversation is being compacted
  // by roles (roles.js): an executor is a task of whoever raised it — its status from the task's outcome, and a chip
  // "task of <agent>" that opens the agent; an agent is never "asleep" here, it is free
  if (of) {
    f.task = taskStatus(s, crewN);
    f.text = taskWord(f.task);
    f.s = TASK_LOOK[f.task];
  } else if (rolesOn() && s.status === "asleep" && !s.stopped) { f.text = agentWord(s); f.s = "idle"; }
  return f;
}
function pill(f) {
  const n = el("span", "pill", f.text);
  Object.assign(n.dataset, { s: f.s }, f.crew ? { crew: "" } : null, f.task ? { task: f.task } : null);
  return n;
}

// --- the chips
function taskChip({ of, name, icon: ic, about }) {
  const c = el("a", "chip task-of");
  if (ic) c.append(avatarNode(ic, "chip-glyph"), document.createTextNode(" "));
  c.append(document.createTextNode(t("web.roles.task_of", { name })));
  c.href = "#/s/" + encodeURIComponent(of);
  c.title = about;
  return c;
}
const taskFacts = (s, of) => {
  const by = sessionOf(of), ic = by && avatar(by);
  return { of, name: by ? sessionLabel(by) : of, icon: ic || "", pic: ic ? kit.avatars[ic] || "" : "", about: s.about || "" };
};
// Opus's safety filter moved it to another model (core/refusals.py): what happened and what the core does — first, it
// is about the session's own model; a server without the field draws no chip
function refusedFacts(rf) {
  // "conversation cleaned" only when the core cut the stopped turn out (cut), otherwise the model alone came back
  const said = rf && { waits: "web.main.refused_waits", again: "web.main.refused_again",
    back: rf.cut === false ? "web.main.refused_back_kept" : "web.main.refused_back" }[rf.state];
  if (!said) return null;
  const names = { asked: modelTitle(rf.asked), got: modelTitle(rf.got) }, again = rf.state === "again";
  return { again, warn: !(rf.state === "back" && rf.day < 2), text: t(said, names) + (rf.day > 1 ? t("web.main.refused_day", { count: rf.day }) : ""),
    title: t("web.main.refused_title", { ...names, at: dayTime(rf.ts) }) + (again ? "\n" + t("web.main.refused_return", names) : "") };
}
// a repeat waits for the owner's hand: the chip is that hand — the same restart as `hub session reload`
const reload = async (name) => {
  const r = await post("/api/session/reload", { session: name });
  if (r.error) banner(r.error);
};
function refusedChip({ name, again, warn, text, title: tip }) {
  const c = el(again ? "button" : "span", "chip refused" + (warn ? " warn" : ""), text);
  c.title = tip;
  if (again) { c.type = "button"; on(c, "click", "reload", () => reload(name)); }
  return c;
}
// its jobs in the schedule (on entering a session you can see whether it has tasks in the schedule)
function jobsFacts(name) {
  const jobs = (S.snap.schedule || []).filter((j) => jobOf(j) === name && ["active", "paused"].includes(j.state));
  if (!jobs.length) return null;
  const next = Math.min(...jobs.map((j) => j.next || Infinity)), tasks = new Set(jobs.map((j) => j.group || j.id)).size;
  return { href: "#/schedule/" + encodeURIComponent(name), warn: jobs.some((j) => j.state === "paused"), pic: kit.avatars["⏰"] || "",
    text: t("web.main.sched_tasks", { count: tasks }) + (Number.isFinite(next) ? `, ${inTime(next)}` : ""),
    title: jobs.map((j) => `${j.when}: ${(j.prompt || j.command || "").replace(/\s+/g, " ").slice(0, 90)}`).join("\n") };
}
function jobsChip(f) {
  const c = el("a", "chip sched" + (f.warn ? " warn" : ""));
  // ⏰ as the theme's image if it has one (avatars: the page's glyphs are treated like session emoji)
  c.append(avatarNode("⏰", "chip-glyph"), document.createTextNode(` ${f.text}`));
  c.href = f.href;   // from a session — its schedule
  c.title = f.title;
  return c;
}
// {key, facts, make, item}: the part of the header and the same chip as a menu item
function chipsOf(s) {
  const out = [], rf = refusedFacts(s.refused), jobs = jobsFacts(s.name);
  if (rf) out.push({ key: "refused", facts: { name: s.name, ...rf }, make: refusedChip,
    item: rf.again ? { label: rf.text, title: rf.title, onClick: () => reload(s.name) } : { text: rf.text, title: rf.title } });
  if (jobs) out.push({ key: "jobs", facts: jobs, make: jobsChip, item: { label: jobs.text, title: jobs.title, onClick: () => { location.hash = jobs.href; } } });
  return out;
}
// away: the list with its strip is a screen away on a phone, so the mark is in the header too (base.css hides it where the list is beside)
const awayChip = (f) => Object.assign(el("span", "chip away warn", t("web.main.away_chip")), { title: f.title });

// --- the buttons
function find({ name, open }) {   // feed search (⌘F)
  const b = button("quiet fs-lupa" + (open ? " on" : ""), "find", () => toggleSearch(name), "search");
  b.title = t("web.search.open");
  b.setAttribute("aria-label", t("web.search.open"));
  b.setAttribute("aria-pressed", String(open));
  return b;
}
// a switch of two: cls — its class; choices — [{key, label, title, on}]; pick(key)
function seg({ cls, label, choices }, pick) {
  const n = el("div", "seg " + cls);
  n.setAttribute("role", "group");
  n.setAttribute("aria-label", label);
  for (const c of choices) {
    const b = el("button", null, c.label);
    b.type = "button";
    b.title = c.title;
    b.setAttribute("aria-pressed", String(c.on));
    n.append(on(b, "click", c.key, () => pick(c.key)));
  }
  return n;
}
// a direction session: "Feed | Board". board-switch tells it from "Brief | Detailed" in any language (clean/clean.js); fold-seg: a
// phone moves the switch into the "More" menu (base.css)
const boardFacts = (name) => ({ name, cls: "board-switch fold-seg", label: t("web.boards.switch"),
  choices: boardChoices(name).map((c) => ({ key: c.board ? "board" : "feed", label: c.label, title: c.title, on: c.on })) });
const boardSeg = (f) => seg(f, (key) => boardChoices(f.name).find((c) => c.board === (key === "board")).pick());
// "Brief | Detailed": how much of the work the feed shows
const viewFacts = () => ({ cls: "fold-seg", label: t("web.main.view"), choices: [
  { key: "brief", label: t("web.main.view_brief"), title: t("web.main.view_brief_tip"), on: S.compact === true },
  { key: "full", label: t("web.main.view_full"), title: t("web.main.view_full_hint"), on: S.compact === false }] });
const viewSeg = (f) => seg(f, (key) => { setCompact(key === "brief"); renderPane(); });
function stopButton({ name, what, cls, label, title: tip, asked }) {
  const b = button(cls, what, () => { (what === "stop-exec" ? stopExecutor : interrupt)(now(name)); render(); }, "stop", label);
  b.title = tip;
  b.disabled = asked;
  return b;
}
// an executor has two stops: the turn's (Esc) is named so next to "Stop executor", which kills its process tree at once, even
// mid-step (it wakes by the owner's message). stop-turn: the hook of a theme (the phone app's head)
function stopsOf(s) {
  const out = [], runner = isRunner(s), name = s.name;
  if (["busy", "dialog"].includes(s.state)) {
    const asked = Date.now() - (stopping.get(name) || 0) < 15000;
    out.push(part("stop-turn", { name, what: "stop-turn", cls: "stop-turn", asked, pic: drawnIcon("stop"), title: t("web.main.stop_hint"),
      label: asked ? t("web.main.stopping") : runner ? t("web.main.stop_turn") : t("web.main.stop") }, stopButton));
  } else stopping.delete(name);
  if (runner && STOPPABLE.includes(s.state)) {
    const asked = stoppingExecutor(s);
    out.push(part("stop-exec", { name, what: "stop-exec", cls: "danger stop-exec", asked, pic: drawnIcon("stop"), title: t("web.main.stop_executor_hint"),
      label: asked ? t("web.main.stopping") : stopTaskLabel() }, stopButton));
  } else stoppedExecutor(s);   // asleep: a woken one gets a working button at once
  return out;
}

// --- the "More" menu: dangerous actions, not next to "Stop" with the same weight; chips that did not fit
const resuming = new Set();   // sessions whose "Resume" request is on its way
async function resume(name) {
  if (resuming.has(name)) return;
  resuming.add(name);
  try {
    const r = await post("/api/session/resume", { session: name });
    if (r.error) banner(r.error);
  } finally { resuming.delete(name); }
}
// "Tools" (the bundled plugin's panel, spec d3716993; off — "Skills and MCP") and what the session loaded and used
// (#/kit/<session>, kit.js) — in "More" (no button in the header), with the number of the hub's advice beside
// "Tools"; what the core granted is shown there too
function toolItems(s) {
  const open = () => { location.hash = "#/kit/" + encodeURIComponent(s.name); };
  return [{ label: t("web.tools.panel_title"), mark: String((s.suggest || []).length || ""),
    onClick: () => dispatchEvent(new CustomEvent("hub-tools-open", { detail: s.name, cancelable: true })) && open() },
  { label: t("web.kit.open"), title: t("web.kit.open_hint"), onClick: open }];
}
// the stops audit line of the agent-dev menu: days since the last marked audit, a requested one not marked, or the alarm
function stopsLine(a) {
  const days = (ts) => Math.max(0, Math.floor((Date.now() / 1000 - (ts || 0)) / 86400));
  if (a.alarm === "off") return t("web.main.stops_off");
  if (a.alarm === "silent") return t("web.main.stops_silent", { count: days(a.ran) });
  if (a.alarm === "failed") return t("web.main.stops_failed", { code: String(a.check) });
  if (a.alarm === "skipped") return t("web.main.stops_skipped", { count: days(a.asked) });
  const last = a.done ? t("web.main.stops_last", { count: days(a.done) }) : t("web.main.stops_never");
  return a.asked ? last + ", " + t("web.main.stops_asked", { count: days(a.asked) }) : last;
}
// the session has executors — an ordinary prompt to the hub: clean up after them
function cleanupItems(s) {
  const hub = (S.snap.sessions || []).find((x) => x.kind === "hub");
  const execs = (S.snap.sessions || []).filter((x) => isRunner(x) && x.raised_by === s.name).map((x) => x.name);
  if (!hub || !execs.length) return [];
  return [{ label: t("web.main.cleanup"), title: t("web.main.cleanup_hint", { list: execs.join(", ") }), onClick: async () => {
    const r = await post("/api/send", { session: hub.name, text: t("web.main.cleanup_prompt", { name: s.name, list: execs.join(", ") }), action: true });
    if (r.error) banner(r.error);
  } }];
}
function menuItems(s, chips) {
  const menu = [...sessionActions(s), ...chips.map((x) => x.item), ...toolItems(s)];   // plugins' items first (1.48: the panel "Files")
  // its turn was cut by a limit (core limit_cut): "Resume" continues it now, before the planned time; while the window is
  // still closed the core says so (409) and the session keeps waiting. A server without "session.resume" in its features
  // (older than API 1.36) has no such endpoint: no item. A second press while the first one is on its way posts nothing
  if (s.limit_cut && (S.snap.features || []).includes("session.resume")) menu.unshift({ label: t("web.main.resume"), title: t("web.main.resume_hint"), onClick: () => resume(s.name) });
  // a system agent always exists: it cannot be fired, put to sleep or deleted
  const fixed = s.kind === "hub" || s.system;
  if (menu.length && (!fixed || s.trains)) menu.push({ sep: true });
  // the agent-training session (s.trains): review the fleet now and force-retrain the agents
  if (s.trains) menu.push({ label: t("web.main.train"), title: t("web.main.train_hint"), onClick: () => askTrain(s.name) });
  // agent-dev: the stops audit of the agents (core/system.stops_view) — a line, red when it does not run or is skipped
  if (s.stops) menu.push({ text: stopsLine(s.stops), cls: s.stops.alarm ? "bad" : "" });
  // the number of executors and "on its own" live in the line under the input field (dock.js parallelChip)
  return [...menu, ...cleanupItems(s), ...lifeItems(s)];
}
// "Brief | Detailed" and "Feed | Board" are in the menu too: on a phone the switches leave the header for it (CSS shows these
// items there and hides them elsewhere); with nothing else in the menu the button itself is only for the phone
function more(s, chips) {
  const menu = menuItems(s, chips), openTasks = (S.snap.direction_tasks || {})[s.name]?.open || 0;
  const boards = (S.snap.directions || []).includes(s.name) ? boardChoices(s.name)
    .map((c) => ({ label: c.board && openTasks ? `${c.label} ${openTasks}` : c.label, title: c.title, checked: c.on, cls: "head-fold head-fold-board", onClick: c.pick })) : [];
  const fold = [...(boards.length ? [...boards, { sep: true, cls: "head-fold head-fold-board" }] : []), ...viewItems(!!menu.length)];
  return moreMenu("head:" + s.name, [...fold, ...menu], undefined, { cls: menu.length ? "" : "head-fold-only",
    button: { cls: "btn quiet menu-btn" + (s.stops?.alarm ? " alert" : "") } });   // alert: seen without opening the menu
}

// --- the line under the name
const asked = new Map();   // "session|button" → {text, failed}: what has already been asked from the board; an error can be retried
// The "Board" of a direction session (the list shows just a task counter, and inside is a dedicated direction recap):
// how many are open, what is in progress, what it is waiting for; if silent — ask it; if there are no tasks — finishing is up to you
function recapFacts(s, dir) {
  const said = [dir.open ? t("web.main.dir_open", { count: dir.open }) : t("web.main.dir_none")];
  // core facts (core/board.py): how many cards have executors at work, how many were handed in and not yet sorted —
  // placed before the "in progress" list, which the line truncates
  if (dir.working) said.push(t("web.main.dir_working", { count: dir.working }));
  if (dir.unsorted) said.push(t("web.main.dir_unsorted", { count: dir.unsorted }));
  if (dir.doing.length) said.push(t("web.main.dir_doing", { list: dir.doing.join("; ") }));
  const f = { board: t("web.main.dir_board", { parts: said.join(", ") }), wait: "", muted: false, ask: null }, busy = ["busy", "starting"].includes(s.state);
  const ask = (key, label, to, text, done) => {
    const was = asked.get(`${s.name}|${key}`);
    f.ask = { key, id: `${s.name}|${key}`, name: label, label: was?.text || label, off: !!was && !was.failed, to, text, done };
  };
  if (s.waiting) f.wait = t("web.main.dir_waits", { text: s.waiting.text, ago: ago(s.waiting.ts) });
  // it spoke, but was written to afterwards — its word stays visible, and asking again is the same button
  else if (dir.open && !busy) {
    f.muted = true;
    f.wait = s.waited ? t("web.main.dir_waited", { text: s.waited.text, at: dayTime(s.waited.stale) }) : t("web.main.dir_silent");
    ask("waiting", t("web.main.ask_waiting"), s.name, t("web.main.ask_waiting_prompt"), t("web.main.ask_waiting_done"));
  } else if (!dir.open && !busy) {
    const hub = (S.snap.sessions || []).find((x) => x.kind === "hub");
    f.wait = t("web.main.dir_finish_yours");
    if (hub) ask("finish", t("web.main.finish_direction"), hub.name, t("web.main.finish_direction_prompt", { name: s.name }), t("web.main.finish_direction_done"));
  }
  return f;
}
async function sendAsk({ id, name, to, text, done }) {
  asked.set(id, { text: name });   // the button's own words, not the error of the try before
  render();
  const r = await post("/api/send", { session: to, text, action: true });   // a button is not an answer to a card
  asked.set(id, r.error ? { text: t("web.main.recap_failed", { error: r.error }), failed: true } : { text: done });
  render();
}
function recap({ board, wait, muted, ask }) {
  const n = el("div", "dir-recap");
  n.append(el("span", "dir-board", board));
  if (wait) n.append(el("span", "dir-wait" + (muted ? " muted" : ""), wait));
  if (ask) {
    const b = el("button", "btn quiet small", ask.label);
    b.type = "button";
    b.disabled = ask.off;
    n.append(on(b, "click", ask.key, () => sendAsk(ask)));
  }
  return n;
}
// what runs in the background: how many, and what printed last (so it is clear what a session is doing)
function bgFacts(list) {
  const bgs = [...(list || [])].sort((a, c) => a.since - c.since), one = bgs.length === 1 ? bgs[0] : null;
  if (!bgs.length) return null;
  const what = (b) => { const p = { title: b.title || b.id, elapsed: elapsed(b.since) }; return b.kind === "agent" ? t("web.main.bg_agent", p) : t("web.main.bg_command", p); };
  return { head: (bgs.length > 1 ? t("web.main.bg_many", { count: bgs.length }) : t("web.main.bg_one")) + " ", text: bgs.map(what).join("; "),
    printed: one?.out_at ? `, ${t("web.main.bg_output", { ago: ago(one.out_at) })} ` : "", out: one?.out || "—",
    tip: bgs.map((b) => `${t("web.main.bg_one")} ${what(b)}${b.out_at ? `, ${t("web.main.bg_output", { ago: ago(b.out_at) })} ${b.out || "—"}` : ""}`) };
}
function bgLine({ head, text, printed, out }) {
  const n = el("span", "bg-line");
  n.append(el("b", null, head), document.createTextNode(text));
  if (printed) n.append(el("span", "muted", printed), el("code", null, out));
  return n;
}
const capital = (x) => x[0].toUpperCase() + x.slice(1);
// the direction board and background work go in one thin line under the row with the name and buttons (so they do
// not take much room at the top); what does not fit goes into the line's tooltip
function metaFacts(s) {
  const dir = (S.snap.direction_tasks || {})[s.name], f = { recap: dir ? recapFacts(s, dir) : null, bg: bgFacts(s.background), notes: [], tip: [] };
  if (f.recap) f.tip.push(f.recap.board + f.recap.wait + (f.recap.ask?.label || ""));
  if (f.bg) f.tip.push(...f.bg.tip);
  // will become a mini-hub after the current task (core/minihub.py) — until then it works the old way, on its own
  if (s.minihub_pending) { f.notes.push(capital(s.minihub_pending)); f.tip.push(t("web.main.pending_general_tip", { text: f.notes.at(-1) })); }
  // a mini-hub with uncommitted changes in its folder: executors do not see them — it hands the sorting to them (core/minihub.py)
  if (s.minihub_dirty) { f.notes.push(capital(s.minihub_dirty)); f.tip.push(t("web.main.dirty_tip", { text: f.notes.at(-1) })); }
  return f.tip.length ? f : null;
}
function meta(f) {
  const n = el("div", "head-meta"), lines = [f.recap && recap(f.recap), f.bg && bgLine(f.bg), ...f.notes.map((x) => el("span", "muted", x))].filter(Boolean);
  lines.forEach((x, i) => n.append(...(i ? [el("span", "sep"), x] : [x])));
  n.title = f.tip.join("\n");
  return n;
}

// the right panel (the session.aside slot) is closed — an open button; an open one is closed by its ×
function sideButton({ name, title: said }, show) {
  const b = button("quiet side-toggle", "side", () => show(name), "board", said);
  b.title = t("web.main.side_show");
  return b;
}

// The header of the session s: old — the one on the page, when it is of this session. side — the right panel: {title, name, open,
// show(name)}. What the session is working on right now is shown only in the feed next to "Working" and in the list on the
// left, not here. -> the header, up to date (the old one, or a new one not on the page yet)
export function chatHead(old, s, side) {
  const h = old?.__parts ? old : el("div", "head"), app = document.documentElement.classList.contains("in-app");
  const crewN = crewOf(s).length, of = taskOf(s), away = S.snap.owner || {}, ic = avatar(s), chips = chipsOf(s), shown = chips.slice(0, HEAD_CHIPS);
  const board = (S.snap.directions || []).includes(s.name);
  const name = part("title", { label: sessionLabel(s), name: s.name, icon: ic || "", pic: ic ? kit.avatars[ic] || "" : "" }, title);
  const state = [part("pill", pillFacts(s, of, crewN), pill),
    of && part("task-of", taskFacts(s, of), taskChip),
    away.state === "away" && part("away", { title: awayTitle(away) }, awayChip),
    shown.length && box("chips", "span", "chips", shown.map((x) => part(x.key, x.facts, x.make)))].filter(Boolean);
  h.classList.toggle("two-rows", app);
  drawParts(h, [
    part("back", null, back),
    // plugin nodes before the name (1.35): after "back" (a narrow screen) and before the title in the markup, so Tab
    // follows the visible order
    given("start", slotNodes("session.header.start", { session: s })),
    // the hub's phone app: the name takes a row of its own, the status and the chips the second one under it (one bar
    // instead of the app's strip and the page's header; base.css lays it out on a phone, elsewhere the box is not there)
    ...(app ? [box("name", "div", "head-name", [name, box("sub", "div", "head-sub", state)])] : [name, ...state]),
    part("spacer", null, () => el("span", "spacer")),
    !(board && boardOpen(s.name)) && part("find", { name: s.name, open: searching(s.name), pic: drawnIcon("search") }, find),   // a board has no feed
    board && part("board", boardFacts(s.name), boardSeg),
    !calm() && part("view", viewFacts(), viewSeg),
    ...stopsOf(s),
    given("more", [more(s, chips.slice(HEAD_CHIPS))]),
    side.title && side.name === s.name && !side.open && part("side", { name: s.name, title: side.title, pic: drawnIcon("board") }, (f) => sideButton(f, side.show)),
    given("slots", slotNodes("session.header", { session: s })),
    ...[metaFacts(s)].filter(Boolean).map((f) => part("meta", f, meta)),
  ].filter(Boolean));
  return h;
}
