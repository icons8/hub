// Settings → Plugins — a catalog (plugins are shown as a catalog with descriptions; each plugin has an icon, a
// description, what it does and why; a plugin is connected after a review, so that the hub looks at the plugin code
// itself and connects it only afterwards, with the user's consent).
// At the top — search and filters (kind, catalog). Next — what is installed: a compact list, quiet actions, trouble on
// a single line. Below — what can be installed, in the same compact row, grouped by kind (plugins, themes, core
// modules): entries of the connected marketplaces (/api/marketplaces, marketplace spec §3.13) and plugins by link
// under review (/api/plugins/search). At the bottom — the marketplaces
// themselves: the owner connects and disconnects them with a command, the page only displays them. Page code is
// "full access to the page" wherever it exists.
import { el, icon as hubIcon } from "./dom.js";
import { clock } from "./clock.js";
import { S } from "./state.js";
import { post } from "./api.js";
import { problems } from "./ext.js";
import { locale, t } from "./i18n.js";
import { band, linkRow, menuButton } from "./setrows.js";
import { linkView } from "./pluginlink.js";
import { pluginOpens } from "./phonerow.js";
import { box, drawParts, given, keptOpen, live, named, on, part, stay } from "./parts.js";
import { fact } from "./reads.js";

const KINDS = (p) => p.kinds || [p.web && t("web.plugins.kind_page"), p.run && t("web.plugins.kind_process"), (p.themes || []).length && t("web.plugins.kind_themes")].filter(Boolean);
const LACK = { icon: t("web.plugins.lack_icon"), description: t("web.plugins.lack_description"), why: t("web.plugins.lack_why") };
const VERDICT = {
  checking: [t("web.plugins.verdict_checking"), ""],
  ok: [t("web.plugins.verdict_ok"), "ok"],
  risky: [t("web.plugins.verdict_risky"), "warn"],
  bad: [t("web.plugins.verdict_bad"), "bad"],
};
// a catalog entry's rights in words (as the catalog words them; what the code asks for, the core computes from the manifest at install)
const RIGHT = { page: t("web.plugins.right_page"), process: t("web.plugins.kind_process"), themes: t("web.plugins.kind_themes"),
  skills: t("web.plugins.right_skills") };
const GROUPS = [["plugin", t("web.plugins.group_plugins")], ["theme", t("web.plugins.group_themes")], ["module", t("web.plugins.group_modules")]];
let available = null, loading = false, loadError = "", query = "";
let mp = null, mpLoading = false;   // connected marketplaces: {catalogs, entries, official}; an old server — empty
let kindBy = "all", catBy = "all", categoryBy = "all";  // kind, catalog and category filters — for the lifetime of the page
// catalog order (by popularity, from the statistics server): popularity is how many hubs installed the plugin, from
// the hub statistics summary at release time (only hubs that enabled statistics)
const SORT = "hub.pluginSort";
let sortBy = (() => { try { return localStorage.getItem(SORT) || "popular"; } catch { return "popular"; } })();
const byName = (a, b) => (a.name || "").localeCompare(b.name || "", locale);
// rows under review by link carry the author's raw manifest, any field included: the day is read only from rows
// built here from the catalog
const fromCatalog = new WeakSet();
// a catalog may name any real day: one later than today (UTC, plus a day for the time zones) is not "newest" — the entry
// counts as undated
const dayOf = (p) => {
  if (!fromCatalog.has(p) || typeof p.added !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(p.added)) return "";
  return p.added <= new Date(Date.now() + 864e5).toISOString().slice(0, 10) ? p.added : "";
};
const ORDER = {
  name: byName,
  newest: (a, b) => dayOf(b).localeCompare(dayOf(a)) || (b.hubs || 0) - (a.hubs || 0) || byName(a, b),
  popular: (a, b) => (b.hubs || 0) - (a.hubs || 0) || byName(a, b),
};
// a server or catalog without `added` (an older core still serving these files): no "Newest first", popularity instead
let dated = false;
const order = () => (sortBy === "newest" && !dated ? "popular" : sortBy);
const sorted = (list) => [...list].sort(ORDER[order()] || ORDER.popular);
// "added 29 Oct" under "Newest first": the year only when it is not this one
const addedOn = (day) => {
  const d = new Date(`${day}T12:00:00`);
  if (isNaN(d)) return "";
  const year = d.getFullYear() !== new Date().getFullYear() ? { year: "numeric" } : {};
  return t("web.plugins.added", { date: d.toLocaleDateString(locale, { day: "numeric", month: "short", ...year }) });
};
let updates = null, updLoading = false;  // plugin key -> {commit, version, review?}: the author has a newer one
const notes = new Map();  // plugin -> {text, warn}: the reply to a button survives a redraw of the tab
// the outcome of the last action — at the top of the tab and after a page reload (so it does not look as if you enable
// something and nothing happens): once installed or enabled, the page reloads with the plugin by itself
const NOTICE = "hub.pluginNotice";
let notice = (() => { try { const n = JSON.parse(sessionStorage.getItem(NOTICE) || "null"); return n && Date.now() - n.ts < 120000 ? n : null; } catch { return null; } })();
function setNotice(n) {
  notice = n;
  try { n ? sessionStorage.setItem(NOTICE, JSON.stringify(n)) : sessionStorage.removeItem(NOTICE); } catch { /* unavailable */ }
}
function noticeBox() {
  if (!notice) return el("div", "plugin-notice-slot");   // its place stands (Clean hides it)
  const box = el("div", "plugin-notice" + (notice.warn ? " warn" : ""));
  box.setAttribute("role", "status");
  box.append(el("span", null, notice.warn ? notice.text : `✓ ${notice.text}`));
  const x = el("button", "btn quiet small", t("web.plugins.hide"));
  x.type = "button";
  box.append(on(x, "click", "hide", () => { setNotice(null); redraw(); }));
  return box;
}

function noteFor(key) {
  const n = el("p", "plugin-note"), got = notes.get(key);
  if (got) { n.textContent = got.text; n.classList.toggle("warn", got.warn); }
  n.dataset.key = key;
  if (asks.has(key)) { n.textContent = ""; n.append(askBox(key)); }
  return n;
}

// an icon is the same node between re-renders (it stands in its place in the row: parts.js stay): Safari showed a new <img> blank for a frame (the icons flickered). A node can sit in only one
// place: the same icon twice in one re-render gets a second node. A new version is a new node: the address stays the same
const icons = new Map(), iconUses = new Map();   // key → nodes; key → how many were taken in this re-render (listParts clears it)
function icon(p) {
  const src = p.icon_url || p.icon;
  if (!src) return letterIcon(el("div", "plugin-icon"), p);
  const key = `${src} ${p.commit || p.version || ""}${p.tile ? " tile" : ""}`, n = iconUses.get(key) || 0, list = icons.get(key) || [];
  iconUses.set(key, n + 1);
  if (!list[n]) {
    const box = el("div", p.tile ? "plugin-icon tile" : "plugin-icon"), img = el("img");   // tile: the hub's own shape, not clipped
    img.alt = "";
    img.loading = "lazy";
    img.src = src;
    let own = p.icon_own;   // the marketplace's icon did not load: the plugin's own, then the letter
    img.addEventListener("error", () => {
      if (own) { box.classList.toggle("tile", !!p.tile_own); img.src = own; own = null; return; }
      img.remove();
      box.classList.remove("tile");
      letterIcon(box, p);
    });
    box.append(img);
    list[n] = box;
  }
  icons.delete(key);
  icons.set(key, list);
  if (icons.size > 300) icons.delete(icons.keys().next().value);
  return stay(list[n]);
}
function letterIcon(box, p) {
  box.textContent = (p.name || "?").replace(/^.*:/, "")[0].toUpperCase();
  box.classList.add("letter");
  return box;
}

