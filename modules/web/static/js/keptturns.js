// The rows of a chat. The feed is redrawn on every event of the hub, most of them other sessions', and a row built only to find
// its markup the same is a hundred nodes and tens of KB of strings thrown away: on a long chat, megabytes a second. So a row stands
// on the page while everything it is made of is the same: its entries, the delivery records of its messages, their reactions, and
// what all rows share (world). Something of it changed: that row is built and written into the node that stands (parts.js), so
// what is under the mouse, a selection in the paragraphs that say the same and a picture stay. Only a redraw the hub asked for skips
// the rows: an action of the owner, or an answer the page was waiting for (a link checked, a step's output), changes what no list
// here names, and builds them all (S.anew, state.js); the ones that say the same stay the same nodes then too.
import { keptOf, usedAhead } from "./ahead.js";
import { lookSig } from "./dom.js";
import { held, liveFeed, withoutGone } from "./lent.js";
import { filesOrigin, themeParam } from "./origin.js";
import { builtNow, tracked, written } from "./parts.js";
import { S, msgOf } from "./state.js";

// What a row is made of besides its entries, by the code of its builders (feed.js KINDS, markdown.js, who.js, busthread.js):
// - the view: "Brief" and its boxes, short paths, the theme, where "Files" is and the theme its links carry, the day — world;
// - the snapshot: every part but ASIDE (cards, features, Jira, the models' names) — world; sessions and linked hubs — person,
//   contact; a message's delivery record and its reaction — factsOf;
// - the files the session touched — freshFiles; the folds the page measures (foldTall) are written into the rows on the page;
// - what comes later (a path, a picture, a title, a diagram, a helper's steps) — again, or a redraw of its own (renderLive);
// - what the owner opens, picks and jumps to — his redraws build everything; the clocks tick by themselves.
// tests/test_web_page_memory.py test_a_kept_turn_says_what_a_whole_build_would goes through them: a new one is added to both.
// The parts of the snapshot no row is made of; of sessions and linked hubs — what rows show of them (person, contact), of messages
// and reactions — each row's own. Any other part, one a later core adds too, builds the feed anew when it changes
const ASIDE = new Set(["seq", "sessions", "messages", "reactions", "timelines", "timeline_rev", "schedule", "delegations", "browsers", "engines", "bus", "limits", "account"]);
const person = (s) => [s.name, s.icon, s.kind, s.role, s.cwd, s.system, s.state === "removed", ...(s.pending || []).map((r) => r.id)];
const contact = (c) => [c.name, c.alias, c.label, c.verified];
const same = (a, b) => a.length === b.length && a.every((x, i) => x === b[i]);

const alike = (was, now, shown) => was.length === now.length && now.every((x, i) => x === was[i] || same(shown(x), shown(was[i])));
let world = { parts: [], who: [], hubs: [] }, loose = false;
// the sessions' icons are a part of the look: a theme draws a replier's icon from the snapshot (Clean's reply avatars)
const faces = () => (S.snap?.sessions || []).filter((s) => s.icon).map((s) => s.name + "=" + s.icon).sort().join("|");
function worldNow() {
  const parts = [S.cur?.name, S.compact, S.brief, S.shortPaths, lookSig(), new Date().toDateString(), new Date().getTimezoneOffset(), filesOrigin(), themeParam(),
    JSON.stringify(S.snap.reactions?.emojis || null)];
  for (const k of Object.keys(S.snap)) if (!ASIDE.has(k)) parts.push(k, S.snap[k]);
  return { parts, who: S.snap.sessions || [], hubs: S.snap.bus?.contacts || [] };
}
const sameWorld = (a, b) => same(a.parts, b.parts) && alike(a.who, b.who, person) && alike(a.hubs, b.hubs, contact);
// Rows built ahead (ahead.js) say what was when they were begun; past() — whether something they are made of has come since: a
// row that took them is built once more by the redraw that follows (late: its rows are worth building ahead again)
const feedNow = () => S.snap.timelines?.[S.cur?.name];
let start = null, late = false;
export const begin = () => { start = { ...worldNow(), anew: S.anew, feed: feedNow() }; };
const past = () => usedAhead() && (S.anew !== start.anew || feedNow() !== start.feed || !sameWorld(start, worldNow()));
// whether the next build keeps the rows that have not changed: they need not be built ahead of it (ahead.js)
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
const names = (list, files) => list.some((it) => it.kind !== "tool" && words(it).some((w) => typeof w === "string" && files.some((n) => w.includes(n))));
// the reaction on a message and what it leads to (feed.js reactions)
const badge = (it) => {
  const r = S.snap.reactions, key = it.kind === "in" ? it.id : it.kind === "out" ? it.seq : null, b = key != null && r?.badges?.[key];
  if (key == null || !r || (b === undefined && !r.quotes?.[key] && !r.links?.[key])) return null;
  return JSON.stringify([b, r.quotes?.[key], r.links?.[key]?.session, r.links?.[key]?.seq]);
};
// an entry made for one redraw (a hidden message, a thread joined with its answer) — by what it was made of
const FACTS = [(it) => it._of || it, (it) => it._req, (it) => it._resolved, (it) => (it.id != null ? msgOf(it.id) : null), badge];
const factsOf = (it) => FACTS.map((f) => f(it));
// a row still is made of these (said — factsOf of each entry, as it was; nothing is allocated: it is asked for every row of the chat)
function sameFacts(said, list) {
  if (said.length !== list.length * FACTS.length) return false;
  let i = 0;
  for (const it of list) for (const f of FACTS) if (said[i++] !== f(it)) return false;
  return true;
}
// a message still on its way to the session: its row says what it waits for, and that changes with no change of its own
const onItsWay = (it) => { const m = it.kind === "in" && it.id != null && msgOf(it.id); return !!m && (m.state !== "delivered" || !!m.inserted_unread); };
// What a row shows may depend on a try that is worth repeating (a file that was not there, a picture or a library that did not
// load, a helper's steps while it works), and building the row is the try. again(node, every): the row node stands in is
// built once more by a redraw that comes `every` ms later, and so on while the node is on the page. Asked for while the row is
// built, before the outcome: of a build that is written into the row on the page the outcome goes with it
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
// the row on the page takes the tries of the build written into it, in place of its own
function moveTries(row, fresh) {
  const mine = [], new_ = [];
  for (const [node, x] of tries) if (fresh.contains(node)) new_.push([node, x]); else if (row.contains(node)) mine.push(node);
  return () => {
    for (const n of mine) tries.delete(n);
    for (const [n, x] of new_) if (!row.contains(n)) { tries.delete(n); const had = tries.get(row); if (!had || had.every > x.every) tries.set(row, x); }
  };
}

