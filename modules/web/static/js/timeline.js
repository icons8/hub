// The feed of the open session is kept apart from the snapshot (the streamed snapshot was megabytes per event, ~90% of
// it the feeds of all sessions). The snapshot carries only each session's feed revision (timeline_rev) and the reader
// (epoch); the page asks /api/timeline for the rows changed after its own revision and merges them by key k: a tool step
// row changes in place ("running" -> "done"). A different reader (page server restart, new journal) — the whole feed.
import { S, renderLive, renderSoon, keepMsgs, msgOf } from "./state.js";
import { failedOnce } from "./backoff.js";
import { feedSkeletonDone } from "./skeleton.js";
import { onPhone } from "./inphone.js";

const LIMIT = 400;   // feed rows kept in page memory per session; older ones load on scroll (/api/history)
// the feeds of this many sessions stay in the page's memory (a conversation is not kept in a browser's storage; only the phone
// app keeps feeds on the phone: a few last rows for its first screen in the hub's own WebView store — appcache.js — and, with
// its own store of the page's data, these feeds whole, sealed with the hub's key — appplace.js; both deleted at unpairing):
// the chat opened a moment ago, or gone back to, is drawn at once and asks the core only for what is new; the one that has not
// been looked at for the longest goes when an eleventh is opened
const KEEP = 10;
// Feeds asked for before their chat is opened (sync ahead: a finger came down on its row) are kept beside those, the newest
// AHEAD of them: they push out no feed that was looked at, in the page's memory and on the phone alike
const AHEAD = 3;
const tl = Object.create(null); // session -> {key, epoch, rev, items, busy, again, ahead}
// whose feed it is: the page server run (epoch) plus the conversation itself (session_id) — a session with the same name
// but a different conversation, or a new server run, gets its feed anew; a late reply to an earlier fetch is dropped
const identity = (snap, name) => {
  const session = snap?.sessions?.find((s) => s.name === name && s.state !== "removed");
  return session && snap.epoch ? JSON.stringify([snap.epoch, name, session.session_id ?? null]) : null;
};
const current = (name, t, snap = S.snap) => !!t && t.key === identity(snap, name);
// the feeds held beyond KEEP: the longest unseen go (never the open one, nor one being fetched)
function evict(keep) {
  const beyond = (names, most) => names.filter((n) => n !== keep && !tl[n].busy && !shown(n)).sort((a, b) => tl[a].used - tl[b].used).slice(0, Math.max(0, names.length - most));
  const all = Object.keys(tl), gone = [...beyond(all.filter((n) => !tl[n].ahead), KEEP), ...beyond(all.filter((n) => tl[n].ahead), AHEAD)];
  for (const n of gone) { discard(n); S.trimmed?.(n); if (S.snap?.timelines) delete S.snap.timelines[n]; }   // trimmed: the earlier rows loaded on top of it no longer join up
}
function discard(name, snap = S.snap) {
  const t = tl[name];
  delete tl[name];
  // the wait of the plates goes with a session that is gone and with one that is not on screen (its next open counts 300 ms anew);
  // a restarted chat that is open keeps counting: it is the same wait for its feed
  if (!identity(snap, name) || !shown(name)) feedSkeletonDone(name);
  if (t) { clearTimeout(t.timer); t.cancel?.(); }
}
// A new page server run (a restart of the page, a new journal) with the same conversation: its rows stay on the screen
// until the new run's whole feed replaces them. Dropped at once, the open chat went empty under the reader's finger
// ("Loading the feed…", on a phone a dark void while it scrolled) and was drawn anew at its top: the reading place was
// lost several times a day, with every restart of the page. The rows are only shown, never merged with the new run's
// (its revisions and row numbers are its own): the feed is a new one, of the old run's epoch, so sync asks for it whole,
// and a reply to a fetch of before is dropped as it was (the fetch goes with the old object)
const talk = (key) => { try { return JSON.stringify(JSON.parse(key).slice(1)); } catch { return null; } };   // the identity without its run
// a session with no conversation id yet is not known to be the same one (removed and made again under its name)
const sameTalk = (key, snap, name) => { const id = identity(snap, name); return !!id && JSON.parse(id)[2] != null && typeof key === "string" && talk(key) === talk(id); };
function carry(name, t, snap) {
  const id = identity(snap, name);
  if (!t?.items.length || !t.epoch || !sameTalk(t.key, snap, name)) return false;
  clearTimeout(t.timer);
  t.cancel?.();
  tl[name] = { key: id, epoch: t.epoch, rev: t.rev, items: t.items, older: t.older, used: t.used, ahead: t.ahead };
  return true;
}

