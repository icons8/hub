// Everything on the page a person can press, by the words on it: tabs, buttons, switches, lists of choices, the items of the
// menus (closed ones too). No list of allowed buttons: what a press may not do is decided by what it does. While a press by
// voice is under way, the page's writes to the hub go through only if they are on the short list of the reversible ones
// below; any other — an answer to a card, deleting, stopping a session, an install, a right, a secret, a message — is not
// sent, and the person is told that the press is theirs. A new button of the page or of a plugin is covered from its first day.
import { menus } from "/static/js/menu.js";
import { S } from "/static/js/state.js";

export const GUARD = 2500;   // ms after a press in which what it started may still write
// the writes a press by voice may cause: what the page tells about itself, and what is taken back by the same control
const HARMLESS = new Set(["/api/seen", "/api/hold", "/api/dive/start", "/api/dive/sound", "/api/dive/ask", "/api/dive/tool", "/api/dive/drop", "/api/dive/stop", "/api/dive/log", "/api/dive/trace", "/api/dive/read", "/api/send/receipt", "/api/paths"]);   // the last one only asks which of the paths in a message exist
const OPEN_ONES = new Set(["/api/session/model", "/api/session/effort"]);   // of the session on the screen
const SETTINGS = new Set(["language", "timezone", "sidebar.roles"]);

export function mayWrite(path, body, open = S.cur?.name) {
  let b = {};
  try { b = JSON.parse(body || "{}") || {}; } catch { return false; }
  if (path === "/api/send") return b.spoken === "sent";   // the sending by voice (send.js) has its own rules, here and in the core
  if (path === "/api/answer") return b.spoken === "voice";   // so has an answer to a card (reply.js); a card's own button pressed by voice does not say so
  return HARMLESS.has(path) || (path === "/api/setup/run" && b.step === "doctor") ||   // the check that "About" starts by itself
    (OPEN_ONES.has(path) && !!open && b.session === open) || (path === "/api/settings/set" && SETTINGS.has(b.key));
}

// --- the guard: one at a time, over every way a page sends something
let until = 0, blocked = false, real = null, inside = false;
const guarded = () => inside || performance.now() < until;
// a press, and whatever it puts off by a timer ("Remove" goes out six seconds later): the timer's own work is under the guard too
function under(run) {
  const was = inside, later = window.setTimeout;
  inside = true;
  window.setTimeout = (fn, ms, ...rest) => later(typeof fn === "function" ? () => under(() => fn(...rest)) : fn, ms);
  try { return run(); } finally { inside = was; window.setTimeout = later; }
}
function guard() {
  until = performance.now() + GUARD; blocked = false;
  if (real) return;
  real = { fetch: window.fetch, open: XMLHttpRequest.prototype.open, beacon: navigator.sendBeacon, win: window.open };
  const refuse = () => { blocked = true; };
  window.fetch = function (input, init = {}) {
    const method = String(init?.method || input?.method || "GET").toUpperCase(), url = new URL(input?.url || input, location.href);
    if (!guarded() || ["GET", "HEAD"].includes(method) || (url.origin === location.origin && typeof init?.body === "string" && mayWrite(url.pathname, init.body))) return real.fetch.apply(window, arguments);
    refuse();
    return Promise.resolve(new Response(JSON.stringify({ error: guard.words }), { status: 403, headers: { "Content-Type": "application/json" } }));
  };
  XMLHttpRequest.prototype.open = function (method) {
    if (guarded() && !["GET", "HEAD"].includes(String(method).toUpperCase())) { refuse(); throw new DOMException("not by voice", "NotAllowedError"); }
    return real.open.apply(this, arguments);
  };
  navigator.sendBeacon = function (url) { if (guarded()) { refuse(); return false; } return real.beacon.apply(navigator, arguments); };
  window.open = function () { if (guarded()) { refuse(); return null; } return real.win.apply(window, arguments); };
}
// a change made by voice in some other way than a press: what it writes goes by the same list
export function guardedly(run, words = "") { guard.words = words; guard(); return under(run); }
export const refusedNow = () => blocked;   // the write that the last such change has caused was not let through
export const release = () => { until = 0; };   // the person's own hand: what it starts is theirs