// the outcome of a button is kept in notes and asks, and the tab is drawn from them: a handler writes into no node (the row
// the click started from may be gone by the answer); a button pressed again while its request is in flight is ignored
const redraw = () => window.dispatchEvent(new Event("hub-plugins"));
const inFlight = new Set();
// a button that sends a task to a session stays held after the answer too: quick repeated clicks do not send the same task again. An error frees it at once
const SENDS = new Set(["/api/plugins/fix", "/api/plugins/review"]), HOLD = 8000;
const sentAt = new Map();   // path + body -> when it was pressed
const held = (key) => Date.now() - (sentAt.get(key) || 0) < HOLD;

function action(label, path, body, note, cls = "btn quiet small", after) {
  const sends = SENDS.has(path), key = path + JSON.stringify(body), owner = note.dataset.key, busy = `${owner} ${path}`;
  const b = el("button", cls, label);
  b.type = "button";
  b.disabled = inFlight.has(busy) || (sends && held(key));
  b.run = async (more = {}) => {   // more: of the body, known at the press; -> whether it went through
    if (inFlight.has(busy) || (sends && held(key))) return true;
    inFlight.add(busy);
    if (sends) { sentAt.set(key, Date.now()); setTimeout(redraw, HOLD + 50); }
    redraw();
    const r = await post(path, { ...body, ...more });
    inFlight.delete(busy);
    if (sends && r.error) sentAt.delete(key);
    const got = { text: r.data?.wider ? r.error : r.error ? t("web.plugins.failed", { error: r.error }) : (r.data?.text || r.text || t("web.plugins.done")), warn: !!r.error };
    notes.set(owner, got);
    asks.delete(owner);
    // the new version asks for more than allowed: show what exactly, plus "Allow and update"
    if (r.data?.wider) asks.set(owner, { list: r.data.wider, path, body: { ...body, ...more, accept: true }, after });
    setNotice({ ...got, ts: Date.now() });
    redraw();
    if (!r.error && after) after();
    else if (r.error && body.at) load(true);   // the catalog was updated — fetch rights and commit again
    return !r.error;
  };
  return on(b, "click", busy, () => b.run());
}

// an update with new rights (a process or another command, page code, executable skill files) waits for an explicit
// "yes", and likewise what will be installed when the catalog did not name the rights (preview). The question lives in
// asks: a redraw of the tab does not lose it
const asks = new Map();   // row key -> {list, path, body, after, preview?}
function askBox(key) {
  const a = asks.get(key);
  const box = el("div", "plugin-review" + (a.preview ? "" : " warn"));
  box.append(el("b", null, t(a.preview ? "web.plugins.preview_head" : "web.plugins.consent_head")));
  const list = el("ul");
  for (const w of a.list) list.append(el("li", null, w));
  box.append(list);
  if (!a.preview) box.append(el("p", null, t("web.plugins.consent_keep")));
  if (!(a.preview && a.list.some((w) => w.startsWith("!")))) {   // "! …" in the preview — the core will not install such an entry
    const go = action(t(a.preview ? "web.plugins.install_with_rights" : "web.plugins.consent_allow"), a.path, a.body, { dataset: { key } },
      a.preview ? "btn small primary" : "btn small danger", a.after);
    go.dataset.sure = "1";   // the second press of what was pressed already: voice control goes through it (bundled/dive/deeds.js)
    box.append(go);
  }
  return box;
}

const reload = () => load(true);
const author = (p) => (p.source || p.repo || "").split("/")[0];
// a link to the plugin's repository on GitHub (so the repos can be followed)
function repoLink(repo, text) {
  if (!/^[\w.-]+\/[\w.-]+$/.test(repo || "")) return null;
  const a = el("a", "plugin-repo", text || `github.com/${repo}`);
  a.href = `https://github.com/${repo}`;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  a.title = t("web.plugins.repo_open");
  return a;
}

// the kind of an entry — for the filter and the group: a core module, a theme (a plugin with themes), anything else is a plugin
const isTheme = (p) => !!((p.themes || []).length || p.rights?.themes || p.category === "themes" ||
  (p.kinds || []).some((k) => [t("web.plugins.kind_themes"), "themes"].some((w) => k.toLowerCase() === w.toLowerCase())));   // a kind from the previous list — spelled by the core in the owner's language
const kindOf = (p) => (p.type === "module" ? "module" : isTheme(p) ? "theme" : "plugin");
// category: the catalog entry's category field, the list is shared with the validator (core/marketplace.CATEGORIES);
// without one, or an unknown one — a theme goes to "Look and themes", anything else to "Other"
const CATEGORIES = [["look", t("web.plugins.cat_look")], ["feed", t("web.plugins.cat_feed")], ["sessions", t("web.plugins.cat_sessions")],
  ["notify", t("web.plugins.cat_notify")], ["work", t("web.plugins.cat_work")], ["tools", t("web.plugins.cat_tools")],
  ["fun", t("web.plugins.cat_fun")], ["other", t("web.plugins.cat_other")]];
const CATEGORY = new Map(CATEGORIES);
const categoryOf = (p) => (CATEGORY.has(p.category) ? p.category : isTheme(p) ? "look" : "other");
const official = () => mp?.official || "agents-hub";
const entryOf = (key) => (mp?.entries || []).find((e) => e.installed === key);
const sameRepo = (a, b) => !!a && !!b && a.toLowerCase() === b.toLowerCase();

function tag(r, p, cat) {
  r.dataset.kind = kindOf(p);
  r.dataset.cat = cat || "";
  r.dataset.category = categoryOf(p);
  r.dataset.text += " " + CATEGORY.get(r.dataset.category).toLowerCase();
}

// a heading of the section with its count beside it, not after a dot (Settings redesign 20A)
function sectionHead(text, count) {
  const h = el("h3", "plugin-section", text);
  if (count !== null) h.append(el("span", "sp-cnt", String(count)));
  return h;
}
// an enabled plugin that failed: the band names it and its "Show" leads to its row
const failedOf = (p) => !p.disabled && !!(p.warning || p.missing === true || p.exits || (problems.get(p.name) || []).length);
// an update button "Update all" presses (bands())
const bulk = (b) => { b.dataset.bulk = "1"; return b; };
// a reference row that opens in place (the long lists: the rest of the installed, the catalog, the marketplaces). While a
// search or a filter is on, a block that holds a match is open and one that holds none is hidden; the owner's own choice
// comes back with the search gone
const folds = new Map();   // key -> opened by the owner
function fold(key, label, body, value, cls = "") {
  const d = el("details", `sp-fold plugin-fold${cls ? " " + cls : ""}`);
  d.dataset.key = key;
  d.open = folds.get(key) === true;
  const sum = el("summary", "sp-row sp-link");
  sum.append(el("span", "sp-lb", label));
  const right = el("span", "sp-r");
  if (value !== "" && value !== null && value !== undefined) right.append(el("span", "sp-v", String(value)));
  const chev = el("span", "sp-chev");
  chev.append(hubIcon("chevron"));
  right.append(chev);
  sum.append(right);
  const inner = el("div", "sp-fold-body plugin-fold-body");
  inner.append(...[body].flat().filter(Boolean));
  d.append(sum, inner);
  return named(on(keptOpen(d), "toggle", "fold:" + key, (n) => { if (!n.closest("[data-filtering]")) folds.set(key, n.open); }), key);
}
function openFold(d) { if (d) { folds.set(d.dataset.key, true); d.open = true; } }

