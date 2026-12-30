// The feed's pictures and videos are the same nodes across redraws (feed.js pic, player). Kept after their chat is left, such
// a node kept the whole feed it stood in — a node holds its tree — so every chat visited with a picture in it stayed in the
// page's memory. A second after a chat is left its media are taken out of their old rows, and only the OFF_PAGE used last
// are kept, so that going back does not load them anew; a tab in the background keeps none.
import { building } from "./ahead.js";
import { filesOrigin } from "./origin.js";
import { verQuery } from "./sentfile.js";
import { S, renderLive } from "./state.js";

const OFF_PAGE = 40;
export const pics = new Map();      // key → nodes
export const players = new Map();   // event seq → <video>

const letGo = (node) => {
  if (node.tagName !== "VIDEO") return;
  node.pause();
  node.removeAttribute("src");   // a video off the page keeps what it has buffered until it is told to let go
  node.load();
};
export function tidyMedia(most = OFF_PAGE) {
  if (building()) return tidySoon(most);
  const off = [];
  for (const [map, key, list] of [...[...pics].map(([k, l]) => [pics, k, l]), ...[...players].map(([k, v]) => [players, k, [v]])])
    if (!list.some((n) => n.isConnected)) off.push([map, key, list]);
  off.forEach(([map, key, list], i) => {
    for (const n of list) n.remove();
    if (i >= off.length - most) return;
    map.delete(key);
    list.forEach(letGo);
  });
}
// also called by the feed when it holds many (feed.js pic): the rows of a chat open for days leave its feed one by one
let soon = 0;
export const tidySoon = (most) => { clearTimeout(soon); soon = setTimeout(tidyMedia, 1000, most); };
addEventListener("hashchange", () => tidySoon());
document.addEventListener("visibilitychange", () => { if (document.hidden && S.snap) tidyMedia(0); });

// an image that failed to load: the feed remembers that too, otherwise each re-render would show its placeholder (alt —
// a line of text) for the duration of three requests, and everything above it would jump
export const pictureFrom = new Map();   // path → where it loaded from: "own", "raw", "none"
const missedAt = new Map(), missedFirst = new Map();
export const MISS_RECHECK = 30000, SOON = 60000;
// how long until a picture that was not there is tried again: one named a moment ago is being made now, every redraw looks for it
export const missWait = (path) => (Date.now() - (missedFirst.get(path) ?? Date.now()) < SOON ? 0 : MISS_RECHECK);
export function missed(path) {
  if (!missedFirst.has(path)) missedFirst.set(path, Date.now());
  if (missedFirst.size > 500) missedFirst.delete(missedFirst.keys().next().value);
  pictureFrom.delete(path);
  pictureFrom.set(path, "none");
  missedAt.set(path, Date.now());
  if (pictureFrom.size > 500) pictureFrom.delete(pictureFrom.keys().next().value);
}
export function recheck(path) {
  if (Date.now() - (missedAt.get(path) || 0) < MISS_RECHECK) return;
  missedAt.set(path, Date.now());
  const probe = new Image();
  probe.onload = () => { if (pictureFrom.get(path) === "none") pictureFrom.delete(path); };   // it appeared — pick it up from the next snapshot
  probe.src = `${filesOrigin()}/raw?path=${encodeURIComponent(path)}`;
}

// the image comes from the page (/api/file: files the session showed to the owner; "Files" serves remote tailnet
// clients only the project folders); if that fails — from "Files", as before (on this machine it sees the whole disk)
// A second error after the src swap may be a late one from the first address (the image from "Files" is loading
// meanwhile) — "not found" only if the fallback address does not load in a probe either
// The page remembers where the image loaded from: the feed is rebuilt on every snapshot, and without this each
// re-render would ask /api/file again and flicker until the swap
// the address of a picture carries the number of its message's event (sentfile.js verQuery); the number is part of the
// node's key too: one message keeps its node across re-renders, a later one loads anew
export function picture(img, path, ver, failed = null) {
  const own = "/api/file?path=" + encodeURIComponent(path) + verQuery(ver), raw = `${filesOrigin()}/raw?path=${encodeURIComponent(path)}${verQuery(ver)}`;
  img.addEventListener("load", () => {
    img.classList.remove("broken");
    pictureFrom.delete(path);
    pictureFrom.set(path, img.dataset.raw ? "raw" : "own");
    if (pictureFrom.size > 500) pictureFrom.delete(pictureFrom.keys().next().value);
  });
  img.addEventListener("error", () => {
    if (!img.dataset.raw) {
      img.dataset.raw = "1";
      img.src = raw;
    } else if (failed && !img.dataset.checked) {
      img.dataset.checked = "1";
      const probe = new Image();
      probe.onerror = () => { missed(path); failed(); };
      probe.src = raw;
    }
  });
  // already known missing — a badge at once and a single request, in case it has appeared
  if (failed && pictureFrom.get(path) === "none") {
    img.classList.add("broken");
    img.dataset.raw = img.dataset.checked = "1";
    img.addEventListener("load", () => { if (!img.isConnected) renderLive(); });   // it is here: the row on the page has the badge
  }
  if (pictureFrom.get(path) === "raw") img.dataset.raw = "1";
  img.src = img.dataset.raw ? raw : own;
}
