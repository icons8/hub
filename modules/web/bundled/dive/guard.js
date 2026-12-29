// While the voice does something on the page, what that writes to the hub is looked at (rights.js): the dangerous is not sent,
// and the person is told that the press is theirs. One guard at a time, over every way a page sends something.
import { danger } from "./rights.js";

export const GUARD = 2500;   // ms after a deed in which what it started is still the voice's
let deed = { flying: 0, lost: false };   // the last deed: its writes that have no answer yet; one of them was refused by the hub
let until = 0, blocked = "", real = null, inside = false, words = "";
const guarded = () => inside || performance.now() < until;

// a deed, and whatever it puts off by a timer ("Remove" goes out six seconds later): the timer's own work is under the guard too
function under(run) {
  const was = inside, later = window.setTimeout;
  inside = true;
  window.setTimeout = (fn, ms, ...rest) => later(typeof fn === "function" ? () => under(() => fn(...rest)) : fn, ms);
  try { return run(); } finally { inside = was; window.setTimeout = later; }
}
const reads = (method) => ["GET", "HEAD"].includes(String(method || "GET").toUpperCase());
// "" - it may go; another method than a plain write, another site and what is not known to be harmless do not
function why(method, address, body) {
  if (!guarded() || reads(method)) return "";
  const url = new URL(address, location.href);
  return url.origin !== location.origin ? "outside" : String(method).toUpperCase() === "DELETE" ? "delete" : danger(url.pathname, body);
}
// what the hub answers to a write of the deed: a value it does not take is no deed done
const OWN = /^\/(?!api\/)|^\/api\/(?:seen|hold|paths|dive|bus\/job|tools\/link|mcp\/link|accounts\/probe|setup\/run)\b/;   // what the page asks and writes by itself
const ASKS = /"op":\s*"(?:people|view|preview|history)"/;
function watched(answer, method, address, body) {
  if (!guarded() || reads(method) || OWN.test(new URL(address, location.href).pathname) || (typeof body === "string" && ASKS.test(body))) return answer;
  const mine = deed;
  mine.flying += 1;
  const over = (bad) => { mine.flying -= 1; mine.lost ||= bad; };
  answer.then((r) => over(!r.ok), () => over(true));
  return answer;
}
const refuse = (kind) => { blocked ||= kind; };
function guard() {
  until = performance.now() + GUARD;
  if (real) return;
  real = { fetch: window.fetch, open: XMLHttpRequest.prototype.open, send: XMLHttpRequest.prototype.send, beacon: navigator.sendBeacon, win: window.open };
  const asked = new WeakMap();
  window.fetch = function (input, init = {}) {
    // a request built beforehand carries its body where it cannot be looked at
    const kind = why(init?.method || input?.method, input?.url || input, init?.body === undefined && input?.url ? null : init?.body);
    if (!kind) return watched(real.fetch.apply(window, arguments), init?.method || input?.method, input?.url || input, init?.body);
    refuse(kind);
    return Promise.resolve(new Response(JSON.stringify({ error: words }), { status: 403, headers: { "Content-Type": "application/json" } }));
  };
  XMLHttpRequest.prototype.open = function (method, address) { asked.set(this, [method, address]); return real.open.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function (body) {
    const kind = why(...(asked.get(this) || ["POST", location.href]), body);
    if (kind) { refuse(kind); throw new DOMException("not by voice", "NotAllowedError"); }
    return real.send.apply(this, arguments);
  };
  navigator.sendBeacon = function (url, body) { const kind = why("POST", url, body); if (kind) { refuse(kind); return false; } return real.beacon.apply(navigator, arguments); };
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
// what the voice does on the page goes through here; say - what a refused write answers
export function guardedly(run, say = "") {
  words = say || words; guard();
  addEventListener("click", kept); addEventListener("submit", kept);
  try { return under(run); } finally { removeEventListener("click", kept); removeEventListener("submit", kept); }
}
export const refusedNow = () => blocked;   // why the write that the last deed has caused was not let through, "" - it was
// a deed begins: what became of the one before is no concern of it
export function begin() { deed = { flying: 0, lost: false }; blocked = ""; }
export const waits = () => deed.flying > 0;
export const failed = () => deed.lost;
export const release = () => { until = 0; };   // the person's own hand: what it starts is theirs