// the name a row shows: one built into the hub that has no page of its own is called as the button that starts it
const CALLED = { dive: "web.dive.key" };
const calledOf = (p) => (p.bundled && CALLED[p.name] ? t(CALLED[p.name]) : p.name.replace(/^.*:/, ""));
// the switch of a plugin does what the "Enable / Disable" button would, so that the request, the note and the
// outcome stay in one place; a refused request puts the switch back (parts.js on)
function switchOf(p, note) {
  const short = calledOf(p);
  const s = el("input", "switch");
  s.type = "checkbox";
  s.checked = !p.disabled;
  s.setAttribute("role", "switch");
  s.setAttribute("aria-label", short);
  s.title = p.disabled ? t("web.plugins.enable") : t("web.plugins.disable");
  const press = action(s.title, "/api/plugins/toggle", { name: p.name }, note, "btn quiet small");
  // what was pressed, not the opposite of what the hub had at the build: the snapshot with the last press may be on its way
  return on(s, "change", "switch", (n) => { n.disabled = true; return press.run({ enabled: n.checked }); });
}
function installedRow(p) {
  const short = calledOf(p);
  const r = el("article", "plugin-row" + (p.disabled ? " off" : ""));
  if (failedOf(p)) r.dataset.failed = "1";
  // from the catalog: installed from it (market) or installed before catalogs from a source the catalog pinned (the
  // core matches them by source) — updated to the catalog's version
  const entry = entryOf(p.name) || null;
  const from = p.market || entry?.catalog;
  r.dataset.text = [p.name, short, p.source, p.description, p.why, from, KINDS(p).join(" ")].join(" ").toLowerCase();
  const old = (available || []).find((a) => sameRepo(a.repo, p.source));
  tag(r, { ...p, category: entry?.category ?? old?.category }, from || old?.cat);
  const main = el("div", "plugin-main");
  const title = el("div", "plugin-title");
  title.append(el("h4", null, short));
  if (author(p)) title.append(el("span", "plugin-author", author(p)));
  if (p.bundled) title.append(el("span", "plugin-author", t("web.plugins.bundled")));
  // newer: for one installed from a catalog — the catalog's version, for older ones — the author's head (/api/plugins/updates)
  const up = entry ? (entry.newer ? { version: entry.version } : null) : (updates || {})[p.name];
  // a row is the plugin (Settings redesign 20A): its name, what it does in one line, then the facts (the version, a newer
  // one, the page access) and a warning if any; the update and the switch on the right; the rarer actions behind "…"
  const what = el("p", "plugin-what clamp-1", p.description || t("web.plugins.no_description"));
  what.title = p.description || "";
  main.append(title, what);
  const facts = el("p", "plugin-meta plugin-facts");
  if (p.version) {
    const v = el("span", "plugin-ver", `v${p.version}`);
    const where = [from && t("web.plugins.from_catalog", { name: from }), p.commit && t("web.plugins.commit", { commit: p.commit })].filter(Boolean).join(", ");
    if (where) v.title = where;
    facts.append(v);
  }
  if (up) facts.append(el("span", "plugin-chip", up.version ? t("web.plugins.update_to", { version: up.version }) : t("web.plugins.update_newer")));
  if (!p.bundled && p.web) {   // page code has full access to the page (there is no isolation): always said, what it means is the tooltip
    const full = el("span", "plugin-chip warn", t("web.plugins.full_chip"));
    full.title = t("web.plugins.full_access");
    facts.append(full);
  }
  if (facts.children.length) main.append(facts);
  const warns = [p.warning, p.missing === true && t("web.plugins.missing_dir"), entry?.revoked && t("web.plugins.revoked", { why: entry.revoked }),
    // its process keeps exiting: hub-up restarts it, the plugin only looks installed and fine
    p.exits && t("web.plugins.process_exits", { code: p.exits.code, count: p.exits.count }),
    ...(problems.get(p.name) || [])].filter(Boolean);
  const note = noteFor(p.name);
  if (warns.length) {
    const w = el("p", "plugin-warn", `⚠ ${warns.length > 1 ? t("web.plugins.warn_more", { first: warns[0], count: warns.length - 1 }) : warns[0]}`);
    w.title = warns.join("\n");
    main.append(w);
  }
  // what the new version asks for beyond what was approved — in the catalog's words; the core gives the exact list on "Update"
  if (entry?.newer && entry.wider?.length) main.append(el("p", "plugin-warn", `⚠ ${t("web.plugins.asks_more", { list: rightsText(entry.wider) })}`));
  const bar = el("div", "plugin-actions"), items = [];
  if (warns.length && p.source && !entry) bar.append(action(t("web.plugins.fix_pr"), "/api/plugins/fix", { name: p.name }, note, "btn small"));
  if (entry?.newer && !entry.revoked) {  // from a catalog — exactly its version: "Update", new rights — "Allow and update"
    const at = (mp.catalogs || []).find((c) => c.name === from)?.commit;   // the version and rights belong to the commit shown on screen
    bar.append(bulk(action(t("web.plugins.update"), "/api/plugins/update", { name: p.name, ...(at ? { at } : {}) }, note, "btn small plugin-upd", reload)));
  } else if (up && !from) {  // update only when there is something to update; check a new version first
    const rv = up.review;
    if (rv) {
      const [label, cls] = VERDICT[rv.state] || [rv.state, ""];
      const box = el("div", "plugin-review " + cls);
      box.append(el("b", null, t("web.plugins.new_version", { verdict: label.toLowerCase(), commit: (rv.commit || "").slice(0, 7) })));
      if (rv.summary) box.append(el("p", null, rv.summary));
      main.append(box);
    }
    if (rv && ["ok", "risky"].includes(rv.state)) {
      // a "risky" verdict is read on its row and updated there, not by "Update all"
      const b = action(t("web.plugins.update_reviewed"), "/api/plugins/update", { name: p.name, reviewed: true }, note, "btn small plugin-upd", refreshUpdates);
      bar.append(rv.state === "ok" ? bulk(b) : b);
    }
    else if (!rv || rv.state === "bad")
      bar.append(action(rv ? t("web.plugins.check_again") : t("web.plugins.check_update"), "/api/plugins/review", { repo: p.source }, note, "btn small plugin-upd", refreshUpdates));
  }
  bar.append(switchOf(p, note));
  // behind "…": the repository, the rarer update and the removal (each item presses its own hidden button)
  const gh = /^[\w.-]+\/[\w.-]+$/.test(p.source || "") ? p.source : "";
  if (gh) items.push({ label: t("web.plugins.open_github"), href: `https://github.com/${gh}`, blank: true });
  // without a review this core installs nothing outside catalogs (unchecked: false — it would refuse); a server of an
  // earlier release still running on the new files (until its restart) may send true or no field — and installs it
  if (up && !from && !entry?.newer && !(up.review && up.review.state === "bad") && up.unchecked !== false) {
    const unchecked = action(t("web.plugins.update_unchecked"), "/api/plugins/update", { name: p.name }, note, "btn quiet small", refreshUpdates);
    items.push({ label: t("web.plugins.update_unchecked"), onClick: () => unchecked.click() });
  }
  if (p.source) {
    const drop = action(t("web.plugins.remove"), "/api/plugins/remove", { name: p.name }, note, "btn quiet small danger", reload);
    items.push({ label: t("web.plugins.remove_plugin"), danger: true, onClick: () => drop.click() });
  }
  if (items.length) {
    const menu = menuButton(t("web.settings.more_of", { name: short }), items);
    menu.classList.add("plugin-menu");
    bar.append(menu);
  } else bar.append(el("span", "plugin-sp"));   // the switches stand in one column
  pluginOpens(r, p.name, short, main, bar, [KINDS(p).join(", "), [from && t("web.plugins.from_catalog", { name: from }), p.commit && t("web.plugins.commit", { commit: p.commit })].filter(Boolean).join(", "),
    !p.bundled && p.web && t("web.plugins.full_access"), ...warns.slice(1)]);
  main.append(note);
  r.append(icon(p), main, bar);
  return named(r, p.name);
}

