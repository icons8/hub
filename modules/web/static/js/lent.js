// Pictures and videos stay in the feed's rows while a row is built again. The build gives out one node per picture and per video
// (feed.js pic, player), and that node stands in the row on the page. Taken into the new row and put back into the old one, it
// changed the feed on every snapshot: a few thousand elements were restyled for a feed where nothing had changed. So the build
// gets a marker of its place (parts.js stay), the first one too: a row says the same whether its picture is on the page yet or not
import { stay } from "./parts.js";
let live = null, building = false;

// make() is a build of the feed drawn into `feed` (null: a new one)
export function lending(feed, make) {
  live = feed;
  building = true;
  try { return make(); } finally { live = null; building = false; }
}
export const liveFeed = () => live;
// a node made once and kept through the redraws (a question's card), though it is made in a build of the feed: what it waits for
// comes into it by itself, no redraw will make it anew
let once = false;
export function madeOnce(make) {
  once = true;
  try { return make(); } finally { once = false; }
}
export const madeAnew = () => !!live && !once;
// one that did not load is a new node in every build (feed.js pic): it says the same as the one that stands, until it has loaded
export function lent(node) {
  if (!building) return node;
  const m = stay(node);
  if (node.classList.contains("broken")) m.dataset.stay = "broken";
  return m;
}
// a guess at a picture that failed after its row was built ahead (feed.js thumbs) stays out, and so does its empty box
export function withoutGone(row) {
  for (const m of row.querySelectorAll?.("i[data-stay]") || []) {
    if (!m.standFor?.dataset?.gone) continue;
    const box = m.parentElement;
    m.remove();
    if (!box.children.length) box.remove();
  }
  return row;
}
// A media node that was moved is laid out again a frame later in Safari (a lazy image gets its place later), and until then the
// row is shorter by the media's height: the layout read that keeps the reader's place sees the rows above cut, scrolls up by that
// height, and a browser without scroll anchoring (Safari) does not carry the view back when the media is there again. So there a
// row built again keeps its height. held(row) before it is written into; what it gives, after
const ANCHORLESS = !globalThis.CSS?.supports?.("overflow-anchor", "auto"), HOLD_MAX = 5000;
const media = (row) => [...row.querySelectorAll("img, video")];
export function held(row, hold = ANCHORLESS) {
  const was = hold ? media(row).map((m) => [m, m.parentNode]) : [], now = performance.now(), since = row.__holdSince || now;
  if (!was.length || now - since >= HOLD_MAX) return null;
  const h = row.getBoundingClientRect().height;
  return (node) => {
    const is = media(node);
    if (!(h > 0) || (is.length === was.length && was.every(([m, p], i) => is[i] === m && m.parentNode === p))) return;   // all in their places
    node.style.minHeight = h + "px";
    node.__holdSince = since;
    untilLaidOut(node, since);
  };
}
// The height is kept for as long as the row's media is not laid out again: two frames at least, and until every picture is
// loaded and every video has its size (over a network a moved picture is fetched again, it takes hundreds of ms), but not
// longer than HOLD_MAX since the first hold (a row held at the next redraw is measured with its hold: the time carries over,
// otherwise a picture that never loads would keep the row tall for as long as the session has events)
const laidOut = (m) => (m.tagName === "VIDEO" ? m.readyState > 0 || !!m.error : m.complete);
function untilLaidOut(row, t0) {
  let frames = 0;
  const step = () => {
    if (row.__holdSince !== t0) return;
    if (++frames > 2 && !(row.isConnected && media(row).some((m) => !laidOut(m))) || performance.now() - t0 > HOLD_MAX) {
      row.__holdSince = 0;
      row.style.removeProperty("min-height");
      if (!row.getAttribute("style")) row.removeAttribute("style");
    } else requestAnimationFrame(step);
  };
  requestAnimationFrame(step);
}
