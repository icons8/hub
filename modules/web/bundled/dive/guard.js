// While the voice does something on the page, what that writes to the hub is looked at (rights.js): most of it goes at once; what
// cannot be taken back is kept here, not sent, until it has stood on the plate (held.js), and then goes as it was, or the page
// is told that it was not wanted. Another site is opened only by the person's own hand: a browser lets nobody else. One guard
// at a time, over every way a page sends something.
import { weigh } from "./rights.js";

export const GUARD = 2500;   // ms after a deed in which what it started is still the voice's
// the last deed: its writes that have no answer yet; one of them was refused by the hub, and in what words; about - what was
// pressed (held.js); kept - its writes that wait; off - they were kept back; free - they have stood on the plate: what the deed writes after them goes too
const fresh = (about = null) => ({ flying: 0, wrote: 0, lost: false, why: "", about, kept: [], free: false });
let deed = fresh(), until = 0, tail = 0, tailOf = null, blocked = "", real = null, inside = null, words = "", keeper = null;
const guarded = () => (inside ? !inside.free : performance.now() < Math.max(until, tail));
// (what a page writes after a refusal is of the press that was refused, whatever has been pressed since: drop)
const mineNow = () => inside || (performance.now() < tail ? tailOf : deed);

// a deed, and whatever it puts off by a timer ("Remove" goes out six seconds later): the timer's own work is under the guard too
function under(run, mine) {
  const was = inside, later = window.setTimeout;
  inside = mine;
  window.setTimeout = (fn, ms, ...rest) => later(typeof fn === "function" ? () => under(() => fn(...rest), mine) : fn, ms);
  try { return run(); } finally { inside = was; window.setTimeout = later; }
}
const reads = (method) => ["GET", "HEAD"].includes(String(method || "GET").toUpperCase());
// "" - it may go now, "wait" - on the plate first; another site and an answer to a card do not go by a press of the voice. What
// the page asks about before it does it (about.sure, deeds.js passage) waits whatever it is: the asking was gone through
function why(method, address, body) {
  if (!guarded() || reads(method)) return "";
  const url = new URL(address, location.href);
  if (url.origin !== location.origin) return "outside";
  const kind = weigh(url.pathname, body), sure = mineNow().about?.sure && !byPage(url.pathname, body) && !HOUSE.test(url.pathname) && !(SAID.test(url.pathname) && !kind);
  return String(method).toUpperCase() === "DELETE" || sure ? "wait" : kind;
}
// what the hub answers to a write of the deed: a value it does not take is no deed done. What the page does after the answer
// (a look at the rights first, then the install) is the deed's as well: the guard stands its time anew
const OWN = /^\/(?!api\/)|^\/api\/(?:seen|hold|paths|dive|bus\/job|tools\/link|mcp\/link|accounts\/probe|setup\/run)\b/;   // what the page asks and writes by itself
const SAID = /^\/api\/(?:send|answer)$/;   // what the person said has stood on the plate itself: of no press
const HOUSE = /^\/api\/(?:layout|voice\/(?:draft|raw|failed)|push\/register|upload|errand|react|feed\/post|send\/receipt)\b/;   // ... in its own time, whatever was pressed before
const ASKS = /"op":\s*"(?:people|view|preview|history)"/;
const byPage = (path, body) => OWN.test(path) || (typeof body === "string" && ASKS.test(body));
function watched(answer, method, address, body) {
  if (!guarded() || reads(method) || byPage(new URL(address, location.href).pathname, body)) return answer;
  const mine = mineNow();
  mine.flying += 1; mine.wrote += 1;
  const over = (bad) => { mine.flying -= 1; mine.lost ||= bad; if (mine === deed && until) until = Math.max(until, performance.now() + GUARD); };
  answer.then(async (r) => {
    if (!r.ok) mine.why ||= String((await r.clone().json().catch(() => null))?.error || "").slice(0, 200);
    over(!r.ok);
  }, () => over(true));
  return answer;
}
const refuse = (kind) => { blocked ||= kind; };
// go() - sends it as it was, → the hub's answer; drop() - the page is told that it did not go
function keep(method, address, body, go, drop) {
  const mine = mineNow(), url = new URL(address, location.href), one = { path: url.pathname, asked: `${method} ${url.pathname}${url.search}`, body: typeof body === "string" ? body : "", go,
    // the page is told, and what it does then ("the next one of them") is of this deed still: kept back with it (deed.off)
    drop() { tail = performance.now() + GUARD; tailOf = mine; drop(); } };
  mine.kept.push(one);
  if (keeper) keeper(mine, one); else one.drop();
}
const no = () => new Response(JSON.stringify({ error: words }), { status: 403, headers: { "Content-Type": "application/json" } });
function guard() {
  until = performance.now() + GUARD;
  if (real) return;
  real = { fetch: window.fetch, open: XMLHttpRequest.prototype.open, send: XMLHttpRequest.prototype.send, beacon: navigator.sendBeacon, win: window.open };
  const asked = new WeakMap();
  window.fetch = function (input, init = {}) {
    // a request built beforehand carries its body where it cannot be looked at
    const args = arguments, method = init?.method || input?.method, address = input?.url || input, body = init?.body === undefined && input?.url ? null : init?.body, kind = why(method, address, body);
    if (!kind) return watched(real.fetch.apply(window, args), method, address, init?.body);
    if (kind === "wait") return new Promise((ok, bad) => { keep(method, address, body, () => { const r = real.fetch.apply(window, args); r.then(ok, bad); return r; }, () => ok(no())); });
    refuse(kind);
    return Promise.resolve(no());
  };
  XMLHttpRequest.prototype.open = function (method, address) { asked.set(this, [method, address]); return real.open.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function (body) {
    const [method, address] = asked.get(this) || ["POST", location.href], kind = why(method, address, body);
    if (!kind) return real.send.apply(this, arguments);
    if (kind === "wait") {
      return keep(method, address, body, () => new Promise((ok) => { this.addEventListener("loadend", () => ok(new Response(null, { status: this.status || 503 }))); real.send.call(this, body); }), () => { this.dispatchEvent(new ProgressEvent("error")); this.dispatchEvent(new ProgressEvent("loadend")); });
    }
    refuse(kind); throw new DOMException("not by voice", "NotAllowedError");
  };
  navigator.sendBeacon = function (url, body) {
    const kind = why("POST", url, body);
    if (kind === "wait") { keep("POST", url, body, async () => new Response(null, { status: real.beacon.call(navigator, url, body) ? 200 : 503 }), () => {}); return true; }
    if (kind) { refuse(kind); return false; }
    return real.beacon.apply(navigator, arguments);
  };
  window.open = function () { if (guarded()) { refuse("outside"); return null; } return real.win.apply(window, arguments); };
}
// a link or a form that nobody on the page has taken would lead the page away, and the voice with it: it stays
function kept(e) {
  if (e.defaultPrevented) return;
  const a = e.type === "click" ? e.target.closest?.("a[href]") : null;
  if (e.type === "click" && !a) return;
  if (a && !a.download && !(a.target && a.target !== "_self")) { const u = new URL(a.href, location.href); if (u.origin === location.origin && u.pathname === location.pathname) return; }
  if (e.type === "submit" && e.target.method === "dialog") return;
  e.preventDefault(); refuse("outside");
}
// what the voice does on the page goes through here; say - what the page is told of a write that did not go
export function guardedly(run, say = "") {
  words = say || words; guard();
  addEventListener("click", kept); addEventListener("submit", kept);
  try { return under(run, deed); } finally { removeEventListener("click", kept); removeEventListener("submit", kept); }
}
// what has stood on the plate and is asked of the core by the voice itself (asks.js): this request alone goes, the guard over a press
// that goes on meanwhile stays
export function freely(run) { const was = inside; inside = { free: true }; try { return run(); } finally { inside = was; } }
export const refusedNow = () => blocked;   // why the last deed was not let through: "outside", "words"; "" - it was
// a deed begins: what became of the one before is no concern of it
export function begin(about = null) { deed = fresh(about); blocked = ""; tail = 0; return deed; }
export const waits = () => deed.flying > 0;
export const failed = () => deed.lost;
export const reason = () => deed.why;
export const wrote = () => deed.wrote > 0;
export const held = () => deed.kept.length > 0;   // something of it stands on the plate, or has
export const keptBy = (fn) => { keeper = fn; };   // (deed, write) - who puts it on the plate
export function allow(mine) { mine.free = true; if (mine === deed) until = 0; }   // it has stood there: the rest of the deed goes with it
// the person's own hand: what it starts is theirs. byHand false - the voice is turned off: what was kept back just now stays so
export function release(byHand = true) { until = 0; if (byHand) tail = 0; }
