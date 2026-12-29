// Settings → Modules: lists every module (browsers, Tailscale, everything else) with a detailed description of what it
// gives. A module card shows what it gives, whether it is on, and how to turn it on; browsers and voice carry their
// setup inside; optional modules (voice reply) have a toggle.
import { el, icon } from "./dom.js";
import { group, row } from "./setrows.js";
import { clock } from "./clock.js";
import { post } from "./api.js";
import { browsersSection } from "./browsers.js";
import { voiceCard } from "./voicehelp.js";
import { moduleSettings, hasModuleSettings } from "./settingrow.js";
import { t, locale } from "./i18n.js";
import { keepOpen } from "./keepopen.js";

const STATE = { on: t("web.modules.state_on"), part: t("web.modules.state_part"), off: t("web.modules.state_off") };
const SECTIONS = { browsers: browsersSection, stats: statsSection };
let got = null, installed = [], pending = false;
const failed = new Map();   // third-party module -> refusal of the last action (the view is rebuilt after load)
const reports = new Map();   // the stats report shown last: a rebuilt block shows it at once
const asking = new Map();   // stats report -> its request in flight

// a module is a row: its name and what it gives in one line on the left; on the right its state, or the switch; the chevron opens
// the rest (the full words, the command, how to turn it on, its settings and setup)
function switchFor(on, busy, onChange, name = "") {
  const sw = el("input", "switch module-toggle");
  sw.type = "checkbox";
  sw.checked = !!on;
  sw.setAttribute("role", "switch");
  if (name) sw.setAttribute("aria-label", name);   // the switch sits in a row's summary: it needs its own name
  sw.disabled = !!busy;
  sw.addEventListener("click", (e) => e.stopPropagation());   // the row is not folded by a press on its switch
  sw.addEventListener("change", onChange);
  return sw;
}

function foldedRow(key, name, line, right, body, { cls = "", open = false } = {}) {
  const d = el("details", `sp-fold mod${cls ? " " + cls : ""}`);
  keepOpen(d, key, open);
  const sum = el("summary", "sp-row sp-link mod-row");
  const left = el("div", "sp-l"), lb = el("span", "sp-lb");
  lb.append(...[].concat(name));
  left.append(lb);
  if (line) left.append(el("span", "sp-h mod-line", line));
  const r = el("span", "sp-r");
  r.append(...right.filter(Boolean));
  const chev = el("span", "sp-chev");
  chev.append(icon("chevron"));
  r.append(chev);
  sum.append(left, r);
  const inner = el("div", "sp-fold-body mod-body");
  inner.append(...body.filter(Boolean));
  d.append(sum, inner);
  return d;
}

function card(m) {
  if (m.id === "voice") {   // the hub's dictation is a row of its own kind: one switch, the models folded inside (voicehelp.js)
    const c = voiceCard(m);
    c.dataset.state = m.state;
    return c;
  }
  const body = [];
  if (m.gives) body.push(el("p", "sp-h", m.gives));
  if (m.detail) body.push(el("p", "sp-h", m.detail));
  if (m.command) {  // which command it runs — display only: changed in the hub settings, not from the page
    const cmd = el("code", "module-cmd", m.command);
    cmd.title = t("web.modules.command_title");
    body.push(el("p", "sp-h", t("web.modules.command")), cmd);
  }
  if (m.how && m.state !== "on" && !(m.toggle && m.enabled)) body.push(el("p", "sp-h", t("web.modules.how", { how: m.how })));
  const own = moduleSettings(m.id);   // the module's settings live here too (the core serves them only while the module is on)
  if (own) {
    const det = el("details");
    det.append(el("summary", null, t("web.settings.tab.general")), own);
    keepOpen(det, m.id + ":set");
    body.push(det);
  }
  if (m.section && SECTIONS[m.section]) {
    const det = el("details");
    det.append(el("summary", null, t("web.modules.setup")), SECTIONS[m.section]());
    keepOpen(det, m.id, m.state !== "on");
    body.push(det);
  }
  // on the right: the switch of an optional module, else a short word of its state (the detail when it is short)
  const right = [];
  if (m.toggle) {
    right.push(switchFor(m.enabled, false, async (e) => {
      const sw = e.target;
      sw.disabled = true;
      const r = await post("/api/modules/toggle", { id: m.id, enabled: sw.checked });
      if (r.error) { sw.checked = !sw.checked; sw.disabled = false; sw.title = r.error; return; }
      if (!(await load())) window.dispatchEvent(new Event("hub-modules"));   // even without new data: the switch comes back enabled
    }, m.title));
  } else {
    const word = m.detail && m.detail.length <= 28 ? m.detail : m.core ? t("web.modules.core") : STATE[m.state] || m.state;
    right.push(el("span", "sp-v", word));
  }
  // a module that is not set up and has its setup here (voice, statistics) comes open: that is what the person came for
  const c = foldedRow(`mod:${m.id}`, m.title, m.gives, right, body, { cls: "mod-item module-card", open: !!m.section && m.state !== "on" });
  c.dataset.state = m.state;
  return c;
}

