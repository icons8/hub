// The words of a dictation's draft (voicedraft.js) over the field, grey, where the exact text will stand. A textarea cannot
// colour a part of its text, so while there are such words the field's own text is transparent and a mirror over it draws
// both: what is typed in the field's colour, the draft in the quiet one. The field's value is never touched: what was
// typed, its kept draft and what a press on "send" takes are the person's own words only, and with the draft gone the field
// is as it was.
// The field stays a field. The place of the draft (mark) follows what is typed before it. Where the draft stands before
// a part of the typed text, that part is drawn further than the field has it: there the caret and the selection are drawn by
// the mirror, and a press is taken to the character it hit.
import { draftWords, onDraft } from "./voicedraft.js";

const COPY = ["fontFamily", "fontSize", "fontWeight", "fontStyle", "fontStretch", "fontKerning", "fontFeatureSettings", "fontVariationSettings",
  "letterSpacing", "lineHeight", "wordSpacing", "textTransform", "textIndent", "textAlign", "direction", "unicodeBidi", "tabSize", "paddingTop", "paddingRight",
  "paddingLeft", "borderTopWidth", "borderRightWidth", "borderBottomWidth", "borderLeftWidth"];
const CAP = 0.4;        // of the window: a field grows with its text up to that, then scrolls (composer.js grow, dock.css)
const views = new Set();   // WeakRefs of the views
const viewOf = new WeakMap();
onDraft(() => paintAll());
document.addEventListener("selectionchange", () => paintAll(true));

function paintAll(shownOnly = false) {
  for (const w of views) {
    const v = w.deref();
    if (!v) views.delete(w);
    else if (!shownOnly || v.shown) v.paint();
  }
}

// the view of a field: paint() - after the field was redrawn; mark(range) - the draft of the recording that begins stands
// after this [start, end] of the text (null - at its end) ; range() - where that is now
export function mirror(field, key) {
  let v = viewOf.get(field);
  if (!v) {
    v = view(field);
    viewOf.set(field, v);
    views.add(new WeakRef(v));
  }
  v.keys.add(key);
  return v;
}

// where a place of the text is after an edit. caret - where the caret is now: typed and deleted text ends there, and what is
// typed may begin as the text after it does. An edit made elsewhere: what is the same at both ends of the text stays, the
// edit is what is between
export function moved(at, was, is, caret = null) {
  const more = is.length - was.length, from = caret === null ? -1 : Math.min(caret, caret - more), to = from + Math.max(0, -more);
  if (from >= 0 && was.slice(0, from) === is.slice(0, from) && was.slice(to) === is.slice(caret)) return at < from ? at : at >= to ? at + more : caret;
  let a = 0, b = 0;
  const least = Math.min(was.length, is.length);
  while (a < least && was[a] === is[a]) a += 1;
  while (b < least - a && was[was.length - 1 - b] === is[is.length - 1 - b]) b += 1;
  if (at < a) return at;
  return at >= was.length - b ? at + is.length - was.length : is.length - b;
}

