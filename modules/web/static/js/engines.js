// Two engines in one hub (spec d3155086): sessions run on Claude Code or on Codex. The page reads snap.engines — a row per
// engine (allowed, the main one, its program found, its sign-in, its limits, how many sessions) — and each session's
// `engine` and `engine_off` (it sleeps on an engine the hub has turned off). Everything here shows only when the hub has
// two engines or sessions on two: a hub with one engine looks as before. «Settings → Accounts» is always there: the main
// engine, each engine's switch, and under each engine's row its sign-in and its pool of accounts — Claude Code's from
// the Accounts pool (snap.accounts: none in a build without it), Codex's from snap.codex (no "Add" in a build without its
// pool); a second engine is turned on there.
import { el, placeNodes } from "./dom.js";
import { S, render } from "./state.js";
import { banner, post } from "./api.js";
import { t } from "./i18n.js";
import { group, row, band, rowButton } from "./setrows.js";
import { codexBlock } from "./codex.js";
import { accountsSection, probeSig } from "./accounts.js";
import { confirmDlg } from "./dialogs.js";
import { criticSection, refreshCritic } from "./critic.js";

export const engineRows = () => (Array.isArray(S.snap?.engines) ? S.snap.engines : []);
const rowOf = (id) => engineRows().find((e) => e.id === id);
// more than one engine is on, or sessions run on more than one (one turned off still has its sessions): the page shows
// engines; otherwise not a node of it changes
export function twoEngines() {
  const rows = engineRows();
  return rows.filter((e) => e.allowed).length > 1 || rows.filter((e) => e.sessions > 0).length > 1;
}
// the engines that get a line in the limits: the ones turned on. One turned off has none, whatever sessions still sleep on
// it (their mark says so) and whatever reading it left: fewer than two lines — the limits line as on a hub with one engine
export const limitEngines = (rows = engineRows()) => rows.filter((e) => e.allowed);
export const engineLabel = (id) => rowOf(id)?.label || (id === "codex" ? "Codex" : "Claude Code");
export const mainEngine = () => engineRows().find((e) => e.default)?.id || "claude";
// the engine's short name, the same in every language (the products' names): on the model button and in the limits line
export const shortEngine = (id) => (id === "codex" ? "Codex" : "Claude");

// "Move to <main engine>": the existing model change — "default" is the main engine's default model (the core keeps
// the conversation of the engine it leaves for a return)
export async function moveToMain(s) {
  const r = await post("/api/session/model", { session: s.name, model: "default" });
  if (r.error) banner(r.error);
  else if (r.data?.queued) banner(r.data.text);
  render();
}

// turn an engine on (the owner's word, as hub engines allow): a hub built entirely on Codex takes Claude Code on after a
// soft restart, which the core asks for itself — said in the banner
export async function turnOn(engine) {
  const mine = hold(engine, true);
  const r = await post("/api/engines", { do: "allow", engine });
  if (r.error) { if (want[engine] === mine) delete want[engine]; banner(r.error); }
  else if (r.data?.restart) banner(t("web.engines.restart"));
  drop();
}

// the two actions of a session asleep on an engine turned off: as menu items (the list) or buttons (the bar)
export function offActions(s) {
  const off = s.engine_off, main = mainEngine();
  return [
    { label: t("web.engines.move_to", { engine: engineLabel(main) }), onClick: () => moveToMain(s), primary: true },
    { label: t("web.engines.turn_on", { engine: engineLabel(off) }), onClick: () => turnOn(off) },
  ];
}

