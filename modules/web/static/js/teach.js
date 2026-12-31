// The line under a result that offers a direction or a specialist (core/teach.py: the snapshot's `teach`; POST /api/teach). One
// node for all it says, right after the row it is about: only its words and its buttons change, so it neither jumps nor is read
// out twice (the feed is a live region already). What the core has not decided yet or could not be told - "Setting up...", a
// refusal, no answer - is this page's alone and gives way to the first snapshot that says something else.
import { el } from "./dom.js";
import { post } from "./api.js";
import { S, render } from "./state.js";
import { t } from "./i18n.js";
import { keyOf } from "./feed.js";
import { isOpen, setOpen } from "./fold.js";

const CALM = 400;        // ms after a change: the second press of a double click would fall on the button that has just come
const LONG = 30000;      // a press the core took and nothing followed: the way to try once more
const now = () => S.snap?.teach || null;
let line = null, words = null, acts = null, sig = "", swapped = 0;
let own = null;          // {id, was: the state it was pressed in, does, st: "wait" | "folder" | "net", error}
let begun = null;        // the offer that stood there when the page was loaded
let allowed = 0, told = 0;   // the offer this page has shown; the one it has told the core of
let hubs = false, plate = "", newcomer = "";

const node = () => {
  if (line) return line;
  line = el("div", "row teach");
  line.dataset.key = "teach";
  const g = el("span", "g"), b = el("div", "b");
  g.setAttribute("aria-hidden", "true");
  words = el("span", "teach-say");
  acts = el("span", "teach-acts");
  b.append(words, acts);
  line.append(g, b);
  line.addEventListener("click", (e) => { if (performance.now() - swapped < CALM) { e.stopImmediatePropagation(); e.preventDefault(); } }, true);
  new IntersectionObserver(look, { threshold: [0, .5, .99, 1] }).observe(line);
  return line;
};
// what the rows may be seen in: in the phone app the feed goes on under the head and the field, and Clean's tab of the folder stands
// over the field (the same two edges as clean.js lgMeasure)
const sight = (f) => {
  const m = f.closest("main"), r = f.getBoundingClientRect(), at = (css) => m?.querySelector(css)?.getBoundingClientRect();
  return { top: Math.max(r.top, at(":scope > .head")?.bottom ?? r.top), bottom: Math.min(r.bottom, ...[at(":scope > .dock"), at(":scope > .dock .stat-left")].filter((x) => x?.height).map((x) => x.top)) };
};
// seen - the whole of it was in sight. A scroll under the field changes nothing for the observer: it is looked at then too
function look() {
  const o = now(), f = o && !o.shown && o.state === "open" && told !== o.id && line?.isConnected && document.visibilityState === "visible" && line.closest(".feed");
  if (!f) return;
  const r = line.getBoundingClientRect(), w = sight(f);
  if (r.height && r.top >= w.top - 1 && r.bottom <= w.bottom + 1) seen();
}
// nor does a dock that grows shorter (the field folds, the queue leaves) over a feed that stands still
const lower = new ResizeObserver(look);
let docks = [];
function watchDock() {
  const all = [...document.querySelectorAll("main > .dock, main > .dock .stat-left")];
  if (all.length === docks.length && all.every((n, i) => n === docks[i])) return;
  lower.disconnect();
  docks = all;
  docks.forEach((n) => lower.observe(n, { box: "border-box" }));
}
let looks = 0;
document.addEventListener("scroll", () => { looks ||= requestAnimationFrame(() => { looks = 0; look(); }); }, { capture: true, passive: true });
// the chat opens at its "New" mark (main.js lineTop): the line under the last answer comes in whole, while the mark stays in sight
export function roomFor(f, mark, top) {
  if (!line?.isConnected || !f.contains(line) || line.nextElementSibling) return top;
  const w = sight(f), at = f.scrollTop, need = line.getBoundingClientRect().bottom + at - w.bottom + 12;
  return need > top && need <= mark.getBoundingClientRect().top + at - w.top - 16 ? need : top;
}
// the second press of a double click beside the new button takes the focus away from it
document.addEventListener("mousedown", (e) => {
  const r = line?.isConnected && performance.now() - swapped < CALM && line.getBoundingClientRect();
  if (r && e.clientY > r.top - 60 && e.clientY < r.bottom + 60) e.preventDefault();
}, true);
document.addEventListener("visibilitychange", look);
function seen() {
  const o = now();
  told = o.id;
  post("/api/teach", { id: o.id, action: "shown" }).then((r) => { if (r.error && r.status !== 409) told = 0; });
}

