// Settings → Accounts (switching between tokens, and viewing the limits of all connected accounts; part of the core,
// not a plugin). The pool's tokens in order, which one is current, the 5-hour and weekly limits of each (the last
// measurement — taken while the hub was running on it, or by "Refresh"), who is busy until reset; "Switch" moves to
// that account now, "Refresh" takes a fresh limits reading without a switch (/api/accounts/probe).
// The core does the switching (modules/accounts); the pool is edited with `hub accounts …`, the page never sees
// secrets. The limits line under the input field leads here.
import { on } from "./parts.js";
import { el, icon } from "./dom.js";
import { clock } from "./clock.js";
import { post } from "./api.js";
import { S, render } from "./state.js";
import { locale, t } from "./i18n.js";
import { band, foldRow, group, row } from "./setrows.js";
import { keepOpen } from "./keepopen.js";

const WIN = [["five_hour", t("web.accounts.win_five_hour")], ["seven_day", t("web.accounts.win_week")]];

// time without a preposition: today — just the hours, otherwise date and hours
function stamp(ts) {
  const d = new Date(ts * 1000), now = new Date();
  const hm = clock(ts, locale);
  if (d.toDateString() === now.toDateString()) return hm;
  return d.toLocaleDateString(locale, { weekday: "short", day: "numeric", month: "short" }) + `, ${hm}`;
}
function when(ts) {
  const d = new Date(ts * 1000);
  return d.toDateString() === new Date().toDateString() ? t("web.accounts.at_time", { time: stamp(ts) }) : stamp(ts);
}

// catalog text with {name} placeholders — <code> nodes in place of the substitutions
function withCode(text, codes) {
  return text.split(/\{(\w+)\}/).map((part, i) => (i % 2 ? el("code", null, codes[part] ?? `{${part}}`) : part));
}

function bar(label, w, now) {
  const row = el("div", "ac-lim");
  // the reset has passed (the same boundary as core/executors.reset_passed): the measurement is of the previous window —
  // not "0%" with an empty bar, but the words of `hub accounts` and "Spending"
  const gone = !!(w && w.resets && w.resets <= now);
  if (!w || typeof w.used !== "number" || gone) {
    row.append(el("span", "ac-lim-name", label),
      el("span", "ac-muted ac-lim-note", gone ? t("web.accounts.window_reset") : t("web.accounts.no_reading")));
    return row;
  }
  const used = Math.round(w.used * 100);
  row.dataset.level = used >= 90 ? "high" : used >= 75 ? "warn" : "ok";
  const track = el("span", "ac-bar");
  track.setAttribute("role", "progressbar");
  track.setAttribute("aria-valuemin", "0");
  track.setAttribute("aria-valuemax", "100");
  track.setAttribute("aria-valuenow", String(Math.min(used, 100)));
  track.setAttribute("aria-label", `${label}: ${used}%`);
  const fill = el("span");
  fill.style.width = `${Math.min(used, 100)}%`;
  track.append(fill);
  row.append(el("span", "ac-lim-name", label), track, el("span", "ac-pct", `${used}%`),
    el("span", "ac-muted", w.resets ? t("web.accounts.resets", { when: when(w.resets) }) : ""));
  return row;
}

// "Refresh" (/api/accounts/probe): a fresh limits reading without a switch. The tab is rebuilt with every core
// snapshot, so what is being measured and the latest failures live here, by account name ("*" — "Refresh all"; its
// request failure is shown under that button, an account's own under its card); a failure is shown for PROBE_KEEP, the
// card's new reading comes with the snapshot. The server takes one reading at a time: while one runs, every button waits
const probing = new Set(), probeErr = new Map();
const PROBE_KEEP = 120000;
const redraw = () => { if (S.selected === ":settings") render(); };

async function runProbe(name) {
  const key = name || "*";
  probing.add(key);
  for (const k of name ? [name, "*"] : [...probeErr.keys()]) probeErr.delete(k);
  redraw();
  const r = await post("/api/accounts/probe", name ? { account: name } : {});
  probing.delete(key);
  const at = Date.now();
  if (r.error) probeErr.set(key, { text: r.error, at });
  for (const x of r.data?.results || []) if (!x.ok) probeErr.set(x.name, { text: x.error || "", at });
  redraw();
}