const rightsText = (pairs) => pairs.map(([k, what]) => (RIGHT[k] || k) + (what ? `: ${what}` : "")).join(", ");
// an entry's rights from the catalog's words -> words; a module has its own kind; if the catalog did not name them, we say so
function entryRights(e) {
  if (e.type === "module") return [t("web.plugins.kind_module")];
  if (!e.rights) return [t("web.plugins.rights_unknown")];
  return Object.entries(e.rights).filter(([, v]) => v).map(([k, v]) => (RIGHT[k] || k) + (typeof v === "string" ? `: ${v}` : ""));
}

// a catalog row: icon, name, author and catalog, what it does, rights, popularity; the action is on the right
function catalogRow(p) {
  const r = el("article", "plugin-row plugin-entry");
  r.dataset.text = [p.name, p.repo, p.cat, p.author, p.description, p.why, ...(p.tags || []), p.type === "module" ? t("web.plugins.kind_module") : "",
    (p.mp ? entryRights(p) : KINDS(p)).join(" ")].join(" ").toLowerCase();
  tag(r, p, p.cat);
  const main = el("div", "plugin-main");
  const title = el("div", "plugin-title");
  title.append(el("h4", null, p.name));
  const by = p.author || author(p);
  if (by) title.append(el("span", "plugin-author", by));
  // official: the catalog's own flag (a team's build has two official catalogs); an older server — by the name
  const ofc = (mp?.catalogs || []).find((c) => c.name === p.cat);
  if (p.cat) title.append(el("span", "chip" + ((ofc ? ofc.official : p.cat === official()) ? " ok" : ""), p.cat));
  else if (p.link) title.append(el("span", "chip", t("web.plugins.by_link")));
  if (p.installed && p.mp) title.append(el("span", "chip ok", t("web.plugins.on")));
  main.append(title);
  const what = el("p", "plugin-what clamp-2", p.description || t("web.plugins.no_description"));
  what.title = p.description || "";
  main.append(what);
  // the "why" is visible too, on a single line
  if (p.why) { const w = el("p", "plugin-why clamp-1", t("web.plugins.why", { why: p.why })); w.title = p.why; main.append(w); }
  const page = (w) => w === RIGHT.page || w.startsWith(t("web.plugins.kind_page"));   // the page is marked below
  const meta = el("p", "plugin-meta", [...(p.mp ? entryRights(p) : KINDS(p)).filter((w) => !page(w)), p.version && `v${p.version}`]
    .filter(Boolean).join(", "));
  if (order() === "newest" && dayOf(p)) meta.prepend(el("span", "plugin-added", addedOn(dayOf(p))), meta.textContent ? ", " : "");
  if (p.hubs) {
    const pop = el("span", "plugin-pop", t("web.plugins.hubs", { count: p.hubs }));
    pop.title = t("web.plugins.hubs_title");
    meta.append(", ", pop);
  }
  const link = repoLink(p.repo, "GitHub");   // short in a catalog row: the author is already in the heading
  if (link) meta.append(", ", link);
  if (p.page_access === "full" || p.rights?.page) {   // page code — on the same line, in the warning color
    const full = el("span", "plugin-full", `⚠ ${t("web.plugins.full_access_short")}`);
    full.title = t("web.plugins.full_access");
    meta.append(", ", full);
  }
  main.append(meta);
  const lack = (p.missing || []).map((k) => LACK[k]).filter(Boolean);
  if (lack.length) main.append(el("p", "plugin-lack", t("web.plugins.lack", { list: lack.join(", ") })));
  if (p.warning) main.append(el("p", "plugin-warn", `⚠ ${p.warning}`));
  const bar = el("div", "plugin-actions");
  const note = noteFor(p.mp ? `${p.name}@${p.cat}` : p.repo);
  if (p.mp) entryActions(p, main, bar, note);
  else oldActions(p, main, bar, note);
  main.append(note);
  r.append(icon(p), main, bar);
  return named(r, note.dataset.key);
}

// an entry of a connected catalog: installed at exactly its commit (core/mpinstall)
function entryActions(p, main, bar, note) {
  const label = `${p.name}@${p.cat}`;
  if (p.revoked) { main.append(el("p", "plugin-warn", `⚠ ${t("web.plugins.revoked", { why: p.revoked })}`)); return; }
  // a skill set entry of a Claude Code or Codex catalog the hub pins itself at install (core/mpinstall._skillset)
  if (!p.pinned && p.type !== "skillset") { main.append(el("p", "plugin-warn", `⚠ ${t("web.plugins.unpinned")}`)); return; }
  if (p.type === "module") {   // a module starts right away — a command installs it and prints its rights after installation
    if (!p.installed || p.newer) main.append(el("p", "plugin-meta", t("web.plugins.module_command", { command: `hub marketplace install ${label}` })));
    return;
  }
  if (p.installed) return;   // already installed — its actions are in the "Installed" list
  if (!(mp.catalogs || []).find((c) => c.name === p.cat)?.official) main.append(el("p", "plugin-warn", `⚠ ${t("web.plugins.third_party")}`));
  // the rights the user sees belong to the catalog commit at: if the catalog was updated before the click, the core refuses rather than installing something else
  const at = (mp.catalogs || []).find((c) => c.name === p.cat)?.commit;
  bar.append(previewButton(label, note));
}