let rows = new Map(), drawing = null;   // key → {node, of, loose}; drawing — the redraw under way: {rows, keep, files, due, live, look}
// begins a redraw of the feed: whatever it draws goes through keptRow
export function drawRows(make) {
  const old0 = past(), keep = worldSame(), live = liveFeed();
  late = loose = old0;
  drawing = { rows: new Map(), keep: keep && !!live, files: freshFiles(), due: dueRows(live), live, look: lookSig() + "\0" + faces() };
  try { return make(); } finally { rows = drawing.rows; drawing = null; }
}
// a row: key — which one it is, list — the entries it is made of, of — what else, compared as it is; make — its builder. The node
// on the page, untouched when nothing of it has changed. it — the entry whose row it is (ahead.js builds it ahead)
export function keptRow(key, list, of, make, it = null) {
  const d = drawing;
  while (d.rows.has(key)) key += "+";   // one entry shown twice
  const was = rows.get(key), had = was && was.look === d.look && d.live && was.node.parentNode === d.live ? was : null;
  if (had && d.keep && !had.loose && same(had.of, of) && sameFacts(had.said, list) && !d.due.has(had.node) && !(d.files.length && names(list, d.files))) {
    if (it) keptOf([it]);
    d.rows.set(key, had);
    return had.node;
  }
  builtNow("msg:" + key);
  const [built, known] = tracked(make), fresh = withoutGone(built), after = had ? moveTries(had.node, fresh) : null, hold = had ? held(had.node) : null;
  const node = written(had?.node, fresh, known);
  after?.();
  hold?.(node);
  d.rows.set(key, { node, it, of, said: list.flatMap(factsOf), look: d.look, loose: loose || list.some(onItsWay) });   // built ahead of what has come since: once more, by the redraw that is to follow
  return node;
}

// The feed is described turn by turn (a turn begins with the owner's word), and a turn nothing of which has changed is not even
// described: its rows are those on the page. Most of the feed is that, on every redraw
let turns = new Map();   // key of its first entry → {facts, said, keys: of its rows}
// its entries; a cut (a hidden message) and a group are made for one redraw — their places are in the facts
const flat = (part) => part.flatMap((x) => (x.kind === "group" ? x.items : x.kind === "cut" ? [] : [x]));
const shape = (part) => part.map((x, i) => (x.kind === "group" ? `${i}*${x.items.length}` : x.kind === "cut" ? i : "")).join("");
function asItWas(turn, facts, list) {
  const d = drawing;
  if (!turn || !d.keep || !same(turn.facts, facts) || !sameFacts(turn.said, list) || (d.files.length && names(list, d.files))) return null;
  const had = turn.keys.map((k) => rows.get(k));
  return had.every((r, i) => r && !r.loose && r.look === d.look && !d.rows.has(turn.keys[i]) && r.node.parentNode === d.live && !d.due.has(r.node)) ? had : null;
}
// list — the feed's entries in order; begins(x) — a turn begins with it; running — the last one goes on; make(part, first, last,
// before) — the rows of one turn; before — the kind of the entry above it
export function byTurns(list, begins, running, make) {
  const parts = [], was = turns, d = drawing;
  for (const x of list) if (!parts.length || begins(x)) parts.push([x]); else parts.at(-1).push(x);
  turns = new Map();
  let above = 0;   // rows of the turns before: a first turn that draws nothing leaves the next one the first
  return parts.flatMap((part, i) => {
    const last = i === parts.length - 1, before = i ? parts[i - 1].at(-1).kind : null, key = `${part[0].kind}:${part[0].seq}`;
    const facts = [!above, last, last && running, before, part.length, shape(part)], ents = flat(part), had = asItWas(was.get(key), facts, ents);
    if (had) {
      const turn = was.get(key);
      had.forEach((r, k) => { d.rows.set(turn.keys[k], r); if (r.it) keptOf([r.it]); });
      turns.set(key, turn);
      above += had.length;
      return had.map((r) => r.node);
    }
    const n = d.rows.size, nodes = make(part, !above, last, before);
    turns.set(key, { facts, said: ents.flatMap(factsOf), keys: [...d.rows.keys()].slice(n) });
    above += nodes.length;
    return nodes;
  });
}
