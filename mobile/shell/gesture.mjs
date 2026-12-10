// Removing a hub is a gesture, the way each system does it (the rows carry no cross): on iOS a row swiped to the left
// shows a red "Remove" behind it, on Android a long press selects the row and the top bar turns into "Selected: 1" with
// a bin. What the finger means is decided here, without the screen (node --test checks it); app.js only moves the row.

export const REVEAL = 88;   // the width of the red button behind a swiped row (iOS)
export const SLOP = 10;     // a finger that moved less than this is still a tap or a press
export const PRESS = 500;   // a long press, ms (Android's own timeout)

// which way a drag goes once it left the slop: "x" — the row's, "y" — the list's scroll, "" — not yet known
export function axis(dx, dy) {
  if (Math.hypot(dx, dy) < SLOP) return "";
  return Math.abs(dx) > Math.abs(dy) ? "x" : "y";
}

// the row's offset under the finger: from where it started (closed or open), never to the right; past the button the
// row follows the finger, so a long swipe reads as "remove"
export function offset(dx, wasOpen) {
  return Math.min(0, (wasOpen ? -REVEAL : 0) + dx);
}

// what the release does: "ask" — a full swipe (past half the row) asks at once, as Mail does; "open" — the button stays
// shown; "close". A quick flick counts by its speed (px/ms, negative — to the left), either way, and comes first: a
// flick to the right closes the row wherever the finger let go, past half of it too
export function release(off, width, speed = 0) {
  if (speed > 0.5) return "close";
  if (off < -width / 2) return "ask";
  if (off < -REVEAL / 2 || speed < -0.5) return "open";
  return "close";
}

// Android's selection: one row at a time ("Selected: 1"); a tap on another row while selecting moves the selection,
// a tap on the selected one ends it
export function select(selected, id) {
  return selected === id ? "" : id;
}