// "Install" first shows what the entry will get (the manifest at the catalog commit: all rights, including those the
// catalog did not name or named more briefly), then installs with them
function previewButton(label, note) {
  const b = el("button", "btn small primary", t("web.plugins.install")), owner = note.dataset.key, busy = `${owner} preview`;
  b.type = "button";
  b.disabled = inFlight.has(busy);
  return on(b, "click", busy, async () => {
    if (inFlight.has(busy)) return;
    inFlight.add(busy);
    redraw();
    const r = await post("/api/plugins/install", { entry: label, preview: true });
    inFlight.delete(busy);
    asks.delete(owner);
    if (r.error) notes.set(owner, { text: t("web.plugins.failed", { error: r.error }), warn: true });
    else {
      notes.delete(owner);
      asks.set(owner, { preview: true, list: r.data.preview || [], path: "/api/plugins/install",
        body: { entry: label, accept: true, ...(r.data.at ? { at: r.data.at } : {}) }, after: reload });
    }
    redraw();
  });
}

// plugins by link: "Review and install", then "Install the reviewed one"
function oldActions(p, main, bar, note) {
  const rv = p.review;
  if (rv) {
    const [label, cls] = VERDICT[rv.state] || [rv.state, ""];
    const box = el("div", "plugin-review " + cls);
    box.append(el("b", null, `${label}${rv.commit ? `, ${rv.commit.slice(0, 7)}` : ""}`));
    if (rv.summary) box.append(el("p", null, rv.summary));
    main.append(box);
  }
  if (p.compat === "incompatible") {
    note.textContent = t("web.plugins.incompatible");
  } else if (rv && ["ok", "risky"].includes(rv.state)) {
    bar.append(action(t("web.plugins.install_reviewed"), "/api/plugins/install", { repo: p.repo, reviewed: true }, note, "btn small primary", reload));
  } else if (!rv || rv.state === "bad") {
    bar.append(action(rv ? t("web.plugins.check_again") : t("web.plugins.check_install"), "/api/plugins/review", { repo: p.repo }, note, "btn small primary", reload));
  }
}

function loadUpdates(fresh) {
  if (updLoading) return;
  updLoading = true;
  fetch(`/api/plugins/updates${fresh ? "?fresh=1" : ""}`).then((r) => r.json()).then((j) => { updates = j.updates || {}; })
    .catch(() => { updates = updates || {}; }).finally(() => {
      updLoading = false;
      window.dispatchEvent(new Event("hub-plugins"));
    });
}
const refreshUpdates = () => loadUpdates(false);

// The catalog is fetched ahead (once the page is idle) and kept in memory: opening the tab shows the list at once. A
// repeated fetch never clears what is already shown: the old list stays until the new answer replaces it, and a failed
// fetch leaves it as it is. "Loading…" appears only while there is nothing at all yet.
const FRESH_MS = 30 * 60 * 1000;   // the list is refetched in the background this often (and when the tab opens, if older)
let triedAt = 0;
function load(force) {
  const stale = Date.now() - triedAt > FRESH_MS;
  if (!loading && (!available || force || stale)) {
    loading = true;
    triedAt = Date.now();
    fetch("/api/plugins/search?q=").then((r) => r.json()).then((j) => {
      const list = j.plugins || [];
      if (j.error && !list.length && available?.length) return;   // the answer is an error: the shown list stays
      available = list;
      loadError = j.error || "";
    }).catch(() => {
      if (available) return;
      available = [];
      loadError = t("web.plugins.no_connection");
    }).finally(() => {
      loading = false;
      window.dispatchEvent(new Event("hub-plugins"));
    });
  }
  if (!mpLoading && (!mp || force || stale)) {   // a server that predates marketplaces answers 404 — no block, the rest as before
    mpLoading = true;
    fetch("/api/marketplaces").then((r) => (r.ok ? r.json() : { catalogs: [], entries: [], none: true })).then((j) => { mp = j; })
      .catch(() => { mp ||= { catalogs: [], entries: [], none: true }; }).finally(() => {
        mpLoading = false;
        window.dispatchEvent(new Event("hub-plugins"));
      });
  }
}
// in the background, when the page has settled (the catalog can take a while: the tab should not wait for it)
if (window.requestIdleCallback) window.requestIdleCallback(() => load(), { timeout: 5000 });
else setTimeout(() => load(), 2000);
setInterval(() => load(true), FRESH_MS);

// while something is under review, keep checking for the verdict
setInterval(() => {
  if (S.selected !== ":settings") return;
  if ((available || []).some((p) => p.review?.state === "checking")) load(true);
  if (Object.values(updates || {}).some((u) => u.review?.state === "checking")) loadUpdates(false);
}, 15000);

