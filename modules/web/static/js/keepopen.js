// A <details> the owner opened stays open when its view is rebuilt: Settings and the schedule are drawn anew with every
// core snapshot that changes them, and a fresh <details> starts closed. Call it right after creating the element; the key names the block
// in its view ("hubs:more"), `open` is the state before the owner has touched it; then(open) — what else a press does.
import { keptOpen, named, on } from "./parts.js";
const state = new Map();
export function keepOpen(d, key, open = false, then = null) {
  d.open = state.has(key) ? state.get(key) : open;
  on(keptOpen(named(d, key)), "toggle", "open:" + key, (n) => { const was = state.get(key) ?? open; state.set(key, n.open); if (n.open !== was) then?.(n.open); });
}
// open a block by its key before it is drawn (a link elsewhere that leads to an opened row)
export function setOpen(key, open = true) { state.set(key, open); }
