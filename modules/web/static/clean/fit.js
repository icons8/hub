// The bottom row of the composer card in the Clean theme: «+», the status chips (executors, model, effort), plugin buttons
// (a plugin's own .vf-slot, or buttons a plugin puts in the row), the camera, the mic and send. CSS container queries cannot
// see how much room the buttons on the right take, so the room is shared here, by measuring: what stays and what gives way is
// decided by the real width, not by a button count. The classes go on .dock-inner; what they do is in clean.css (the section
// «bottom row and status line»).
//
// Steps the status line gives way in (the number is an index into STEPS), each next one only if the room is short:
//   0 — as is; 1 — short labels (abbreviated executors label, «Opus»); 2 — labels shrink with an ellipsis; 3 — effort goes into the model menu;
//   4 — the model goes; 5 — the executors go.
// Plugin buttons that do not fit one row with «+», camera, mic and send wrap to a row above; they go there too when in one
// row the status would vanish altogether (step 5) and above it fits.

export const GAP = 8;                       // gap between neighbours in the row
export const MIN = { par: 96, mod: 72, eff: 64 };   // down to how many px a label shrinks with an ellipsis (button padding and chevron included)
export const CHIPS = ["par", "mod", "eff"];
export const STEPS = [[], ["short"], ["short", "shrink"], ["short", "shrink", "noeff"], ["short", "shrink", "noeff", "nomod"], ["short", "shrink", "noeff", "nomod", "nopar"]];
// While a voice recording runs the row is «+», ✕, «Done», the wave, the time and the record button. On a narrow phone with a larger
// text size they did not fit, and the record button — the one that sends — went past the card's edge. Steps the row gives way in,
// each next one only if the row still sticks out: 1 — «Done» is its check mark alone; 2 — the wave goes; 3 — the time goes.
// ✕, «Done» (the words go into the field, nothing is sent) and the record button always stay
export const REC_STEPS = [[], ["done-short"], ["done-short", "nowave"], ["done-short", "nowave", "notime"]];
const CLASSES = ["clean-up", ...["short", "shrink", "noeff", "nomod", "nopar"].map((n) => "clean-fit-" + n), ...["done-short", "nowave", "notime"].map((n) => "clean-rec-" + n)];

// Which step the status line needs to fit into room px. Button widths by name: long — with full labels, short — with short
// ones; a missing button (a session without effort) has no key.
export function pickStep({ long, short }, room) {
  const sum = (w, names, floor) => {
    const ws = names.filter((k) => w[k] != null).map((k) => (floor ? Math.min(w[k], MIN[k]) : w[k]));
    return ws.length ? ws.reduce((a, b) => a + b, 0) + GAP * (ws.length - 1) : 0;
  };
  if (sum(long, CHIPS) <= room) return 0;
  if (sum(short, CHIPS) <= room) return 1;
  if (sum(short, CHIPS, true) <= room) return 2;
  if (sum(short, ["par", "mod"], true) <= room) return 3;
  if (sum(short, ["par"], true) <= room) return 4;
  return 5;
}

// The recording row (REC_STEPS): the first step after which nothing in the row ends past the row's end. Measured along the line,
// as the status line below: in a right-to-left page the record button sticks out on the left. The row's nodes are the bar's and
// the recording strip's (display: contents, its nodes are grid items of the bar). Classes go on .dock-inner (d), as the status
// line's. Nothing observes the text size: the clock's ticks rerun it, and the key in run() measures again when the text size
// (or the row's width, nodes, language, direction, the dock's classes) changed.
export function fitRec(d, card, bar) {
  const rtl = getComputedStyle(card).direction === "rtl";
  const end = (e) => { const r = e.getBoundingClientRect(); return rtl ? -r.left : r.right; };
  const nodes = [...bar.children, ...(bar.querySelector(":scope > .recstrip")?.children || [])].filter((e) => e.getClientRects().length > 0);
  // the row's content edge: an item in the bar's end padding already touches the card's rounded edge
  const pad = parseFloat(getComputedStyle(bar).paddingInlineEnd) || 0;
  const out = () => { const edge = end(bar) - pad; return nodes.some((e) => e.getClientRects().length > 0 && end(e) > edge + 1); };
  let step = 0;
  for (; step < REC_STEPS.length; step++) {
    for (let i = 1; i < REC_STEPS.length; i++) for (const n of REC_STEPS[i]) d.classList.toggle("clean-rec-" + n, REC_STEPS[step].includes(n));
    if (!out()) break;
  }
  step = Math.min(step, REC_STEPS.length - 1);
  if (step) d.dataset.fit = "rec" + step; else delete d.dataset.fit;   // a row with room: nothing is touched
  return step;
}