// a GitHub repo link in the field (just paste a github link to a plugin — installed only through a review)
const repoOf = (text) => {
  const m = /^\s*(?:https?:\/\/)?(?:www\.)?github\.com\/([A-Za-z0-9-]+)\/([A-Za-z0-9._-]+?)(?:\.git)?(?:[/#?].*)?\s*$/.exec(text);
  return m && m[2].replace(/\./g, "") ? `${m[1]}/${m[2]}` : null;
};

function linkBox(full) {
  const box = el("div", "plugin-link");
  const note = noteFor(`link:${full}`);
  box.append(el("p", null, t("web.plugins.link_note", { repo: full })));
  const bar = el("div", "plugin-actions"), sent = notes.get(`link:${full}`);
  // sent for review — no button any more: a card with the verdict will appear in the catalog below
  if (!sent || sent.warn) bar.append(action(t("web.plugins.check_install"), "/api/plugins/review", { repo: full }, note, "btn small primary", reload));
  box.append(bar, note);
  return box;
}

function filter(root) {
  const link = repoOf(query);
  const words = link ? [] : query.toLowerCase().split(/\s+/).filter(Boolean);
  let shown = 0;
  for (const c of root.querySelectorAll(".plugin-row:not(.plugin-mp):not(.plugin-engine)")) {
    const ok = words.every((w) => c.dataset.text.includes(w)) && (kindBy === "all" || c.dataset.kind === kindBy) &&
      (catBy === "all" || c.dataset.cat === catBy) && (categoryBy === "all" || c.dataset.category === categoryBy);
    c.hidden = !ok;
    shown += ok;
  }
  // Claude and Codex plugins: by the words of the search; they have no category or catalog of the shared list
  for (const c of root.querySelectorAll(".plugin-engine")) {
    const ok = words.every((w) => c.dataset.text.includes(w)) && ["all", "plugin"].includes(kindBy) && catBy === "all" && categoryBy === "all";
    c.hidden = !ok;
    shown += ok;
  }
  // a group with no visible rows has no heading
  for (const g of root.querySelectorAll(".plugin-group")) g.hidden = !g.querySelector(".plugin-row:not([hidden])");
  const active = !!(words.length || kindBy !== "all" || catBy !== "all" || categoryBy !== "all");
  // the opened blocks: with a search on, those that hold a match are open and the others are not shown (an empty Claude and
  // Codex block too); without one, the owner's choice
  if (active) root.dataset.filtering = "1"; else delete root.dataset.filtering;
  for (const d of root.querySelectorAll("details.plugin-fold")) {
    const has = !!d.querySelector(".plugin-row:not([hidden], .plugin-mp)");
    d.hidden = active && !has;
    d.open = active ? has : folds.get(d.dataset.key) === true;
  }
  const none = root.querySelector(".plugin-none");
  if (none) none.hidden = shown > 0 || !active || !!link;
}

let wrap = null, input = null, body = null;
// search the catalog by words (from Themes — "Find themes in the plugin catalog")
export function findPlugins(q) {
  query = q;
  if (input) input.value = q;
}
// "Open in Plugins" of the Tools panel (a page plugin of the hub by its link): the search holds that link
addEventListener("hub-plugins-find", (e) => { findPlugins(String(e.detail || "")); redraw(); });

function select(cls, label, options, value, set) {
  const pick = el("select", "plugin-sort " + cls);
  pick.setAttribute("aria-label", label);
  for (const [v, text] of options) {
    const o = el("option", null, text);
    o.value = v;
    o.selected = v === value;
    pick.append(o);
  }
  return on(pick, "change", cls, (n) => { set(n.value); filter(body); redraw(); });
}

// marketplaces: what is connected and from where; connecting and disconnecting is done by a command (or by telling the hub), the page only displays them
function marketsBlock() {
  const parts = [];
  if (mp.error) parts.push(el("p", "plugin-warn bad", `⚠ ${t("web.plugins.load_failed", { error: mp.error })}`));
  const rows = [...(mp.catalogs || [])];
  if (rows.length) {
    const list = el("div", "plugin-list");
    for (const c of rows) {
      const r = el("article", "plugin-row plugin-mp");
      const main = el("div", "plugin-main"), title = el("div", "plugin-title");
      title.append(el("h4", null, c.name), el("span", "chip" + (c.official ? " ok" : ""), c.official ? t("web.plugins.official") : t("web.plugins.third_party_short")));
      main.append(title);
      if (c.description) main.append(el("p", "plugin-what clamp-2", c.description));
      const when = c.updated ? clock(c.updated, locale, { day: "numeric", month: "short" }) : "";
      main.append(el("p", "plugin-meta", [c.source, t("web.plugins.entries", { count: c.entries || 0 }),
        c.skipped && t("web.plugins.skipped", { count: c.skipped }), when && t("web.plugins.updated", { when })].filter(Boolean).join(", ")));
      for (const bad of [c.problem, c.error && t("web.plugins.not_updated", { error: c.error })].filter(Boolean)) main.append(el("p", "plugin-warn", `⚠ ${bad}`));
      const mark = el("div", "plugin-icon letter", c.name[0].toUpperCase());
      r.append(mark, main, el("div", "plugin-actions"));
      list.append(r);
    }
    parts.push(list);
  }
  parts.push(el("p", "hint", t("web.plugins.markets_how")));
  return parts;
}

// "Claude and Codex plugins": what the hub installed from the engines' own catalogs (the built-in claude-plugins-official
// and openai-curated). They are not in the shared list: the hub installs them when asked and gives each to the sessions
// that need it (hub tools grant). Per plugin: its catalog, what is inside (skills, commands, MCP servers), which sessions
// have it, what will not work as shipped (a placeholder instead of a server's sign-in data), "Give to a session…" and
// "Remove". The list comes with /api/marketplaces (engine); a server of an earlier release (until its restart) has no such
// field — the rows come from the snapshot's catalog then, without what is inside
const ENGINE = new Set(["claude-plugins-official", "openai-curated"]);
const engineCat = (name) => !!name && ((mp?.catalogs || []).find((c) => c.name === name)?.builtin ?? ENGINE.has(name));
// a session the core grants to: up, or asleep and coming up with the same set (core/tools LIVE + ASLEEP, not retired)
const GRANTABLE = new Set(["starting", "idle", "busy", "dialog", "held", "asleep", "parked", "absent"]);
const giving = new Map();   // plugin key -> the session picked in "Give to a session…" (open while the key is here)
const opened = new Set();   // "<key> <kind>" of a parts line opened to its whole list (a tap: a phone has no tooltip)
let focusPick = null;   // the key whose picker was just opened: the focus goes to its session list, not to the page
function enginePlugins() {
  if (Array.isArray(mp?.engine)) return mp.engine;
  return Object.entries(S.snap.catalog || {}).filter(([k, v]) => v.kind === "plugin" && engineCat(k.split("@").pop()))
    .map(([k, v]) => ({ key: k, entry: k.replace(/@[^@]*$/, ""), catalog: k.split("@").pop(), description: v.description || "" }))
    .sort((a, b) => a.key.localeCompare(b.key));
}
const holders = (key) => fact(() => (S.snap.sessions || []).filter((s) => s.state !== "removed" && (s.tools || []).includes(key)).map((s) => s.name));

// one line, cut; a tap or Enter opens the whole list (and closes it again) — it stays open across redraws of the tab
function partLine(id, label, names, count) {
  if (!count) return null;
  const line = el("p", "plugin-meta plugin-part" + (opened.has(id) ? "" : " clamp-1"), `${label}: ${names.join(", ")}${count > names.length ? "…" : ""}`);
  line.title = names.join(", ");
  line.tabIndex = 0;
  line.setAttribute("role", "button");
  line.setAttribute("aria-expanded", String(opened.has(id)));
  const flip = () => { if (!opened.delete(id)) opened.add(id); redraw(); };
  on(line, "click", id, flip);
  return on(line, "keydown", id, (n, e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); flip(); } });
}

function engineRow(p) {
  const r = el("article", "plugin-row plugin-engine");
  r.dataset.key = p.key;
  r.dataset.text = [p.entry, p.catalog, p.description, ...(p.skills || []), ...(p.commands || []), ...(p.mcp || [])]
    .join(" ").toLowerCase();
  const entry = (mp?.entries || []).find((e) => e.installed === p.key);
  const main = el("div", "plugin-main"), title = el("div", "plugin-title");
  title.append(el("h4", null, p.entry), el("span", "plugin-author", t("web.plugins.from_catalog", { name: p.catalog })));
  const about = p.description || entry?.description || "";
  const what = el("p", "plugin-what clamp-2", about || t("web.plugins.no_description"));
  what.title = about;
  main.append(title, what);
  const c = p.counts || {};
  for (const line of [partLine(`${p.key} skills`, t("web.plugins.engine_skills", { count: c.skills || 0 }), p.skills || [], c.skills),
    partLine(`${p.key} commands`, t("web.plugins.engine_commands", { count: c.commands || 0 }), p.commands || [], c.commands),
    partLine(`${p.key} mcp`, t("web.plugins.engine_mcp", { count: c.mcp || 0 }), p.mcp || [], c.mcp)]) if (line) main.append(line);
  const have = holders(p.key);
  main.append(el("p", "plugin-meta", have.length ? t("web.plugins.engine_granted", { names: have.join(", ") }) : t("web.plugins.engine_granted_none")));
  const warns = [p.missing && t("web.plugins.missing_dir"), entry?.revoked && t("web.plugins.revoked", { why: entry.revoked }),
    ...(p.warnings || []).filter((w) => w.code === "placeholder").map((w) => t("web.plugins.engine_placeholder", { server: w.server, value: w.value }))]
    .filter(Boolean);
  for (const w of warns) main.append(el("p", "plugin-warn", `⚠ ${w}`));
  const note = noteFor(`engine:${p.key}`);
  const bar = el("div", "plugin-actions");
  // a page server of the previous release (until its restart) has no grant path, it would answer 404 — no button
  if (!giving.has(p.key) && mp?.grant) {
    const give = el("button", "btn small", t("web.plugins.engine_give"));
    give.type = "button";
    bar.append(on(give, "click", "give", () => { giving.set(p.key, ""); focusPick = p.key; redraw(); }));
  }
  if (entry?.newer && !entry.revoked) {   // its catalog has a newer one; new rights — the list and "Allow and update"
    const at = (mp.catalogs || []).find((c) => c.name === p.catalog)?.commit;
    bar.append(action(t("web.plugins.update"), "/api/plugins/update", { name: p.key, ...(at ? { at } : {}) }, note,
      "btn small plugin-upd", reload));
  }
  bar.append(removeOf(p, have, note, main));
  if (giving.has(p.key)) main.append(giveBox(p.key, have, note));
  main.append(note);
  r.append(entry?.icon ? icon({ ...entry, name: p.entry }) : letterIcon(el("div", "plugin-icon"), { name: p.entry }), main, bar);
  return named(r, p.key);
}