// ——— «Settings → Accounts» ———
let detail = null, loadedAt = 0, loading = false, reload = false, ask = null;   // ask: the engine whose turning off waits for a choice
// a switch pressed and not yet read back: engine id → {on, ts}. The core folds the new setting and the snapshot shows it a
// moment later (seconds on a big journal): until it does, the switch stays where it was put and the engine's row says
// «Turning on…», instead of the switch jumping back and the sign-in standing empty
const want = {};
const WANT_MAX = 45000;
function hold(id, on) {
  const mine = { on, ts: Date.now() };
  want[id] = mine;
  setTimeout(() => { if (want[id] === mine) { delete want[id]; render(); } }, WANT_MAX);
  render();
  return mine;
}
const wanted = (e) => (want[e.id] ? want[e.id].on : !!e.allowed);
let draft = "", giving = false;   // Anthropic's code being typed (a browser on another machine), and while it goes
const note = el("p", "ac-note eng-note");
note.setAttribute("role", "status");
function drop() { loadedAt = 0; load(true); }
// again: a change was made (a switch, an install, a sign-in) while a reading was under way: that reading was asked before
// it and does not say it — one more follows at once, not in half a minute
async function load(again) {
  if (loading) { if (again) reload = true; return; }
  loading = true;
  reload = false;
  try {
    const r = await fetch("/api/engines", { headers: { "X-Hub": "1" } });
    if (r.ok) detail = await r.json();
  } catch { /* the snapshot's rows stay */ } finally {
    loading = false;
    loadedAt = reload ? 0 : Date.now();
  }
  if (reload) return load();
  render();
}

async function act(body, done) {
  note.textContent = "…";
  const mine = body.do === "allow" || body.do === "deny" ? hold(body.engine, body.do === "allow") : null;
  const r = await post("/api/engines", body);
  if (mine && r.error && want[body.engine] === mine) { delete want[body.engine]; render(); }
  note.textContent = r.error ? r.error : done || "";
  if (!r.error && r.data?.restart) note.textContent = t("web.engines.restart");
  ask = null;
  drop();
}

// what the snapshot and /api/engines say of one engine's program, in one line: found, version, sessions (its sign-in and
// its accounts are the rows under it)
function facts(e, d) {
  // the version that runs is on the «Version» row under it (sourceRow), when the server says where the program comes from
  const prog = d?.program, parts = [], ver = d?.source ? "" : prog?.version;
  parts.push(e.found || prog?.found ? (ver ? t("web.engines.version", { version: ver }) : t("web.engines.found"))
    : t("web.engines.not_found"));
  parts.push(t("web.engines.sessions", { count: e.sessions || 0 }));
  return parts.join(", ");
}

// ——— Claude Code's sign-in: the step «Setup» runs (modules/setup: `claude auth login`), as the setup band ———
const claudeJob = () => (detail?.engines || []).find((d) => d.id === "claude")?.sign_in?.job || {};
// the browser is on the hub's machine (with a screen): the sign-in's local link; elsewhere Anthropic's page and a code to
// paste here
const loginUrl = (j) => (detail?.here ? j.local_url || j.url : j.url || j.local_url);

let starting = false;   // «Sign in» was pressed and its step is being asked for: a second press opens no second window

