// The place in a list across a redraw. The scroll number alone slides the list: a row that left or came above the visible
// part moves everything below it, and the number put back overwrote the browser's own anchoring (Safari has none). So the
// first few leaf rows in view are remembered with their place in the list (and the order of all the rows), and after the redraw
// the list moves like the browser's anchoring would: by the shift of the first of them that is still there. Rows that came or
// went (a group opened, executors, "N more") move what is below them, not the view. Only a row that changed its place by
// itself (a task re-sorted by rank) is not followed: among the rows that were in the list before and are now, those outside
// the longest run that kept their order moved by themselves. None of the remembered rows stays — the list keeps its number.
// A theme that holds the list itself (Clean's "Sort by last message", clean.js holdView) gets the old number back and does the rest
const LEAF = "li[data-s], li[data-m], li[data-f], li[data-q], li[data-more]", KINDS = ["s", "m", "f", "q", "more"], EDGE = 5;
const rowKey = (li) => { const k = KINDS.find((x) => li.dataset[x] !== undefined); return k + ":" + li.dataset[k]; };
const inList = (list, li) => li.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop;
export function placeOf(list) {
  const rows = [], all = [], box = list.getBoundingClientRect();
  if (!list.scrollTop || document.documentElement.classList.contains("th-clean-recent")) return { top: list.scrollTop, rows, all };
  for (const li of list.querySelectorAll(LEAF)) {
    const key = rowKey(li);
    all.push(key);
    if (rows.length >= EDGE) continue;   // the keys of all the rows are the order; only the first few in view are measured
    const b = li.getBoundingClientRect();
    if (b.height && b.bottom > box.top && b.top < box.bottom) rows.push({ key, was: inList(list, li) });
  }
  return { top: list.scrollTop, rows, all };
}
// the rows that moved by themselves: of those in both lists (before, in the old order) the ones outside the longest run of
// increasing new places, found by patience sorting in O(n log n); a row that came or went is in only one list and takes no part
function movedByThemselves(before, keys) {
  const at = new Map(keys.map((k, i) => [k, i])), kept = [], tails = [], prev = [];
  for (const k of before) {
    const x = at.get(k);
    if (x === undefined) continue;
    let lo = 0, hi = tails.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (at.get(kept[tails[mid]]) < x) lo = mid + 1; else hi = mid; }
    prev[kept.length] = lo ? tails[lo - 1] : -1;
    tails[lo] = kept.length;
    kept.push(k);
  }
  const still = new Set();
  for (let i = tails.length ? tails[tails.length - 1] : -1; i >= 0; i = prev[i]) still.add(kept[i]);
  return new Set(kept.filter((k) => !still.has(k)));
}
export function putBack(list, spot) {
  const now = [...list.querySelectorAll(LEAF)], keys = now.map(rowKey), moved = movedByThemselves(spot.all, keys);
  const index = new Map(keys.map((k, i) => [k, i]));
  let shift = 0;
  for (const r of spot.rows) {
    const li = now[index.get(r.key)];
    if (!li || moved.has(r.key) || !li.getBoundingClientRect().height) continue;
    shift = Math.round(inList(list, li) - r.was);
    break;
  }
  if (list.scrollTop !== spot.top + shift) list.scrollTop = spot.top + shift;
}