function probeError(key) {
  const e = probeErr.get(key);
  if (e && Date.now() - e.at > PROBE_KEEP) probeErr.delete(key);
  return probeErr.get(key)?.text || "";
}

function probeButton(name) {
  const busy = probing.has(name || "*") || (!!name && probing.has("*"));
  const b = el("button", "btn small ac-probe", busy ? t("web.accounts.probing") : t(name ? "web.accounts.probe" : "web.accounts.probe_all"));
  b.type = "button";
  b.title = t(name ? "web.accounts.probe_title" : "web.accounts.probe_all_title");
  b.dataset.probe = name || "*";
  b.disabled = probing.size > 0;
  return on(b, "click", "probe " + (name || "*"), () => runProbe(name));
}

// account name with its email, if one is recorded in the pool (`hub accounts email`): "work (me@example.com)"
function accountLabel(name, pool) {
  const email = (pool || []).find((a) => a.name === name)?.email;
  return email ? `${name} (${email})` : name;
}

// the weekly window of an account: its name, a bar, the percent, and under it the reset. No reading (never measured, or the
// reset has passed) — an empty bar and the words
function weekBlock(w, now) {
  const box = el("div", "acr-wk"), line = el("div", "acr-lim");
  const label = WIN[1][1];
  const gone = !!(w && w.resets && w.resets <= now);
  const none = !w || typeof w.used !== "number" || gone;
  const track = el("span", "ac-bar acr-bar");
  const fill = el("span");
  fill.style.width = "0";
  track.append(fill);
  line.append(el("span", "acr-lk", label), track);
  if (none) {   // an empty bar and the reason under it, where the reset stands for an account with a reading
    line.append(el("span", "acr-pc", ""));
    box.append(line, el("span", "sp-h acr-rs", gone ? t("web.accounts.window_gone") : t("web.accounts.no_reading")));
    return box;
  }
  const used = Math.round(w.used * 100);
  line.dataset.level = used >= 90 ? "high" : used >= 75 ? "warn" : "ok";
  track.setAttribute("role", "progressbar");
  track.setAttribute("aria-valuemin", "0");
  track.setAttribute("aria-valuemax", "100");
  track.setAttribute("aria-valuenow", String(Math.min(used, 100)));
  track.setAttribute("aria-label", `${label}: ${used}%`);
  fill.style.width = `${Math.min(used, 100)}%`;
  line.append(el("span", "acr-pc", `${used}%`));
  box.append(line);
  if (w.resets) box.append(el("span", "sp-h acr-rs", t("web.accounts.resets", { when: when(w.resets) })));
  return box;
}

// the 5-hour window as one line under the name: "5 hours 27%, resets at 23:00", or why there is no number
function fiveLine(w, now) {
  const label = WIN[0][1];
  const gone = !!(w && w.resets && w.resets <= now);
  if (!w || typeof w.used !== "number" || gone) return `${label}: ${gone ? t("web.accounts.window_gone") : t("web.accounts.no_reading")}`;
  return `${label} ${Math.round(w.used * 100)}%${w.resets ? ", " + t("web.accounts.resets", { when: when(w.resets) }) : ""}`;
}

// "Switch" asks once more, then says how it went: account name → {text, sent}
const going = new Map();
async function use(name) {
  const st = going.get(name);
  if (st?.sent) return;
  going.set(name, { text: t("web.accounts.go_sure"), sent: !!st });
  redraw();
  if (!st) return;
  const r = await post("/api/accounts/use", { name });
  going.set(name, { text: r.error || t("web.accounts.going"), sent: true });
  redraw();
  setTimeout(() => { going.delete(name); redraw(); }, 8000);   // the switch comes with the snapshot; refused — it can be pressed again
}
// a question asked and not answered goes with the screen it stood on: a press after a return asks anew
addEventListener("hashchange", () => {
  if (gw?.kind === "sure") gw = null;
  for (const [name, st] of going) if (!st.sent) going.delete(name);
});
// an account is a row: number, name (with "now" or "busy until"), the 5-hour line, the weekly bar, "Switch"; the chevron opens
// the rest — the email, when it was measured, "Refresh" and its failure
// the latest reading of an account and what it was refused by: its plan, its sign-in (reducer._refuse_login) or a limit
function measured(seen) {
  const at = { when: when(seen.ts) };
  if (seen.status !== "rejected") return t("web.accounts.measured", at);
  if (seen.type !== "auth") return t("web.accounts.measured_refused", at);
  return seen.plan ? t("web.accounts.measured_plan", at) : t("web.accounts.measured_signin", at);
}

