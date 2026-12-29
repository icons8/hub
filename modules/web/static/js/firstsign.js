// The sign-in inside the first run of a new hub (js/first.js): what the band of the setup says (setup.js appBand), as a few
// words and two buttons under the ready tasks, then beside whoever waits for it. Claude downloads meanwhile; "Sign in to
// Claude" pressed before it is here is remembered by the hub (/api/first/sign), and its page opens on the next press.
import { el } from "./dom.js";
import { post } from "./api.js";
import { S } from "./state.js";
import { t } from "./i18n.js";
import { copyText } from "./markdown.js";
import { appBand, appOn, setupActs, setupNow } from "./setup.js";
import { firstPlug } from "./firstplug.js";

const MB = (n) => Math.floor(Number(n) / 1e6);
let note = { code: "", said: "" };   // the code that was copied (or not): said until another code comes
let pressed = null;                  // {opened}: this page's own press, before the hub's answer carries it
let fault = "";                      // a press here that was refused, said until the next one
let sent = "";                       // the engine asked for here: its button waits

const band = () => { const st = setupNow(); return st ? appBand(st, S.snap || {}) : null; };
const holds = (b) => !!b && /^(claude|login|codex)/.test(b.kind);
// null — not known yet; false — nothing to sign in to; true — the hub waits for the person
export const signNeeded = () => (setupNow() ? holds(band()) : null);
const pick = () => pressed || setupNow()?.pick || null;

function choose(opened = false) {
  pressed = { opened: opened || !!pick()?.opened };
  post("/api/first/sign", { opened: pressed.opened }).then(() => setupActs.load());
  setupActs.load();
}
async function engine(host) {
  if (host === "claude") choose();
  sent = host;
  fault = "";
  const r = await post("/api/setup/host", { host });
  if (r.error) sent = "";
  if (r.error && r.status) fault = r.error;   // no answer at all: the hub restarts onto the engine and may cut it
  setupActs.load();
}

