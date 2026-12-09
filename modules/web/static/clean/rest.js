// The composer at rest in the hub's phone app (html.in-app, a window up to 760 px wide). While nobody writes, the card is
// one row: «+», the field's placeholder and the mic; the tokens tab, the model labels and the plugin buttons wait. A tap
// into the field grows the same card to its full form — the tab comes out from under its top edge, the model and the
// plugin buttons come back on the bottom row. The card's look (background, radius, shadow, the 36 px buttons in their
// places) stays the same: it grows, it is not replaced.
//
// "Writing" is: the field has the focus, a tap inside the dock started a moment ago (the model menu, the camera — the
// field loses the focus to them and the card must not shrink under the finger), or the field holds something — text,
// files, a reply quote, a command's answer, a screen recording of a plugin under way. The card goes back to rest when the
// field loses the focus to the outside (the keyboard is put away, a tap in the feed) and holds nothing.
//
// The class clean-rest on .dock-inner says "at rest"; what it hides is in clean.css (the section «the phone app's composer
// at rest»). Growing is a FLIP of transforms and a clip (the page's rule: no layout property is animated): the card is
// clipped to its old height and opens upward, the text row slides from the bottom row to the top one, the tab rises from
// under the card. Reduced motion: the card changes at once.

const NARROW = "(max-width: 760px)";
const GROW = 220, SHRINK = 160;   // ms: growing is the one moment the eye follows, shrinking goes with the keyboard
const EASE = "cubic-bezier(0.23, 1, 0.32, 1)";   // ease-out (the motion tokens of the theme)
const SHADE = 24;   // px the growing card's clip reaches past its box: the far layer of the shadow (0 8 20)
const HELD = 700;   // ms: a tap inside the dock keeps the card open while the field loses the focus to a button there

// Whether the field holds something that must stay in view (rest is only for an empty field). Exported for the tests.
export function holds(form) {
  if (!form) return false;
  const ta = form.querySelector("textarea");
  if (ta && ta.value !== "") return true;
  const shown = (e) => !!e && e.getClientRects().length > 0;
  return [":scope > .pending", ":scope > .bar.reply-bar", ":scope > .cmd-answer:not([hidden])"].some((q) => shown(form.querySelector(q)))
    || !!form.closest(".dock-inner")?.querySelector(".vf-btn:is(.vf-count, .vf-rec, .vf-work)");
}