// the third, the fourth, then a number; under the hub's own words the helper is spoken of, not "me"
const offers = (at) => {
  if (now().kind === "direction") return hubs ? t("web.teach.offer_direction_hub", at) : t("web.teach.offer_direction", at);
  if (at.n === 3) return hubs ? t("web.teach.offer_specialist_hub", at) : t("web.teach.offer_specialist", at);
  if (at.n === 4) return hubs ? t("web.teach.offer_specialist_hub_4", at) : t("web.teach.offer_specialist_4", at);
  return hubs ? t("web.teach.offer_specialist_hub_n", at) : t("web.teach.offer_specialist_n", at);
};
function said(o) {
  const at = { folder: o.name, name: o.session, n: o.n };
  if (own?.st === "folder") return t("web.teach.failed", { error: own.error });
  if (own?.st === "net") return t("web.teach.failed_net");
  if (o.state === "declined") return t("web.teach.declined", at);
  if (o.state !== "made") return offers(at);
  if (o.kind === "specialist") return t("web.teach.made_specialist", at);
  return o.session === o.name ? t("web.teach.made_direction", at) : t("web.teach.made_direction_named", at);
}
function buttons(o) {
  const b = (label, cls, act) => { const x = el("button", cls, label); x.type = "button"; x.addEventListener("click", act); return x; };
  const no = () => b(t("web.teach.no"), "btn quiet linkbtn", () => press("no"));
  if (own?.st === "wait" && own.does === "yes") { const x = b(t("web.teach.wait"), "btn", () => {}); x.setAttribute("aria-disabled", "true"); return [x]; }
  if (own?.st === "folder" || own?.st === "net") return [b(t("web.teach.again"), "btn", () => press(own.does)), ...(own.does === "yes" ? [no()] : [])];
  if (o.state === "made") return [b(t("web.teach.open"), "btn", () => { location.hash = `#/s/${encodeURIComponent(o.session)}`; })];
  if (o.state === "declined") return [b(t("web.teach.undo"), "btn", () => press("undo"))];
  return [b(o.kind === "direction" ? t("web.teach.yes_direction") : hubs ? t("web.teach.yes_specialist_hub") : t("web.teach.yes_specialist"), "btn", () => press("yes")), no()];
}
async function press(does) {
  const o = now();
  if (!o || own?.st === "wait") return;
  const mine = own = { id: o.id, was: o.state, does, st: "wait" };
  draw();
  const r = await post("/api/teach", { id: o.id, action: does });
  if (own !== mine) return;   // a snapshot has said more meanwhile
  if (!r.error) { setTimeout(() => { if (own === mine) { own.st = "net"; draw(); } }, LONG); return; }
  if (r.data?.code === "teach_over") { own = null; render(); return; }   // settled elsewhere: the snapshot says how
  own.st = r.data?.code === "teach_folder" ? "folder" : "net";
  own.error = r.error;
  draw();
}

function draw() {
  const o = now();
  if (!o) return;
  if (own && (own.id !== o.id || own.was !== o.state)) own = null;
  const next = JSON.stringify([o.id, o.kind, o.name, o.session, o.n, o.state, own?.st, own?.does, own?.error, hubs]);
  if (next === sig) return;
  const fresh = !sig.startsWith(`[${o.id},`), had = !!line?.contains(document.activeElement), wide = own?.st === "wait" && acts?.firstChild?.offsetWidth;
  sig = next;
  node();
  swapped = performance.now();
  words.textContent = said(o);
  acts.replaceChildren(...buttons(o));
  if (wide) acts.firstChild.style.minWidth = `${wide}px`;
  if (had && !fresh) acts.firstChild.focus({ preventScroll: true });
}

// The feed of the hub with the line in it: nodes - its rows, items - what they show
export function withTeach(s, nodes, items) {
  const o = s.kind === "hub" ? now() : null;
  if (s.kind !== "hub") return nodes;
  if (S.snap) begun ??= o?.id || 0;
  if (!o) { gone(); return nodes; }
  const it = items.find((x) => x.seq === o.at && (x.kind === "reply" || x.kind === "out")), key = it && keyOf(it);
  const i = it ? nodes.findIndex((n) => n.dataset?.key === key) : -1;
  if (i < 0) return nodes;
  // they are writing: a new line does not come over it; one they have seen stays, after a reload too
  if (allowed !== o.id && !(o.shown && begun === o.id) && o.state === "open" && (document.getElementById("msg")?.value || S.drafts[s.name] || "").trim()) return nodes;
  allowed = o.id;
  hubs = it.kind !== "reply";
  const face = o.state === "made" ? null : nodes[i].querySelector(".byline .av");
  if (face) plate = getComputedStyle(face).getPropertyValue("--c-head-bg").trim() || plate;
  if (o.state === "made" && sig && !sig.includes('"made"') && sig.startsWith(`[${o.id},`)) arrived(o);
  draw();
  requestAnimationFrame(watchDock);
  return [...nodes.slice(0, i + 1), node(), ...nodes.slice(i + 1)];
}
function gone() {
  if (line?.contains(document.activeElement)) document.getElementById("msg")?.focus({ preventScroll: true });
  sig = "";
  own = null;
}

// The helper has moved to another shelf of the list: its row wears the colour of its character for a moment. By a rule of its own:
// the list writes its rows anew with every snapshot. On a phone the list is not on the screen: it waits for its first showing
const light = document.head.appendChild(el("style"));
function arrived(o) {
  newcomer = o.session;
  const shelf = o.kind === "direction" ? "directions" : "agents";
  if (!isOpen(shelf)) setOpen(shelf, true);
  shine();
}
function shine() {
  const app = document.getElementById("app");
  if (!newcomer || matchMedia("(max-width: 760px)").matches && app?.dataset.view !== "list") return;
  const row = `#list li[data-s="${CSS.escape(newcomer)}"] .srow`;
  light.textContent = `${row} { --teach-fresh: ${plate || "var(--accent)"}; animation: teach-fresh 2.2s ease-out both; }\n@media (max-width: 760px) { ${row} { border-radius: 12px !important; } }`;
  newcomer = "";
  setTimeout(() => { light.textContent = ""; }, 2400);
}
new MutationObserver(shine).observe(document.getElementById("app") || document.body, { attributes: true, attributeFilter: ["data-view"] });
