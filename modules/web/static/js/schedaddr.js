// The address of the schedule: #/schedule[/<session>][?view=day|week|month&date=YYYY-MM-DD]. Without a view it is the list, so
// every way in from the menu opens the list. A new view, a day and a session are new entries of the history; a step back or
// forth in the calendar replaces its entry. An entry remembers where its page stood and what had the focus: "back" returns both.
import { S } from "./state.js";
import { dayOk } from "./caldays.js";

export const VIEWS = ["list", "day", "week", "month"];
const phone = matchMedia("(max-width: 760px)");
export const onPhone = () => phone.matches;
export const onWidth = (fn) => phone.addEventListener("change", fn);

const part = (x) => { try { return decodeURIComponent(x); } catch { return x; } };   // a broken escape in a pasted link
// {session, view, date} of an address of the schedule, or null; a session name never contains ":" or "?"
export function scheduleAt(hash) {
  const m = /^#\/schedule(?:\/([^?]+))?(?:\?(.*))?$/.exec(hash);
  if (!m) return null;
  const q = new URLSearchParams(m[2] || ""), view = q.get("view"), date = q.get("date");
  return { session: m[1] ? part(m[1]) : null, view: VIEWS.includes(view) ? view : "list", date: dayOk(date) ? date : null };
}
const at = () => S.schedAt || { session: null, view: "list", date: null };
export const viewNow = () => (at().view === "week" && phone.matches ? "day" : at().view);   // seven columns do not fit a phone
export function scheduleHash(to = {}) {
  const { session, view, date } = { ...at(), session: S.scheduleFor, ...to };
  const q = [view !== "list" || date ? `view=${view}` : "", date ? `date=${date}` : ""].filter(Boolean).join("&");
  return "#/schedule" + (session ? "/" + encodeURIComponent(session) : "") + (q ? "?" + q : "");
}

const feed = () => document.querySelector("main > .feed");
let want = null;   // what the next draw does once it has something to show: {top, focus, reveal}
export const wanted = () => want;
for (const kind of ["pointerdown", "keydown", "wheel"]) addEventListener(kind, () => { want = null; }, { capture: true, passive: true });   // the person has moved on

export function remember() {
  history.replaceState({ ...(history.state || {}), sched: { top: feed()?.scrollTop || 0, focus: document.activeElement?.dataset?.focus || "" } }, "");
}
export function goTo(to, then = null) {
  const hash = scheduleHash(to);
  if (hash === location.hash) return false;
  remember();
  want = then;
  location.hash = hash;
  return true;
}
// a step in the calendar: the same entry of the history. The page hears it as any other change of the address
export function turnTo(to) {
  const was = location.href, hash = scheduleHash(to);
  if (hash === location.hash) return;
  const { sched, ...state } = history.state || {};
  turned = true;
  history.replaceState(state, "", hash);
  dispatchEvent(new HashChangeEvent("hashchange", { oldURL: was, newURL: location.href }));
}

// what changed since the last draw: "" — nothing, "session" — whose jobs, "turn" — a step in the calendar, "place" — a view or a
// day, "enter" — the page came here from another one
let drawn = null, drawnAt = null, turned = false, visits = 0;
export const visit = () => visits;   // how many times the schedule was entered, its list included
export function moved() {
  const now = S.schedAt, was = document.querySelector("main")?.dataset.for === ":schedule" ? drawn : null, turn = turned;
  turned = false;
  if (was && now === drawnAt) return "";
  drawn = now ? { ...now, view: viewNow() } : null;
  drawnAt = now;
  const back = history.state?.sched;
  if (back && !want) want = { top: back.top, focus: back.focus };
  if (was && turn) return "turn";
  if (!was) { visits++; return "enter"; }
  return now && was.view === drawn.view && was.date === now.date ? "session" : "place";
}

const byFocus = (key) => (key ? [...document.querySelectorAll("main [data-focus]")].find((x) => x.dataset.focus === key && !x.hidden) : null);
export const focusOn = (key) => { const n = byFocus(key); if (n && n !== document.activeElement) n.focus({ preventScroll: true }); return n; };
// after the page has put the view in: its place and its focus. ready — the view has its rows; until then the wish stays
export function settle(change, ready) {
  queueMicrotask(() => {
    const f = feed();
    if (!f || S.selected !== ":schedule") return;
    if ((change === "place" || change === "enter") && want?.top == null) f.scrollTop = 0;
    if (!want) return;
    if (want.top != null) f.scrollTop = want.top;
    const n = want.focus === ":first" ? f.querySelector(".job summary") : byFocus(want.focus);
    if (n) { n.focus({ preventScroll: true }); if (want.reveal) (n.closest(".job") || n).scrollIntoView({ block: "nearest" }); }
    if (ready) want = null;
  });
}
