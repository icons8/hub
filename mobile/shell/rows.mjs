// A hub's row in the list: the tap that opens the hub, the swipe that shows "Remove" behind it (iOS) and the long press
// that selects it (Android). What the finger means is decided in gesture.mjs; this file wires it to the row's elements
// and keeps the open row. It touches nothing but the row it is given, so node --test runs it on fake elements.
import { axis, offset, PRESS, release, REVEAL, SLOP } from "./gesture.mjs";

const SPAN = 80;   // ms of the finger's last moves a release's speed is measured over

// platform: "ios" | "android"; open(hub), askRemove(hub, li), choose(hub) — what the gestures do; selecting() — is a
// row selected now (Android); rtl() — the page reads right to left: the swipe is mirrored, toward the line's end
export function rowGestures({ platform, open, askRemove, choose, selecting,
  rtl = () => globalThis.document?.documentElement?.dir === "rtl" }) {
  let openLine = null;   // iOS: the row whose "Remove" is shown
  // gesture.mjs thinks left to right: right to left, the finger's x and the row's offset are mirrored
  const side = () => (rtl() ? -1 : 1);

  // a gesture that ended on a row eats the click its own touch ends with. Only that one: iOS sends no click after a
  // touch that moved (a swipe, a scroll), so a mark left by it would eat the next real tap — the next touch starts
  // clean, and a mark older than a second (a key's click) is not the gesture's
  const eat = (face) => { face.dataset.eaten = String(Date.now()); };
  const eaten = (face) => {
    const at = Number(face.dataset.eaten);
    delete face.dataset.eaten;
    return at > 0 && Date.now() - at < 1000;
  };

  function openRow(li) {
    if (openLine && openLine !== li) closeRow(openLine);
    openLine = li;
    li.classList.add("open");
    li.style.removeProperty("--reveal");   // the button settles at its own width, however far the finger went
    li.querySelector(".face").style.transform = `translateX(${-REVEAL * side()}px)`;
  }

  function closeRow(li) {
    if (!li) return;
    li.classList.remove("open");
    const face = li.querySelector(".face");
    face.style.transform = "";
    li.style.removeProperty("--reveal");
    if (openLine === li) openLine = null;
  }

  // iOS: a swipe to the left (to the right, right to left) shows "Remove"; a full swipe asks at once
  function swipe(li, face, hub) {
    let g = null;
    face.addEventListener("pointerdown", (e) => {
      if (e.button !== 0) return;
      delete face.dataset.eaten;
      // the list drawn anew (a card came, back from "By address") took the open row off the page: nothing is open
      if (openLine && !openLine.isConnected) openLine = null;
      // a tap anywhere while another row is open only closes it
      if (openLine && openLine !== li) { closeRow(openLine); eat(face); return; }
      const s = side();
      g = { x: s * e.clientX, y: e.clientY, s, open: li.classList.contains("open"), ax: "", off: 0, id: e.pointerId,
        trail: [{ x: s * e.clientX, t: e.timeStamp }] };
    });
    face.addEventListener("pointermove", (e) => {
      if (!g || e.pointerId !== g.id) return;
      const x = g.s * e.clientX;
      const dx = x - g.x;
      if (!g.ax) {
        g.ax = axis(dx, e.clientY - g.y);
        if (g.ax === "x") { face.setPointerCapture(e.pointerId); li.classList.add("dragging"); }
        if (g.ax === "y") { g = null; return; }
      }
      if (g.ax !== "x") return;
      g.off = offset(dx, g.open);
      // the speed over the moves of the last SPAN ms, not the last move alone: a finger trembles as it lets go. Only
      // moves that young count, so a pause is not part of a flick after it; with one move left, its own step decides
      g.trail.push({ x, t: e.timeStamp });
      while (g.trail.length > 2 && e.timeStamp - g.trail[0].t > SPAN) g.trail.shift();
      const first = g.trail[0];
      g.speed = (x - first.x) / Math.max(1, e.timeStamp - first.t);
      face.style.transform = `translateX(${g.s * g.off}px)`;
      li.style.setProperty("--reveal", `${Math.max(REVEAL, -g.off)}px`);
    });
    const end = (e) => {
      if (!g || e.pointerId !== g.id) return;
      const was = g;
      g = null;
      li.classList.remove("dragging");
      if (!was.ax) {
        if (was.open) { closeRow(li); eat(face); }
        return;
      }
      eat(face);   // the click a drag ends with does not open the hub
      if (e.type === "pointercancel") return closeRow(li);
      const what = release(was.off, li.clientWidth, was.speed || 0);
      if (what === "close") return closeRow(li);
      openRow(li);
      if (what === "ask") askRemove(hub, li);
    };
    face.addEventListener("pointerup", end);
    face.addEventListener("pointercancel", end);
  }

  // Android: a long press selects the row; the top bar offers the bin. Selecting draws the list anew, so the click the
  // same touch ends with comes to the new row, which carries no mark: the finger lifted after a selection is remembered
  // to take that one click. A click with no lift of its own (Enter, TalkBack) is a choice and goes through
  let pickedAt = 0;   // a selection made by the touch still down
  let liftedAt = 0;   // that touch let go: its click is due
  const picked = (hub) => { pickedAt = Date.now(); choose(hub); };
  function press(li, face, hub) {
    let p = null;
    const stop = () => { if (p) clearTimeout(p.timer); p = null; };
    face.addEventListener("pointerdown", (e) => {
      delete face.dataset.eaten;
      pickedAt = liftedAt = 0;
      if (e.button !== 0 || selecting()) return;
      p = { x: e.clientX, y: e.clientY };
      p.timer = setTimeout(() => {
        p = null;
        if (!selecting()) picked(hub);
      }, PRESS);
    });
    face.addEventListener("pointermove", (e) => { if (p && Math.hypot(e.clientX - p.x, e.clientY - p.y) >= SLOP) stop(); });
    face.addEventListener("pointerup", (e) => {
      stop();
      if (pickedAt && e.button === 0) liftedAt = Date.now();
      pickedAt = 0;
    });
    face.addEventListener("pointercancel", () => { stop(); pickedAt = 0; });
    // the system's own long press (and a right click, Shift+F10): the same selection, no menu of the WebView
    face.addEventListener("contextmenu", (e) => {
      e.preventDefault();
      stop();
      if (!selecting()) picked(hub);
    });
  }

  // a row of the list: li holds the face (the button that opens the hub)
  function wire(li, face, hub) {
    if (platform === "ios") swipe(li, face, hub);
    else press(li, face, hub);
    face.addEventListener("click", () => {
      if (eaten(face)) return;
      const lifted = liftedAt && Date.now() - liftedAt < 1000;
      pickedAt = liftedAt = 0;
      if (lifted) return;   // the selecting touch's own click
      if (platform === "android" && selecting()) return choose(hub);
      open(hub);
    });
  }

  return { wire, openRow, closeRow, forget: () => { openLine = null; } };
}
