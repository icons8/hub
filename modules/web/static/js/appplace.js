// The phone app's place in its hub (spec d3626933 §2.3, §2.5): the chat that was open, where the reader was in it, and
// the feeds the page holds — kept by the app (appdata.js) and brought back when the page starts anew after the system
// unloaded or killed it. Only in a window that marks its User-Agent "AgentsHubData/1"; elsewhere nothing here runs.
//
// The start waits for the app's answer (a local request, milliseconds; at most WAIT): the chat is set before the page
// reads its address, the feeds are there before the first screen is drawn (appcache.js). A chat is brought back only
// when the window opened on no place of its own (a push, a link name one); the place in it only by the row it was at —
// found by its key once the feed holds it, from the kept rows or the live ones, never guessed. A reader who touches
// the page first keeps their own place.
import { on as appData, load as appLoad, put as appPut } from "./appdata.js";
import { OWN } from "./dom.js";

export const WAIT = 800;      // ms the start waits for the app at most: a stuck proxy does not hold the page
export const SEEK = 15000;    // ms the place is looked for: the kept feed, then the live one
export const NEAR = 24;       // px: closer to the end of the feed is "at the end" — no place kept (main.js NEAR)
export const FEEDS = 10, ROWS = 400;   // the feeds the page holds in memory (timeline.js KEEP, LIMIT)
// bytes a kept feed may take: all FEEDS together stay well under the app's 32 MiB a hub, so the drafts and the outbox
// always find room
export const VALUE = 1.5 * 1024 * 1024;
// ms the start waits for the kept feeds, read and opened apart from the place (bigger): no longer than for the place —
// late, the first screen draws the page's own few rows
export const FEEDS_WAIT = WAIT;
const START = ["route", "anchor"];
const CHAT = /^#\/(s|hub)\/[^/?#]+$/;

const parse = (text) => { try { return JSON.parse(text); } catch { return null; } };
const quick = (p, ms, late = {}) => Promise.race([p, new Promise((r) => setTimeout(() => r(late), ms))]);

// what the app kept: {name: text}; {} outside the app, or when it did not answer within WAIT
// the feeds in a request of their own: a slow one does not cost the chat and the place. Not come in time: read on
// later, only to know which values are there (one no longer held goes at the next save)
const LATE = Symbol("late");
const [small, big] = appData
  ? await Promise.all([quick(appLoad(START), WAIT), quick(appLoad(["feeds.*"]), FEEDS_WAIT, LATE)])
  : [{}, {}];
export const kept = { ...small, ...(big === LATE ? {} : big) };

// ---- the chat that was open

// the session a chat address names (#/s/<name>), else null
export function chatOf(hash) {
  const m = /^#\/s\/([^/?#]+)$/.exec(hash || "");
  if (!m) return null;
  try { return decodeURIComponent(m[1]); } catch { return null; }
}

