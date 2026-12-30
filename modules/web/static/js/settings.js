// Settings and service information (browsers are tucked away into settings, on a page for extra data).
// The side list holds only sessions and the schedule; everything else is here. As tabs: "About" (version, what's
// new, and what is not set up yet), "General" (the hub's main decisions + a single "Advanced"), "Modules" (what each gives, its toggle and
// settings), "Accounts", "Plugins", "Look" (everything kept in the browser: theme, size, feed), then the plugin
// tabs (hub.addSettings). Tabs with their own state (a search field, plugin tabs)
// are built once and not reset by new core snapshots.
import { aboutSection, aboutWarn, loadAbout, localEditsBand } from "./updates.js";
import { el, icon } from "./dom.js";
import { box, drawParts, given, live, on, part, stay } from "./parts.js";
import { frame } from "./screen.js";
import { goBack } from "./swipeback.js";   // the phone app: "back" moves the screen away
import { S, render, BRIEF, setBrief, setShortPaths, setFeedAtEnd, foldOn } from "./state.js";
for (const e of ["hub-modules", "hub-plugins", "hub-about", "hub-secrets"]) window.addEventListener(e, () => { if (S.selected === ":settings") render(); });
import { settingRow, agentRow, tickRow } from "./settingrow.js";
import { group as spGroup, foldRow } from "./setrows.js";
import { browsersDown } from "./browsers.js";
import { askModules, modulesSection } from "./modules.js";
import { pluginParts, pluginsWarn } from "./plugins.js";
import { accountsSection } from "./accounts.js";
import { secretsSection, refreshSecrets, secretsWarn } from "./secrets.js";
import { appSetupSection, checkWarn, setupOn } from "./setup.js";
import { codexSection } from "./codex.js";
import { engineParts, engineRows } from "./engines.js";
// Claude Code is on (a hub with Codex too has both sign-ins); a server without snap.engines — as a hub entirely on Codex
const claudeOn = () => !!engineRows().find((e) => e.id === "claude")?.allowed;
import { instancesSection, refreshInstances } from "./instances.js";
import { phoneSection, refreshPhone } from "./phone.js";
import { themesSection, groupHint, textSizeScreen, TEXT_SIZE_ADDRESS } from "./themes.js";
import { hubsSection, refreshHubs } from "./hubs.js";
import { settingsTabs, hasSettingsTab, hasView, pluginOptions, optionValue, setOption } from "./ext.js";
import { t } from "./i18n.js";
import { keepOpen } from "./keepopen.js";
import { canNotify, notifyDenied, notifyOn, setNotify } from "./notify.js";

