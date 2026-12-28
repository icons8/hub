// Where the plate of voice control lies: over the page, never on the header, the field or a card. The page's size and places
// stay as they are; the plate looks for a free place itself, and keeps the one it has while that one is free.
const GAP = 8;
const TALL = 44;   // px kept for the plate

const over = (a, b) => Math.max(0, Math.min(a.right, b.right) - Math.max(a.left, b.left)) * Math.max(0, Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top));

// area: where it may lie; size: { width, height }; busy: rects it must not cover; from: "top" | "bottom" — where the search
// begins; was — its place now. → { x, y }: the middle of its top edge
export function spot({ area, size, busy, from = "top", was = null }) {
  const width = Math.min(size.width, area.right - area.left), height = Math.max(size.height, TALL);
  const x = (area.left + area.right) / 2;
  const covers = (y, x_ = x) => { const me = { left: x_ - width / 2, right: x_ + width / 2, top: y, bottom: y + height }; return busy.reduce((n, r) => n + over(me, r), 0); };
  const first = area.top + GAP, last = Math.max(first, area.bottom - GAP - height);
  // the place it has, wherever the middle of the page is now: left only when it does not fit there or covers something
  if (was && was.x - width / 2 >= area.left && was.x + width / 2 <= area.right && was.y >= first && was.y <= last && !covers(was.y, was.x)) return was;
  // the ends, and right under and right over everything it must not cover
  const tries = [first, last, ...busy.flatMap((r) => [r.bottom + GAP, r.top - GAP - height])].filter((y) => y >= first && y <= last);
  tries.sort((a, b) => (from === "top" ? a - b : b - a));
  let best = null;
  for (const y of tries) {
    const n = covers(y);
    if (!n) return { x, y };
    if (!best || n < best.n) best = { y, n };
  }
  return { x, y: best.y };   // no free place: where it covers least
}

const seen = (n) => n.offsetWidth > 0 && n.offsetHeight > 0;
const rect = (n) => n.getBoundingClientRect();
const CONTROLS = "button, input, select, textarea, a[href], [role=button], [role=switch], h1, h2";
// what can be pressed inside a node, in a page of its own too ("Files" is one): its rects are counted from that page's corner
function controls(node) {
  const own = [...node.querySelectorAll(CONTROLS)].filter(seen).map(rect);
  const inner = [...node.querySelectorAll("iframe")].filter(seen).flatMap((f) => {
    let all = [];
    try { all = [...f.contentDocument.querySelectorAll(CONTROLS)].filter(seen); } catch {}   // a page of another site
    const { left, top } = rect(f);
    return all.map(rect).map((r) => ({ left: r.left + left, right: r.right + left, top: r.top + top, bottom: r.bottom + top }));
  });
  return [...own, ...inner];
}

// the page as it stands now → what spot() asks for. dialog — the window on top of the page, if there is one
export function lay(dialog) {
  const area = { left: 0, right: innerWidth, top: inset("top"), bottom: innerHeight - inset("bottom") };
  if (dialog) {
    const d = rect(dialog), whole = d.height > innerHeight - 2 * (TALL + 2 * GAP);
    return { area, busy: whole ? controls(dialog) : [d], from: "top" };
  }
  const main = document.getElementById("main"), side = [...document.querySelectorAll(".side")].find(seen);
  const pop = [...document.querySelectorAll("#nav-extra, [role=menu]")].filter(seen).map(rect);
  if (side && rect(side).width > innerWidth * 0.8) return { area, busy: controls(side), from: "top" };
  if (!main || !seen(main)) {   // a phone's list of sessions: its rows scroll, what stands over and under them does not
    const list = document.getElementById("list"), box = list && seen(list) ? rect(list) : area;
    return { area: { ...area, top: Math.max(area.top, box.top), bottom: Math.min(area.bottom, box.bottom) }, busy: pop, from: "bottom" };
  }
  const m = rect(main);
  const at = { left: Math.max(0, m.left), right: Math.min(innerWidth, m.right), top: Math.max(area.top, m.top), bottom: Math.min(area.bottom, m.bottom) };
  // a session: its header, field and cards; any other page: its header and whatever can be pressed there
  const bars = [...main.children].filter((n) => !n.matches(".feed, .drop") && seen(n) && n.offsetHeight < m.height / 2).map(rect);
  const inside = document.getElementById("msg") ? [...main.querySelectorAll(".feed .card")].filter(seen).map(rect) : controls(main);
  return { area: at, busy: [...bars, ...inside, ...pop], from: "top" };
}

// the room a phone keeps for its own bars (the page takes it whole there)
let probe = null;
function inset(side) {
  if (!probe) { probe = document.createElement("div"); probe.style.cssText = "position:fixed;visibility:hidden;pointer-events:none;width:0;height:0;padding:env(safe-area-inset-top) 0 env(safe-area-inset-bottom)"; }
  if (!probe.isConnected) document.body.append(probe);
  return parseFloat(getComputedStyle(probe)[side === "top" ? "paddingTop" : "paddingBottom"]) || 0;
}
