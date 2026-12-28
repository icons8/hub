// The plate of voice control: a sign (the wave, "stop"), the state in one line, a short word or "?" and a cross; it has one
// size, whatever it says, and one place (spot.js finds it). What is told to the person stands in the bubble by it. The hub's
// own pointer and the light on its target. It lies over the page and moves nothing there. One root in the browser's top
// layer, clicks pass through it everywhere but the plate and the bubble; while a modal window is open the root lives inside
// it: everything outside a modal window takes no presses.
import { icon } from "/static/js/dom.js";
import { lay, spot } from "./spot.js";
import { parts } from "./words.js";

const SVG = "http://www.w3.org/2000/svg";
const SETTLE = 160;                  // ms after the last change of the page before the plate looks for its place again
const GAP = 8, EDGE = 16;             // px between the plate and the bubble; between the bubble and the edge of the page
const ROOM = 200, LEAST = 64;         // px a side must have for a long answer; the least the bubble has anywhere
const HINTED = "hub.dive.hinted";    // the examples were shown at the first start; later they are behind "?"
const calm = matchMedia("(prefers-reduced-motion: reduce)");

function drawing(cls, box, marks) {
  const s = document.createElementNS(SVG, "svg");
  s.setAttribute("viewBox", box); s.setAttribute("class", cls); s.setAttribute("aria-hidden", "true");
  for (const [tag, at] of marks) {
    const n = document.createElementNS(SVG, tag);
    for (const [k, v] of Object.entries(at)) n.setAttribute(k, v);
    s.append(n);
  }
  return s;
}
const arrow = () => drawing("dive-pointer", "0 0 24 26", [["path", { d: "M3 2.5l18 10.5c.9.5.7 1.7-.3 1.9l-7 1.5-3.2 6.5c-.5.9-1.8.8-2-.3z" }]]);
const mute = () => drawing("dive-mic", "0 0 20 20", [["rect", { x: 7, y: 2, width: 6, height: 10.5, rx: 3, class: "fill" }],
  ["path", { d: "M4 9.5a6 6 0 0 0 12 0M10 15.5V18M3 3l14 14" }]]);