const TAB = "hub.settingsTab";
const keep = {};   // id -> the node of a tab that draws itself (keep: made once, refresh() brings it up to date)
// built-in tabs are separate from plugin tabs: settingsTabs() draws those (plugin render)
const builtinTabs = () => [
  // no «Setup» tab: what is not set up yet (modules/setup) is a card on top of "About" — a page server without it (older,
  // before its restart) has none
  { id: "about", title: t("web.settings.tab.about"), make: () => (setupOn() ? withSetup(aboutSection()) : aboutSection()), ask: loadAbout,
    warn: () => aboutWarn() + (setupOn() ? checkWarn() : 0) },   // a failed hub check counts here, not as a band on top
  { id: "general", title: t("web.settings.tab.main"), parts: generalParts },   // right after "About"
  // «Accounts»: which engines run the sessions and the main one (spec d3155086 §3.2), each engine's sign-in and its pool of
  // accounts under its row — always here, in every build (a build without the pools has the engines' rows alone)
  ...(S.snap?.engines ? [{ id: "accounts", title: t("web.settings.tab.accounts"), parts: engineParts }]
    // a page server without snap.engines (an older one, before its restart): its Claude accounts and Codex as they were
    : [...(S.snap?.accounts === null || S.snap?.codex && !claudeOn() ? [] : [{ id: "accounts", title: t("web.settings.tab.accounts"), make: accountsSection }]),
      ...(S.snap?.codex ? [{ id: "codex", title: "Codex", make: codexSection }] : [])]),
  // the hub's vault (spec d2345345): here unless the owner turned it off (secrets.enabled: false in hub.json)
  ...((S.snap.settings || []).find((r) => r.key === "secrets.enabled")?.value === false ? []
    : [{ id: "secrets", title: t("web.settings.tab.secrets"), make: secretsSection, keep: true, refresh: refreshSecrets, warn: secretsWarn }]),
  // the hub bus (spec hubbus/ux §3.2): always here — without it the feature cannot be found
  { id: "hubs", title: t("web.settings.tab.hubs"), make: hubsSection, keep: true, refresh: refreshHubs },
  { id: "modules", title: t("web.settings.tab.modules"), make: modulesSection, ask: askModules, warn: () => (browsersDown() ? 1 : 0) },
  { id: "plugins", title: t("web.settings.tab.plugins"), parts: pluginParts, warn: pluginsWarn },
  { id: "theme", title: t("web.settings.tab.look"), parts: lookParts },   // theme, size, feed — all "in this browser"
];
// the side column groups the sections (Settings redesign 20A): the hub itself, what it connects to, what extends it, how
// it looks. A plugin's own tab (hub.addSettings) sits with the extensions
const PLACE = {
  about: ["hub", "info"], general: ["hub", "settings"],
  accounts: ["connect", "person"], codex: ["connect", "person"], secrets: ["connect", "key"], hubs: ["connect", "link"],
  modules: ["extend", "modules"], plugins: ["extend", "plugin"],
  theme: ["look", "palette"],
};
const GROUPS = [["hub", "web.settings.group_hub"], ["connect", "web.settings.group_connect"], ["extend", "web.settings.group_extend"],
  ["look", "web.settings.group_look"]];
// a plugin's tab: the group and the icon it asked for (hub.addSettings, 1.44), else with the extensions
const placeOf = (tab) => PLACE[tab.id] || [GROUPS.some(([g]) => g === tab.group) ? tab.group : "extend", tab.icon || "plugin"];
// a line under the section's title: what it is about (a plugin's own tab — its hint)
const SUBTITLE = {
  about: () => t("web.settings.sub_about"), general: () => t("web.settings.sub_general"),
  accounts: () => t(S.snap?.engines ? "web.settings.sub_connect" : "web.settings.sub_accounts"),
  codex: () => t("web.settings.sub_codex"), secrets: () => t("web.settings.sub_secrets"), hubs: () => t("web.settings.sub_hubs"),
  modules: () => t("web.settings.sub_modules"), plugins: () => t("web.settings.sub_plugins"), theme: () => t("web.settings.sub_look"),
};
const tabs = () => [...builtinTabs(), ...settingsTabs()];
export const sectionNames = () => (S.snap ? builtinTabs().map(({ id, title }) => ({ id, title })) : []);   // for voice control: what can be asked for
// the browser and the check come first, before the facts and «What's new»: on the app they are what the person comes here for
const withSetup = (about) => { about.prepend(stay(appSetupSection())); return about; };

// a plugin's hub.openSettings(tab) (1.28): the tab choice and memory live here, as with a click
// the sections that met in another one: their address (a link, a plugin's hub.openSettings) opens that one
const ALIAS = { engines: "accounts", codex: "accounts", critic: "accounts" };   // the critic's block is in «Accounts»
addEventListener("hub-open-settings", (e) => {
  let id = String(e.detail);
  if (ALIAS[id] && S.snap && !builtinTabs().some((x) => x.id === id)) id = ALIAS[id];   // no snapshot yet: refused below
  if (id === "x:usage" && hasView("usage")) {   // "Usage" left the tabs for a ☰ view next to "Flow": the old tab address leads there
    e.preventDefault();
    location.hash = "#/x/usage";
    return;
  }
  // whether the tab exists — without tabs(): that calls render() of every plugin's tabs
  if (!S.snap || !(builtinTabs().some((x) => x.id === id) || id.startsWith("x:") && hasSettingsTab(id.slice(2)))) return;
  e.preventDefault();
  openSection(id);
});