// the page server is older than this page (JS is served from disk at once, the server only after a restart) — it
// sends the feeds in the snapshot itself, as before; it has no /api/timeline
const oldServer = () => !!(S.snap && !S.snap.epoch);

export const loaded = (name) => oldServer() || !!(current(name, tl[name]) && tl[name].epoch === S.snap.epoch);
// the phone app: the rows held are of an earlier moment than the snapshot, what is new is on its way: a chat opened now is not
// yet known to have nothing unread in its feed (main.js markNew)
export const behind = (name) => onPhone() && !!tl[name] && tl[name].rev < (S.snap.timeline_rev?.[name] || 0);
// the last feed fetch failed (network, non-200 reply): the feed shows the connection status (main.js feed)
// (a hub that has just started and reads its journal says "later" (503): the feed is loading, nothing failed)
export const failed = (name) => !!(current(name, tl[name]) && tl[name].error &&
  !(tl[name].later && tl[name].epoch !== S.snap.epoch && S.snap.reader?.ok !== false));
// when the next automatic attempt at a failed feed starts (ms); the pause grows by Fibonacci (backoff.js) and a
// snapshot does not shorten it — otherwise every hub event would be one more failed attempt and the count would run away
export const nextTry = (name) => (current(name, tl[name]) && tl[name].nextAt) || 0;
// only a feed that has not loaded yet waits out a pause: a loaded one that failed to refresh retries with the next hub
// event, as before, and a press on the status or "Retry" (t.press) does not wait — also when it came during a fetch
// (a feed carried over from an earlier run of the page server has not loaded in this one either)
const paused = (t) => t.epoch !== S.snap?.epoch && t.error && !t.press && t.nextAt - Date.now() > 50;
// the automatic attempts are for the feed on screen (api.js loads that one); another one is fetched when it is opened
const shown = (name) => (S.cur?.name || S.selected) === name;
// a press on the status: the failure is cleared at once (the feed shows "Loading…" again) and the fetch runs anew;
// the failure is not cleared by the automatic attempts — otherwise the feed would flicker "Loading…" / status on every try
export function retry(name) {
  if (tl[name]) { tl[name].error = false; tl[name].press = true; }
  renderLive();
  sync(name);
}
// the connection is back or the tab is in front again: the feed on screen that did not load tries right now; `fresh`
// (the network or the stream is back) starts the pauses over, a mere return to the tab does not
export function retryFailed(fresh) {
  for (const [name, t] of Object.entries(tl)) {
    if (!t.error || t.busy || !current(name, t) || !shown(name)) continue;
    if (fresh) t.fails = 0;
    t.nextAt = 0;
    sync(name);
  }
}
// nothing exists before what was served (fresh session, the whole feed): false; unknown (old server) — undefined
export const olderKnown = (name) => current(name, tl[name]) ? tl[name].older : undefined;