// statistics (telemetry settings): what will be sent and what was sent — the same text as hub stats and
// hub stats log; loaded when expanded (the report is built from the journal — takes seconds)
function report(what) {   // one request per `what` at a time: blocks are rebuilt with every snapshot while it runs
  if (!asking.has(what)) {
    asking.set(what, fetch(`/api/stats?what=${what}`).then((r) => r.json()).then((j) => j.text || j.error || "")
      .catch(() => t("web.modules.stats_offline"))
      .then((text) => { reports.set(what, text); asking.delete(what); return text; }));
  }
  return asking.get(what);
}

function statsSection() {
  const wrap = el("div", "stats-peek");
  for (const [what, title] of [["next", t("web.modules.stats_next")], ["sent", t("web.modules.stats_sent")]]) {
    const d = el("details"), pre = el("pre", null, reports.get(what) ?? t("web.modules.loading"));
    keepOpen(d, "stats:" + what);
    d.append(el("summary", null, title), pre);
    const ask = () => {
      pre.textContent = t("web.modules.loading");
      report(what).then((text) => { pre.textContent = text; });
    };
    let seen = d.open;   // a block restored open after a rebuild does not start a request: it joins the one under way
    d.addEventListener("toggle", () => {
      if (d.open === seen) return;
      seen = d.open;
      if (seen) ask();
    });
    if (d.open && (asking.has(what) || !reports.has(what))) ask();
    wrap.append(d);
  }
  return wrap;
}

function load() {
  pending = true;
  // on failure the previous list stays; 503 (the page is still reading the journal) while there is no list — ask again in 3 s
  return fetch("/api/modules").then((r) => { if (r.status >= 400) throw r.status; return r.json(); }).then((j) => {
    pending = false;
    const fresh = JSON.stringify([j.modules, j.installed || []]) !== JSON.stringify([got, installed]);
    got = j.modules;
    installed = j.installed || [];
    if (fresh) window.dispatchEvent(new Event("hub-modules"));
    return fresh;
  }).catch((status) => {
    pending = false;
    // redraws the tab if it is open; if the list already exists, do not redraw (card fields would lose input)
    if (status === 503 && !got) setTimeout(() => window.dispatchEvent(new Event("hub-modules")), 3000);
    return false;
  });
}

// the filter of the list: a module stays when its words hold what was typed
let query = "";
const holds = (m) => !query || [m.title, m.gives, m.name, m.description].some((x) => String(x || "").toLocaleLowerCase().includes(query));

