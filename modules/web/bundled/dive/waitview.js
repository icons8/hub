// What is about to leave, as it stands under the plate (hold.js): what the same answer has told, to whom and what goes, and
// its two presses, "Send" and "Cancel". The line under "Send" is the time. The styles draw all of it from the marks of the
// root (dive.css): --left, the part of the time that is left, 1...0, and --ms, how long that is; data-paused - it stands;
// data-asks - what they said last was not made out, no time runs and a press is waited for; data-tab - Tab sends from where
// the focus is now. The keys are the same two on the page and in the small window: Tab and Esc.
import { parts } from "./words.js";

// Tab is "Send" only here: alone, not while a word is being composed, and with no text field under it but the message field
// that is empty or holds the very words that wait. In every other field, a form's empty one too, it goes to the next one
const TICKS = /^(button|checkbox|radio|submit|reset|range|color|file|image)$/;
function free(doc, words) {
  const n = doc.activeElement;
  const field = n && (n.isContentEditable || n.tagName === "TEXTAREA" || n.tagName === "SELECT" || (n.tagName === "INPUT" && !TICKS.test(n.type)));
  return !field || (n.id === "msg" && (!n.value.trim() || n.value === words));
}
export function tabSends(e, words) {
  return e.key === "Tab" && !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey && !e.isComposing && e.keyCode !== 229
    && free(e.target?.ownerDocument || document, words);
}

const SCROLLED = 600;   // ms after the text has moved last: they are still reading it

// onRead(yes) - the person scrolls a long text or holds it under a finger: the time stands, and begins anew once they let go
export function createWait({ el, t, doc = document, onRead = () => {} }) {
  const root = el("div", "dive-wait"), told = el("p", "dive-told"), goes = el("p", "dive-goes"), lost = el("p", "dive-lost", t("web.dive.wait_lost")), acts = el("div", "dive-acts");
  const button = (cls, name, key, cap) => {
    const b = el("button", `dive-press ${cls}`), kbd = el("kbd", "", cap);
    b.type = "button"; b.setAttribute("aria-keyshortcuts", key);
    kbd.setAttribute("aria-hidden", "true");
    b.append(el("span", "", t(name)), kbd);
    return b;
  };
  acts.append(button("dive-go", "web.dive.wait_send", "Tab", "Tab"), button("dive-cancel", "web.dive.wait_cancel", "Escape", "Esc"));
  const go = acts.querySelector(".dive-go > span");
  let id = 0, mark = "", words = "", listens = false;
  const tab = () => root.toggleAttribute("data-tab", free(doc, words));
  const later = () => setTimeout(tab);   // the focus is still on its way
  function listen(yes) {
    if (listens === yes) return;
    listens = yes;
    for (const k of ["focusin", "focusout", "input"]) doc[yes ? "addEventListener" : "removeEventListener"](k, later, true);
  }
  let held = false, moved = 0, reads = false;
  function reading() {
    const now = held || !!moved;
    if (now !== reads) onRead(reads = now);
  }
  const hold = (yes) => () => { held = yes; reading(); };
  function scrolled(e) {
    if (e.target.scrollHeight <= e.target.clientHeight) return;
    clearTimeout(moved); moved = setTimeout(() => { moved = 0; reading(); }, SCROLLED);
    reading();
  }
  for (const n of [told, goes]) {
    n.addEventListener("scroll", scrolled, { passive: true });
    n.addEventListener("touchstart", hold(true), { passive: true });
    for (const k of ["touchend", "touchcancel"]) n.addEventListener(k, hold(false), { passive: true });
    n.addEventListener("pointerdown", (e) => {   // a mouse that selects the text lets go anywhere
      if (e.pointerType !== "mouse" || e.target.closest("button")) return;
      hold(true)();
      for (const k of ["pointerup", "pointercancel"]) doc.addEventListener(k, hold(false), { once: true, capture: true });
    });
  }
  function let_go() { clearTimeout(moved); moved = 0; held = false; reading(); }
  // to whom, a press that opens it, and what: more words put to it change the text alone
  function write(w) {
    const all = parts(w.line), last = all.at(-1), text = typeof last === "string" ? last : "";
    if (w.id !== id) {
      goes.replaceChildren(...all.slice(0, text ? -1 : undefined).map((p) => {
        if (typeof p === "string") return doc.createTextNode(p);
        const b = el("button", "dive-name", p.name);
        b.type = "button"; b.dataset.name = p.name;
        return b;
      }), el("span", "dive-text"));
      goes.scrollTop = 0;
    }
    const at = goes.querySelector(".dive-text");
    if (at.textContent !== text) at.textContent = text;
  }
  function time(w) {
    const now = `${w.id}:${w.mark}:${w.runs}:${w.asks}:${w.gone}`;
    if (now === mark) return;
    mark = now;
    root.style.setProperty("--left", w.gone ? "0" : (w.left / w.all).toFixed(3));
    root.style.setProperty("--ms", String(Math.round(w.left)));
    root.toggleAttribute("data-asks", !!w.asks);
    root.toggleAttribute("data-paused", true);
    root.offsetWidth;   // the line goes on from here, not from where the one before it was
    root.toggleAttribute("data-paused", !!w.gone || !w.runs);
  }
  return {
    root,
    // w: { id, line, told, text, mark, left, all, runs, asks, gone - it is on its way: nothing to press }, null - nothing waits
    show(w) {
      listen(!!w);
      if (!w) { root.remove(); id = 0; mark = ""; return let_go(); }
      if (w.id !== id) let_go();
      write(w);
      if (told.textContent !== w.told) told.textContent = w.told;
      // (a node put in its place anew loses the focus and where its text was scrolled to)
      const all = [...(w.told ? [told] : []), goes, ...(w.asks ? [lost] : []), acts];
      for (const n of [told, lost]) if (!all.includes(n)) n.remove();
      all.forEach((n, i) => { if (root.children[i] !== n) root.insertBefore(n, root.children[i] || null); });
      const name = w.go || t("web.dive.wait_send");   // the press says what it does
      if (go.textContent !== name) go.textContent = name;
      words = w.text; id = w.id;
      acts.inert = !!w.gone;
      time(w); tab();
    },
    // what is read aloud of it, once: whose words go where, and that they go; then only that the last ones were not made out
    spoken: (w) => (w.asks ? t("web.dive.wait_lost") : [w.told, parts(w.line).map((p) => p.name || p).join(""), w.go ? "" : t("web.dive.wait_said")].filter(Boolean).join(". ")),
  };
}