function accountRow(a, acc, now, i, pooled) {
  const active = a.name === acc.active;
  const until = (acc.blocked || {})[a.name] || 0;
  const seen = (acc.seen || {})[a.name] || {}, win = seen.windows || {};
  const box = el("details", "sp-fold acr");
  box.dataset.account = a.name;
  if (active) box.classList.add("on");
  keepOpen(box, `acc:${a.name}`);
  const sum = el("summary", "sp-row sp-link acr-row");
  const who = el("div", "sp-l acr-who"), lb = el("span", "sp-lb");
  lb.append(el("span", "acr-name", a.name));
  if (active) lb.append(el("span", "ac-badge", acc.pinned ? t("web.accounts.badge_now_manual") : t("web.accounts.badge_now")));
  else if (until > now) lb.append(el("span", "ac-badge busy", t("web.accounts.busy_until", { time: stamp(until) })));
  who.append(lb, el("span", "sp-h", fiveLine(win.five_hour, now)));
  const act = el("span", "sp-r acr-act");
  if (!active && until <= now && pooled) {
    const st = going.get(a.name), go = el("button", "btn small ac-go", st?.text || t("web.accounts.go"));
    go.type = "button";
    go.title = t("web.accounts.go_title");
    go.disabled = !!st?.sent;
    if (st) go.dataset.sure = "1";
    act.append(on(go, "click", "use", (n, e) => { e.stopPropagation(); use(a.name); }));   // a press on the button is not a press on the row (it would fold the account)
  }
  const chev = el("span", "sp-chev");
  chev.append(icon("chevron"));
  act.append(chev);
  sum.append(el("span", "acr-num", String(i + 1)), who, weekBlock(win.seven_day, now), act);
  const more = el("div", "sp-fold-body acr-more");
  if (a.email) more.append(el("p", "sp-h acr-email", a.email));
  const line = el("div", "acr-meas");
  line.append(el("span", "sp-h", seen.ts ? measured(seen) : t("web.accounts.no_limits_yet")));
  if (a.probe) line.append(probeButton(a.name));
  more.append(line);
  const err = a.probe && probeError(a.name);
  if (err) more.append(el("p", "sp-h ac-probe-err", err));
  box.append(sum, more);
  return box;
}

// accounts gateway (modules/gateway, off by default): a switch row with the explanation and the state. Turning it on does
// not restart sessions (running ones go direct until their own restart); turning it off restarts the sessions on the
// gateway with the same conversation, hence it takes a second click. gw — what the click made it say: the second click asked
// for, "…" while the request runs, the answer; it is said while the core has the on/off and the level it was said about
let gw = null;   // {of, text, kind, sent}

function gatewayRow(g) {
  const of = `${!!g.enabled}|${g.level || "off"}`;
  if (gw?.of !== of) gw = null;
  const say = (next) => { gw = next && { of, ...next }; redraw(); };
  const row = el("label", "sp-row acr-gw");
  const sw = el("input", "switch");
  sw.type = "checkbox";
  sw.checked = !!g.enabled;
  sw.disabled = !!gw?.sent;
  if (gw?.kind === "sure") sw.dataset.sure = "1";
  const note = el("small", "ac-gw-note", gw?.text || "");
  if (gw?.kind) note.dataset.kind = gw.kind;   // a hook for themes: what the note says
  const state = el("p", "sp-h ac-gw-state", g.text || "");
  state.dataset.level = g.level || "off";
  const left = el("div", "sp-l");
  left.append(el("span", "sp-lb", t("web.accounts.gateway")), el("span", "sp-h", t("web.accounts.gateway_line")), note, state);
  row.append(left, on(sw, "change", "gateway", async (n) => {
    const want = n.checked;
    if (!want && g.level !== "off" && gw?.kind !== "sure") {
      n.checked = true;
      return say({ text: t("web.accounts.gateway_off_sure"), kind: "sure" });
    }
    say({ text: "…", sent: true });
    const r = await post("/api/settings/set", { key: "gateway.enabled", value: want });
    say(r.error ? { text: t("web.updates.failed", { error: r.error }) } : want ? { text: t("web.accounts.gateway_starting"), kind: "starting" } : { text: t("web.accounts.gateway_off") });
    return !r.error;   // a refused one goes back to the core's position
  }));
  return row;
}