// The phone app's first screen (appcache.js): the feeds of the `most` sessions looked at last, their last `rows` rows,
// each with its identity (the page server run, the name, the conversation) — what the next start draws before the hub
// answers. Seeded back, a feed counts as the one of that conversation only while the live snapshot names the same
// conversation: adopt() drops any other; the same one asks only for the rows after its revision, or, of an earlier run of
// the page server, is drawn until its whole feed comes (carry). Each with its rows' delivery records (messages): the
// snapshot carries only the newest delivered, and the feed asked after the kept revision brings no record of a kept row
export function keptFeeds(most, rows) {
  return Object.entries(tl).filter(([, t]) => t.epoch && t.items.length && !t.error && !t.ahead).sort((a, b) => b[1].used - a[1].used)
    .slice(0, most).map(([name, t]) => {
      const items = t.items.slice(-rows);
      return { name, key: t.key, epoch: t.epoch, rev: t.rev, older: t.older || t.items.length > rows, items, messages: delivered(items) };
    });
}
// the records of these rows that no longer change (a delivered message); any other comes with every snapshot
function delivered(items) {
  const out = {};
  for (const it of items) {
    const m = it?.id != null && msgOf(it.id);
    if (m?.state === "delivered") out[it.id] = m;
  }
  return out;
}
export function seedFeeds(feeds, snap) {
  feeds.forEach((f, i) => {
    // a feed of an earlier run of the same conversation too: drawn, and asked whole (adopt below carries it)
    if (!f || typeof f.name !== "string" || !Array.isArray(f.items) || !Number.isFinite(f.rev) || !sameTalk(f.key, snap, f.name)) return;
    keepMsgs(f.messages);   // msgOf takes a kept record only when delivered
    tl[f.name] = { key: f.key, epoch: f.epoch, rev: f.rev, items: f.items, older: f.older, used: -1 - i };
  });
  adopt(snap);
}

// the streamed snapshot carries no feeds — fill in the ones the page already knows
export function adopt(snap) {
  for (const [name, t] of Object.entries(tl)) if (!current(name, t, snap) && !carry(name, t, snap)) discard(name, snap);
  if (!snap.epoch) return;  // old server: the feeds are already in the snapshot
  snap.timelines = {};
  // a feed carried over from an earlier run (carry) is drawn as it was until its whole feed comes
  for (const [name, t] of Object.entries(tl)) if (t.epoch === snap.epoch || (t.epoch && t.items.length)) snap.timelines[name] = t.items;
}

// in an open session that is being read above the bottom, old rows are not dropped: every row dropped from the top
// shortened everything above the reading position and the text jumped. The cap is LIMIT × 4; once the reader is
// back at the bottom, the next revision trims to LIMIT
function merge(items, fresh, name) {
  const at = new Map(items.map((it, i) => [it.k, i]));
  for (const it of fresh) {
    if (at.has(it.k)) items[at.get(it.k)] = it;
    // a row above the first one held changed (a step ended there): put on top, it would hide what lies between them
    else if (items.length && it.k < items[0].k) continue;
    else { at.set(it.k, items.length); items.push(it); }
  }
  items.sort((a, b) => a.k - b.k);
  const keep = S.reading?.(name) ? LIMIT * 4 : LIMIT;
  if (items.length > keep) S.trimmed?.(name);
  return items.slice(-keep);
}

// a whole feed of this run in place of a feed carried over from an earlier one (carry): the rows the page held above the
// new first row stay while the feed is read above its bottom (the same cap as merge), numbered below the new rows — row
// numbers are each run's own and merge() orders by them. Otherwise a reader far up in a long chat lost the rows under
// the finger when the new run's feed came with only its last rows
function whole(t, items, name) {
  const fresh = items.slice(-LIMIT), first = fresh.length ? fresh[0].seq : Infinity;
  const cap = (S.reading?.(name) ? LIMIT * 4 : LIMIT) - fresh.length;
  const before = t.epoch && t.epoch !== S.snap.epoch && cap > 0 ? t.items.filter((it) => it.seq < first).slice(-cap) : [];
  // between the new first row's number and the one before it: never the number of a row of this run
  const low = fresh.length ? fresh[0].k : 0;
  return before.map((it, i) => ({ ...it, k: low - 1 + (i + 1) / (before.length + 1) })).concat(fresh);
}

