// The phone app's first screen: the hub as it was last seen, drawn at once at the next start, before the hub answers —
// the list of sessions and the last rows of the chats opened last; the live snapshot and the fresh rows replace it as they
// come (the feed asks only for the rows after the kept revision while the page server is the same run).
//
// Only in the app whose window marks its User-Agent "AgentsHubCache/1": that build keeps each hub in its own WebView
// store and deletes it when the hub is unpaired. A browser, and an earlier build of the app, keep nothing on disk.
// Kept in this page's localStorage (the hub's own origin on the phone): at most MAX characters — the first screen's view
// of the snapshot (view(): what that screen draws, not the whole hub), then the feeds of the FEEDS sessions looked at last,
// ROWS rows each, as many as fit; written SAVE_MS after a change and at once when the page is hidden (the app went to the
// background, another hub's window came over it).
import { S, keepMsgs } from "./state.js";
import { markState } from "./appstate.js";
import { keptFeeds, seedFeeds } from "./timeline.js";
// the app's own store of the place and the feeds (AgentsHubData/1): read before this module runs, so the first screen
// below draws the chat that was open with the rows the app kept
import { FEEDS as APP_FEEDS, ROWS as APP_ROWS, saveFeeds, withAppFeeds } from "./appplace.js";
import { on as appData } from "./appdata.js";

export const KEY = "hub.first_screen.v2";
// the whole snapshot of an earlier page (up to 1.5M characters): gone at the first save, it would hold the store's room
const OLD = ["hub.first_screen.v1"];
export const MAX = 1500000;
export const FEEDS = 5;
export const ROWS = 60;
const SAVE_MS = 2000;
const root = document.documentElement;

export const on = /\bAgentsHubCache\/1\b/.test(navigator.userAgent);

// A session's row as kept: whole, but for what piles up with the hub and no screen draws before the live snapshot —
// the answers it got (a card this page answered marks itself by them; a page just started answered none) and its settled
// tool requests (the list marks only those waiting for the owner, sidebar needsOwner). Read off the page's code and the
// themes (Classic, Clean): a field the core adds later stays kept, plugins see the row they see live.
const PILED = ["answered"];
// the jobs a screen shows (the schedule's list, a chat's "in the schedule" chip); done and removed ones only pile up
const LIVE_JOBS = ["active", "paused", "expired"];

const session = (s) => {
  const o = { ...s };
  for (const k of PILED) delete o[k];
  if (Array.isArray(o.requests)) o.requests = o.requests.filter((r) => r?.state === "needs-owner");
  return o;
};
// the delivery states of the rows of these feeds that the snapshot carries — the only ones the kept feeds draw; an older
// row's record goes with its feed (timeline.js keptFeeds)
const states = (messages, feeds) => {
  const out = {};
  for (const f of feeds) for (const it of f.items) if (it && it.id != null && messages[it.id]) out[it.id] = messages[it.id];
  return out;
};

// The first screen's view of a snapshot: everything but its feeds, with the sessions, the schedule and the delivery
// states cut to what that screen draws — what grows with the hub stays with the hub
export function view(snap, feeds = []) {
  const { timelines, sessions, schedule, messages, ...rest } = snap;
  const out = { ...rest, sessions: Array.isArray(sessions) ? sessions.map(session) : [] };
  if (Array.isArray(schedule)) out.schedule = schedule.filter((j) => LIVE_JOBS.includes(j?.state));
  if (messages && typeof messages === "object") out.messages = states(messages, feeds);
  return out;
}

// what goes to storage: the first screen's view, then the feeds that fit (each with the delivery states of its rows)
export function pack(snap, feeds, max = MAX) {
  const base = { v: 2, at: Date.now(), snap: view(snap), feeds: [] };
  const all = snap.messages && typeof snap.messages === "object" ? snap.messages : null;
  let text = JSON.stringify(base);
  if (text.length > max) return null;   // a hub bigger than the store: no first screen rather than a cut one
  for (const f of feeds) {
    const kept = [...base.feeds, f];
    const next = { ...base, feeds: kept };
    if (all) next.snap = { ...base.snap, messages: states(all, kept) };
    const json = JSON.stringify(next);
    if (json.length > max) break;
    Object.assign(base, next);
    text = json;
  }
  return text;
}

let timer = 0;
// the app's keeper of the stream holds a generation (appkept.js): the first screen comes from it, this page's own copy
// is gone and no longer written (spec d3626933 §4, §5: no snapshot in the WebView's store). The keeper having none
// (a first start, its disk refused) — the copy stays the first screen, as before
let keeperHolds = false;
export function save() {
  clearTimeout(timer);
  timer = 0;
  if (!on || !S.snap || S.fromCache) return;   // nothing live yet: what is kept stays as it was
  if (!keeperHolds) {
    const text = pack(S.snap, keptFeeds(FEEDS, ROWS));
    try {
      for (const k of OLD) localStorage.removeItem(k);
      if (text) localStorage.setItem(KEY, text);
      else localStorage.removeItem(KEY);
    } catch { /* the store is full or refused: the next start simply waits for the hub */ }
  }
  if (appData) saveFeeds(keptFeeds(APP_FEEDS, APP_ROWS));   // the app's store: more feeds, more rows, each when it changed
}
export function saveSoon() {
  if (on && !timer) timer = setTimeout(save, SAVE_MS);
}
if (on) {
  addEventListener("visibilitychange", () => { if (document.hidden) save(); });
  addEventListener("pagehide", save);
}

// At the start, before the stream: the kept hub on the screen (html.from-cache — the app's loading screen goes, the
// connection status still says it is connecting). -> true when something was drawn from it
export function restore() {
  if (!on || S.snap) return false;
  let kept;
  try { kept = JSON.parse(localStorage.getItem(KEY) || "null"); } catch { kept = null; }
  if (!kept || kept.v !== 2 || !kept.snap || typeof kept.snap !== "object" || !Array.isArray(kept.snap.sessions)) return false;
  S.snap = kept.snap;
  keepMsgs(kept.snap.messages);   // the live snapshot may no longer carry a kept row's record
  S.fromCache = true;
  seeded = true;
  seedFeeds(withAppFeeds(Array.isArray(kept.feeds) ? kept.feeds : []), S.snap);
  root.classList.add("from-cache");
  markState();
  return true;
}

// the first live snapshot is on the page: the kept one is gone from the screen
export function live() {
  if (!S.fromCache) return;
  S.fromCache = false;
  root.classList.remove("from-cache");
  markState({ kept: false });
}

// The keeper of the stream gave what it kept (appkept.js; gen 0 — nothing): its generation becomes the first screen —
// the snapshot at the last frame the phone had, whole — with the feeds the app keeps (appplace.js), seeded once whatever
// this page's own copy held; `live` — it is the connection still open: the caller takes it as live (no "connecting")
export function fromKeeper(snap, gen, live) {
  if (gen > 0 && !keeperHolds) {
    keeperHolds = true;
    try { localStorage.removeItem(KEY); } catch { /* refused: it is no longer written all the same */ }
  }
  if (!snap) return;
  S.snap = snap;
  keepMsgs(snap.messages);
  if (!seeded) { seeded = true; seedFeeds(withAppFeeds([]), snap); }
  if (live) return;
  S.fromCache = true;
  root.classList.add("from-cache");
  markState({ kept: true });
}
let seeded = false;