// checkboxes of the core (what to show in "Brief") and of plugins (hub.addOptions, API 1.12) — plugins and modules can
// add their own settings here; they live on the "Look" tab. The choice is per browser; sync() re-reads the values (a
// checkbox that was never touched follows the "Reactions" module)
// A group of switch rows (setrows.js): the group's short hint stands on the right of its heading, a longer one under it; the
// secondary ticks (adv) are behind the "Advanced" line of the group, which stays open once opened
function optionsGroup(id, title, hint, options, value, set) {
  const main = [], deepRows = [];
  const rows = options.map((o) => {
    const l = tickRow(o, value, set);
    (o.adv ? deepRows : main).push(l);
    return l;
  });
  const { action, line } = groupHint(hint);
  const deep = el("div", "sp-rows");
  deep.append(...deepRows);
  const more = deepRows.length ? foldRow(t("web.settings.advanced"), deep, "look:" + id) : null;   // the group id, not its title: the title is translated
  // a long list (a plugin with a dozen ticks): the first rows stay, the rest is one row away
  let rest = null;
  if (main.length > 8) {
    const hidden = main.splice(5), box = el("div", "sp-rows");
    box.append(...hidden);
    rest = foldRow(t("web.settings.options_more", { n: hidden.length }), box, "look:" + id + ":rest");
  }
  return spGroup(title, [line, ...main, rest, more], { action });
}

// hub settings (hub.json and the watchdog) — from the core allowlist (modules/web/settings.py): simple ones up front,
// the rest under "Advanced". A field the owner is currently in is not overwritten by a snapshot (parts.js)

// hint for a group — by the keys of its rows (the server returns the group title in the page language)
const hintOf = (rows) => (rows.some((r) => r.engine === "codex") ? t("web.settings.group_executors_codex_hint")   // Codex's pairs: no endpoint
  : rows.some((r) => r.key.startsWith("executors.")) ? t("web.settings.group_executors_hint") : null);

// "Notifications": a system notification on each new question that waits (notify.js) — on in the desktop app, a tick in a
// browser; the browser's refusal is said under the tick (its own site settings lift it, not the page)
const notifyGroup = () => optionsGroup("notify", t("web.notify.title"), t("web.notify.hint"),
  [{ key: "notify", label: t("web.notify.waiting"), ...(notifyDenied() ? { hint: t("web.notify.denied") } : {}) }],
  () => notifyOn(), async (_, on) => { await setNotify(on); render(); return notifyOn() === on; });

const generalRows = () => (S.snap.settings || []).filter((r) => !r.place?.startsWith("module:") && !["hidden", "look"].includes(r.place));
// the hub's settings of how texts look (place "look", e.g. how long card links live) — on "Look", after the feed
const lookRows = () => (S.snap.settings || []).filter((r) => r.place === "look");
function lookFields() {
  const nodes = lookRows().map((r) => {
    // the card links' lifetime reads as a row of the group named after it: its own label, a short line, the unit after the field
    if (r.key !== "question_links_days") return settingRow(r);
    const row = settingRow({ ...r, hint: t("web.settings.card_links_hint") }, t("web.settings.card_links_label"));
    row.querySelector("input")?.after(el("span", "sp-v", t("web.settings.card_links_unit")));
    return row;
  });
  return nodes.length ? [spGroup(t("web.settings.card_links_title"), nodes)] : [];
}
// a snapshot without place (core older than the page) — main fields by name, the rest under "Advanced"
const MAIN = ["title", "timezone", "executors.parallel", "permissions.auto_allow"];
const where = (r) => r.place || (MAIN.includes(r.key) ? "main" : "more");
function generalMain() {
  // the main rows in two groups, as in the design: the hub itself (its name, time zone, language) and the sessions (what they may
  // do, how many run at once); a row of the server's own group stays with the hub's
  const mainRows = generalRows().filter((r) => where(r) === "main");
  const hubGroup = mainRows.find((r) => r.key === "title")?.group;
  const groups = new Map([[hubGroup || t("web.settings.group_hub"), []], [t("web.settings.group_sessions"), []]]);
  for (const r of mainRows) groups.get(!hubGroup || r.group === hubGroup ? [...groups.keys()][0] : t("web.settings.group_sessions")).push(settingRow(r));
  const main = el("div", "settings-main");
  main.append(...[...groups].filter(([, nodes]) => nodes.length).map(([title, nodes]) => spGroup(title, nodes)));
  return main;
}
// one "Advanced" per tab, with group subheadings inside
function generalMore() {
  const rest = generalRows().filter((r) => where(r) !== "main");
  if (!rest.length) return [];
  const more = el("details", "set-more");
  keepOpen(more, "general:more");
  more.append(el("summary", null, t("web.settings.advanced")));
  for (const g of [...new Set(rest.map((r) => r.group))]) {
    const rows = el("div", "feed-opts");
    const mine = rest.filter((r) => r.group === g), hint = hintOf(mine);
    rows.append(...mine.filter((r) => !r.agent).map((r) => settingRow(r)));
    more.append(el("h4", "set-sub", g), ...(hint ? [el("p", "hint", hint)] : []), rows, ...agentsBlock(mine));
  }
  return more;
}
let instances = null, phone = null;

