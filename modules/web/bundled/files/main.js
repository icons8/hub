// "Files" — the library of every agent's files: what agents sent you, wrote, named in their answers, and what you
// attached (core/library.py gathers them from the feeds, modules/web/library.py answers /api/library). A preinstalled
// plugin: a view of the ☰ menu (#/x/files), on the place of the feed; the groups by agent on the left (on a phone — a
// choice above the tiles), the tabs by type with their counts, the page's search field, tiles or a list.
import * as lib from "./lib.js";
import { on, place, redraw, stay, written } from "/static/js/parts.js";   // what changed is written into what stands
import registerPanel from "./panel.js";   // a chat's "Files" panel, from the chat's "More" menu

let hub = null;
const el = (...a) => hub.el(...a);
const q = { group: "all", type: "all", q: "", sort: "new" };
let view = localStorage.getItem("hub.files.view") === "list" ? "list" : "grid";
let data = null, items = [], loading = false, root = null, parts = null, typed = null, more = null;

function query(page) {
  return { ...q, snap: page ? data?.snap : null, page: page || 0 };
}

// every request has a number: an answer is drawn only when it answers the latest one (a search typed fast, a tab
// clicked while a page loads — the newest query wins, none is dropped)
let asked = 0;
async function fetchPage(page = 0) {
  if (page && loading) return;   // the next page waits for the one in flight; a new query does not
  const mine = ++asked;
  loading = true;
  const got = await lib.load(query(page));
  if (mine !== asked) return;
  loading = false;
  if (got.error || got.off) { data = { ...(data || {}), error: got.error, off: got.off }; return paint(); }
  if (got.expired) return reload();   // the server forgot our snapshot: a new one from the first page
  if (got.building && items.length) return;   // a re-read of the live part (a scrub) asked for the next page: the shown tiles stay
  if (!page) items = [];
  data = got;
  items = items.concat(got.items || []);
  paint();
  nearEnd();
}

function reload() { items = []; data = data && { ...data, items: [], page: 0 }; return fetchPage(0); }

// the end of the list is in view already (a short list, or it was reached while a request ran): the next page now
function nearEnd() {
  const s = parts?.sentinel;
  if (!s || !data?.more || loading || !s.isConnected) return;
  if (s.getBoundingClientRect().top < innerHeight + 600) fetchPage((data.page || 0) + 1);
}

// while the view is open: the history is still being gathered — the first page again soon (it grows); afterwards only
// a look at what came since (the pill), without touching the tiles already shown
const GATHER_MS = 3000, PEEK_MS = 30000, STILL = 10;   // STILL looks with no progress: it is stuck, look rarely
const WAIT_MS = 700;   // the server has no tiles yet (its own first read, the live part): a look costs it nothing, the tiles come at once
let timer = null, still = 0, seen = null;
const gathering = () => {
  if (data?.building) return true;   // the page's first read of the journal is not done yet
  const p = data?.progress;
  return !!p && (!p.live || p.done < p.total);
};
async function peek() {
  if (!data?.snap || loading) return;
  const got = await lib.load({ ...query(0), snap: data.snap });
  if (got.error || got.off || got.building) return;   // a re-read of the live part (a scrub): the shown tiles stay
  if (got.expired) { if ((data.page || 0) === 0) reload(); else { data.changed = Math.max(1, data.changed || 0); paint(); } return; }
  if (got.changed !== data.changed || JSON.stringify(got.progress) !== JSON.stringify(data.progress)) {
    data.changed = got.changed;
    data.progress = got.progress;
    paint();
  }
}
function tick() {
  clearTimeout(timer);
  const p = JSON.stringify(data?.progress || null) + (data?.building ? "b" : "");
  still = p === seen ? still + 1 : 0;
  seen = p;
  const gap = data?.building ? WAIT_MS : GATHER_MS;
  const fast = gathering() && still * gap < STILL * GATHER_MS;   // stuck for as long as STILL looks of the gathering pace
  timer = setTimeout(async () => {
    if (!root?.isConnected) return;
    // gathering: the first page again while the owner has not scrolled past it; a longer list keeps its tiles, the
    // pill says what came
    // still no tiles (the server's first read, the live part): only the first page can bring them — peek has no snapshot
    if (data?.building || (fast && (data?.page || 0) === 0)) await fetchPage(0);
    else await peek();
    tick();
  }, fast ? gap : PEEK_MS);
}
// opened: the first page, then the looks — chosen by its answer. Chosen before it, with nothing known yet, they were the
// slow ones, and a library still gathering stayed empty behind the "new files" pill
function begin() {
  clearTimeout(timer);
  reload().then(() => { if (root?.isConnected) tick(); });
}

