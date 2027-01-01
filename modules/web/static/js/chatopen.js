// The phone app: a row of the list pressed, its chat on the screen. Two things make it sooner.
//   - Its feed is asked for as the finger comes down, not after it has left: the answer is often here before the chat is drawn,
//     and after a pause the connection to the hub is made anew meanwhile. A finger that only scrolls the list opens nothing and
//     marks nothing read: the feed is taken, and the page does not count it as looked at (timeline.js sync, ahead)
//   - The chat is drawn first and comes in over the list; the list, which it covers, is drawn when it has come to rest. The
//     width and the direction are read before anything changes: read in between, each makes the browser lay the page out again
import { S, renderChat, renderRest } from "./state.js";
import { sync } from "./timeline.js";
import { comeIn, room, syncSwipeBack } from "./swipeback.js";
import { arriving, onPhone } from "./inphone.js";

let last = 0;
const LATE = 1500;   // ms: the end of a motion that never came does not hold the list for more

// draw(how) — the change of the page; how — the redraw to make it with
export function openOver(draw) {
  const app = document.getElementById("app"), at = room(), mine = ++last;
  draw(renderChat);
  const rest = () => { if (mine === last) { arriving(false); renderRest(); } };
  arriving(true);
  const came = app.dataset.view === "session" && comeIn(at, rest);
  syncSwipeBack();   // the finger's strip: after the writes of the motion, so they are laid out once
  setTimeout(rest, came ? LATE : 0);   // "reduce motion", a session that is not there: nothing moves
}

document.addEventListener("pointerdown", (e) => {
  if (!e.isPrimary || !onPhone() || !S.snap) return;
  const row = e.target.closest?.("#list li > .srow")?.parentElement.dataset, name = row?.s || row?.m || row?.f;
  if (name) sync(name, true);
}, { capture: true, passive: true });