// The "Own pair per agent" block of the executors group: a line per agent (the server sends two rows each, model and effort)
function agentsBlock(rows) {
  const model = rows.filter((r) => r.agent && r.field === "model");
  if (!model.length) return [];
  const list = el("div", "feed-opts");
  list.append(...model.map((m) => agentRow(m, rows.find((r) => r.agent === m.agent && r.field === "effort"))));
  return [el("h5", "set-sub", t("web.settings.executors_agents")), el("p", "hint", t("web.settings.executors_agents_hint")), list];
}

function generalParts() {
  instances ||= instancesSection();   // the hubs of this machine, each with its password: its own state (the forms, a running install)
  phone ||= phoneSection();   // the phone through hub-connect: its own state (the QR shown, a pairing under way)
  refreshInstances();
  refreshPhone();
  return [box("general", "div", "settings-groups", [live("main", generalMain), given("instances", [instances]), given("phone", [phone]), live("more", generalMore),
    part("else", null, () => el("p", "hint", t("web.settings.where_else")))])];
}

// "Look": theme and text size (themes.js; a theme's own settings under its row), the "Brief" feed, plugin checkboxes
// (hub.addOptions without themes; plugins load after the page — their groups appear later)
let themes = null;
const pluginGroup = (g) => optionsGroup(g.ext, g.title, g.hint || t("web.settings.plugin_hint", { ext: g.ext }), g.options,
  (k) => optionValue(g.ext, k), (k, on) => setOption(g.ext, k, on));
const briefGroup = () => optionsGroup("brief", t("web.settings.look_brief"), t("web.settings.look_brief_note"),
  [...BRIEF, { key: "shortPaths", adv: true, label: t("web.brief.short_paths"),
    hint: t("web.brief.short_paths_hint") }, { key: "atEnd", adv: true, label: t("web.brief.at_end"), hint: t("web.brief.at_end_hint") }],
  (k) => (k === "shortPaths" ? S.shortPaths : k === "atEnd" ? S.feedAtEnd : k === "resolved" ? foldOn() : S.brief[k]),
  (k, on) => { if (k === "shortPaths") setShortPaths(on); else if (k === "atEnd") setFeedAtEnd(on); else setBrief(k, on); render(); });
function lookParts() {
  themes ||= themesSection();
  themes.sync();
  return [box("look", "div", "settings-groups", [given("themes", [themes]), live("brief", briefGroup), ...(canNotify() ? [live("notify", notifyGroup)] : []),
    box("plugins", "div", "settings-groups", pluginOptions().map((g) => part("plugin " + g.ext, [g.sig, g.options.map((o) => optionValue(g.ext, o.key))], () => pluginGroup(g)))),
    box("rows", "div", "look-rows", [live("rows", lookFields)])])];
}

// a plugin declared its ticks after "Look" was drawn: only the tab's groups are redrawn, not the page — a plugin that declares
// them in its own render (with a changing hint, say) would otherwise loop the page
addEventListener("hub-options", () => { if (S.selected === ":settings" && S.snap && look?.page.isConnected) drawPage(look); });