function setQ(k, v) {
  if (q[k] === v) return;
  q[k] = v;
  if (k === "group" || k === "q") q.type = "all";   // another set of files; a new order keeps the tab
  reload();
}

// the left column: every file, the recent, what was sent to you, each agent (its executors under it), the removed, folders
function groupRow(id, label, n, icon) {
  const b = el("button", "flib-group");
  b.type = "button";
  b.setAttribute("aria-current", String(q.group === id));
  if (icon) b.append(hub.icon(icon));
  b.append(el("span", "flib-gname", label));
  if (n != null) b.append(el("span", "flib-n", String(n)));
  return on(b, "click", "group:" + id, () => setQ("group", id));
}

function groupList(g) {
  const out = [groupRow("all", hub.t("web.library.all"), g?.all, "file"), groupRow("recent", hub.t("web.library.recent"), null, "clock"),
    groupRow("sent", hub.t("web.library.sent"), g?.sent, "send")];
  if (g?.agents?.length) {
    out.push(el("h4", "flib-h", hub.t("web.library.agents")));
    for (const a of g.agents) {
      out.push(groupRow("agent:" + a.name, a.name, a.n));
      if (a.executors && (q.group === "agent:" + a.name || q.group === "executors:" + a.name)) {
        const sub = groupRow("executors:" + a.name, hub.t("web.library.executors"), a.executors);
        sub.classList.add("flib-sub");
        out.push(sub);
      }
    }
  }
  if (g?.removed) out.push(groupRow("removed", hub.t("web.library.removed"), g.removed, "close"));
  out.push(el("h4", "flib-h", hub.t("web.library.folders")));
  const folders = el("a", "flib-group");
  folders.href = lib.filesHome();
  folders.target = "_blank";
  folders.rel = "noopener";
  folders.append(hub.icon("dir"), el("span", "flib-gname", hub.t("web.library.project_folders")));
  out.push(folders);
  return out;
}

// a phone: the groups are a choice above the tiles
function groupSelect(g) {
  const s = el("select", "flib-select flib-groups");
  s.setAttribute("aria-label", hub.t("web.library.group"));
  const add = (id, label) => { const o = el("option", null, label); o.value = id; o.selected = q.group === id; s.append(o); };
  add("all", hub.t("web.library.all"));
  add("recent", hub.t("web.library.recent"));
  add("sent", hub.t("web.library.sent"));
  for (const a of g?.agents || []) add("agent:" + a.name, hub.t("web.library.agent_n", { name: a.name, count: a.n }));
  if (g?.removed) add("removed", hub.t("web.library.removed"));
  if (![...s.options].some((o) => o.selected)) {   // chosen on a wide screen and not in this list: its executors, a gone agent
    const [kind, name] = q.group.split(/:(.*)/);
    add(q.group, kind === "executors" ? `${name}: ${hub.t("web.library.executors")}` : name || q.group);
  }
  return on(s, "change", "group", (n) => setQ("group", n.value));
}