export function modulesSection() {
  const wrap = el("div", "modules");
  if (!got) {
    wrap.append(el("p", "hint", t("web.modules.loading")));
    if (!pending) load();
    return wrap;
  }
  const find = el("label", "sec-find mod-find");
  const input = el("input");
  input.type = "search";
  input.value = query;
  input.placeholder = t("web.modules.find");
  input.setAttribute("aria-label", t("web.modules.find"));
  input.autocomplete = "off";
  input.addEventListener("input", () => { query = input.value.trim().toLocaleLowerCase(); if (wrap.isConnected) fill(); });
  find.append(icon("search"), input);
  const body = el("div", "mod-groups");
  wrap.append(find, body);
  function fill() {
    // working core parts without a toggle or settings go in one folded row; the ones that work, the ones that can be turned on,
    // and the third-party ones are the groups
    const quiet = (m) => m.state === "on" && !m.toggle && !m.section && !hasModuleSettings(m.id);
    const mine = got.filter(holds);
    const running = mine.filter((m) => !quiet(m) && (m.state !== "off" || (m.toggle && m.enabled)));
    const can = mine.filter((m) => !quiet(m) && !running.includes(m));
    const always = mine.filter(quiet);
    const parts = [];
    if (running.length || always.length) {
      const rows = running.map(card);
      if (always.length) {
        const det = el("details", "sp-fold mod-quiet");
        keepOpen(det, ":quiet");
        const sum = el("summary", "sp-row sp-link");
        const lb = el("span", "sp-lb", t("web.modules.quiet_row"));
        const r = el("span", "sp-r");
        const chev = el("span", "sp-chev");
        chev.append(icon("chevron"));
        r.append(el("span", "sp-v", String(always.length)), chev);
        sum.append(lb, r);
        const inner = el("div", "sp-fold-body mod-body");
        inner.append(...always.map(card));
        det.append(sum, inner);
        rows.push(det);
      }
      parts.push(group(t("web.modules.group_running"), rows, { count: running.length + always.length }));
    }
    if (can.length) parts.push(group(t("web.modules.group_can"), can.map(card), { count: can.length }));
    const third = thirdParty();
    if (third) parts.push(third);
    if (!parts.length) parts.push(el("p", "hint", t("web.settings.find_none")));
    body.replaceChildren(...parts);
  }
  fill();
  if (!pending) load();   // fresh data on each opening of the tab; core snapshots do not trigger it
  return wrap;
}

// Third-party modules (Module API, installed with `hub module add`) are shown, each marked as third-party: the same
// rows as `hub modules`, with a badge, source, permissions and buttons
const THIRD_STATE = { ready: "on", static: "on", starting: "wait", disabled: "off", suspended: "bad", stopped: "bad", blocked: "bad" };
const CAPS = {
  "launch.env": t("web.modules.cap_launch_env"), cli: t("web.modules.cap_cli"), doctor: t("web.modules.cap_doctor"),
  exec: t("web.modules.cap_exec"), fs: t("web.modules.cap_fs"), net: t("web.modules.cap_net"), http: t("web.modules.cap_http"),
  prompt: t("web.modules.cap_prompt"), "core.write": t("web.modules.cap_core_write"),
  "voice.transcribe": t("web.modules.cap_voice_transcribe"), sessions: t("web.modules.cap_sessions"),
  accounts: t("web.modules.cap_accounts"), messages: t("web.modules.cap_messages"), model: t("web.modules.cap_model"),
  profile: t("web.modules.cap_profile"),
  speech: t("web.modules.cap_speech"), stats: t("web.modules.cap_stats"),
  "bus.transport": t("web.modules.cap_bus_transport"), "task.admit": t("web.modules.cap_task_admit"),
  "queue.pause": t("web.modules.cap_queue_pause"), "message.rush": t("web.modules.cap_message_rush"),
};
const THIRD_LABEL = {
  ready: t("web.modules.third_ready"), static: t("web.modules.third_static"), starting: t("web.modules.third_starting"), disabled: t("web.modules.third_disabled"),
  suspended: t("web.modules.third_suspended"), stopped: t("web.modules.third_stopped"), blocked: t("web.modules.third_blocked"),
};
const hhmm = (ts) => clock(ts, locale);

function thirdParty() {
  const mine = installed.filter(holds);
  if (query && !mine.length) return null;
  const rows = [el("p", "sp-h mod-third-intro", t("web.modules.third_intro")), ...mine.map(thirdCard)];
  if (!installed.length) rows.push(el("p", "hint", t("web.modules.third_none")));
  const cmd = el("code", "module-cmd", t("web.modules.third_cmd"));
  rows.push(row({ label: t("web.modules.third_add"), hint: t("web.modules.third_how"), value: cmd, cls: "mod-add" }));
  return group(t("web.modules.third_title"), rows, { count: installed.length, cls: "third-party-list" });
}