// doc — another window's document (the small window over other programs): the plate alone, as large as that window
export function createCloud({ el, t, onStop, onClose, onName, onRead = () => {}, doc = null }) {
  const root = el("div", "dive"), cloud = el("div", "dive-cloud"), state = el("span", "dive-state"), side = el("button", "dive-side");
  const note = el("div", "dive-note"), line = el("div", "dive-line"), shut = el("button", "dive-shut");
  const pointer = arrow(), light = el("div", "dive-light");
  const sign = el("button", "dive-sign"), first = el("span", "dive-first"), more = el("small", "dive-more");
  const help = el("button", "dive-help", "?"), close = el("button", "dive-off"), hint = el("p", "dive-hint", t("web.dive.hint"));
  if (!doc) root.popover = "manual";
  root.setAttribute("role", "region");
  root.setAttribute("aria-label", t("web.dive.strip"));
  line.setAttribute("role", "status");
  sign.type = help.type = close.type = side.type = shut.type = "button";
  for (const b of [close, shut]) b.append(icon("close"));
  for (const [b, name] of [[help, t("web.dive.help")], [close, t("web.dive.close")], [shut, t("web.cards.box_close")]]) { b.title = name; b.setAttribute("aria-label", name); }
  hint.hidden = side.hidden = note.hidden = true;
  line.append(first, more);
  // the small window shows one thing: the plate and the bubble are one there
  if (doc) { cloud.append(sign, line, close); root.append(light, pointer, cloud); } else {
    note.append(line, hint, shut); cloud.append(sign, state, side, help, close); root.append(light, pointer, cloud, note);
  }

  let view = null, pressed = false, fades = {}, over = false, last = "", at = null, up = null, page = "", settling = 0, frame = 0;
  const acting = () => !!view?.act;

  // what a press means is decided when it begins: the finger went down on a stop, the action ended under it — still a stop
  root.addEventListener("pointerdown", (e) => {
    pressed = cloud.contains(e.target) && acting() && !e.target.closest(".dive-off, .dive-side, .dive-press");
    if (pressed) { e.preventDefault(); onStop(); }
  });
  root.addEventListener("click", (e) => {
    if (pressed) { pressed = false; return; }
    const on = (cls) => e.target.closest(cls);
    if (on(".dive-off")) return onClose();
    if (on(".dive-shut")) return dismiss();
    if (e.detail === 0 && acting() && on(".dive-sign")) return onStop();   // the keyboard: no pointerdown came before
    if (on(".dive-help")) return examples(hint.hidden);
    const name = on(".dive-name")?.dataset.name;
    if (name) return onName(name);
    if (on(".dive-side")) return view.side?.press();
    if (on(".dive-press")) return view.note?.press?.();
    if (on(".dive-line")) line.toggleAttribute("data-open", !line.hasAttribute("data-open"));   // a cut text unfolds whole until the next press
  });
  for (const n of [cloud, note]) {
    n.addEventListener("pointerenter", () => { over = true; });
    n.addEventListener("pointerleave", () => { over = false; settle(); });
  }
  // the bubble is taken away by its own cross or Esc; the voice goes on
  function dismiss() {
    if (note.hidden) return false;
    if (!hint.hidden) examples(false); else { clearTimeout(fades.note); onRead("note"); }
    return true;
  }

  function examples(show) {
    hint.hidden = !show;
    help.setAttribute("aria-expanded", String(show));
    bubble();
  }
  function bubble() {
    const was = note.hidden;
    line.hidden = !doc && !view?.note;
    note.hidden = hint.hidden && line.hidden;
    if (note.hidden) up = null; else if (was) hang();
  }
  function put(node, text) {
    node.replaceChildren(...parts(text).map((p) => {
      if (typeof p === "string") return document.createTextNode(p);
      const b = el("button", "dive-name", p.name);
      b.type = "button"; b.dataset.name = p.name;
      return b;
    }));
    node.hidden = !text;
  }
  // a line has been read: the plate says again that it listens, the bubble goes. Not from under the mouse, not while the person
  // speaks: nothing changes before their eyes then but the state
  function away(what) {
    clearTimeout(fades[what]);
    if (over || (what === "note" && (view?.voice || note.contains(document.activeElement)))) { fades[what] = setTimeout(away, 1000, what); return; }
    if (what === "note") last = "";   // the same answer once more is a new one
    onRead(what);
  }

  const SIGNS = { wave: () => [0, 1, 2, 3].map(() => el("b")), dots: () => [0, 1, 2].map(() => el("i", "dive-dot")), stop: () => [el("i", "dive-stop")],
    ring: () => [el("i", "dive-stop"), el("i", "dive-ring")], mute: () => [mute()] };
  function draw(next) {
    const kind = next.mode === "off" ? "mute" : next.sign === "none" ? "dots" : next.sign;   // nothing to press, but it is at work
    if (sign.dataset.sign !== kind) { sign.dataset.sign = kind; sign.replaceChildren(...(SIGNS[kind] || SIGNS.wave)()); }
    sign.tabIndex = next.act ? 0 : -1;
    sign.setAttribute("aria-label", next.act ? t("web.dive.stop") : "");
    sign.toggleAttribute("aria-hidden", !next.act);
  }
  // next — plate.js face(): { text, sign, mode, act, side, note }
  function show(next) {
    const was = view;
    if (doc) next = { ...next, text: next.line || next.word, note: { ...next, line: next.line || next.word } };   // it is given the whole line (main.js view)
    view = next;
    root.dataset.mode = next.mode;
    root.dataset.sign = next.sign;
    cloud.toggleAttribute("data-act", !!next.act);
    draw(next);
    state.setAttribute("aria-live", ["listening", "thinking"].includes(next.mode) ? "off" : "polite");   // what is done is read out, not that it listens
    if (was?.text !== next.text) { put(state, next.text); state.title = parts(next.text).map((p) => p.name || p).join(""); clearTimeout(fades.state); fades.state = 0; }
    if (!next.act && next.mode === "answer") fades.state ||= setTimeout(away, 5000, "state");
    side.hidden = !next.side; help.hidden = !!next.side || !!next.act || next.mode === "off";
    if (next.side) side.textContent = next.side.label;
    // whom the words go to is seen whole: a long name does not fit on the plate
    told(next.note || (next.mode === "sending" && state.scrollWidth > state.clientWidth ? { line: next.text, more: "", stay: true, mode: "sending" } : null));
    if ((next.mode !== "listening" || next.note) && !hint.hidden) examples(false);
    if (!next.act) aim(null);
    settle(0);
  }
  function told(n) {
    const now = n ? [n.line, n.more, !!n.press, n.label].join("\n") : "";
    if (now && now === last) return;
    last = now; clearTimeout(fades.note);
    bubble();
    if (!n) return;
    line.dataset.mode = n.mode || "answer"; line.removeAttribute("data-open"); put(first, n.line); put(more, n.more || "");
    if (n.press) {   // the second line is a press, or it stands after that line
      const b = el("button", "dive-press", n.label || n.more);
      b.type = "button";
      b.toggleAttribute("data-apart", !!n.label && !!n.more);
      if (n.label) more.append(...(n.more ? [" ", b] : [b])); else more.replaceChildren(b);
      more.hidden = false;
    }
    hang();
    const size = n.line.length + (n.more || "").length;
    if (n.mode === "answer" && !n.stay) fades.note = setTimeout(away, n.long ? Math.min(60_000, Math.max(15_000, size * 150)) : Math.min(10_000, Math.max(5000, size * 90)), "note");   // long — an answer to read, perhaps after a look at the page
  }

  // the light on the target and the pointer over it; null — both gone. Resolves when the pointer has come
  function aim(target) {
    const r = target?.getBoundingClientRect();
    root.toggleAttribute("data-aim", !!r);
    if (!r) return Promise.resolve();
    Object.assign(light.style, { left: `${r.x}px`, top: `${r.y}px`, width: `${r.width}px`, height: `${r.height}px`,
      borderRadius: getComputedStyle(target).borderRadius });
    const from = sign.getBoundingClientRect(), to = `translate(${r.x + r.width * 0.55}px, ${r.y + r.height * 0.55}px)`;
    pointer.style.transform = to;
    if (calm.matches || !pointer.animate) return Promise.resolve();
    // a tab behind another window draws no frames: the animation would never end there
    const flight = pointer.animate([{ transform: `translate(${from.x + 8}px, ${from.y + 8}px)`, opacity: 0.4 }, { transform: to, opacity: 1 }],
      { duration: 280, easing: "cubic-bezier(.23,1,.32,1)" });
    return Promise.race([flight.finished.catch(() => {}), new Promise((r) => setTimeout(r, 400))]);
  }

  // into the window on top of the page, or back to the page; the top layer again after each move
  const top = () => [...document.querySelectorAll("dialog[open]")].filter((d) => d.matches(":modal")).at(-1);
  function place() {
    if (doc) { if (root.parentNode !== doc.body) doc.body.append(root); return; }
    const home = top() || document.body;
    if (root.parentNode !== home) home.append(root);
    if (root.showPopover && !root.matches(":popover-open")) root.showPopover();
    settle();
  }
  // the page has changed: the plate keeps its place and only leaves one that something has covered (a card, a keyboard), and
  // never while the person speaks or the mouse is on it
  function settle(ms = SETTLE) {
    if (doc || (settling && ms)) return;   // a feed that never stops writing does not put it off for ever
    clearTimeout(settling);
    settling = setTimeout(() => {
      settling = 0;
      if (!root.isConnected || (at && over)) return;
      if (at && view?.voice) return void settle(SETTLE);
      const next = spot({ ...lay(top()), size: { width: cloud.offsetWidth, height: cloud.offsetHeight }, was: at });
      if (page !== location.hash) {   // a page drawn in steps, or in a frame of its own whose changes are not seen from here
        page = location.hash;
        for (const later of [600, 1500, 3000]) setTimeout(moved, later);
      }
      if (at && Math.abs(at.x - next.x) < 1 && at.y === next.y) return hang();
      cloud.toggleAttribute("data-new", !at);   // the first place is taken at once, the next ones are moved to
      at = next;
      cloud.toggleAttribute("data-placed", true);
      cloud.style.transform = `translate(calc(${at.x}px - 50%), ${at.y}px)`;
      hang();
    }, ms);
  }
  // the bubble hangs under the plate, or stands over it where it would cover less (a card, the field); it does not change
  // sides while it is seen
  function hang() {
    if (!at || note.hidden) return;
    const tall = cloud.offsetHeight, half = note.offsetWidth / 2, x = Math.max(EDGE + half, Math.min(innerWidth - EDGE - half, at.x));
    const busy = lay(top()).busy.filter((r) => r.left < x + half && r.right > x - half);
    const below = Math.min(innerHeight - GAP, ...busy.filter((r) => r.top >= at.y + tall).map((r) => r.top - GAP)) - at.y - tall - GAP;
    const above = at.y - GAP - Math.max(GAP, ...busy.filter((r) => r.bottom <= at.y).map((r) => r.bottom + GAP));
    up ??= below < Math.min(note.scrollHeight, ROOM) && above > below;
    note.toggleAttribute("data-up", up);
    const room = Math.max(up ? above : below, LEAST);   // no room on either side: two lines of it, the rest scrolls
    Object.assign(note.style, { left: `${x}px`, top: up ? "" : `${at.y + tall + GAP}px`, bottom: up ? `${innerHeight - at.y + GAP}px` : "", maxHeight: `${room}px` });
  }
  // the wave: four bars, each a little behind the voice
  const REACH = [0.55, 1, 0.75, 0.4];
  let loud = 0, heard = 0;
  function wave() {
    frame = requestAnimationFrame(wave);
    if (view?.sign !== "wave") return;
    heard = loud > heard ? loud : heard * 0.86 + loud * 0.14;
    root.toggleAttribute("data-hear", heard > 0.08);
    if (!calm.matches) [...sign.children].forEach((b, i) => b.style.setProperty("--v", (heard * REACH[i]).toFixed(2)));
  }

  const watch = new MutationObserver((all) => { if (all.some((m) => !root.contains(m.target))) place(); });
  const moved = () => settle();
  return {
    root, show, aim, place,
    // how loud it is now, as the ears measure it (the root mean square of the sound: a voice is some 0.02…0.2)
    level(rms) { loud = Math.min(1, Math.sqrt(Math.max(0, rms - 0.008) / 0.12)); },
    owns: (node) => cloud.contains(node) || note.contains(node),
    dismiss,
    held: () => over,   // the mouse is on the plate: what it says stays
    on() {
      place();
      if (doc) return;
      watch.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["open", "hidden"] });
      addEventListener("resize", moved);
      addEventListener("scrollend", moved, true);
      if (!frame) wave();
      let shown = false;
      try { shown = localStorage.getItem(HINTED) === "1"; localStorage.setItem(HINTED, "1"); } catch {}
      examples(!shown);
    },
    off() {
      watch.disconnect(); for (const f of Object.values(fades)) clearTimeout(f); clearTimeout(settling); cancelAnimationFrame(frame); aim(null);
      removeEventListener("resize", moved); removeEventListener("scrollend", moved, true);
      root.remove(); cloud.removeAttribute("data-placed"); view = null; fades = {}; last = ""; at = null; over = false; frame = settling = loud = heard = 0; note.hidden = true;
    },
  };
}