// --- what there is to press
const PRESS = 'button, a[href], summary, select, input[type="checkbox"], input[type="radio"], [role="tab"], [role="switch"], [role="menuitem"], [role="radio"]';
// not by voice whatever it does: the voice's own plate, the list's rows (they are sessions), a card's answers, the field's
// send, a form's own button, a dialog's "yes" and the secrets
const NEVER = '.dive, .strip-row[data-k="queue"], #list, .ask-card, form.composer .send, #confirm-ok, .danger, .sec-dlg, [data-secret], [aria-hidden="true"], [inert]';
const THEIRS = ".ask-card, form.composer .send, #confirm-ok, .danger, .sec-dlg, [data-secret]";
const short = (s) => (s || "").replace(/\s+/g, " ").trim();
// the caption proper: the first words of the control, without the hint and the counter that stand after them
function first(node) {
  const walk = document.createTreeWalker(node, NodeFilter.SHOW_TEXT);
  for (let n = walk.nextNode(); n; n = walk.nextNode()) if (/\p{L}/u.test(n.data) && !n.parentElement.closest("option, .sr")) return short(n.data);
  return "";
}
const head = (s) => short(short(s).split(/[,:;(\u2014\u2013]/)[0]);
function namesOf(node) {
  const label = node.matches("input, select") ? node.closest("label") : null;
  const all = [first(label || node), node.matches("select") ? "" : head(node.getAttribute("aria-label")), head(node.title)];
  if (node.matches("input, select") && node.getAttribute("aria-label")) all.unshift(short(node.getAttribute("aria-label")));
  return [...new Set(all.filter((x) => x && x.length <= 60))];
}
const link = (a) => { const u = new URL(a.href, location.href); return !a.download && !a.target && u.origin === location.origin && u.pathname === location.pathname; };
function usable(node) {
  if (node.disabled || node.getAttribute("aria-disabled") === "true" || node.closest(NEVER) || node.matches(".live-nav")) return false;
  if (node.matches("a") && !link(node)) return false;
  if (node.type === "submit" && node.form && node.form.method !== "dialog") return false;
  return node.getClientRects().length > 0 || !!node.closest("#nav-extra") || (node.matches("input") && !!node.closest("label")?.getClientRects().length);
}
// on, off, or null — it has no such state: a button to press
const MARKS = ["aria-checked", "aria-pressed", "aria-selected", "aria-expanded"];
const markOf = (node) => MARKS.find((a) => node.hasAttribute(a));
export function stateOf(c) {
  if (c.item) return c.item.checked === undefined ? null : !!c.item.checked;
  const n = c.node, mark = markOf(n);
  return n.matches("input") ? n.checked : n.matches("summary") ? n.parentElement.open : mark ? n.getAttribute(mark) === "true" : null;
}
const inView = (node) => { const r = node.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight; };

// → [{ id, names, title, node, … }]; of several with one name (a "Copy" under every message) — the last one in sight
export function controls(root = document) {
  const by = new Map(), put = (names, more) => {
    if (!names.length) return;
    const key = names[0].toLowerCase(), was = by.get(key);
    if (was && !(more.node && inView(more.node))) return;
    by.set(key, { names, title: names[0], ...more });
  };
  const top = [...root.querySelectorAll("dialog[open]")].at(-1) || root;   // under an open dialog nothing is within reach
  for (const node of top.querySelectorAll(PRESS)) {
    if (!usable(node)) continue;
    const names = namesOf(node);
    if (!node.matches("select")) { put(names, { node }); continue; }
    for (const o of node.options.length <= 40 ? node.options : []) if (short(o.textContent)) put(names.slice(0, 1).map((n) => `${n} ${short(o.textContent)}`).concat(names.length ? [] : [short(o.textContent)]), { node, option: o.value });
  }
  if (top === root) for (const btn of root.querySelectorAll('.menu-btn[data-key][aria-expanded="false"]')) {
    if (!btn.getClientRects().length || btn.closest(NEVER)) continue;
    for (const it of menus.get(btn.dataset.key) || []) {
      if (!it.label || !it.onClick || it.disabled) continue;
      put([short(it.label)], { node: btn, item: it });
      for (const s of it.sub?.items || []) if (s.label && s.onClick && !s.disabled) put([`${short(it.label)} ${short(s.label)}`], { node: btn, item: s });
    }
  }
  return [...by].map(([key, c]) => ({ id: numberOf(key), ...c }));
}
// a caption keeps its number while the page lives: an answer of the model about it may come after the page has been redrawn
const numbers = new Map();
function numberOf(key) {
  if (!numbers.has(key)) numbers.set(key, `c${numbers.size + 1}`);
  return numbers.get(key);
}
// a control the person asks for that is never pressed by voice: shown to them, for their own press
export const theirs = () => [...document.querySelectorAll(PRESS)].filter((n) => n.closest(THEIRS) && !n.closest(".dive") && n.getClientRects().length)
  .map((node, i) => ({ id: `t${i + 1}`, names: namesOf(node), node })).filter((c) => c.names.length);

// the press as a step of the runner; want — true or false for a switch, null — a plain press. `refused` — what it does is not
// for the voice
// the only control of this caption; one of several ("Copy" under every message) is not known again once it is gone
export function alone(id) {
  const c = controls().find((x) => x.id === id);
  const all = c && [...document.querySelectorAll(PRESS)].filter((n) => usable(n) && namesOf(n)[0]?.toLowerCase() === c.title.toLowerCase());
  return c && (c.item || all.length === 1) ? { node: c.node, item: c.item } : null;
}
// again() finds the same control when the page has drawn it anew meanwhile
export function press(c, want, words, again = () => null) {
  const from = location.hash;
  let was, before, other;
  function read() {
    was = stateOf(c); before = c.node.matches("select") ? c.node.value : null;
    // one of a choice (tabs, "Brief | Detailed"): the one chosen before it, to go back to
    const mark = !c.item && ["aria-pressed", "aria-selected", "aria-checked"].find((a) => c.node.hasAttribute(a));
    other = (mark && [...c.node.parentElement.children].find((n) => n !== c.node && n.matches(PRESS) && n.getAttribute(mark) === "true")) || null;
  }
  function here() {
    if (c.node.isConnected) return true;
    const now = again();
    if (!now) return false;
    Object.assign(c, now); read();
    return true;
  }
  read();
  let ran = false, at = from;
  const act = () => {
    guard.words = words;
    guard();
    under(() => {
      if (c.item) c.item.onClick();
      else if (c.option !== undefined) { c.node.value = c.option; c.node.dispatchEvent(new Event("change", { bubbles: true })); }
      else c.node.click();
    });
  };
  const step = { id: "press", name: c.title, target: () => (c.node.getClientRects().length ? c.node : null), guard: here,
    async run() {
      if (typeof want !== "boolean" || was === null || want !== was) act();
      ran = true;
      for (let i = 0; i < 15 && !blocked; i++) await new Promise((r) => setTimeout(r, 20));
      at = location.hash;
      // it asks the person first: that answer is theirs
      step.refused = blocked || !!document.querySelector("#confirm-dlg[open]");
    },
    check: () => ran && !step.refused,
    undo() {
      if (location.hash !== at) return "kept";   // gone somewhere else since: that is the person's own move
      if (at !== from) { location.hash = from || "#/"; return "undone"; }
      guard();
      if (before !== null) { c.node.value = before; c.node.dispatchEvent(new Event("change", { bubbles: true })); return "undone"; }
      const back = other?.isConnected ? other : c.node.isConnected && !c.item && was !== null && stateOf(c) !== was ? c.node : null;
      if (back) under(() => back.click());
      return back ? "undone" : "cannot";
    } };
  return step;
}
