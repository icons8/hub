// The turns of a feed that have not changed are not built again. The feed is redrawn on every event of the hub, most of them
// other sessions', and a row built only to find its markup the same is a hundred nodes and tens of KB of strings thrown away:
// on a long chat, megabytes a second. So the feed is cut into turns — each begins with the owner's word — and a turn keeps its
// rows while everything they are made of is the same: its entries, the delivery records of its messages, and what all rows
// share (world). Only a redraw the hub asked for keeps them: an action of the owner, or an answer the page was waiting for (a
// link checked, a step's output), changes what no list here names, and builds them all anew (S.anew, state.js).
import { keptOf, made, madeSince, usedAhead } from "./ahead.js";
import { lookSig } from "./dom.js";
import { liveFeed } from "./lent.js";
import { filesOrigin, themeParam } from "./origin.js";
import { S, msgOf } from "./state.js";

// What a row is made of besides its entries, by the code of its builders (feed.js KINDS, markdown.js, who.js, busthread.js):
// - the view: "Brief" and its boxes, short paths, the theme, where "Files" is and the theme its links carry, the day — world;
// - the snapshot: every part but ASIDE (reactions, cards, features, Jira, the models' names) — world; sessions and linked hubs —
//   person, contact; a message's delivery record — factsOf;
// - the files the session touched — freshFiles; the folds the page measures (foldTall) are written into the rows on the page;
// - what comes later (a path, a picture, a title, a diagram, a helper's steps) — again, or a redraw of its own (renderLive);
// - what the owner opens, picks and jumps to — his redraws build everything; the clocks tick by themselves.
// tests/test_web_page_memory.py test_a_kept_turn_says_what_a_whole_build_would goes through them: a new one is added to both.
// The parts of the snapshot no row is made of; of sessions and linked hubs — what rows show of them (person, contact), of messages — each turn's own.
// Any other part, one a later core adds too, builds the feed anew when it changes
const ASIDE = new Set(["seq", "sessions", "messages", "timelines", "timeline_rev", "schedule", "delegations", "browsers", "engines", "bus", "limits", "account"]);
const person = (s) => [s.name, s.icon, s.kind, s.role, s.cwd, s.system, s.state === "removed", ...(s.pending || []).map((r) => r.id)];
const contact = (c) => [c.name, c.alias, c.label, c.verified];
const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

const alike = (was, now, shown) => was.length === now.length && now.every((x, i) => x === was[i] || same(shown(x), shown(was[i])));
let world = { parts: [], who: [], hubs: [] }, turns = new Map(), loose = false;
function worldNow() {
  const parts = [S.cur?.name, S.compact, S.brief, S.shortPaths, lookSig(), new Date().toDateString(), new Date().getTimezoneOffset(), filesOrigin(), themeParam()];
  for (const k of Object.keys(S.snap)) if (!ASIDE.has(k)) parts.push(k, S.snap[k]);
  return { parts, who: S.snap.sessions || [], hubs: S.snap.bus?.contacts || [] };
}
const sameWorld = (a, b) => same(a.parts, b.parts) && alike(a.who, b.who, person) && alike(a.hubs, b.hubs, contact);
// Rows built ahead (ahead.js) say what was when they were begun; past() — whether something they are made of has come since: a
// turn that took them is built once more by the redraw that follows (late: its rows are worth building ahead again)
const feedNow = () => S.snap.timelines?.[S.cur?.name];
let start = null, late = false;
export const begin = () => { start = { ...worldNow(), anew: S.anew, feed: feedNow() }; };
const past = () => usedAhead() && (S.anew !== start.anew || feedNow() !== start.feed || !sameWorld(start, worldNow()));
// whether the next build keeps the turns that have not changed: their rows need not be built ahead of it (ahead.js)
export const steady = () => !late && !S.anew && sameWorld(world, worldNow());
function worldSame() {
  const now = worldNow(), ok = !S.anew && sameWorld(world, now);
  world = now;
  S.anew = 0;
  return ok;
}

// the files the session touched since the last build: an earlier text that names one gets its link now
let touched = new WeakSet();
function freshFiles() {
  const names = [];
  for (const it of S.snap.timelines?.[S.cur?.name] || []) {
    if (it.kind !== "tool" || touched.has(it)) continue;
    touched.add(it);
    const path = it.input?.file_path || it.input?.notebook_path;
    if (typeof path === "string") names.push(path.split("/").pop());
  }
  return names;
}