// "Remove" of a Claude or Codex plugin: the sessions that have it lose it too (the server takes it from each first) —
// said before the press: "Taken from maps, tiles too", then "Remove" again; nobody has it — one press
const removing = new Set();   // plugin keys whose "Remove" asks again
function removeOf(p, have, note, main) {
  const drop = action(t("web.plugins.remove"), "/api/plugins/remove", { name: p.key }, note, "btn quiet small danger",
    () => { removing.delete(p.key); reload(); });
  if (!have.length) return drop;
  if (!removing.has(p.key)) {
    const ask = el("button", "btn quiet small danger", t("web.plugins.remove"));
    ask.type = "button";
    return on(ask, "click", "ask", () => { removing.add(p.key); redraw(); });
  }
  const box = el("div", "plugin-give");
  const no = el("button", "btn quiet small", t("web.plugins.engine_give_cancel"));
  no.type = "button";
  drop.dataset.sure = "1";
  on(no, "click", "no", () => { removing.delete(p.key); redraw(); });
  box.append(el("span", "hint", t("web.plugins.engine_remove_from", { names: have.join(", ") })), drop, no);
  main.append(box);
  return el("span", "plugin-sp");
}

// "Give to a session…": a session that does not have it yet, then "Give" — the owner's word from the page, the same fact
// as hub tools grant <session> <id> (the core brings a free session up with the new set, a sleeping one gets it on wake-up)
function giveBox(key, have, note) {
  const box = el("div", "plugin-give"), owner = note.dataset.key, busy = `${owner} grant`;
  const free = fact(() => (S.snap.sessions || []).filter((s) => GRANTABLE.has(s.state) && !(s.tools || []).includes(key)).map((s) => s.name));
  const cancel = on(el("button", "btn quiet small", t("web.plugins.engine_give_cancel")), "click", "cancel", () => { giving.delete(key); redraw(); });
  cancel.type = "button";
  if (!free.length) { box.append(el("span", "hint", t("web.plugins.engine_give_none")), cancel); return box; }
  const pick = el("select", "plugin-sort plugin-give-pick");
  pick.setAttribute("aria-label", t("web.plugins.engine_give_label"));
  for (const name of free) {
    const o = el("option", null, name);
    o.value = name;
    pick.append(o);
  }
  pick.value = free.includes(giving.get(key)) ? giving.get(key) : free[0];
  giving.set(key, pick.value);
  on(pick, "change", "session", (n) => giving.set(key, n.value));
  const ok = el("button", "btn small primary", t("web.plugins.engine_give_ok"));
  ok.type = "button";
  ok.disabled = inFlight.has(busy);
  on(ok, "click", "ok", async () => {
    if (inFlight.has(busy)) return;
    inFlight.add(busy);
    redraw();
    const r = await post("/api/tools/grant", { session: giving.get(key), tool: key });
    inFlight.delete(busy);
    notes.set(owner, { text: r.error ? t("web.plugins.failed", { error: r.error }) : (r.data?.text || t("web.plugins.done")), warn: !!r.error });
    if (!r.error) giving.delete(key);
    redraw();
  });
  box.append(pick, ok, cancel);
  return box;
}

function engineBlock() {
  const list = enginePlugins();
  const body = [];
  if (!list.length) body.push(el("p", "hint", t("web.plugins.engine_empty")));
  else { const box = el("div", "plugin-list"); box.append(...list.map(engineRow)); body.push(box); }
  for (const k of [...giving.keys()]) if (!list.some((p) => p.key === k)) giving.delete(k);
  return fold("plugins:engine", t("web.plugins.engine_title"), body, list.length, "plugin-engines");   // the search hides it whole when none of its rows matches
}