// a pool longer than this, under its engine in «Settings → Accounts», is one row away (its count on it): the engines'
// rows stay in sight
export const FOLD_AT = 3;

// Claude Code's account pool (redesign 20A): how it switches, the accounts as rows, how to add one; redrawn with the
// core snapshot. fold — under its engine's row in «Settings → Accounts»: a long list of accounts opens on a press
export function accountsSection({ fold = false } = {}) {
  const conf = S.snap?.accounts || { pool: [] }, acc = S.snap?.account || {}, now = Date.now() / 1000;
  const wrap = el("div", "ac");
  const pool = conf.pool || [];
  const pct = Math.round((conf.switch_at || 0.95) * 100);
  if (conf.on && acc.exhausted && acc.exhausted.until > now) {
    // told by the token command's next fresh token (core/poolbusy.py): no stand until a reset, a new token then
    const retry = acc.exhausted.retry;
    wrap.append(band(typeof retry === "number" ? t("web.accounts.pool_retry", { when: when(retry) })
      : t("web.accounts.pool_exhausted", { when: when(acc.exhausted.until) }), ""));
  }
  const current = acc.active ? accountLabel(acc.active, pool) : t("web.accounts.default_login");
  const how = [row({ label: t("web.accounts.now_label"), value: current,
    hint: !pool.length ? t("web.accounts.pool_empty") : !conf.on ? t("web.accounts.pool_paused")
      : acc.since ? t("web.accounts.since", { time: stamp(acc.since) }) : "", cls: "ac-now" })];
  if (pool.length && conf.on) how.push(row({ label: t("web.accounts.rule_label"), hint: t("web.accounts.rule_line", { pct }) }));
  if (conf.gateway) how.push(gatewayRow(conf.gateway));
  wrap.append(group(t("web.accounts.group_how"), how));
  if (pool.length) {
    // the one in use first, with its own number; the rest in the pool's order
    const order = pool.map((a, i) => [a, i]);
    const first = conf.on ? order.findIndex(([a]) => a.name === acc.active) : -1;
    if (first > 0) order.unshift(...order.splice(first, 1));
    const seenAt = Math.max(0, ...pool.map((a) => ((acc.seen || {})[a.name] || {}).ts || 0));
    let action = null;
    if (pool.filter((a) => a.probe).length > 1) {   // right in the heading of the rows it refreshes
      action = el("span", "acr-ga");
      if (seenAt) action.append(el("span", "sp-h", t("web.accounts.measured_head", { when: when(seenAt) })));
      action.append(probeButton(null));
    }
    const rows = order.map(([a, i]) => accountRow(a, conf.on ? acc : { ...acc, active: null }, now, i, conf.on));
    const err = pool.some((a) => a.probe) ? probeError("*") : "";
    if (err) rows.unshift(el("p", "sp-h ac-probe-err acr-err", err));
    if (fold && pool.length > FOLD_AT) {
      const box = el("div", "sp-rows");
      box.append(...rows);
      wrap.append(group(null, [foldRow(t("web.engines.pool_rows"), [action, box], "acc:pool", String(pool.length))], { cls: "acr-list" }));
    } else wrap.append(group(t(fold ? "web.engines.pool_rows" : "web.settings.tab.accounts"), rows, { count: pool.length, action, cls: "acr-list" }));
  }
  // adding and replacing a token happen with `hub accounts …` (or by telling the hub): the rows open the words
  const addText = el("p", "sp-h acr-how");
  addText.append(...withCode(t("web.accounts.how"), { setup: "claude setup-token", add: t("web.accounts.how_add"),
    move: t("web.accounts.how_move"), off: "hub accounts off" }));
  const adds = [foldRow(t("web.accounts.add_label"), addText, "acc:add", t("web.accounts.add_value"))];
  if (pool.length) {   // replacing a token happens in place, not remove + add (that drops out of the pool for a moment and lands at the end)
    const tok = el("p", "sp-h acr-how");
    tok.append(...withCode(t("web.accounts.how_token"), { token: t("web.accounts.how_token_cmd") }));
    adds.push(foldRow(t("web.accounts.replace_label"), tok, "acc:replace"));
  }
  wrap.append(group(t("web.accounts.group_add"), adds));
  return wrap;
}
