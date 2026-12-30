// The frame of a screen in the chat's place: a header and a scrolled feed with a page in it. One of each per screen, kept: what
// is inside is drawn by parts (parts.js), the frame stays on the page and with it the place the reader has scrolled to.
import { el } from "./dom.js";

const frames = new Map();
export function frame(id, { head = "head", page = "feed-inner" } = {}) {
  if (!frames.has(id)) {
    const f = { head: el("div", head), feed: el("div", "feed"), page: el("div", page) };
    f.feed.append(f.page);
    frames.set(id, f);
  }
  return frames.get(id);
}