// what the plugins ask of the person (the red count in the side column of Settings): a plugin that failed, and newer
// versions (the author's or the catalog's) once the section has asked for them
export function pluginsWarn() {
  if (updates === null && S.snap) loadUpdates(false);   // its answer redraws Settings (hub-plugins)
  const { failed, newer } = needs();
  return failed.length + newer.length;   // the plugins the bands on top of the section name
}
// what the plugins ask of the person: the enabled ones that failed, and every installed one with a newer version (the
// author's or the catalog's)
function needs() {
  const mine = S.snap?.plugins || [];
  const failed = mine.filter(failedOf);
  const newer = mine.filter((p) => { const e = entryOf(p.name); return e ? e.newer && !e.revoked : !p.market && (updates || {})[p.name]; })
    .map((p) => {
      const e = entryOf(p.name), up = e ? { version: e.version } : updates[p.name];
      // bulk: "Update all" can do it — a catalog's version, or the author's one its review found fine
      return { name: p.name.replace(/^.*:/, ""), version: up?.version || "", bulk: !!e || up?.review?.state === "ok" };
    });
  return { failed, newer };
}
// the bands on top of the section: what can be updated (with "Update all": the update buttons a catalog version or a
// review found fine has; a review to start or a "risky" verdict stays on its row), what failed (its row says how)
function bands() {
  const { failed, newer } = needs(), out = [];
  if (newer.length) {
    const all = el("button", "btn small primary", t("web.plugins.update_all"));
    all.type = "button";
    on(all, "click", "all", () => {
      for (const b of wrap?.querySelectorAll(".plugin-row:not(.plugin-entry) .plugin-actions .plugin-upd[data-bulk]:not(:disabled)") || []) b.click();
    });
    out.push(band(t("web.plugins.band_newer", { count: newer.length }),
      newer.map((n) => (n.version ? t("web.plugins.band_newer_to", { name: n.name, version: n.version }) : n.name)).join(", "),
      newer.some((n) => n.bulk) ? [all] : []));
  }
  if (failed.length) {
    // "Show": the first such plugin's row, where its warning and its "Fix" are
    const show = el("button", "btn small", t("web.plugins.band_show"));
    show.type = "button";
    on(show, "click", "show", () => {
      const r = wrap?.querySelector(".plugin-row[data-failed]");
      openFold(r?.closest(".plugin-fold"));
      r?.scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
      r?.querySelector(":scope > .plugin-actions button")?.focus({ preventScroll: true });   // the row's own buttons: those behind "…" are hidden
    });
    out.push(band(t("web.plugins.band_failed", { count: failed.length }), failed.map(calledOf).join(", "), [show]));
  }
  return out;
}
// the section: the bands, the search field (one node: it keeps the text and the caret), the filters, the outcome of the last
// press, what is installed and what can be
export function pluginParts() {
  if (!wrap) {
    wrap = el("div", "plugins");
    input = el("input", "plugin-filter");
    input.type = "search";
    input.placeholder = t("web.plugins.filter_placeholder");
    input.setAttribute("aria-label", t("web.plugins.filter_label"));
    input.value = query;
    on(input, "input", "find", (n) => { query = n.value; filter(body); redraw(); });
  }
  load();
  if (updates === null) loadUpdates(false);
  // the magnifier on the left of the field, the hint after it: as the search of the secrets
  const built = drawParts(wrap, [box("bands", "div", "plugin-bands", [live("bands", bands)]),
    box("find", "label", "plugin-find", [part("sign", null, () => hubIcon("search")), given("field", [input])]),
    box("picks", "div", "plugin-filters", [live("picks", filters)]), live("notice", noticeBox),
    box("body", "div", "", [box("link", "div", "plugin-link-slot", [live("link", linkOf)]), live("list", listParts)])]);
  body = wrap.lastChild;
  if (built) filter(body);
  if (focusPick) { wrap.querySelector(`.plugin-engine[data-key="${CSS.escape(focusPick)}"] .plugin-give-pick`)?.focus(); focusPick = null; }
  return [given("section", [wrap])];
}
// a plugin of Claude Code or Codex installs here as it is shown (pluginlink.js); a page plugin of the hub — linkBox
function linkOf() {
  const link = repoOf(query);
  return link && linkView(query.trim(), () => linkBox(link), reload, redraw, mp?.link);
}
// what can be installed: the catalogs' entries and the ones by link
function offered() {
  const mine = S.snap.plugins || [];
  const sources = new Set(mine.map((p) => (p.source || "").toLowerCase()).filter(Boolean));
  // the engines' catalogs (Claude Code, Codex) are not in the shared list: their plugins have a section of their own
  const entries = (mp?.entries || []).filter((e) => !engineCat(e.catalog)).map((e) => ({ ...e, mp: true, cat: e.catalog }));
  for (const e of entries) fromCatalog.add(e);
  // by link: if the same repo is pinned in a connected catalog — one row, from the catalog (an unpinned entry cannot
  // be installed from the page — the row with code review stays)
  const fromMp = new Set(entries.filter((e) => e.pinned).map((e) => (e.repo || "").toLowerCase()).filter(Boolean));
  // and for the installed ones' filter; rows without link come only from a server of an earlier release (until its restart)
  for (const p of available || []) p.cat = p.link ? "" : author(p);
  const old = (available || []).filter((p) => !sources.has((p.repo || "").toLowerCase()) && !fromMp.has((p.repo || "").toLowerCase()));
  const rest = [...entries.filter((e) => !e.installed || e.type === "module"), ...old];
  dated = rest.some(dayOf);
  return rest;
}
// filters: category and kind — always; catalog — when there is more than one
function filters() {
  const cats = [...new Set([...(mp?.catalogs || []).filter((c) => !engineCat(c.name)).map((c) => c.name),
    ...offered().map((p) => p.cat).filter(Boolean)])].sort();
  if (catBy !== "all" && !cats.includes(catBy)) catBy = "all";
  return [select("plugin-category", t("web.plugins.category_label"), [["all", t("web.plugins.category_all")], ...CATEGORIES],
    categoryBy, (v) => { categoryBy = v; }), select("plugin-kind", t("web.plugins.kind_label"), [["all", t("web.plugins.kind_all")], ...GROUPS], kindBy, (v) => { kindBy = v; }),
    ...(cats.length > 1 ? [select("plugin-cat", t("web.plugins.catalog_label"), [["all", t("web.plugins.catalog_all")], ...cats.map((c) => [c, c])], catBy, (v) => { catBy = v; })] : [])];
}
function listParts() {
  iconUses.clear();
  const mine = S.snap.plugins || [], rest = offered();
  const parts = [sectionHead(t("web.plugins.installed_title"), mine.length)];
  if (mine.length) {
    // the first ten are in view, the rest is one row away (a long list is not a wall)
    const cut = mine.length > 11 ? 10 : mine.length, list = el("div", "plugin-list");
    list.append(...mine.slice(0, cut).map(installedRow));
    if (cut < mine.length) {
      const more = el("div", "plugin-list");
      more.append(...mine.slice(cut).map(installedRow));
      list.append(fold("plugins:rest", t("web.plugins.more_n", { count: mine.length - cut }), more, "", "plugin-rest"));
    }
    parts.push(list);
  } else parts.push(el("p", "hint", t("web.plugins.none_installed")));
  const none = el("p", "hint plugin-none", t("web.plugins.no_match"));
  none.hidden = true;
  parts.push(none);
  // the catalog: what can be installed (by category), the Claude and Codex plugins, the marketplaces, the core modules
  const ready = available && mp, avail = [];
  if (ready && rest.length > 1) {
    avail.push(select("plugin-order", t("web.plugins.sort_label"), [["popular", t("web.plugins.sort_popular")], ...(dated ? [["newest", t("web.plugins.sort_newest")]] : []), ["name", t("web.plugins.sort_name")]], order(), (v) => {
      sortBy = v;
      try { localStorage.setItem(SORT, sortBy); } catch { /* unavailable */ }
    }));
  }
  if (!ready) avail.push(el("p", "hint", t("web.plugins.loading")));
  else if (!rest.length) avail.push(el("p", "hint", loadError ? t("web.plugins.load_failed", { error: loadError }) :
    t("web.plugins.empty_catalog")));
  else {
    // groups by category — as compact rows, not a column of identical cards; "Newest first" is one list across categories
    const box = el("div", "plugin-catalog");
    if (order() === "newest") {
      const g = el("section", "plugin-group");
      const list = el("div", "plugin-list");
      list.append(...sorted(rest).map(catalogRow));
      g.append(list);
      box.append(g);
    }
    for (const [category, label] of order() === "newest" ? [] : CATEGORIES) {
      const items = sorted(rest.filter((p) => categoryOf(p) === category));
      if (!items.length) continue;
      const g = el("section", "plugin-group");
      const list = el("div", "plugin-list");
      list.append(...items.map(catalogRow));
      const head = el("h4", "plugin-group-head", label);
      head.append(el("span", "sp-cnt", String(items.length)));
      g.append(head, list);
      box.append(g);
    }
    avail.push(box);
  }
  const foot = el("p", "hint plugin-foot", t("web.plugins.footer", { api: S.snap.plugin_api || "1.0" }));
  const rows = [fold("plugins:avail", t("web.plugins.available"), avail, ready ? rest.length : "", "plugin-avail"), engineBlock()];
  if (mp && !mp.none) rows.push(fold("plugins:markets", t("web.plugins.markets_head"), [...marketsBlock(), foot], (mp.catalogs || []).length, "plugin-markets"));
  rows.push(linkRow(t("web.plugins.core_modules"), "#/settings/modules", t("web.plugins.core_modules_where")));
  parts.push(el("h3", "plugin-section plugin-catalog-head", t("web.plugins.catalog_head")), ...rows);
  if (!(mp && !mp.none)) parts.push(foot);
  return parts;
}
