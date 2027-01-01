// "Asleep or failed" at the end of the list: a group folded by default. On a hub of hundreds of sessions its rows were two
// thirds of the page's nodes, built anew on every event for nobody to see — megabytes of garbage a second, which a tab left
// open for a day grew to hundreds of megabytes on. Folded, it is its heading alone; opening it draws the rows in the same step.
import { chevron, el } from "./dom.js";
import { onPhone } from "./inphone.js";
import { t } from "./i18n.js";
import { part, within } from "./parts.js";

// The group opens by itself for a session in it that is open (chat), and for a search (query). Folded by hand
// it stays folded for that one
let foldedFor = null, openFor = null;
// In the phone app the list is not beside the chat but a screen before it, so an open chat is no reason to open the group; and
// one left open (by hand, by a search that is over) is folded when a chat is opened: its hundreds of rows were laid out anew
// with every move between chats, for as long as the page lived
const SEARCH = "?";
export function restOpen(open, query, chat) {
  const was = openFor, phone = onPhone();
  const why = openFor = query ? SEARCH + query : phone ? null : chat;
  if (why !== null) return foldedFor !== why;
  return open && !(phone && (was?.startsWith(SEARCH) || document.getElementById("app")?.dataset.view === "session"));
}

// n — how many are in it; open — restOpen(); fill() — the parts of its content; redraw() — the list anew. The node is one for as
// long as the page lives. The press opens it here and not in the browser: "toggle" comes a task later, and the group would stand
// empty for a frame
let det = null;
export function restGroup(n, open, fill, redraw) {
  det ||= made(redraw);
  det.open = open;
  return within("resting", det, [part("head", { n, open }, head), ...(open ? fill() : [])]);
}
function head({ n, open }) {   // the same look as group headings
  const sum = el("summary", "sgroup-h");
  sum.append(chevron(open), el("span", "gt", t("web.sidebar.group_resting")), el("span", "gcount", String(n)));
  return sum;
}
function made(redraw) {
  const d = el("details", "resting");
  d.addEventListener("click", (e) => {
    if (e.target.closest?.("summary")?.parentElement !== d) return;
    e.preventDefault();
    d.open = !d.open;
    foldedFor = d.open ? null : openFor;
    redraw();
  });
  d.addEventListener("toggle", () => { if (d.open !== !!d.querySelector(":scope > ul")) redraw(); });   // opened by something else than a press
  return d;
}
