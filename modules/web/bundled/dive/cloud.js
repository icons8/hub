// The plate of voice control: a sign (the wave while it listens, the dots while it thinks, "stop" while it acts) and the
// cross that turns it off; it has one size and one place, whatever happens (dive.css). What the hub tells the person - its
// answer, what it has done, words that did not go with their one press - stands under it and grows only down. The hub's own
// pointer and the light on its target. It lies over the page and moves nothing there. One root in the browser's top layer,
// clicks pass through it everywhere but the plate and the answer; while a modal window is open the root lives inside it:
// everything outside a modal window takes no presses.
import { icon } from "/static/js/dom.js";
import { createWait } from "./waitview.js";
import { parts } from "./words.js";

const SVG = "http://www.w3.org/2000/svg";
const SWAP = 300;                    // ms after the answer has changed: a press meant for what was there before does nothing
const SWAP_SMALL = 500;              // ... after a word of the start's steps changed in its place (start.js)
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
// ms a word of so many characters stands under the plate to be read
export const reads = (size) => Math.min(60_000, Math.max(6000, size * 120));

export function createCloud({ el, t, onStop, onGo = () => {}, onKeep = () => {}, onHold = () => {}, onClose,onName, onRead = () => {}, doc = null, swap = SWAP }) {
  const root = el("div", "dive"), cloud = el("div", "dive-cloud");
  const note = el("div", "dive-note"), line = el("div", "dive-line"), shut = el("button", "dive-shut"), voice = el("span", "sr");
  const pointer = arrow(), light = el("div", "dive-light");
  const sign = el("button", "dive-sign"), first = el("span", "dive-first"), more = el("small", "dive-more"), close = el("button", "dive-off");
  if (!doc) root.popover = "manual";
  root.setAttribute("role", "region");
  root.setAttribute("aria-label", t("web.dive.strip"));
  voice.setAttribute("role", "status");   // read aloud is what is told to the person
  sign.type = close.type = shut.type = "button";
  for (const b of [close, shut]) b.append(icon("close"));
  for (const [b, name] of [[close, t("web.dive.close")], [shut, t("web.cards.box_close")]]) { b.title = name; b.setAttribute("aria-label", name); }
  note.inert = true;
  const wait = createWait({ el, t, doc: doc || document, onRead: (yes) => onHold(yes) });   // what is about to leave stands here instead of a line
  line.append(first, more);
  // the small window shows one thing: the plate and the answer are one there
  if (doc) { cloud.append(sign, line, close); root.append(light, pointer, cloud, voice); } else {
    note.append(line, shut); cloud.append(sign, close); root.append(light, pointer, cloud, note, voice);
  }

  let view = null, pressed = false, fades = {}, over = false, last = "", born = 0, deaf = swap, frame = 0, told_ = null, read_ = "";
  const acting = () => !!view?.act;

  // what a press means is decided when it begins: the finger went down on a stop, the action ended under it — still a stop
  root.addEventListener("pointerdown", (e) => {
    pressed = cloud.contains(e.target) && acting() && !e.target.closest(".dive-off, .dive-press");
    if (pressed) { e.preventDefault(); onStop(); }
  });
  root.addEventListener("click", (e) => {
    if (pressed) { pressed = false; return; }
    const on = (cls) => e.target.closest(cls);
    if (on(".dive-off")) return onClose();
    if (on(".dive-shut")) return dismiss();
    if (e.detail === 0 && acting() && on(".dive-sign")) return onStop();   // the keyboard: no pointerdown came before
    const name = on(".dive-name")?.dataset.name;
    if (name) return onName(name);
    if (on(".dive-cancel")) return onKeep();
    if (on(".dive-go")) return onGo();
    if (on(".dive-press")) { if (!e.detail || performance.now() - born >= deaf) told_?.press?.(); return; }
  });
  for (const n of [cloud, note]) {
    n.addEventListener("pointerenter", () => { over = true; });
    n.addEventListener("pointerleave", () => { over = false; });
  }
  // the answer is taken away by its own cross or Esc; the voice goes on
  function dismiss() {
    if (!note.hasAttribute("data-on")) return false;
    if (note.contains(document.activeElement)) close.focus();
    clearTimeout(fades.note); onRead();
    return true;
  }
  function bubble() {
    if (doc) return;
    note.toggleAttribute("data-on", !!told_); note.inert = !told_;   // its text stays while it fades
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
  // an answer has been read: it goes. Not from under the mouse, not while the person speaks: nothing changes before their eyes
  // then but the sign
  function away() {
    clearTimeout(fades.note);
    if (over || view?.voice || note.contains(document.activeElement)) { fades.note = setTimeout(away, 1000); return; }
    last = "";   // the same answer once more is a new one
    onRead();
  }

  const SIGNS = { wave: () => [0, 1, 2, 3].map(() => el("b")), dots: () => [0, 1, 2].map(() => el("i", "dive-dot")), stop: () => [el("i", "dive-stop")], mute: () => [mute()] };
  function draw(next) {
    const kind = next.mode === "off" ? "mute" : SIGNS[next.sign] ? next.sign : "wave";
    if (sign.dataset.sign !== kind) { sign.dataset.sign = kind; sign.replaceChildren(...SIGNS[kind]()); }
    sign.tabIndex = next.act ? 0 : -1;
    sign.setAttribute("aria-label", next.act ? t("web.dive.stop") : "");
    sign.toggleAttribute("aria-hidden", !next.act);
    // while nothing listens the cross only closes the plate: "turn the voice off" would read as a cancel of what goes on
    const name = t(next.mode === "off" ? "web.cards.box_close" : "web.dive.close");
    if (close.title !== name) { close.title = name; close.setAttribute("aria-label", name); }
  }
  // next: { sign, mode, act — a press on the plate stops what is being done, voice — the person speaks, note — what stands
  // under the plate: { line, wait? — it is about to leave (waitview.js), more?, press?, label?, stay?, grows?, brief? — a short word of the hub's own }, null — nothing }
  function show(next) {
    // the small window is given a line: there it is all the plate says
    if (doc) next = { ...next, note: next.line || next.word || next.more ? { line: next.line || next.word || "", more: next.more || "", press: next.press, label: next.label, stay: true, wait: next.wait } : null };
    view = next;
    root.dataset.mode = next.mode;
    root.dataset.sign = next.sign;
    cloud.toggleAttribute("data-act", !!next.act);
    draw(next);
    told(next.note || null);
    const w = told_?.wait, about = w ? `${w.id}:${w.asks}` : "";
    if (w && about === read_) { if (!next.act) aim(null); return; }   // read aloud once: words put to it are not read again
    read_ = about;
    // (aloud - what is read of a line whose numbers change every second: the step, once)
    const said = w ? wait.spoken(w) : told_ ? told_.aloud || [told_.line, told_.more].filter(Boolean).join(". ") : "";
    const now = parts(said).map((p) => p.name || p).join("");
    if (voice.textContent !== now && !told_?.grows) voice.textContent = now;   // an answer still coming is read when it is whole
    if (!next.act) aim(null);
  }
  function told(n) {
    wait.show(n?.wait || null);
    if (n?.wait && n.wait.id === told_?.wait?.id) { told_ = n; return; }   // the same one: only its marks and its text have changed, its nodes stand
    const now = n ? [n.line, n.wait?.id, n.more, !!n.press, n.label, !!n.grows, !!n.brief, !!n.tally, !!n.list].join("\n") : "";   // an answer that has ended is another one: its time to be read begins
    if (now && now === last) return;
    // a step that stands and counts (start.js): its words change in place - no new node, the focus and the press stay where
    // they are, and nothing is dead for a moment under the finger
    if (n?.small && told_?.small && n.step === told_.step && !!n.press === !!told_.press && n.label === told_.label && first.firstChild?.nodeType === 3 && first.childNodes.length === 1) {
      first.firstChild.data = n.line; told_ = n; last = now;
      return;
    }
    const grown = !!n && !!told_ && !!told_.grows && n.line.startsWith(told_.line);   // the same answer, further on: no new fade, no dead press
    last = now; clearTimeout(fades.note);
    told_ = n;
    if (n) write(n, grown);
    if (doc && !n) { put(first, ""); put(more, ""); }
    bubble();
  }
  function write(n, grown) {
    // a step of the start (small): the dead time is only for a word that changed in its place under the finger - "Cancel"
    // comes where "Download" stood - and longer, as a double click of the system is; a card just opened takes a press at once
    const swapped = note.hasAttribute("data-on"), focused = !!n.small && note.contains(document.activeElement);
    deaf = n.small ? swap && SWAP_SMALL : swap;
    if (!grown) { born = n.small && !swapped ? -1e9 : performance.now(); line.style.animation = "none"; line.offsetWidth; line.style.animation = ""; }   // a new answer comes by its opacity
    note.toggleAttribute("data-brief", !!n.brief);
    note.toggleAttribute("data-small", !!n.small);
    const tally = n.tally && first.querySelector(":scope > .dive-tally");   // the same node while it stands: the focus stays on it
    if (!tally) put(first, n.line);
    put(more, n.press ? "" : n.more || "");
    for (const old of line.querySelectorAll(":scope > .dive-list")) if (old !== n.list) old.remove();
    if (n.wait) { put(first, ""); line.append(wait.root); return; }
    if (n.tally) {   // the line is a press itself, and opens what stands under it (errands.js: the list of errands)
      const b = tally || el("button", "dive-tally dive-press", n.line);
      b.type = "button"; b.textContent = n.line; b.setAttribute("aria-expanded", String(!!n.list));
      if (!tally) first.replaceChildren(b);
      if (n.list && n.list.parentNode !== line) line.append(n.list);
    } else if (n.press) {
      const b = el("button", "dive-press", n.label || n.more);
      b.type = "button";
      more.replaceChildren(b); more.hidden = false;
    }
    if (grown) first.scrollTop = first.scrollHeight;
    // the focus stays on the word that came in place of the one pressed; no word any more - on the plate's cross
    if (focused) (more.querySelector(".dive-press") || close).focus({ preventScroll: true });
    const size = n.line.length + (n.more || "").length;
    if (!n.stay && !n.grows) fades.note = setTimeout(away, reads(size));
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
      if (!frame) wave();
    },
    off() {
      watch.disconnect(); for (const f of Object.values(fades)) clearTimeout(f); cancelAnimationFrame(frame); aim(null);
      wait.show(null); root.remove(); read_ = ""; view = told_ = null; fades = {}; last = ""; over = false; frame = loud = heard = 0; note.inert = true; note.removeAttribute("data-on");
    },
  };
}