// what the block says now: {kind, text, load: [key, done, total], acts, code, form}
function model(before) {
  const st = setupNow(), b = band();
  if (!holds(b)) return null;
  const mine = pick(), item = (id) => (st.items || []).find((i) => i.id === id), url = setupActs.link();
  const claude = (main) => (b.kind === "login" ? { label: t("web.first.sign_claude"), main, ...(url ? { href: url, on: () => choose(true) }
      : { on: () => { choose(true); setupActs.open("login"); } }) }
    : { label: t("web.first.sign_claude"), main, on: () => choose() });
  const back = (main) => ({ label: t("web.first.sign_claude"), main, on: () => engine("claude"), wait: sent === "claude" });
  // a hub from git signs in to Claude only: it chooses its engine in the settings
  const gpt = (main) => (appOn() ? [{ label: t("web.first.sign_chatgpt"), main, on: () => engine("codex"), wait: sent === "codex" }] : []);
  const wrong = firstPlug.signTrouble(b, st.items || []);
  if (wrong && wrong.kind !== "remote")   // a code from another computer is asked for below
    return { kind: `trouble-${wrong.kind}`, text: wrong.text, why: wrong.why, saved: before ? "" : wrong.saved, acts: ways(wrong.acts, b.kind) };
  const p = Array.isArray(b.progress) && b.progress[1] ? b.progress : null;
  if (b.kind === "claude" && b.level === "hold" && !(b.acts || []).some((a) => a.run)) {
    const load = p && ["claude", MB(p[0]), MB(p[1])];
    if (mine) return { kind: "picked", load: load && ["web.first.picked", ...load.slice(1)], text: load ? "" : t("web.first.picked_soon"), acts: gpt() };
    return { kind: "choose", text: t(before ? "web.first.sign_choose" : "web.first.wait_sign"), acts: [claude(!before), ...gpt(!before)],
      load: load && ["web.first.loading", ...load.slice(1)] };
  }
  if (b.kind === "login") {
    const failed = item("login")?.state === "failed", far = !!b.code;
    if (!mine && !failed) return { kind: "choose", text: t(before ? "web.first.sign_choose" : "web.first.wait_sign"), acts: [claude(!before), ...gpt(!before)] };
    const open = (label) => ({ label: t(label), main: label !== "web.first.again" || far, ...(url ? { href: url, on: () => choose(true) } : appOn() && !failed ? { wait: true, on() {} } : { on: () => { choose(true); setupActs.open("login"); } }) });
    if (far) return { kind: "remote", text: t("web.first.remote"), why: b.why, acts: [open("web.first.open"), ...gpt()], form: true };
    return mine?.opened && url ? { kind: "opened", text: t("web.first.opened"), acts: [open("web.first.again"), ...gpt()] }
      : { kind: "ready", text: t("web.first.ready"), why: b.why, acts: [open("web.first.open"), ...gpt()] };
  }
  if (b.kind === "codex" && b.level === "hold" && !(b.acts || []).some((a) => a.run))
    return { kind: "gpt", load: p && ["web.first.gpt_loading", MB(p[0]), MB(p[1])], text: p ? "" : t("web.first.gpt_soon"), acts: [back()] };
  if (b.kind === "codex_login" && !b.device && b.level === "hold" && !(b.acts || []).length) return { kind: "gpt", text: t("web.first.gpt_soon"), acts: [back()] };
  if (b.device) {
    const href = (b.acts || []).find((a) => a.href)?.href;
    return { kind: "code", text: t("web.first.code"), code: b.device, said: note.code === b.device ? note.said : "",
      acts: [{ label: t("web.first.copy_open"), main: true, href, on: () => copy(b.device) }, back()] };
  }
  // anything else the setup says (an older program of the person's, a step to press): its own words and buttons
  const own = (a) => ({ label: a.label, main: !!a.primary, href: a.href, on: () => (a.run ? (a.open ? setupActs.open(a.run) : setupActs.run(a.run)) : a.post ? engine(a.post[1].host || "codex") : null) });
  return { kind: b.kind, text: b.text, why: b.why, acts: (b.acts || []).map(own) };
}
// the buttons of js/trouble.js by their ids; the first one is the main
const MANUAL = "https://code.claude.com/docs/en/setup";
function ways(acts, kind = "") {
  const codex = kind.startsWith("codex");
  const on = { retry: () => setupActs.run(codex ? "codex" : kind === "login" ? "login" : "claude"),
    new_code: () => (codex ? post("/api/codex/login", {}).then((r) => { fault = r.error || ""; setupActs.load(); }) : setupActs.open("login")),
    claude: () => (codex ? engine("claude") : setupActs.open("login")), other: () => { choose(true); setupActs.open("login"); }, chatgpt: () => engine("codex") };
  return (acts || []).filter((a) => a.id !== "chatgpt" || appOn()).map((a, i) => ({ label: a.label, main: !i, ...(a.id === "manual" ? { href: a.href || MANUAL } : { on: on[a.id] }) }));
}
// under the words of a session that stopped (a refused account): the ways out
export function troubleActs(acts, codex) {
  const box = el("div", "first-acts first-sign");
  box.append(...ways(acts, codex ? "codex" : "login").map(button));
  return box;
}
function copy(code) {   // the link beside it opens the page whatever comes of the copy; the code stays on the screen
  const say = (key) => { note = { code, said: t(key) }; paint(); };
  copyText(code).then(() => say("web.first.copied"), () => say("web.first.not_copied"));
}