// the way out, back to where the section was opened from (a chat, the list; the page keeps it — open's ctx.close):
// × at the end of the head on a wide screen, "‹" before the title on a phone, Esc on both
let closeView = null;
function leave() {
  if (closeView) closeView(); else location.hash = "#/sessions";
}
function exitButton(cls, icon, label) {
  const b = el("button", "flib-ib " + cls);
  b.type = "button";
  b.setAttribute("aria-label", label);
  b.title = label;
  b.append(hub.icon(icon));
  return on(b, "click", "leave", leave);
}
const FIELD = "input, textarea, select, [contenteditable], [role=menu], .menu, dialog";
function onKey(e) {
  if (e.key !== "Escape" || e.defaultPrevented || !root?.isConnected || !/^#\/x\/files(\?|$)/.test(location.hash)) return;
  if (document.querySelector("dialog[open], #flib-viewer") || e.target.closest?.(FIELD)) return;   // its own Esc first
  e.preventDefault();
  leave();
}

function headTools() {
  const box = el("div", "flib-tools");
  const sort = el("select", "flib-select");
  sort.setAttribute("aria-label", hub.t("web.library.sort"));
  const names = { new: hub.t("web.library.sort_new"), old: hub.t("web.library.sort_old"), name: hub.t("web.library.sort_name") };
  for (const k of ["new", "old", "name"]) {
    const o = el("option", null, names[k]);
    o.value = k;
    o.selected = q.sort === k;
    sort.append(o);
  }
  on(sort, "change", "sort", (n) => setQ("sort", n.value));
  const toggle = (v, icon, label) => {
    const b = el("button", "flib-ib");
    b.type = "button";
    b.setAttribute("aria-pressed", String(view === v));
    b.setAttribute("aria-label", label);
    b.title = label;
    b.append(hub.icon(icon));
    return on(b, "click", "view:" + v, () => { view = v; localStorage.setItem("hub.files.view", v); paint(); });
  };
  box.append(sort, toggle("grid", "board", hub.t("web.library.view_grid")), toggle("list", "menu", hub.t("web.library.view_list")));
  return box;
}

// nothing to show yet (no answer, the server still reading, a query asked): grey boxes, not an empty page
// gathering with no match (a search, a side that keeps failing) is "nothing found" with its tabs, not boxes for ever
const waiting = () => !items.length && !data?.error && !data?.off && (!data || loading || !!data.building);

function status() {
  if (data?.error) {
    const p = el("div", "flib-empty");
    const again = el("button", "btn quiet", hub.t("web.library.retry"));
    again.type = "button";
    again.addEventListener("click", reload);
    p.append(el("p", null, hub.t("web.library.failed")), again);
    return p;
  }
  if (data?.off) return el("div", "flib-empty", hub.t("web.library.off"));
  if (waiting()) return lib.skeleton(hub);
  if (!items.length && !loading && data && !gathering()) {
    const e = el("div", "flib-empty");
    e.append(el("h3", null, q.q || q.group !== "all" ? hub.t("web.library.none_found") : hub.t("web.library.empty")),
      el("p", null, hub.t("web.library.empty_hint")));
    return e;
  }
  return null;
}

function notes() {
  const out = [];
  const p = data?.progress;
  if (p && (!p.live || p.done < p.total)) {
    out.push(el("div", "flib-note", hub.t("web.library.gathering", { done: p.done, total: p.total })));
  }
  if (data?.changed) {
    const b = el("button", "flib-pill", hub.t("web.library.new_files", { count: data.changed }));
    b.type = "button";
    b.addEventListener("click", reload);
    out.push(b);
  }
  return out;
}

function paint() {
  if (!root) return;
  if (!parts) {
    parts = { side: el("nav", "flib-side"), main: el("section", "flib-main"), head: el("div", "flib-top"),
      tabs: el("div", "flib-filters"), notes: el("div", "flib-notes"), body: el("div", "flib-body"), sentinel: el("div", "flib-more") };
    parts.side.setAttribute("aria-label", hub.t("web.library.groups"));
    parts.main.append(parts.head, parts.tabs, parts.notes, parts.body, parts.sentinel);
    root.replaceChildren(parts.side, parts.main);
    root.classList.add("flib");
    more?.disconnect();
    more = new IntersectionObserver((es) => {
      if (es.some((e) => e.isIntersecting) && data?.more && !loading) fetchPage((data.page || 0) + 1);
    }, { rootMargin: "600px" });
    more.observe(parts.sentinel);
  }
  const g = data?.groups;
  redraw(parts.side, groupList(g));
  const title = el("h2", "flib-title", hub.t("web.library.title"));
  redraw(parts.head, [exitButton("flib-back", "back", hub.t("web.menu.back")), title, typed ? stay(typed.node) : "",
    headTools(), exitButton("flib-close", "close", hub.t("web.library.close_viewer"))]);
  // no "All 0" before the count; a new query keeps the last counts while it is asked. The group choice (a phone's) stands in
  // one row with the tabs
  redraw(parts.tabs, [groupSelect(g), waiting() && !data?.counts ? "" : lib.tabs(hub, data?.counts, q.type, (k) => setQ("type", k))]);
  redraw(parts.notes, notes());
  const shown = status() || grid();
  if (parts.body.firstChild !== shown || parts.body.childNodes.length !== 1) parts.body.replaceChildren(shown);
}

// the tiles keep their nodes by file: the next page only adds its own, a look or a new query rebuilds only the tiles
// that changed (a picture already on screen is not loaded and decoded again) — hundreds of tiles redrawn at every
// page were long tasks on a phone
let shelf = null, drawn = [];   // the grid or list on screen and its tiles in order: [{ key, sig, node }]
function grid() {
  const cls = view === "list" ? "flib-list" : "flib-grid";
  if (shelf?.className !== cls) { shelf = el("div", cls); drawn = []; }
  const list = () => items, old = new Map(drawn.map((d) => [d.key, d]));
  const next = items.map((it) => {
    const sig = JSON.stringify(it) + lib.ago(hub, it.ts);
    const d = old.get(it.key);
    return d?.sig === sig ? d : { key: it.key, sig, node: written(d?.node, lib.tile(hub, it, { list, row: view === "list" })) };
  });
  if (next.length >= drawn.length && drawn.every((d, i) => next[i] === d)) shelf.append(...next.slice(drawn.length).map((d) => d.node));
  else place(shelf, next.map((d) => d.node));
  drawn = next;
  return shelf;
}

export default function register(h) {
  hub = h;   // its styles come with the manifest ("css"): on the page before the first draw
  hub.addView({
    id: "files", title: hub.t("web.library.title"), subtitle: hub.t("web.library.hint"), icon: "dir", ownBack: true,
    search: { placeholder: hub.t("web.library.search"), query(text) { setQ("q", text.trim()); } },
    render(r) {
      if (root !== r) {
        root = r;
        parts = null;
        shelf = null;
        if (hub.capabilities?.viewSearch && hub.searchField) {   // a phone: the page's search field is not beside the view
          typed = hub.searchField({ placeholder: hub.t("web.library.search"), text: q.q, mic: false,
            onInput(text) { setQ("q", text.trim()); } });
          typed.node.classList.add("flib-search");
        }
        paint();
        if (!data) begin();   // opened by its address: the first draw comes without show()
      }
    },
    show() { begin(); },
    hide() { clearTimeout(timer); },
    open(r, params, ctx) {   // "All the agent's files" of a chat's panel: hub.go("files", { group: "agent:<name>" })
      if (typeof ctx?.close === "function") closeView = ctx.close;
      if (typeof params?.group === "string" && params.group && params.group !== q.group) { q.group = params.group; q.type = "all"; reload(); }
    },
  });
  document.removeEventListener("keydown", onKey);   // a registration made again keeps one listener
  document.addEventListener("keydown", onKey);
  if (hub.capabilities?.sessionActions) registerPanel(hub);   // an older page has no item in the chat's menu for it
}
