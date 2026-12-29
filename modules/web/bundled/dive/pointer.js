// The hub's own pointer and the light on what it touches: every deed of the voice on the page is seen - which row was opened,
// which switch pressed, which field written in. It flies from the plate, or from where it stands, so that deeds in a row are
// one pointer going from target to target; the deed does not wait for it to land. A target that is not on the screen (a row
// past the edge of the list, the list of a phone behind a chat) gets none. The numbers and the curve: a response of the
// system that starts at once (ease-out, under 300 ms); with "reduce motion" the light alone, no flight.
const FLY = 280;       // ms of a flight
const STAY = 900;      // ms the light stands once the deed is done
const EASE = "cubic-bezier(.23,1,.32,1)";
const calm = matchMedia("(prefers-reduced-motion: reduce)");

// what is seen of a node: its box within the screen and whatever clips it; null - nothing, or something lies over it
export function seenBox(node) {
  if (!node?.isConnected || !node.getClientRects().length) return null;
  const r = node.getBoundingClientRect();
  let [x, y, x2, y2] = [Math.max(0, r.left), Math.max(0, r.top), Math.min(innerWidth, r.right), Math.min(innerHeight, r.bottom)];
  for (let up = node.parentElement; up && up !== document.body; up = up.parentElement) {
    if (getComputedStyle(up).overflow === "visible") continue;
    const c = up.getBoundingClientRect();
    [x, y, x2, y2] = [Math.max(x, c.left), Math.max(y, c.top), Math.min(x2, c.right), Math.min(y2, c.bottom)];
  }
  if (x2 - x < 6 || y2 - y < 6) return null;
  const at = document.elementFromPoint((x + x2) / 2, (y + y2) / 2);
  if (at && !at.closest(".dive") && !node.contains(at) && !at.contains(node) && !node.closest("label")?.contains(at)) return null;
  return { x, y, width: x2 - x, height: y2 - y };
}

// from() - where it comes from when it stands nowhere: the plate's sign
export function createPointer({ root, light, pointer, from }) {
  let timer = 0, frame = 0, held = false, node = null, flight = null;
  const spot = (b) => [b.x + b.width * 0.55, b.y + b.height * 0.55], to = ([x, y]) => `translate(${x}px, ${y}px)`;
  function put(b) {
    Object.assign(light.style, { left: `${b.x}px`, top: `${b.y}px`, width: `${b.width}px`, height: `${b.height}px` });
    pointer.style.transform = to(spot(b));
  }
  function gone() { clearTimeout(timer); cancelAnimationFrame(frame); held = false; node = null; root.removeAttribute("data-aim"); }
  function last(ms) { clearTimeout(timer); timer = setTimeout(gone, ms); }
  // the page moves under it (a list that folds, a feed that grows): it stays on its target
  function follow(was = "") {
    frame = requestAnimationFrame(() => {
      if (!node) return;
      const r = node.getBoundingClientRect(), now = [r.x, r.y, r.width, r.height].join(), b = now === was ? null : seenBox(node);
      if (b) put(b);
      follow(now);
    });
  }
  // hold - it stands until rest(); stay - for so long. true - there is a target on the screen, and it is on its way there
  function aim(target, { hold = false, stay = STAY } = {}) {
    const b = seenBox(target);
    if (!b) { if (node) last(0); return false; }
    const shown = root.hasAttribute("data-aim"), now = getComputedStyle(pointer).transform, s = from();
    const start = shown && now !== "none" ? now : to([s.x + 8, s.y + 8]);
    clearTimeout(timer); cancelAnimationFrame(frame); flight?.cancel();
    node = target; held = hold;
    put(b); light.style.borderRadius = getComputedStyle(target).borderRadius;
    root.setAttribute("data-aim", "");
    if (!calm.matches && pointer.animate) flight = pointer.animate([{ transform: start, opacity: shown ? 1 : 0.4 }, { transform: to(spot(b)), opacity: 1 }], { duration: FLY, easing: EASE });
    light.animate?.([{ opacity: 0 }, { opacity: 1 }], { duration: 120, easing: "ease" });
    if (!hold) last(FLY + stay);
    follow();
    return true;
  }
  return { aim, gone, rest() { if (held) { held = false; last(STAY); } } };
}