function button(a) {
  const b = el(a.href && !a.wait ? "a" : "button", a.main ? "btn primary" : "btn", a.label);
  if (a.href && !a.wait) Object.assign(b, { href: a.href, target: "_blank", rel: "noopener noreferrer" });
  else { b.type = "button"; b.disabled = !!a.wait; }
  b.addEventListener("click", () => { fault = ""; a.on?.(); });
  return b;
}
function loadBar([key, done, total]) {
  const box = el("div", "first-load"), bar = el("span", "su-bar"), wrap = el("div", "su-prog");
  bar.append(el("span"));
  bar.setAttribute("role", "progressbar");
  bar.setAttribute("aria-valuemin", "0");
  bar.setAttribute("aria-valuemax", "100");
  wrap.append(bar);
  box.append(el("p"), wrap);
  move(box, [key, done, total]);
  return box;
}
function move(box, [key, done, total]) {   // the same nodes for the whole download
  const text = t(key, { done, total }), bar = box.querySelector(".su-bar"), pct = Math.min(100, Math.floor(done * 100 / total));
  if (box.firstChild.textContent !== text) box.firstChild.textContent = text;
  bar.firstChild.style.width = `${pct}%`;
  bar.setAttribute("aria-valuenow", pct);
  bar.setAttribute("aria-label", text);
}
function codeForm() {
  const f = el("form", "su-code"), i = el("input"), b = el("button", "btn", t("web.first.send"));
  i.type = "text";
  i.autocomplete = "off";
  i.spellcheck = false;
  i.placeholder = t("web.first.remote_field");
  i.setAttribute("aria-label", t("web.first.remote_field"));
  f.append(i, b);
  f.addEventListener("submit", (e) => { e.preventDefault(); if (i.value.trim()) setupActs.give("login", i.value.trim()); });
  return f;
}

// one block on the page; it moves from under the tasks to whoever waits with everything typed in it
const node = el("div", "first-sign");
node.setAttribute("role", "group");
node.setAttribute("aria-label", t("web.first.sign"));
let painted = "", under = true;
export const signKind = () => node.dataset.kind || "";
export function signBlock(before) {
  under = before;
  paint();
  return painted ? node : null;
}
function paint() {
  const m = model(under);
  if (m) m.wrong = fault || setupActs.error((band()?.kind || "").startsWith("codex") ? ["codex"] : band()?.kind === "login" ? ["login"] : ["claude", "claude_upgrade"]);
  if (!m) { painted = ""; delete node.dataset.kind; node.replaceChildren(); return; }
  if (sent && !m.acts.some((a) => a.wait)) sent = "";
  const sig = JSON.stringify([m.kind, m.text, m.why, m.wrong, m.saved, m.code, m.said, under, !!m.load, m.acts.map((a) => [a.label, a.href, a.wait, a.main])]);
  if (sig !== painted) {
    const field = node.querySelector("input"), typed = field?.value, had = node.contains(document.activeElement), inField = document.activeElement === field;
    const acts = el("div", "first-acts"), form = m.form ? codeForm() : null, load = m.load ? loadBar(m.load) : null;
    acts.append(...m.acts.map(button));
    const said = m.said ? el("p", "first-note", m.said) : null;
    said?.setAttribute("role", "status");
    const wrong = m.wrong && m.wrong !== m.why ? el("p", "first-note", m.wrong) : null;
    wrong?.setAttribute("role", "alert");
    node.replaceChildren(...[m.kind === "choose" ? null : load, m.text ? el("p", null, m.text) : null, m.why ? el("p", "first-note", m.why) : null,
      m.saved ? el("p", "first-note", m.saved) : null, m.code ? el("code", "su-device-code", m.code) : null, said,
      m.acts.length ? acts : null, m.kind === "choose" ? load : null, form, wrong].filter(Boolean));
    if (form && typed) form.firstChild.value = typed;
    painted = sig;
    if (node.dataset.kind && node.dataset.kind !== m.kind) dispatchEvent(new CustomEvent("hub-first-moved"));   // its buttons are others now
    node.dataset.kind = m.kind;
    if (inField && form) form.firstChild.focus();
    else if (had) { node.tabIndex = -1; node.focus({ preventScroll: true }); }   // not on a button: a held Enter does not press the next one
  } else if (m.load) move(node.querySelector(".first-load"), m.load);
}
addEventListener("hub-setup", () => { if (node.isConnected) paint(); });