// on() — whether Clean is the theme. Returns { hook, reset }: hook is called on every sweep of the page (cheap), reset — when
// the theme is switched off.
export function mountRest(on) {
  let engaged = false, downAt = -Infinity, bound = false, last = null;
  const narrow = typeof matchMedia === "function" ? matchMedia(NARROW) : null;
  const still = typeof matchMedia === "function" ? matchMedia("(prefers-reduced-motion: reduce)") : null;
  const app = () => on() && document.documentElement.classList.contains("in-app") && !!narrow?.matches;
  const dock = () => document.querySelector(".dock-inner");
  const field = (d) => d?.querySelector(":scope > form.composer");
  const inDock = (n) => !!n?.closest?.(".dock");

  // the FLIP of the card from its old box to the new one; only growing gets the clip (a smaller old box cannot be drawn
  // outside the new one). The clip reaches SHADE past the sides and the bottom: the card's shadow is all that tells it
  // from the page's ground of the same colour. The text row moves by its text field (the row's own box does not move:
  // at rest only its padding makes room for «+»)
  const animate = (d, before) => {
    if (!before || still?.matches || typeof Element.prototype.animate !== "function") return;
    const form = field(d), ta = form?.querySelector(":scope > .prompt > textarea");
    if (!form || !ta) return;
    const card = form.getBoundingClientRect(), row = ta.getBoundingClientRect();
    const dy = before.card.top - card.top, rx = before.row.left - row.left, ry = before.row.top - row.top;
    const grow = dy > 0.5, ms = grow ? GROW : SHRINK;
    const o = `-${SHADE}px`;
    if (grow) form.animate({ clipPath: [`inset(${dy}px ${o} ${o} ${o} round 20px)`, `inset(${o} ${o} ${o} ${o} round ${20 + SHADE}px)`] }, { duration: ms, easing: EASE });
    if (Math.abs(rx) > 0.5 || Math.abs(ry) > 0.5) ta.animate({ transform: [`translate(${rx}px, ${ry}px)`, "none"] }, { duration: ms, easing: EASE });
    if (!grow) return;
    const tab = d.querySelector(":scope > .status > .stat-left");
    if (tab?.getClientRects().length) tab.animate({ transform: [`translateY(${dy}px)`, "none"], opacity: [0, 0, 1] }, { duration: ms, easing: EASE });
    // the model labels and the plugin buttons appear once the card is open: they fade in late, without moving
    const late = d.querySelectorAll(":scope > .status > :is(.stat-par, .stat-spec, .stat-mod, .stat-eff), :scope > .slot-host.composer, form.composer > .bar > .slot-composer-tools");
    for (const e of late) if (e.getClientRects().length) e.animate({ opacity: [0, 0, 1] }, { duration: ms, easing: EASE });
  };

  const apply = () => {
    const d = dock();
    if (!d) return;
    const same = d === last;   // a dock the core just put in (another chat) takes its state at once, without a move
    last = d;
    const rest = app() && !engaged && !holds(field(d));
    if (d.classList.contains("clean-rest") === rest) return;
    const form = field(d), ta = form?.querySelector(":scope > .prompt > textarea");
    const before = form && ta ? { card: form.getBoundingClientRect(), row: ta.getBoundingClientRect() } : null;
    d.classList.toggle("clean-rest", rest);
    if (same) animate(d, before);
  };

  const focusin = (e) => {
    if (!e.target.closest?.(".dock-inner > form.composer")) return;
    engaged = true;
    apply();
  };
  // the field lost the focus: to a button in the dock (or by the tap that started there) — the card stays open; to the
  // outside — the card rests, unless the field holds something
  const focusout = (e) => {
    if (!e.target.closest?.(".dock-inner > form.composer")) return;
    setTimeout(() => {
      if (inDock(document.activeElement) || performance.now() - downAt < HELD) return;
      engaged = false;
      apply();
    }, 0);
  };
  // a tap outside the dock while the field has no focus any more (the model menu was used, the camera pressed): the card rests
  const pointerdown = (e) => {
    if (inDock(e.target)) { downAt = performance.now(); return; }
    if (!engaged || inDock(document.activeElement)) return;
    engaged = false;
    apply();
  };

  const bind = () => {
    if (bound) return;
    bound = true;
    document.addEventListener("focusin", focusin, true);
    document.addEventListener("focusout", focusout, true);
    document.addEventListener("pointerdown", pointerdown, true);
    document.addEventListener("input", apply, true);
    narrow?.addEventListener?.("change", apply);
  };
  const unbind = () => {
    if (!bound) return;
    bound = false;
    document.removeEventListener("focusin", focusin, true);
    document.removeEventListener("focusout", focusout, true);
    document.removeEventListener("pointerdown", pointerdown, true);
    document.removeEventListener("input", apply, true);
    narrow?.removeEventListener?.("change", apply);
  };

  // every sweep: the core may have put a new dock in (another chat — it opens at rest unless its field has the focus), or
  // filled or emptied the field itself (a draft, a sent message)
  const hook = () => {
    if (!on()) return;
    bind();
    const d = dock();
    if (d && !d.classList.contains("clean-rest") && !engaged) engaged = !!field(d)?.contains(document.activeElement);
    apply();
  };
  const reset = () => {
    unbind();
    engaged = false;
    last = null;
    for (const d of document.querySelectorAll(".dock-inner.clean-rest")) d.classList.remove("clean-rest");
  };
  return { hook, reset };
}
