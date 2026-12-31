// The screens of the page by address. main.js opens what the address names, and the walk over every screen
// (tests/test_page_steady.py) takes its list from the same table: a screen says here both how its address is read and where
// to find it (tour), so a new one is walked from its first day.
//   at(hash) — what S.selected becomes at this address, undefined when the address is another screen's (the first that takes it wins)
//   tour()   — its addresses on this hub now, one for each look of the screen worth walking
import { S } from "./state.js";
import { markOpen } from "./boards.js";
import { routeOf, settingsTabIds, viewIds } from "./ext.js";
import { scheduleAt, VIEWS } from "./schedaddr.js";
import { sectionNames } from "./settings.js";

const enc = encodeURIComponent, dec = decodeURIComponent;
const is = (address, name) => (hash) => (hash === address ? name : undefined);
const sessions = () => (S.snap?.sessions || []).map((s) => s.name);
// one session of each look: its kind, its state, whether it asks something
const looks = () => [...new Map((S.snap?.sessions || []).map((s) => [[s.kind, s.role, s.state, !!s.pending?.length].join(), s.name])).values()];

export const ROUTES = [
  // schedule: everything is #/schedule, one session's is #/schedule/<session>, the calendar's view and day follow (schedaddr.js)
  { name: "schedule", at: (hash) => {
    const sch = scheduleAt(hash);
    if (!sch) return undefined;
    S.schedAt = sch;
    S.scheduleFor = sch.session;
    return ":schedule";
  }, tour: () => VIEWS.map((v) => "#/schedule" + (v === "list" ? "" : "?view=" + v)) },
  { name: "kit", at: (hash) => {   // "Skills and MCP" of a session (kit.js)
    const m = hash.match(/^#\/kit\/(.+)$/);
    if (!m) return undefined;
    S.kitFor = dec(m[1]);
    return ":kit";
  }, tour: () => sessions().slice(0, 1).map((n) => "#/kit/" + enc(n)) },
  { name: "flow", at: is("#/flow", ":x:flow"), tour: () => [] },   // Flow is a preinstalled plugin (bundled/flow), the old address
  { name: "updates", at: is("#/updates", ":updates"), tour: () => ["#/updates"] },
  { name: "how", at: is("#/how", ":how"), tour: () => ["#/how"] },   // "How to work with Hub" (how.js)
  { name: "sessions", at: is("#/sessions", ":sessions"), tour: () => ["#/sessions"] },   // phone: the session list sits behind the "All sessions" button; on a wide screen — the hub feed
  // a plugin view; since 1.28 also with the item's params (#/x/<id>?k=v)
  { name: "view", at: (hash) => { const x = routeOf(hash); return x ? ":x:" + x.id : undefined; }, tour: () => viewIds().map((id) => "#/x/" + id) },
  // Settings, #/settings/<section> — one section; the phone's one screen inside it is #/settings/theme/text-size (settings.js)
  { name: "settings", at: (hash) => {
    const set = hash.match(/^#\/settings(?:\/(theme)\/text-size|\/([^/]+))?$/);
    if (!set) return undefined;
    // a broken escape in a pasted link opens Settings where they were, not a page that stops on a URIError
    if (set[1] || set[2]) { try { localStorage.setItem("hub.settingsTab", dec(set[1] || set[2])); } catch { /* keep the last section */ } }
    return ":settings";
  }, tour: () => ["#/settings", ...[...sectionNames().map((x) => x.id), ...settingsTabIds().map((id) => "x:" + id)].map((id) => "#/settings/" + enc(id))] },
  { name: "browsers", at: is("#/browsers", ":settings"), tour: () => [] },   // the old address of a part of Settings
  { name: "hub", at: (hash) => { const m = hash.match(/^#\/hub\/(.+)$/); return m ? ":hub:" + dec(m[1]) : undefined; },   // a linked hub: the owners' chat (hubs.js)
    tour: () => (S.snap?.bus?.contacts || []).slice(0, 1).map((c) => "#/hub/" + enc(c.name)) },
  // a session, with a card of it: #/s/<session>/q<id> — the page shows the card once the session is on it (landCard)
  { name: "session", at: (hash) => {
    const m = hash.match(/^#\/s\/(.+?)(?:\/(q\d+))?$/);
    if (!m) return undefined;
    if (m[2]) S.card = { name: dec(m[1]), id: m[2], busy: false };
    return dec(m[1]);
  }, tour: () => looks().map((n) => "#/s/" + enc(n)) },
  { name: "board", at: (hash) => {   // a direction board (hub direction board <slug>)
    const m = hash.match(/^#\/board\/(.+)$/);
    if (!m) return undefined;
    markOpen(dec(m[1]));
    return dec(m[1]);
  }, tour: () => (S.snap?.directions || []).filter((n) => sessions().includes(n)).slice(0, 1).map((n) => "#/board/" + enc(n)) },
];

export function readRoute(hash) {
  for (const r of ROUTES) { const at = r.at(hash); if (at !== undefined) return at; }
  return null;
}