// bring the feed of `name` to the revision from the snapshot; one fetch per session at a time, revisions that arrive
// during it wait for the next one.
// ahead — the chat is not open, it may be in a moment (chatopen.js): the feed is taken without counting as looked at, nothing
// is redrawn for it, and a failure is not kept: the opening asks anew at once. If the chat is open by the answer, it is an
// ordinary fetch
export async function sync(name, ahead = false) {
  // a first screen kept on the phone (appcache.js) names an earlier run: the feed is asked with the live snapshot
  if (!S.snap || S.fromCache || !name || name.startsWith(":") || oldServer()) return;
  const key = identity(S.snap, name);
  if (tl[name] && !current(name, tl[name]) && !carry(name, tl[name], S.snap)) discard(name);
  if (!key) return;
  const want = (S.snap.timeline_rev || {})[name] || 0;
  const t = tl[name] || (tl[name] = { key, epoch: null, rev: 0, items: [], used: 0, ahead });
  if (!ahead) t.ahead = false;
  if (!ahead || t.ahead) t.used = performance.now();
  evict(name);
  if (t.epoch === S.snap.epoch && t.rev >= want) return;
  if (t.busy) { t.again ||= !ahead; return; }
  if (paused(t)) return;   // the pause timer, retryFailed and a press end it
  clearTimeout(t.timer);
  t.timer = null;
  t.busy = true;
  t.press = false;
  let later = false;
  const epoch = S.snap.epoch, controller = new AbortController();
  const valid = () => tl[name] === t && current(name, t), unasked = () => ahead && !shown(name);
  let rejectRead;
  const cancelled = new Promise((_, reject) => { rejectRead = reject; });
  t.cancel = () => { controller.abort(); rejectRead(new Error("Timeline read cancelled")); };
  // the deadline covers the whole reply, body read included: a hung connection can't hold the fetch forever (abort may not fire)
  const timeout = setTimeout(t.cancel, 15000);
  try {
    const since = t.epoch === epoch ? t.rev : 0;
    const q = new URLSearchParams({ session: name, since: String(since), epoch: t.epoch || "" });
    const r = await Promise.race([(async () => {
      const res = await fetch(`/api/timeline?${q}`, { signal: controller.signal });
      later = res.status === 503;
      if (!res.ok) throw new Error(String(res.status));
      return res.json();
    })(), cancelled]);
    if (!valid()) return;
    if (controller.signal.aborted) throw new Error("Timeline read cancelled");   // the deadline hit together with the reply
    if (r.epoch !== epoch || !Number.isFinite(r.rev) || r.rev < Math.max(since, want) || !Array.isArray(r.items) ||
        // only rows of this run are added to: a feed with none yet, or carried over from an earlier run, takes a whole one
        typeof r.full !== "boolean" || t.epoch !== epoch && !r.full ||
        r.items.some((it) => !it || !Number.isFinite(it.k) || typeof it.kind !== "string")) {
      throw new Error("Invalid timeline generation");
    }
    keepMsgs(r.messages);   // its rows' delivery records: the snapshot carries only the newest delivered
    const outrun = r.full && t.epoch === epoch && t.items.length > 0;   // more new rows than the server keeps: core/snapcut.outrun
    t.items = r.full ? whole(t, r.items, name) : merge(t.items, r.items, name);
    t.older = r.older;   // whether anything exists before what was served — if not, no "Show earlier" is drawn
    t.epoch = r.epoch;
    t.rev = r.rev;
    feedSkeletonDone(name, true);   // the feed is here, in view or not: its next wait counts its 300 ms anew
    t.error = false;
    t.fails = 0;
    t.nextAt = 0;
    (S.snap.timelines ||= {})[name] = t.items;
    if (outrun) S.trimmed?.(name, true);   // the earlier rows loaded over the old feed no longer join up (after the new one is in: a search goes on from its top)
  } catch {
    // network, server failure, deadline hit or a reply for the wrong feed — retry after the Fibonacci pause (backoff.js),
    // or at once when the connection is back or the status is pressed, not in a loop: the earlier retry after 300 ms
    // hammered the server endlessly while the feed hung on "Loading feed…". t.again is left alone: a press in the
    // middle of this fetch is one more fetch
    if (valid() && !unasked()) {
      t.error = true;
      if ((t.later = later)) t.fails = 0;   // asked again at an even pace: a pause that grew would outlast the read
      if (t.epoch !== epoch) failedOnce(t, () => { if (valid() && shown(name)) sync(name); });
    }
  } finally {
    clearTimeout(timeout);
    t.cancel = null;
    t.busy = false;
    // what came during the fetch: a press goes in 300 ms, a hub event waits out the pause of a feed that did not load
    if (valid() && t.again) {
      t.again = false;
      if (!paused(t)) {
        clearTimeout(t.timer);
        t.timer = setTimeout(() => { t.timer = null; if (valid()) sync(name); }, 300);
      }
    }
  }
  if (valid() && !unasked()) renderSoon();
}