// the window opened on no place of its own: the kept chat, before the page reads its address (no hashchange: nothing
// listens yet, and the address replaces the root rather than adding a step back)
export function bringBackChat(hash = location.hash, to = kept.route) {
  if (!appData || /^#\/./.test(hash || "") || typeof to !== "string" || !CHAT.test(to)) return false;
  history.replaceState(null, "", to);
  return true;
}

let route = kept.route ?? null;   // the address kept last: the same one is not written again
function noteChat() {
  const now = location.hash || null;
  if (now === route) return;
  route = now;
  appPut("route", now);
}

// ---- the place in it: the row at the top of the window, its offset, and the session

let noted = kept.anchor ?? null;   // the text kept last: a scroll that changes nothing writes nothing
let seeking = false;               // the kept place is being brought back: until then the feed's own scrolls are not the reader's

// the row at the top of the feed's window and its offset, as main.js takes it (rowAt)
export function rowAt(f) {
  const top = f.getBoundingClientRect().top;
  for (const n of f.querySelectorAll(`[data-key]${OWN}`)) {
    const r = n.getBoundingClientRect();
    if (r.bottom > top) return { key: n.dataset.key, y: Math.round(r.top - top) };
  }
  return null;
}

// what the open feed says of the reader: at its end — nothing to keep; higher — the row and the session
export function placeOf(f, name) {
  if (!f || !name) return null;
  const gap = f.scrollHeight - f.scrollTop - f.clientHeight;
  const row = gap > NEAR ? rowAt(f) : null;
  return row ? { name, key: row.key, y: row.y, at: Date.now() } : null;
}

let placeTimer = 0;
function notePlace(f) {
  clearTimeout(placeTimer);
  placeTimer = setTimeout(() => {
    placeTimer = 0;
    const main = document.getElementById("main");
    if (seeking || !f.isConnected || !main?.contains(f)) return;
    const p = placeOf(f, main.dataset.for);
    const text = p ? JSON.stringify(p) : null;
    if (text === noted || (!text && !noted)) return;
    noted = text;
    appPut("anchor", text);
  }, 250);
}

export const HOLD = 3000;   // ms the place is held after it is put: the window and the feed settle at a start

// the kept place, once its row is in the open feed of its session: put where it was, and held there for HOLD while the
// start settles (the window takes its size, the live feed comes). The reader's own touch, or another address, ends it;
// so does SEEK with no row. -> a function that ends it (tests)
export function bringBackPlace(place, until = Date.now() + SEEK) {
  if (!place || typeof place.key !== "string" || !place.name) return () => {};
  seeking = true;
  let timer = 0, held = 0, feed = null;
  const kinds = ["wheel", "touchstart", "keydown", "pointerdown"];
  const end = () => {
    if (!seeking) return;
    seeking = false;
    clearTimeout(timer);
    for (const k of kinds) document.removeEventListener(k, end, true);
    removeEventListener("hashchange", end);
    if (held && feed?.isConnected) notePlace(feed);   // where it stays is the reader's place now
  };
  for (const k of kinds) document.addEventListener(k, end, { capture: true, passive: true });
  addEventListener("hashchange", end);
  const look = () => {
    if (!seeking) return;
    if (held ? Date.now() > held + HOLD : Date.now() > until) return end();
    const main = document.getElementById("main");
    const f = main?.dataset.for === place.name ? main.querySelector(".feed") : null;
    const n = f && [...f.querySelectorAll(`[data-key]${OWN}`)].find((x) => x.dataset.key === place.key);
    const dy = n ? n.getBoundingClientRect().top - f.getBoundingClientRect().top - (Number(place.y) || 0) : 0;
    if (n && Math.abs(dy) >= 2) {
      // the feed hears "the reader went up" (main.js: away from the end, no longer pulled down, the "Last read" line
      // no longer held) — as from a wheel; the listener here is not told (it is ours)
      for (const k of kinds) document.removeEventListener(k, end, true);
      f.dispatchEvent(new WheelEvent("wheel", { deltaY: -1 }));
      for (const k of kinds) document.addEventListener(k, end, { capture: true, passive: true });
      f.scrollTop += dy;   // a plain scroll, not the page's own setScroll: the reader's too
    }
    if (n && !held) held = Date.now();
    if (n) feed = f;
    timer = setTimeout(look, 150);
  };
  timer = setTimeout(look, 0);
  return end;
}

// ---- the feeds the page holds (timeline.js), each a value of its own: written when it changed, while the page is in
// front (appdata.js holds a big value back on the way out)

// a session's name as a value's name (any name: letters of any script, upper case)
export function feedName(session) {
  let h = 0x811c9dc5;
  for (const ch of new TextEncoder().encode(session)) h = Math.imul(h ^ ch, 0x01000193) >>> 0;
  return "feeds." + h.toString(36);
}

// what a kept feed is: its conversation, revision, rows, its rows' delivered records (a row's message is delivered with no
// new revision of the feed) and its place in the order (n: the order changes the value)
const sig = (f, n = f.n) => [f.key, f.rev, f.items?.length, f.older ? 1 : 0, Object.keys(f.messages || {}).length, n].join("|");
const written = new Map();   // value name -> the signature of the feed kept there
const keptFeeds = Object.entries(kept).filter(([k]) => k.startsWith("feeds.")).map(([k, v]) => [k, parse(v)])
  .filter(([k, f]) => f && typeof f.name === "string" && Array.isArray(f.items) && feedName(f.name) === k);
for (const [k, f] of keptFeeds) written.set(k, sig(f));
for (const k of Object.keys(kept)) if (k.startsWith("feeds.") && !written.has(k)) written.set(k, "");   // broken: goes
// the feeds came too late for the start: which values there are still counts (one no longer held goes, one held is
// written anew)
if (big === LATE) appLoad(["feeds.*"]).then((v) => { for (const k of Object.keys(v)) if (!written.has(k)) written.set(k, ""); });

// the kept feeds, in the order they were looked at (the latest first)
export function appFeeds() {
  return keptFeeds.map(([, f]) => f).sort((a, b) => (a.n ?? 0) - (b.n ?? 0));
}

const bytes = (s) => new TextEncoder().encode(s).length;

// the feeds as timeline.js keptFeeds gives them: each that changed goes, each no longer held is removed
export function saveFeeds(feeds) {
  if (!appData) return;
  const now = new Set();
  feeds.forEach((f, n) => {
    const name = feedName(f.name);
    now.add(name);
    if (written.get(name) === sig(f, n)) return;
    written.set(name, sig(f, n));
    let one = { ...f, n }, text = JSON.stringify(one);
    while (bytes(text) > VALUE && one.items.length > 1) {   // a feed of huge rows: its latest that fit
      one = { ...one, items: one.items.slice(Math.ceil(one.items.length / 2)), older: true };
      text = JSON.stringify(one);
    }
    appPut(name, text);
  });
  for (const name of [...written.keys()]) if (!now.has(name)) { written.delete(name); appPut(name, null); }
}

// the feeds of the first screen: the app's (ROWS rows) over the page's own few, by session. The page's own were kept
// with the snapshot they are drawn over: one of another conversation or page server run (key) is theirs, whatever its
// revision (a revision of another run means nothing); of the same, the later revision wins
export function withAppFeeds(own) {
  const by = new Map(own.filter((f) => f && typeof f.name === "string").map((f) => [f.name, f]));
  for (const f of appFeeds()) {
    const o = by.get(f.name);
    if (!o || (o.key === f.key && !(o.rev > f.rev))) by.set(f.name, f);
  }
  const rank = new Map(appFeeds().map((f, i) => [f.name, i]));
  return [...by.values()].sort((a, b) => (rank.get(a.name) ?? FEEDS + 1) - (rank.get(b.name) ?? FEEDS + 1));
}

if (appData) {
  bringBackChat();
  noteChat();
  addEventListener("hashchange", noteChat);
  document.addEventListener("scroll", (e) => { if (e.target?.classList?.contains("feed")) notePlace(e.target); }, true);
  const place = parse(kept.anchor);
  if (place && chatOf(location.hash) === place.name) bringBackPlace(place);
}