function view(field) {
  const node = document.createElement("div");
  node.className = "vd-mirror";
  node.setAttribute("aria-hidden", "true");   // a screen reader reads the field: its own text, then the exact one
  const v = { keys: new Set(), shown: false, paint, mark, range };
  let place_ = null, last = "", down = null, drawn = "", sizes = null, base = 0, low = 0;

  function mark(range) { place_ = range; last = field.value; }
  // the draft follows the words typed before it, and those put in by code (a pasted picture's mark)
  function range() {
    const text = field.value;
    const caret = document.activeElement === field && field.selectionStart === field.selectionEnd ? field.selectionStart : null;
    if (place_ && text !== last) place_ = place_.map((at) => Math.max(0, Math.min(text.length, moved(at, last, text, caret))));
    last = text;
    return place_ || [text.length, text.length];
  }

  function paint() {
    let words = "";
    for (const k of v.keys) words ||= draftWords(k);
    if (!words || !field.isConnected || !field.parentNode || field.readOnly || field.disabled) return off();
    const text = field.value, at = range()[1], tail = text.slice(at);
    const grey = (at && !/\s$/.test(text.slice(0, at)) ? " " : "") + words + (tail && /^[\p{L}\p{N}]/u.test(tail) ? " " : "");
    const own = document.activeElement === field ? [field.selectionStart, field.selectionEnd] : null;
    const beyond = own && own[1] > at ? own : null;   // the part of the text the field has in another place
    const sig = [at, grey, text, beyond].join("\0");
    const fresh = !v.shown;
    if (fresh) on();
    else if (node.parentNode !== field.parentNode) stand();   // a plugin has put its field anew: the mirror goes with it
    if (sig !== drawn) {
      drawn = sig;
      const follows = fresh || low <= field.scrollTop + field.clientHeight + 8;   // the newest words are in sight, and stay so; scrolled away from, they are left alone
      const grown = span("vd-draft", grey);
      node.replaceChildren(...typed(0, at, text, beyond), grown, ...typed(at, text.length, text, beyond));
      field.classList.toggle("vd-beyond", !!beyond);
      place();
      low = grown.offsetTop + grown.offsetHeight + base;
      if (follows && low > field.scrollTop + field.clientHeight) field.scrollTop = low - field.clientHeight;
    } else place();
    node.scrollTop = field.scrollTop;
  }

  // a part of the typed text, with the caret and the selection in it where the mirror draws them
  function typed(from, to, text, sel) {
    if (!sel || sel[1] < from || sel[0] > to || (sel[0] === sel[1] && sel[0] === from && from)) return from < to ? [span("vd-typed", text.slice(from, to))] : [];
    const a = Math.max(from, sel[0]), b = Math.min(to, sel[1]), out = [span("vd-typed", text.slice(from, a))];
    if (sel[0] === sel[1]) out.push(span("vd-caret", ""));
    else out.push(span("vd-typed vd-sel", text.slice(a, b)));
    out.push(span("vd-typed", text.slice(b, to)));
    return out.filter((n) => n.textContent || n.className === "vd-caret");
  }

  function on() {
    v.shown = true;
    base = parseFloat(getComputedStyle(field).paddingBottom) || 0;
    field.classList.add("vd-field");
    sizes = new ResizeObserver(place);
    stand();
    field.addEventListener("input", paint);
    field.addEventListener("scroll", follow);
    field.addEventListener("pointerdown", press);
    field.addEventListener("pointerup", release);
  }
  function stand() {
    node.parentNode?.classList.remove("vd-host");
    sizes.disconnect();
    field.parentNode.classList.add("vd-host");
    field.after(node);
    sizes.observe(field.parentNode);
    drawn = "";
  }
  function off() {
    if (!v.shown) return;
    v.shown = false;
    drawn = "";
    sizes.disconnect();
    for (const [type, fn] of [["input", paint], ["scroll", follow], ["pointerdown", press], ["pointerup", release]]) field.removeEventListener(type, fn);
    node.remove();
    field.parentNode?.classList.remove("vd-host");
    field.classList.remove("vd-field", "vd-beyond");
    field.style.minHeight = field.style.paddingBottom = "";
    field.dispatchEvent(new Event("hub-draft-off"));   // the field is as high as its own text again (composer.js)
  }

  // the mirror stands exactly over the field. The field is as high as the text with the draft in it, and past the cap scrolls
  // as far: its own shorter text gets the rest as room under it
  const barOf = (cs) => field.offsetWidth - field.clientWidth - parseFloat(cs.borderLeftWidth) - parseFloat(cs.borderRightWidth);
  function place() {
    if (!v.shown || !field.isConnected) return;
    const bar = fitted();
    if (barOf(getComputedStyle(field)) !== bar) fitted();   // with that height the scroll bar has come, or gone
  }
  function fitted() {
    const cs = getComputedStyle(field), s = node.style;
    for (const p of COPY) s[p] = cs[p];
    s.width = `${field.offsetWidth}px`;
    s.left = `${field.offsetLeft}px`;
    s.top = `${field.offsetTop}px`;
    s.paddingBottom = `${base}px`;
    // a field that scrolls has its text narrower by the scroll bar
    const bar = barOf(cs), side = cs.direction === "rtl" ? "paddingLeft" : "paddingRight";
    if (bar > 0) s[side] = `${parseFloat(cs[side]) + bar}px`;
    s.height = "auto";
    const need = node.offsetHeight, high = `${Math.ceil(Math.min(need, innerHeight * CAP))}px`;
    if (field.style.minHeight !== high) field.style.minHeight = high;
    const lack = need - (field.scrollHeight - (parseFloat(field.style.paddingBottom) || base) + base);
    const room = need > innerHeight * CAP && lack > 0 ? `${Math.ceil(base + lack)}px` : "";
    if (field.style.paddingBottom !== room) field.style.paddingBottom = room;
    s.height = `${field.offsetHeight}px`;
    return bar;
  }
  function follow() { node.scrollTop = field.scrollTop; }

  // a press on the text drawn further than the field has it: the character under the finger, not the field's own there
  function press(e) { down = hit(e); }
  function release(e) {
    const up = hit(e), from = down;
    down = null;
    if (from === null || up === null || (from <= range()[1] && up <= range()[1])) return;
    setTimeout(() => { field.setSelectionRange(Math.min(from, up), Math.max(from, up), up < from ? "backward" : "forward"); paint(); });
  }
  function hit(e) {
    field.style.pointerEvents = "none";
    node.style.pointerEvents = "auto";
    const p = document.caretPositionFromPoint?.(e.clientX, e.clientY), r = p ? null : document.caretRangeFromPoint?.(e.clientX, e.clientY);
    field.style.pointerEvents = node.style.pointerEvents = "";
    const inside = p?.offsetNode || r?.startContainer, offset = p?.offset ?? r?.startOffset;
    if (!inside || !node.contains(inside)) return null;
    let n = 0;
    for (const part of node.childNodes) {
      const grey = part.className === "vd-draft";
      if (part.contains(inside)) return grey ? range()[1] : n + (inside.nodeType === 3 ? offset : 0);
      if (!grey) n += part.textContent.length;
    }
    return field.value.length;
  }
  return v;
}

function span(cls, text) {
  const s = document.createElement("span");
  s.className = cls;
  s.textContent = text;
  return s;
}