function current(list) {
  if (location.hash === "#/browsers") localStorage.setItem(TAB, "modules");   // old address — browsers are now under "Modules"
  if (["jev", "browsers"].includes(localStorage.getItem(TAB))) localStorage.setItem(TAB, "modules");
  if (localStorage.getItem(TAB) === "updates") localStorage.setItem(TAB, "about");
  const was = ALIAS[localStorage.getItem(TAB)];   // «Engines» and «Codex» met in «Accounts»: their old addresses lead there
  if (was && !list.some((x) => x.id === localStorage.getItem(TAB))) {
    if (/^#\/settings\/(engines|codex)$/.test(location.hash)) history.replaceState(null, "", `#/settings/${was}`);
    localStorage.setItem(TAB, was);
  }
  return list.find((x) => x.id === localStorage.getItem(TAB)) || list[0];
}

// One section on screen, chosen in the side column (Settings redesign 20A): #/settings/<id> is its address, the last one
// is remembered for a plain #/settings. On a phone #/settings is the list of sections and a section is the next screen
export function openSection(id) {
  localStorage.setItem(TAB, id);
  // explicit navigation: a focused field of the section would keep the view from re-rendering
  const a = document.activeElement;
  if (a?.closest?.("main .feed")) a.blur();
  const to = `#/settings/${encodeURIComponent(id)}`;
  if (location.hash !== to) { location.hash = to; return; }
  render();
}
// where "All sessions" (and Esc) leads: the session that was open before Settings, the list when there was none
let before = "";
export function rememberBeforeSettings(hash) { if (!/^#\/(settings|browsers|theme)\b/.test(hash || "")) before = hash || ""; }
export function leaveSettings() {
  query = "";   // the search of the sections starts empty next time
  const input = nav?.querySelector(".setnav-find input");
  if (input) input.value = "";
  location.hash = !narrowScreen.matches && before && before !== "#/sessions" ? before : "#/sessions";
}
export const narrowScreen = matchMedia("(max-width: 760px)");
// Esc: from the phone's own screen inside "Look" (the steps of the text size) back to "Look", from anywhere else out of Settings
// (a wide window has the group in "Look" and no such screen)
export function settingsEsc() { const to = settingsBackTo(); if (to === "#/settings/theme") location.hash = to; else leaveSettings(); }
// the window crossed the phone's width: the address of the screen that is no more goes to its section (without a step in the history)
export function settingsWidthChanged() { if (!narrowScreen.matches && location.hash === TEXT_SIZE_ADDRESS) location.replace("#/settings/theme"); }
// a phone at #/settings shows the list of sections (the side column as its own screen), not a section
// (#/browsers, the old address, is the Modules section)
// where "back" leads from a section of Settings on a phone: the phone's own screen inside "Look" (text size) to its section,
// any other section to the list of sections (the header's "‹" and the edge swipe both ask this)
export const settingsBackTo = () => narrowScreen.matches && location.hash === TEXT_SIZE_ADDRESS ? "#/settings/theme" : "#/settings";
export const settingsListScreen = () => narrowScreen.matches && !/^#\/(settings\/.|browsers$)/.test(location.hash);

const count = (tab) => { try { return Math.max(0, Number(tab.warn?.()) || 0); } catch { return 0; } };

// the side column while Settings are open: back, the title, a search through the settings, the sections by group. Built
// once and kept: its search field keeps the text and focus across snapshots, the sections are its parts
let nav = null, query = "";
function sideNav(list, cur) {
  const aside = document.querySelector("aside");
  if (!aside) return;
  if (!nav) {
    nav = el("nav", "setnav");
    nav.id = "setnav";
    nav.setAttribute("aria-label", t("web.settings.sections"));
    const back = el("button", "setnav-back");
    back.type = "button";
    back.append(icon("back"), el("span", null, t("web.nav.all_sessions")), el("kbd", null, "Esc"));
    back.addEventListener("click", leaveSettings);
    const find = el("label", "setnav-find");
    const input = el("input");
    input.type = "search";
    input.placeholder = t("web.settings.find");
    input.setAttribute("aria-label", t("web.settings.find"));
    input.autocomplete = "off";
    input.spellcheck = false;
    // tabs() draws every plugin's tab: once per keystroke
    const redo = () => { const l = tabs(); sideNav(l, current(l)); };
    input.addEventListener("input", () => { query = input.value; redo(); });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && input.value) { e.preventDefault(); e.stopPropagation(); input.value = ""; query = ""; redo(); }
      if (e.key === "Enter") { e.preventDefault(); nav.querySelector("[data-settings-tab]")?.click(); }
    });
    find.append(icon("search"), input);
    nav.append(back, el("h2", "setnav-title", t("web.settings.tab.general")), find, el("div", "setnav-groups"));
    aside.insertBefore(nav, aside.querySelector("#aside-foot"));
    watchChosen(nav);
  }
  const q = query.trim().toLocaleLowerCase();
  const shown = list.filter((tab) => !q || words(tab).some((w) => w.includes(q)));
  const groups = GROUPS.map(([g, key]) => ({ g, title: t(key), items: shown.filter((x) => placeOf(x)[0] === g)
    .map((x) => ({ id: x.id, title: x.title, icon: placeOf(x)[1], n: count(x), on: x.id === cur.id && !settingsListScreen() })) })).filter((x) => x.items.length);
  drawParts(nav.querySelector(".setnav-groups"), groups.length ? groups.map((x) => part(x.g, x, navGroup))
    : [part("none", null, () => el("p", "setnav-none", t("web.settings.find_none")))]);
  if (chosen !== cur.id) { chosen = cur.id; showChosen(); }
}
function navGroup({ g, title, items }) {
  const sec = el("div", "setnav-group");
  sec.setAttribute("role", "group");
  const head = el("p", "setnav-gt", title);
  head.id = `setnav-${g}`;
  // a group of one section of the same name ("Look" over "Look"): a theme may say it once (Clean hides the heading)
  if (items.length === 1 && items[0].title === title) head.dataset.same = "";
  sec.setAttribute("aria-labelledby", head.id);
  sec.append(head, ...items.map(navItem));
  return sec;
}
// the chosen section is in sight in a column lower than the sections: as Settings open, as another one is chosen, and when the
// column gets lower while it was in sight (a list the person scrolled away stays). A phone's list of sections has none chosen
let chosen = "";
const chosenItem = () => nav.querySelector("[aria-current=page]");
const showChosen = () => { if (!narrowScreen.matches) chosenItem()?.scrollIntoView({ block: "nearest" }); };
function watchChosen(box) {
  let was = 0;   // the height before this change; 0 — the sections were not on the screen
  new ResizeObserver(() => {
    const top = box.getBoundingClientRect().top, at = chosenItem()?.getBoundingClientRect();
    // typing in the search (a tablet's keyboard makes the column lower): the field scrolls with the sections, it stays in sight
    const typing = document.activeElement?.closest?.(".setnav-find");
    if (at && !typing && (!was || (at.top >= top - 1 && at.bottom <= top + was + 1))) showChosen();
    was = box.clientHeight;
  }).observe(box);
}
function navItem({ id, title, icon: sign, n, on: chosen }) {
  const b = el("button", "setnav-item");
  b.type = "button";
  b.dataset.settingsTab = id;
  b.setAttribute("aria-pressed", String(chosen));
  b.setAttribute("aria-selected", String(chosen));
  if (chosen) b.setAttribute("aria-current", "page");
  b.append(icon(sign), el("span", "setnav-nm", title));
  if (n) {
    const w = el("span", "setnav-warn", String(n));
    w.title = t("web.settings.needs_you");
    b.append(w);
  }
  b.append(el("span", "setnav-chev", ""));
  b.lastChild.append(icon("chevron"));
  return on(b, "click", id, () => openSection(id));
}
// what the search finds a section by: its title and line, and the names it holds (settings, modules, plugins, accounts)
function words(tab) {
  const snap = S.snap || {}, rows = snap.settings || [];
  const of = (r) => [r.label, r.hint, r.group].filter(Boolean);
  const extra = {
    general: () => generalRows().flatMap(of),
    theme: () => [...lookRows().flatMap(of), t("web.settings.look_brief"), ...BRIEF.map((b) => b.label)],
    modules: () => [...(snap.modules || []).flatMap((m) => [m.name, m.title]), ...rows.filter((r) => r.place?.startsWith("module:")).flatMap(of)],
    plugins: () => (snap.plugins || []).flatMap((p) => [p.name, p.description]),
    accounts: () => (snap.accounts?.list || []).flatMap((a) => [a.name, a.email]),
    about: () => [t("web.updates.fact_version"), t("web.updates.check"), t("web.updates.whats_new"), t("web.updates.history")],
  }[tab.id];
  let more = [];
  try { more = extra ? extra() : []; } catch { more = []; }
  return [tab.title, tab.hint, SUBTITLE[tab.id]?.(), ...more].filter((x) => typeof x === "string").map((x) => x.toLocaleLowerCase());
}

