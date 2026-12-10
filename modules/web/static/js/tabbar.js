// The phone's tab bar (a screen up to 760 px, the hub's phone app among them): Chats · the plugins' tabs · Schedule ·
// Settings at the bottom of the root screens, as a phone's own apps have it — the sections no longer hide behind ☰. The
// bar is built once and its buttons stay the same nodes across snapshots (a press is not lost on a redraw). A screen of
// one chat has its own input at the bottom and no bar. A wide screen keeps ☰ as it was: the bar is not drawn there.
//
// The ☰ items that did not become tabs (Away, Usage, the plugin views without a tab, the sidebar.nav slot) move on a
// phone into "Settings" as the "Sections" group: the same live nodes (#nav-extra), not copies, so a plugin's item keeps
// its state. "Something to know" (the ☰ dot) is on the Settings tab.
import { $, el, icon, kit } from "./dom.js";
import { S } from "./state.js";
import { t } from "./i18n.js";
import { tabViews } from "./ext.js";

const narrow = matchMedia("(max-width: 760px)");
// the core's own tabs: the hub sprite's filled icons (Icons8 Forma Regular Filled), the same in every theme
const CORE = {
  chats: { hash: "#/sessions", icon: "tab-chats", title: () => t("web.tabs.chats") },
  schedule: { hash: "#/schedule", icon: "tab-clock", title: () => t("web.schedule.title") },
  settings: { hash: "#/settings", icon: "tab-settings", title: () => t("web.settings.tab.general") },
};

let bar = null;
const nodes = new Map();   // tab id -> { b, g, nm, c, sig }

// which tab the open screen belongs to: a view without a tab was opened from "Settings → Sections"
function currentTab(views) {
  const s = S.selected || "";
  if (s === ":schedule") return "schedule";
  if (s === ":settings" || s === ":updates" || s === ":kit") return "settings";
  if (s.startsWith(":x:")) return views.some((v) => v.id === s.slice(3)) ? `x:${s.slice(3)}` : "settings";
  return "chats";
}
// the bar stands on the root screens and on what opens from them; a chat (a session, a linked hub) has its input there
function onScreen() {
  if (!narrow.matches) return false;
  const s = S.selected || "";
  return $("app")?.dataset.view === "list" || /^:(schedule|settings|updates|kit|x:)/.test(s);
}

function tabNode(id, hash) {
  let n = nodes.get(id);
  if (n) return n;
  const b = el("a", "tab");
  b.href = hash;
  b.dataset.tab = id;
  // the whole cell is the press, the plate of the current tab is round the icon and the caption only
  const plate = el("span", "tab-in"), g = el("span", "tab-ico"), nm = el("span", "tab-nm"), c = el("span", "tab-count");
  plate.append(g, nm);
  b.append(plate);
  g.append(c);
  n = { b, g, nm, c, sig: null };
  nodes.set(id, n);
  return n;
}

function put(n, { title, sig, glyph, current, count = "", dot = "" }) {
  if (n.sig !== sig) { n.sig = sig; n.g.replaceChildren(glyph(), n.c); }
  if (n.nm.textContent !== title) n.nm.textContent = title;
  if (n.c.textContent !== count) n.c.textContent = count;
  n.c.hidden = !count;
  const label = count ? `${title}, ${count}` : title;
  if (n.b.getAttribute("aria-label") !== label) n.b.setAttribute("aria-label", label);
  if (current) n.b.setAttribute("aria-current", "page"); else n.b.removeAttribute("aria-current");
  if ((n.b.dataset.dot || "") !== dot) { if (dot) n.b.dataset.dot = dot; else delete n.b.dataset.dot; }
}

export function tabBar() {
  const app = $("app");
  if (!app) return;
  const show = onScreen();
  app.toggleAttribute("data-tabs", show);
  placeSections();
  if (!show && !bar) return;
  if (!bar) {
    bar = el("nav", "tabbar");
    bar.id = "tabbar";
    bar.setAttribute("aria-label", t("web.index.sections"));
    app.append(bar);
  }
  bar.hidden = !show;
  if (!show) return;
  const views = tabViews(), cur = currentTab(views);
  // the Settings tab carries the ☰ dot: yellow — something to know, red — no connection (api.js account())
  const state = $("navmenu")?.querySelector(".dot")?.dataset.s || "";
  const want = [
    ["chats", CORE.chats],
    ...views.map((v) => [`x:${v.id}`, v]),
    ["schedule", CORE.schedule],
    ["settings", CORE.settings],
  ].map(([id, x]) => {
    const n = tabNode(id, x.hash || `#/x/${x.id}`);
    const own = id.startsWith("x:");
    put(n, { title: own ? x.title : x.title(), current: cur === id, count: own ? x.badge : "",
      sig: own ? x.sig : x.icon + (kit.icons[x.icon] || ""), glyph: own ? x.icon : () => icon(x.icon),
      dot: id === "settings" && (state === "warn" || state === "off") ? state : "" });
    return n.b;
  });
  for (const [id, n] of nodes) if (!want.includes(n.b)) { n.b.remove(); nodes.delete(id); }
  want.forEach((b, i) => { if (bar.children[i] !== b) bar.insertBefore(b, bar.children[i] || null); });
}

// "Settings → Sections" on a phone: the ☰ menu's own box moves into the Settings screen (settings.js keeps a place for
// it), the items that are tabs (Settings itself, Schedule, a view with a tab) are hidden there by the CSS; on a wide
// screen, or away from Settings, the box goes back under ☰ as it was
function placeSections() {
  const box = $("nav-extra"), home = $("setnav-sections");
  if (!box) return;
  const tabs = new Set(tabViews().map((v) => v.id));
  for (const b of box.querySelectorAll(".srow.nav[data-view]")) b.toggleAttribute("data-tabbed", tabs.has(b.dataset.view));
  const inSettings = narrow.matches && home?.isConnected && S.selected === ":settings";
  if (inSettings) {
    if (box.parentElement !== home) home.append(box);
    box.hidden = false;   // a menu's closing may have hidden it on the way
    // nothing left once the tabs are out: the group has no heading of its own either
    home.hidden = ![...box.children].some((n) => n.id !== "conn" && !n.hasAttribute("data-tabbed") && !n.classList.contains("tab-nav"));
  } else if (box.parentElement === home || !box.parentElement) {
    box.hidden = true;
    $("list")?.before(box);
  }
}

// a field with the cursor in it (the phone's keyboard is up): the bar steps aside instead of riding over the field
document.addEventListener("focusin", (e) => {
  const f = e.target?.matches?.("input:not([type=checkbox], [type=radio], [type=button], [type=submit]), textarea, [contenteditable=''], [contenteditable=true]");
  document.documentElement.toggleAttribute("data-typing", !!f);
});
document.addEventListener("focusout", () => {
  queueMicrotask(() => { if (!document.activeElement?.matches?.("input, textarea, [contenteditable]")) document.documentElement.removeAttribute("data-typing"); });
});
narrow.addEventListener("change", () => tabBar());