// Hooks into the page. on() tells whether the theme is selected. Returns { hook, reset }: hook is called on every page redraw
// (cheap), reset — when the theme is switched off.
export function mountFit(on) {
  let ro = null, mo = null, dock = null, queued = false, recKey = null;
  const supported = () => typeof CSS !== "undefined" && CSS.supports?.("anchor-name: --a");
  const shown = (e) => !!e && e.getClientRects().length > 0;

  const clear = (d) => {
    for (const c of CLASSES) d.classList.remove(c);
    d.style.removeProperty("--fit-l");
    d.style.removeProperty("--fit-r");
    delete d.dataset.fit;
    for (const k of CHIPS) { const w = d.querySelector(`:scope > .status > .stat-${k}`); if (w) w.style.minWidth = ""; }
  };
  const set = (d, names) => { for (const c of CLASSES) d.classList.toggle(c, names.includes(c)); };

  const run = () => {
    queued = false;
    const d = document.querySelector(".dock-inner");
    if (!d || !on()) { if (d) clear(d); recKey = null; return; }
    const card = d.querySelector(":scope > form.composer"), status = d.querySelector(":scope > .status");
    const bar = card?.querySelector(":scope > .bar:not(.reply-bar)");
    // the recording row needs no anchor positioning, so it is fitted in every browser. The clock rewrites itself twice a second:
    // the row is measured again only when its width, its text's length, its nodes, the text size, the language or the classes on
    // the dock changed (or a font arrived: recKey is dropped then)
    if (card && bar && card.classList.contains("rec")) {
      for (const e of [d, card, bar]) ro?.observe(e);
      const key = () => [bar.getBoundingClientRect().width, bar.textContent.length, bar.querySelectorAll("*").length,
        getComputedStyle(document.documentElement).getPropertyValue("--ui-scale"), getComputedStyle(bar).fontSize,
        document.documentElement.lang, document.documentElement.dir, d.className].join("|");
      if (key() === recKey) return;
      clear(d);
      fitRec(d, card, bar);
      recKey = key();
      return;
    }
    recKey = null;
    if (!supported() || !card || !status || !bar) { clear(d); return; }
    for (const e of [d, card, bar, d.querySelector(":scope > .slot-host.composer")]) if (e) ro?.observe(e);

    const chips = {};
    for (const k of CHIPS) { const w = status.querySelector(`:scope > .stat-${k}`); if (w) chips[k] = w; }
    const widths = () => { const o = {}; for (const [k, w] of Object.entries(chips)) if (shown(w)) o[k] = w.getBoundingClientRect().width; return o; };
    const plus = card.querySelector(":scope > .attach");
    // What else stands in the line in the flow (the «specs» mark): it takes room that the three buttons do not get, so it is taken off
    // the room first, and it is the last to go (the class of the last step hides it); the tab (stat-left) is out of the flow
    const fixed = () => [...status.children].filter((e) => !CHIPS.some((k) => e.classList.contains("stat-" + k)) && shown(e) && getComputedStyle(e).position !== "absolute")
      .reduce((a, e) => a + e.getBoundingClientRect().width + GAP, 0);
    for (const w of Object.values(chips)) w.style.minWidth = "";   // left from the last run: widths are measured without it

    // The layout for a given wrap of plugin buttons: the free room on the bottom row — between «+» and the nearest button on
    // the right, 8 px off each — and the step of the status line (button widths with full and with short labels).
    // Measured along the line: "left" is the line start, "right" its end — in a right-to-left page the x axis is mirrored.
    const rtl = getComputedStyle(card).direction === "rtl";
    const box = (e) => {
      const r = e.getBoundingClientRect();
      return rtl ? { left: -r.right, right: -r.left, top: r.top, bottom: r.bottom } : r;
    };
    // Everything after the spacer is the right part of the row: the mic or send, dictation, and buttons a plugin put in the row
    // itself with a class of its own — a fixed list of classes missed those, and the model and effort were drawn under them.
    // A node of the row that takes no place in it is not a neighbour: laid over the row (absolute, fixed — a plugin's popover),
    // not visible (visibility), or 0 px wide (an empty holder, below). The plugin's own slot (.vf-slot) is placed over the row on
    // purpose and is measured by its buttons. Read once a pass: the step classes layout() tries do not move or hide these nodes
    const inRow = (e) => { const s = getComputedStyle(e); return s.position !== "absolute" && s.position !== "fixed" && s.visibility === "visible"; };
    const rowRight = [...bar.querySelectorAll(":scope > .spacer ~ *, :scope > .mic, :scope > .send, :scope > .dictate")].filter(inRow);
    const layout = (up) => {
      const mode = up ? ["clean-up"] : [];
      set(d, mode);
      const sr = box(status), cr = box(card);
      const left = shown(plus) ? box(plus).right + GAP : cr.left + 12;
      let right = cr.right - 12;
      const occupants = [...rowRight, ...d.querySelectorAll(".vf-slot .btn")];
      for (const e of occupants) {
        if (!shown(e)) continue;
        const r = box(e);
        if (r.right - r.left <= 0) continue;
        if (Math.min(r.bottom, sr.bottom) - Math.max(r.top, sr.top) > 4) right = Math.min(right, r.left - GAP);   // on the same row as the status
      }
      const long = widths();
      set(d, [...mode, "clean-fit-short"]);
      const step = pickStep({ long, short: widths() }, right - left - extra);
      return { up, step, left, right, sr };
    };
    // Plugin buttons stay in one row while they fit with «+», camera, mic and send; otherwise they go a row above. If in one row
    // nothing is left for the status at all (step 5) and above it fits, the buttons go above: losing the executors and the
    // model altogether is worse than an extra row.
    set(d, []);
    const extra = fixed();   // measured once, with no step classes (the mark's width does not depend on them; at the last step it is hidden)
    // "does not fit" is read off the children, not off bar.scrollWidth: the 44 px tap area of «send» on a touch screen (a pseudo-element
    // 4 px beyond the button) made scrollWidth exceed clientWidth by 4 and sent a row that fits into the wrapped layout
    const crowded = () => { const end = box(bar).right; return [...bar.children].some((e) => shown(e) && box(e).right > end + 1); };
    let best = layout(crowded());
    if (best.step === 5 && !best.up) { const alt = layout(true); if (alt.step < 5) best = alt; }
    best = layout(best.up);
    d.style.setProperty("--fit-l", `${Math.max(0, Math.round(best.left - best.sr.left))}px`);
    d.style.setProperty("--fit-r", `${Math.max(0, Math.round(best.sr.right - best.right))}px`);
    set(d, [...(best.up ? ["clean-up"] : []), ...STEPS[best.step].map((n) => "clean-fit-" + n)]);
    d.dataset.fit = String(best.step);
    // shrinking with an ellipsis does not go below MIN: else a label is left as «Op…»
    const short = (set(d, [...(best.up ? ["clean-up"] : []), "clean-fit-short"]), widths());
    set(d, [...(best.up ? ["clean-up"] : []), ...STEPS[best.step].map((n) => "clean-fit-" + n)]);
    for (const [k, w] of Object.entries(chips)) w.style.minWidth = best.step >= 2 && short[k] != null ? `${Math.min(Math.ceil(short[k]), MIN[k])}px` : "";
  };
  const schedule = () => { if (!queued) { queued = true; requestAnimationFrame(run); } };
  const fontsIn = () => { recKey = null; schedule(); };

  const hook = () => {
    const d = on() ? document.querySelector(".dock-inner") : null;
    if (d === dock) return;
    ro?.disconnect(); mo?.disconnect();
    dock = d; recKey = null;   // a new dock carries none of the classes the old one was measured into
    if (!d) return;
    ro = new ResizeObserver(schedule);
    // our own classes on .dock-inner do not count; nor does an attribute written over with the same value (the core sets the form's
    // class on every key: measuring the row again for it cost a few forced layouts per key)
    const real = (m) => m.target !== d && !(m.type === "attributes" && m.oldValue === m.target.getAttribute(m.attributeName));
    mo = new MutationObserver((list) => { if (list.some(real)) schedule(); });
    mo.observe(d, { childList: true, subtree: true, characterData: true, attributes: true, attributeOldValue: true, attributeFilter: ["hidden", "class"] });
    ro.observe(d);
    schedule();
    document.fonts?.ready?.then(schedule);
    document.fonts?.addEventListener?.("loadingdone", fontsIn);   // the same function: added once however many docks come
  };
  const reset = () => {
    ro?.disconnect(); mo?.disconnect(); ro = mo = null; recKey = null;
    document.fonts?.removeEventListener?.("loadingdone", fontsIn);
    const d = document.querySelector(".dock-inner");
    if (d) clear(d);
    dock = null;
  };
  return { hook, reset, run: schedule };
}