// a third-party module is a row like the others: the name with its version, the description, the switch; the rights, the
// source and the rarer actions are in the opened part
function thirdCard(m) {
  const body = [];
  const from = m.origin === "git"
    ? t(m.ref ? "web.modules.third_from_git_ref" : "web.modules.third_from_git", { source: m.source, ref: m.ref, commit: (m.commit || "").slice(0, 12) })
    : m.embed ? t("web.modules.third_from_embed", { embed: m.embed, source: m.source })   // the build's code (core/embed.py)
    : t("web.modules.third_from_path", { source: m.source });
  const where = el("p", "sp-h module-from", from);
  where.append(el("span", null, ", " + t("web.modules.third_api", { api: m.api || "—" })));
  if (m.trusted) where.append(el("span", null, ", " + t("web.modules.third_trusted")));
  body.push(where);
  const why = m.state === "suspended" ? t("web.modules.third_why_suspended", { time: m.until ? hhmm(m.until) : "?", failure: m.failure })
    : m.state === "stopped" ? t("web.modules.third_why_stopped", { failure: m.failure })
    : m.state === "blocked" ? t("web.modules.third_why_blocked", { reason: m.reason }) : "";
  if (why || m.halt !== "ok") {   // the reason and the button that clears it — on one row
    const r = el("div", "module-row");
    r.append(...(why ? [el("p", "hint warn module-why", why)] : []));
    if (m.halt !== "ok") r.append(act(m, "reset", m.halt === "suspended" ? t("web.modules.third_reset_pause") : t("web.modules.third_reset_stop"), {}, "btn small"));
    body.push(r);
  }
  if (m.core_write) {   // the right to write to core state — made prominent, ahead of the permissions list
    const r = el("div", "module-row"), w = el("p", "hint core-written", t("web.modules.third_core_write", { name: m.name }));
    const done = m.core_written;
    if (done) w.append(el("span", null, " " + t("web.modules.third_core_written", { count: done.count || 0 })));
    r.append(w);
    if (done && !done.forgot) r.append(act(m, "forget", t("web.modules.third_forget"), {}, "btn quiet small"));
    body.push(r);
  }
  if (m.model) {   // model calls on the hub accounts spend the owner's limits: the owner allows it with the button here
    const r = el("div", "module-row model-right");
    r.append(el("p", "hint" + (m.model_allowed ? "" : " warn"), t(m.model_allowed ? "web.modules.third_model_on" : "web.modules.third_model")),
      act(m, "model", m.model_allowed ? t("web.modules.model_deny") : t("web.modules.model_allow"), { allowed: !m.model_allowed },
        m.model_allowed ? "btn quiet small" : "btn small"));
    body.push(r);
  }
  const caps = el("p", "module-caps");
  caps.append(el("span", "hint", t("web.modules.third_rights")));
  for (const cap of m.capabilities) caps.append(el("span", "cap" + (cap === "core.write" || cap === "model" ? " danger" : ""), CAPS[cap] || cap));
  if (!m.capabilities.length) caps.append(el("span", "hint", t(m.state === "static" ? "web.modules.third_rights_static" : "web.modules.third_rights_none")));
  body.push(caps);
  if (m.dev) body.push(el("p", "hint", t("web.modules.third_dev")));
  if (failed.has(m.name)) body.push(el("p", "hint warn", failed.get(m.name)));
  const name = [el("span", null, m.name), el("span", "module-ver", m.version)];
  const state = m.state === "ready" ? null : el("span", "pill module-state", THIRD_LABEL[m.state] || m.state);
  const sw = switchFor(m.enabled, false, async (e) => {
    const box = e.target;
    box.disabled = true;
    const r = await post("/api/modules/enable", { name: m.name, enabled: box.checked, embed: !!m.embed });
    if (r.error) failed.set(m.name, r.error); else failed.delete(m.name);
    if (!(await load())) window.dispatchEvent(new Event("hub-modules"));   // even without new data: show the refusal, restore the switch
  }, m.name);
  sw.dataset.act = "enable";
  const c = foldedRow(`third:${m.name}`, name, m.description, [state, sw], body, { cls: "mod-item module-card third-party" });
  c.dataset.state = THIRD_STATE[m.state] || "bad";
  c.dataset.name = m.name;
  return c;
}

function act(m, what, label, extra, cls) {
  const b = el("button", cls, label);
  b.type = "button";
  b.dataset.act = what;
  b.addEventListener("click", async () => {
    b.disabled = true;
    const r = await post(`/api/modules/${what}`, { name: m.name, ...extra });
    if (r.error) failed.set(m.name, r.error);
    else failed.delete(m.name);
    if (!(await load())) window.dispatchEvent(new Event("hub-modules"));   // even without new data: show the refusal, restore the button
  });
  return b;
}