// the page of a section: its heading, the red band about own edits of the core, what the section says
const heading = ({ id, title, sub }) => {
  const ph = el("header", "set-ph");
  ph.dataset.tab = id;   // a theme may style a section's heading (Clean hides Look's subtitle)
  ph.append(el("h1", null, title), ...(sub ? [el("p", null, sub)] : []));
  // Look's short line: that its settings belong to this browser (a theme may show it instead of the whole subtitle)
  if (id === "theme") { const kept = el("p", "set-kept", t("web.settings.sub_look_kept")); kept.hidden = true; ph.append(kept); }
  return ph;
};
function sectionParts(cur) {
  if (cur.node) return [given("section", [cur.node])];   // a plugin's tab: its own node
  if (cur.parts) return cur.parts();
  if (!cur.keep) { cur.ask?.(); return [live("section", cur.make)]; }
  const node = keep[cur.id] ||= cur.make();
  cur.refresh?.(node);   // the tab keeps its fields (focus, typed text), values come from the snapshot
  return [given("section", [node])];
}
let look = null;   // the open section: {page, cur}
// a field of a section that draws itself has the cursor (a plugin's own tab, "Accounts", "Secrets"): not now
export const settingsBusy = () => !!(look?.cur.keep || look?.cur.node) && !!document.activeElement?.closest?.("main .feed")
  && ["INPUT", "TEXTAREA", "SELECT"].includes(document.activeElement.tagName);
