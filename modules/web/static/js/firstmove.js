// The one trip of the first run (js/first.js): the character of the pressed task moves from the first screen to its row in the
// feed, the rest of the screen fades. Transform and opacity only; "less motion" — none of it. And the guard: for 300 ms
// after the feed changed under a finger a second press goes to nobody.
const INOUT = "cubic-bezier(0.77, 0, 0.175, 1)", OUT = "cubic-bezier(0.23, 1, 0.32, 1)";
const HOLD = 300, LIFT = 15000;   // ms: a press that brings no row in LIFT has nothing to move
let from = null, moved = -1e9, shown = false;

const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const box = (n) => n.getBoundingClientRect();

// the screen as it stands at the press: where its faces are, and a copy of it to fade
export function lift(screen) {
  if (!screen?.isConnected) return;
  const feed = screen.closest(".feed"), faces = new Map();
  for (const n of screen.querySelectorAll("[data-face]")) faces.set(n.dataset.face, box(n));
  from = { screen, feed, faces, at: performance.now(), r: box(screen), f: box(feed), copy: screen.cloneNode(true) };
}

function ghost(gone, landedFaces) {
  const { copy, r, f } = gone, hole = document.createElement("div");
  hole.className = "first-ghost";
  hole.inert = true;
  hole.setAttribute("aria-hidden", "true");
  const { font } = getComputedStyle(document.querySelector("main .feed-inner"));   // it stood in the feed: the feed's size of words
  hole.style.cssText = `left:${f.left}px;top:${f.top}px;width:${f.width}px;height:${f.height}px`;
  hole.style.font = font;
  copy.style.cssText = `position:absolute;box-sizing:border-box;margin:0;left:${r.left - f.left}px;top:${r.top - f.top}px;width:${r.width}px`;
  copy.removeAttribute("data-key");
  for (const n of copy.querySelectorAll("[data-face]")) if (landedFaces.has(n.dataset.face)) n.style.visibility = "hidden";
  hole.append(copy);
  document.body.append(hole);
  hole.animate([{ opacity: 1 }, { opacity: 0 }], { duration: 160, easing: OUT, fill: "forwards" });
  setTimeout(() => hole.remove(), 180);
}

// after a redraw: the screen left — its faces travel to where they stand now, the words beside them come when they are there
export function landed(inner) {
  const here = !!inner.querySelector(".first-start");
  if (here) { shown = true; return; }
  if (!shown) return;
  shown = false;
  moved = performance.now();
  const who = [...inner.querySelectorAll(".first-who")].at(-1);
  if (document.activeElement === document.body || !document.activeElement) {   // the pressed row is gone: the block, never a button in it
    const n = inner.querySelector(".first-sign") || who;
    if (n) { n.tabIndex = -1; n.focus({ preventScroll: true }); }
  }
  const gone = from;
  from = null;
  if (calm() || !gone || performance.now() - gone.at > LIFT) return;
  const now = new Map([...inner.querySelectorAll(".first-who [data-face]")].filter((n) => gone.faces.has(n.dataset.face)).map((n) => [n.dataset.face, n]));
  ghost(gone, now);
  for (const [id, n] of now) {
    const a = gone.faces.get(id), b = box(n);
    if (!a.width || !b.width) continue;
    const dx = a.x + a.width / 2 - b.x - b.width / 2, dy = a.y + a.height / 2 - b.y - b.height / 2;
    n.classList.add("moving");
    n.animate([{ transform: `translate(${dx}px, ${dy}px) scale(${a.width / b.width})` }, { transform: "none" }], { duration: 500, easing: INOUT })
      .finished.catch(() => {}).then(() => n.classList.remove("moving"));
    n.closest(".first-who")?.lastChild.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 200, delay: 380, easing: OUT, fill: "backwards" });
  }
}

export function guard(on) {
  addEventListener("hub-first-moved", () => { moved = performance.now(); });
  addEventListener("click", (e) => {
    if (performance.now() - moved < HOLD && on()) { e.stopPropagation(); e.preventDefault(); }
  }, true);
}