async function claudeLogin() {
  if (starting) return;
  starting = true;
  render();
  // the window opens on the press (a browser lets a window open only then), the link goes into it once the step has it
  const w = window.open("", "_blank");
  if (w) w.opener = null;   // the sign-in's site gets no hold of this page
  const was = claudeJob().started;   // an earlier sign-in's file keeps its expired link: only the new one's
  note.textContent = "…";
  let r;
  try {
    r = await post("/api/setup/run", { step: "login" });
  } finally {
    starting = false;
  }
  if (r.error) { note.textContent = r.error; if (w) w.close(); render(); return; }
  note.textContent = "";
  const end = Date.now() + 60000;
  const look = async () => {
    await load(true);
    const j = claudeJob();
    const url = j.state === "running" && j.started !== was ? loginUrl(j) : "";
    if (url && /^https?:\/\//.test(url)) { if (w && !w.closed) w.location.href = url; return; }
    if (Date.now() < end && !(w && w.closed)) setTimeout(look, 700);
    else if (w && !w.closed) w.close();
  };
  look();
}

async function giveCode(text) {
  giving = true;
  render();
  const r = await post("/api/setup/input", { step: "login", text });
  giving = false;
  note.textContent = r.error || "";
  if (!r.error) draft = "";
  drop();
}

function codeForm() {
  const f = el("form", "su-code eng-code");
  const inp = el("input");
  inp.type = "text";
  inp.name = "eng-code";
  inp.autocomplete = "off";
  inp.spellcheck = false;
  inp.placeholder = t("web.setup.login_code");
  inp.setAttribute("aria-label", t("web.setup.login_code"));
  inp.value = draft;
  inp.addEventListener("input", () => { draft = inp.value; });
  const go = el("button", "btn small", t("web.setup.send"));
  go.disabled = giving;
  inp.disabled = giving;
  f.addEventListener("submit", (ev) => {
    ev.preventDefault();
    if (giving || !inp.value.trim()) return;   // one sending at a time: a second Enter sends nothing
    inp.blur();   // the section redraws with the step's answer (checking, a wrong code), not under the person's caret
    giveCode(inp.value.trim());
  });
  f.append(inp, go);
  return f;
}

// the sign-in row under Claude Code: who is signed in, or "Sign in"; while a sign-in goes on — its link, and the code
// field when the browser is on another machine. Nothing while «Setup» cannot tell (no program yet, an older Claude Code)
function claudeSignIn(d) {
  const l = d?.sign_in;
  if (!l || ["wait", "unknown"].includes(l.state)) return null;
  const j = l.job || {};
  let value = "", hint = "";
  const acts = [];
  if (l.state === "ok") {
    value = l.via === "team" ? t("web.engines.via_pool") : l.account?.email || t("web.engines.signed_in");
    if (l.via === "working") hint = t("web.engines.via_working");
  } else if (l.state === "running") {
    const url = loginUrl(j);
    if (!url) hint = t("web.setup.login_starting");
    else {
      const a = el("a", "btn small primary", t("web.setup.app_login_go"));
      a.href = url;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      acts.push(a);
      // the browser elsewhere: Anthropic's page shows a code, the field under the row takes it
      hint = j.code_sent ? t("web.setup.login_checking") : detail?.here ? "" : t("web.engines.paste_code");
    }
  } else {
    value = t("web.engines.signed_out");
    const b = rowButton(t("web.engines.sign_in"), claudeLogin, "primary");
    b.disabled = starting;
    acts.push(b);
    // the reason as the setup band says it: a wrong code, nothing for a sign-in that ran out of time, the step's words
    if (l.state === "failed") hint = j.why === "code" ? t("web.setup.login_bad_code") : j.why === "timeout" ? ""
      : j.why === "gone" ? t("web.setup.gone") : j.text || j.why || "";
  }
  const r = row({ label: t("web.engines.sign_in_label"), hint, value, actions: acts, cls: "eng-signin" });
  r.dataset.state = l.state;
  return l.state === "running" && loginUrl(j) && !detail?.here ? [r, codeForm()] : [r];
}

function onSwitch(e, box) {
  if (box.checked) return act({ do: "allow", engine: e.id });
  if (e.sessions > 0) { ask = e.id; render(); return; }   // its sessions: sleep, or move them all — the owner's choice
  return act({ do: "deny", engine: e.id });
}

function engineRow(e, d) {
  const box = el("input", "switch");
  box.type = "checkbox";
  const on = wanted(e), pending = on !== !!e.allowed;
  box.checked = on;
  box.disabled = !!e.default;   // the main engine is not turned off: another one becomes the main first
  // the switch's name is the engine; its checked state says on or off, the tooltip says it in words
  box.setAttribute("aria-label", e.label);
  box.title = e.default ? t("web.engines.main_cannot_off") : on ? t("web.engines.on_aria", { engine: e.label })
    : t("web.engines.turn_on", { engine: e.label });
  box.addEventListener("change", () => onSwitch(e, box));
  const acts = [];
  const prog = d?.program;
  if (e.id === "codex" && prog) {
    if (prog.state === "running") acts.push(el("span", "sp-v", t("web.engines.installing")));
    else if (prog.state !== "ok" && (prog.own || !prog.found)) {
      acts.push(rowButton(t(prog.state === "failed" ? "web.engines.install_again" : "web.engines.install"), async () => {
        note.textContent = "…";
        const r = await post("/api/setup/run", { step: "codex" });
        note.textContent = r.error ? r.error : "";
        drop();
      }, "primary"));
    }
  }
  const label = el("span", "sp-lb eng-name");
  label.append(e.label, ...(e.default ? [el("span", "eng-main", t("web.engines.is_main"))] : []));
  const r = row({ label, hint: pending ? t(on ? "web.engines.turning_on" : "web.engines.turning_off") : facts(e, d), actions: [...acts, box], cls: "eng-row" });
  r.dataset.engine = e.id;
  // where the conversations go: under Codex's facts, in its own row
  if (e.id === "codex") r.querySelector(".sp-l").append(el("span", "sp-h eng-data", t("web.engines.openai_note")));
  const out = [r];
  if (e.allowed && !pending) out.push(sourceRow(e, d));   // where its program comes from, under its row
  if (ask === e.id) {
    const main = engineLabel(mainEngine());
    out.push(band(t("web.engines.off_title", { engine: e.label }), t("web.engines.off_text", { count: e.sessions, engine: e.label }), [
      rowButton(t("web.engines.off_sleep"), () => act({ do: "deny", engine: e.id })),
      rowButton(t("web.engines.off_move", { engine: main }), () => act({ do: "deny", engine: e.id, move: true }), "primary"),
      rowButton(t("web.engines.cancel"), () => { ask = null; render(); }, "quiet"),
    ]));
  }
  return out;
}

function mainRow() {
  const pick = el("select", "eng-pick");
  pick.setAttribute("aria-label", t("web.engines.main_label"));
  pick.translate = false;
  for (const e of engineRows()) {
    const o = el("option", null, e.label);
    o.value = e.id;
    o.selected = !!e.default;
    pick.append(o);
  }
  pick.addEventListener("change", () => {
    const to = pick.value, label = engineLabel(to);
    pick.value = mainEngine();   // until the owner confirms
    confirmDlg(t("web.engines.main_confirm_title", { engine: label }), t("web.engines.main_confirm", { engine: label }),
      t("web.engines.main_ok"), () => act({ do: "main", engine: to }), "");
  });
  return row({ label: t("web.engines.main_label"), hint: t("web.engines.main_hint"), value: pick, cls: "eng-main-row" });
}

// ——— where the program comes from (core/enginesource: hub.json claude_source / codex_source) ———
// "pinned" — the copy the release names, tested with it; "local" — the person's own install with its own updates. /api/engines
// says per engine on: the setting, what runs (source: env | local | pinned), its version and why "local" is not taken
const SOURCES = [["pinned", "web.engines.source_pinned"], ["local", "web.engines.source_local"]];
const srcWant = {};   // engine id → the value picked and not read back yet

async function setSource(e, value) {
  srcWant[e.id] = value;
  note.textContent = "…";
  const r = await post("/api/settings/set", { key: `${e.id}_source`, value });
  note.textContent = r.error || "";
  delete srcWant[e.id];
  drop();
}

function sourceRow(e, d) {
  const src = d?.source;
  if (!src) return null;   // a page server before the setting, or the engine is off
  const pick = el("select", "eng-pick eng-source");
  pick.setAttribute("aria-label", `${e.label}: ${t("web.engines.source_label")}`);
  for (const [v, k] of SOURCES) {
    const o = el("option", null, t(k));
    o.value = v;
    o.selected = (srcWant[e.id] || src.setting) === v;
    pick.append(o);
  }
  pick.addEventListener("change", () => setSource(e, pick.value));
  const hint = el("span", "sp-h eng-source-h");
  hint.append(src.version || t("web.engines.found"));   // the version that runs, nothing around it
  if (src.path) hint.title = src.path;
  // what the person should know about the program that runs: untested by the release, or why "local" is not taken
  const why = src.reason === "env" ? t("web.engines.source_env", { var: e.id === "codex" ? "HUB_CODEX_BIN" : "HUB_CLAUDE" })
    : src.reason === "missing" ? t("web.engines.source_missing") : src.reason === "old" ? t("web.engines.source_old", { floor: src.floor })
      : src.source === "local" && !src.tested ? t("web.engines.source_untested") : "";
  if (why) {
    const w = el("span", "eng-source-note", why);
    w.dataset.why = src.reason || "untested";
    hint.append(w);
  }
  const r = row({ label: t("web.engines.source_label"), hint, value: pick, cls: "eng-source-row" });
  r.dataset.source = src.source;
  return r;
}

// what stands under an engine's row while it is on: its sign-in and its pool of accounts — Claude Code's sign-in row and
// the Accounts pool (none in a build without it: snap.accounts null), Codex's sign-in, limits and pool (snap.codex; no
// "Add" in a build without its pool). A long pool opens on a press
function engineBlock(e, d) {
  if (!wanted(e)) return null;
  if (!e.allowed) {   // pressed, not read back yet: its place is held, the sign-in comes with the snapshot
    const w = el("div", "eng-block");
    w.dataset.engine = e.id;
    w.append(el("p", "sp-h eng-pending", t("web.engines.turning_on")));
    return w;
  }
  const parts = [];
  if (e.id === "claude") {
    const sign = claudeSignIn(d);
    if (sign) parts.push(group(null, sign));
    if (S.snap?.accounts) parts.push(accountsSection({ fold: true }));
  } else if (e.id === "codex" && S.snap?.codex) parts.push(codexBlock(e.limits, d?.program));
  if (!parts.length) return null;
  const b = el("div", "eng-block");
  b.dataset.engine = e.id;
  b.append(...parts);
  return b;
}

// the critic's block (js/critic.js, the owner's word: «in Accounts, not a section of its own»): after the engines' rows,
// one node kept across the section's redraws — its own refresh redraws it when its data change
let criticBox = null;

export function enginesSection() {
  const wrap = el("div", "settings-groups engines");
  criticBox = criticSection();
  refreshEngines(wrap);
  return wrap;
}

// the snapshot redraws the section (the pools' rows and limits with it); the programs and sign-ins are asked again every
// 30 s, every 3 s while an install or a sign-in goes on. A field in it keeps its focus: no redraw under it
export function refreshEngines(wrap) {
  if (criticBox) refreshCritic(criticBox);
  for (const [id, w] of Object.entries(want)) if (!!rowOf(id)?.allowed === w.on || Date.now() - w.ts > WANT_MAX) delete want[id];
  const busy = (detail?.engines || []).some((d) => d.program?.state === "running" || d.sign_in?.job?.state === "running");
  if (Date.now() - loadedAt > (busy ? 3000 : 30000)) load();
  const by = new Map((detail?.engines || []).map((d) => [d.id, d]));
  const focus = document.activeElement && wrap.contains(document.activeElement) ? document.activeElement : null;
  if (["SELECT", "INPUT"].includes(focus?.tagName) && focus.type !== "checkbox") return;
  // drawn anew only when what it shows changed (a minute passes for the times in it): a switch or a button keeps the
  // keyboard's focus, and a press is not lost to a snapshot between its down and up
  const sig = JSON.stringify([engineRows(), detail, ask, want, S.snap?.accounts, S.snap?.account, S.snap?.codex, giving, starting,
    probeSig(), Math.floor(Date.now() / 60000)]);
  if (wrap.dataset.sig === sig) return;
  wrap.dataset.sig = sig;
  // an engine: its row (with the band of turning it off), and under it what it signs in with
  const unit = (e) => {
    const u = el("div", "eng-unit");
    u.dataset.engine = e.id;
    u.append(...[group(null, engineRow(e, by.get(e.id)), { cls: "eng-sec" }), engineBlock(e, by.get(e.id))].filter(Boolean));
    return u;
  };
  placeNodes(wrap, [group(null, [mainRow()]), ...engineRows().map(unit), note, ...(criticBox ? [criticBox] : [])]);   // the critic's open menu is not taken out
}