function drawPage({ page, cur }) {
  drawParts(page, [part("heading", { id: cur.id, title: cur.title, sub: SUBTITLE[cur.id]?.() || cur.hint || "" }, heading),
    live("edits", localEditsBand), ...sectionParts(cur)]);
}

export function settingsView() {
  const list = tabs(), cur = current(list);
  sideNav(list, cur);
  // the header is the phone's (and a folded side column's): back to the list of sections and the section's title; on a
  // wide screen the side column says both
  // a phone's own screen inside "Look" (#/settings/theme/text-size): its back leads to the section, not to the list of sections
  // (built from the same answer the back goes by, so the button's label and its target cannot part)
  const to = settingsBackTo(), inner = to !== "#/settings";
  const { head, feed, page } = frame("settings " + (inner ? to : cur.id), { head: "head set-head", page: "feed-inner set-page" });
  drawParts(head, [part("back", { to, label: inner ? cur.title : t("web.settings.tab.general") }, (f) => {   // the theme draws its arrow
    const b = el("button", "btn quiet back set-back", f.label);
    b.type = "button";
    return on(b, "click", f.to, () => { if (!goBack(f.to)) location.hash = f.to; });
  }), part("title", inner ? t("web.themes.text_size") : cur.title, (title) => el("h2", null, title))]);
  page.dataset.section = cur.id;
  look = inner ? null : { page, cur };
  if (inner) drawParts(page, [live("size", textSizeScreen)]);
  else drawPage(look);
  return [head, feed];
}

// A link at the bottom of the side list; if the browser does not respond, it is visible from here too