// the words of a row that are linked: its text, a caption, a quote, a task's gist, the questions of a card, a thread's request and
// answer — not a step's input and output, which name files all the time and show no such links
const words = (it) => [it.text, it.caption, it.md, it.words, it.context, it.quote, it._req?.text, it.hubbus?.body, ...(Array.isArray(it.input?.questions) ? it.input.questions : []).map((q) => q?.question)];
const names = (part, files) => entries(part).some((it) => it.kind !== "tool" && words(it).some((w) => typeof w === "string" && files.some((n) => w.includes(n))));
const entries = (part) => part.flatMap((x) => (x.kind === "group" ? x.items : [x]));
// what the rows of a turn are made of; an entry made for one redraw (a hidden message, a thread joined with its answer) — by
// what it was made of
function factsOf(part) {
  const out = [];
  for (const x of part) {
    if (x.kind === "cut") { out.push("cut", x.seq); continue; }
    if (x.kind === "group") out.push("group");
    for (const it of x.kind === "group" ? x.items : [x]) out.push(it._of || it, it._req, it._resolved, it.id != null ? msgOf(it.id) : null);
  }
  return out;
}
// a message still on its way to the session: its row says what it waits for, and that changes with no change of its own
const onItsWay = (it) => { const m = it.kind === "in" && it.id != null && msgOf(it.id); return !!m && (m.state !== "delivered" || !!m.inserted_unread); };
// What a row shows may depend on a try that is worth repeating (a file that was not there, a picture or a library that did not
// load, a helper's steps while it works), and building the row is the try. again(node, every): the turn node stands in is
// built once more by a redraw that comes `every` ms later, and so on while the node is on the page. Asked for while the row is
// built, before the outcome: a build of the same markup is thrown away for the row on the page, and the outcome with it
const tries = new Map();   // node → {every, due, off: redraws it has been off the page, at: when it was asked for}
let sweepAt = 0;
export const again = (node, every) => {   // of two for one node the sooner
  if (!S.snap) return;   // not the hub's page: "Files" draws its documents with the same code and has no turns
  const now = Date.now(), had = tries.get(node);
  if (now > sweepAt) {   // of texts drawn outside a chat, that no redraw of a feed counts; a row being built is younger
    sweepAt = now + 60000;
    for (const [n, x] of tries) if (!n.isConnected && now - x.at > 60000) tries.delete(n);
  }
  tries.set(node, { every: Math.min(every, had?.every ?? every), due: Math.min(now + every, had?.due ?? Infinity), off: 0, at: now });
};
function dueRows(live) {
  const rows = new Set(), now = Date.now();
  for (const [node, x] of tries) {
    if (!node.isConnected) { if (++x.off > 2) tries.delete(node); continue; }   // built ahead, it comes in with the redraw
    x.off = 0;
    if (now < x.due) continue;
    x.due = now + x.every;
    let r = node;
    while (r && r.parentNode !== live) r = r.parentNode;
    if (r) rows.add(r);
  }
  return rows;
}

// list — the feed's entries in order; begins(x) — a turn begins with it; make(part, first, last, before) — the rows
// of one turn; before — the kind of the entry above it
export function byTurns(list, begins, running, make) {
  const old0 = past(), keep = worldSame(), files = freshFiles(), live = liveFeed(), was = turns, due = dueRows(live), parts = [];
  for (const x of list) if (!parts.length || begins(x)) parts.push([x]); else parts.at(-1).push(x);
  turns = new Map();
  late = old0;
  let above = 0;   // rows of the turns before: a first turn that draws nothing leaves the next one the first
  return parts.flatMap((part, i) => {
    const first = !above, last = i === parts.length - 1, key = `${part[0].kind}:${part[0].seq}`, before = i ? parts[i - 1].at(-1).kind : null, facts = [before, ...factsOf(part)];
    const old = keep && live ? was.get(key) : null;
    if (old && !old.loose && old.first === first && old.last === last && (!last || old.running === running)
        && same(old.facts, facts) && old.nodes.every((n) => n.parentNode === live && !due.has(n))
        && !(files.length && names(part, files))) { turns.set(key, old); keptOf(old.made); above += old.nodes.length; return old.nodes; }
    loose = old0 || entries(part).some(onItsWay);   // built ahead of what has come since: once more, by the redraw that is to follow
    const n = made(), nodes = make(part, first, last, before);
    above += nodes.length;
    turns.set(key, { made: madeSince(n), facts, first, last, running, nodes: [...nodes], loose });
    return nodes;
  });
}

// A kept row is on the page and must not leave it for the feed being built: a mark goes there in its place, and the merge
// (feedmerge.js) reads the row from the mark
export const standIn = (n) => {
  if (!n || !liveFeed() || n.parentNode !== liveFeed()) return n;
  const m = document.createComment("");
  m.kept = n;
  return m;
};
// the merge kept the row on the page instead of its fresh build (n.__at): the turn's rows are those on the page
export function settle() {
  // a row that stayed takes the tries of the build it stands for, in place of its own
  const stayed = new Set([...turns.values()].flatMap((x) => x.nodes.map((n) => n.__at).filter(Boolean))), moved = [];
  if (stayed.size) for (const [node, x] of tries) {
    let r = node;
    while (r && !r.__at && !stayed.has(r)) r = r.parentNode;
    if (!r) continue;
    tries.delete(node);
    if (r.__at) moved.push([r.__at, x]);
  }
  for (const [row, x] of moved) if (!tries.has(row) || tries.get(row).every > x.every) tries.set(row, x);
  for (const turn of turns.values()) turn.nodes = turn.nodes.map((n) => { const o = n.__at || n; delete n.__at; return o; });
}
