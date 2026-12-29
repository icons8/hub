// What stands between a person and the answer, in plain words: no network, a program that did not install, a sign-in code that ran
// out, an account the service does not let in, a spent limit. Only the words and the choices: who draws them wires the buttons
// (the sign-in block of the first screen, js/first*.js; after it — troubleCard here, under the chat it is about).
// saved: the line that says the task is not lost.
//   {kind, text, why?, saved?, acts: [{id, label}], field?: {label, send}}
import { S } from "./state.js";
import { el } from "./dom.js";
import { locale, t } from "./i18n.js";

const ACTS = { retry: "web.trouble.retry", new_code: "web.trouble.new_code", claude: "web.trouble.claude", chatgpt: "web.trouble.chatgpt",
  other: "web.trouble.other", open: "web.trouble.open", manual: "web.setup.manual" };
const say = (kind, text, ids, more = {}) => ({ kind, text, acts: ids.map((id) => ({ id, label: t(ACTS[id]) })), ...more });

// a failed install tried again: each failure is counted once by the start of its step, a reload of the page forgets nothing
const TRIES = "hub.install.failed";
function failures(started) {
  let seen = [];
  try { seen = JSON.parse(sessionStorage.getItem(TRIES)) || []; } catch { /* no storage: this failure alone */ }
  if (started && !seen.includes(started)) { seen.push(started); try { sessionStorage.setItem(TRIES, JSON.stringify(seen)); } catch { /* the same */ } }
  return seen.length;
}

function notInstalled(band, job, gpt) {
  const space = job?.why === "disk", need = Number(job?.need) || 0;
  // the installer's own page once two more tries did not help: a person who has just come does not start with it
  const ids = ["retry", ...(failures(job?.started) > 2 ? ["manual"] : []), gpt ? "claude" : "chatgpt"];
  const size = need ? (need / 1e9).toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) : "";
  if (space && size && !gpt) return say("failed", t("web.trouble.failed_disk", { size }), ids, { saved: t("web.trouble.saved") });
  return say("failed", t(gpt ? "web.trouble.failed_gpt" : "web.trouble.failed"), ids, { why: band.why || "", saved: t("web.trouble.saved") });
}

// band — what setup.js appBand() says of the setup (one place decides what holds the hub), items — the setup's own list
export function signTrouble(band, items = []) {
  const job = (id) => items.find((i) => i.id === id)?.job;
  switch (band?.kind) {
    case "claude_net": return say("net", t("web.trouble.net"), [], { saved: t("web.trouble.saved") });
    case "codex_net": return say("net", t("web.trouble.net_gpt"), [], { saved: t("web.trouble.saved") });
    case "claude_failed": return notInstalled(band, job("claude"), false);
    case "codex_failed": return notInstalled(band, job("codex"), true);
    case "codex_login": return band.level === "fail" ? say("expired", t("web.trouble.expired"), ["new_code", "claude"], { saved: t("web.trouble.saved") }) : null;
    case "login":
      if (job("login")?.state === "failed" && job("login").why === "code") return say("expired", t("web.trouble.expired"), ["new_code", "chatgpt"], { saved: t("web.trouble.saved") });
      return band.code ? say("remote", t("web.trouble.remote"), ["open", "chatgpt"],
        { field: { label: t("web.trouble.remote_field"), send: t("web.trouble.send") } }) : null;
    default: return null;
  }
}

const PAID = /^(pro|max|ultra|team|enterprise)/i;
const service = (engine) => (engine === "codex" ? "ChatGPT" : "Claude");
// when a limit is over: the time, with the day when it is another one
export function when(ts) {
  const d = new Date(ts * 1000), today = d.toDateString() === new Date().toDateString();
  return d.toLocaleString(locale, { hour: "2-digit", minute: "2-digit", ...(today ? {} : { day: "numeric", month: "long" }) });
}

// s — a row of the snapshot (its `trouble`: core/trouble.py); account — the setup's sign-in, {subscriptionType}: a 403 is said both
// of a plan without access and of a network the service refuses, so with a paid plan it is not called the plan
export function sessionTrouble(s, account = null) {
  const x = s?.trouble;
  if (x?.kind === "limit") return x.until ? say("limit", t("web.trouble.limit", { service: service(x.engine), time: when(x.until) }), [])
    : say("limit", t("web.trouble.limit_unknown", { service: service(x.engine) }), []);
  if (x?.kind !== "plan" || x.maybe && PAID.test(account?.subscriptionType || "")) return null;
  return say("plan", t("web.trouble.plan", { service: service(x.engine) }), x.engine === "codex" ? ["claude"] : ["other", "chatgpt"], { saved: t("web.trouble.saved") });
}

// After the first run: the same words under the chat of the session they are about, the ways to sign in are in Settings, "Accounts"
// last: the feed's last row; the short line of the same failure gives way to the card, and is back in its place after it
export function troubleCard(s, account, last) {
  const x = S.snap.first_run && !S.snap.first_run.on ? sessionTrouble(s, account) : null;
  if (!x) return [];
  if (last?.matches(".row.out.err")) last.hidden = true;
  const box = el("section", "trouble-card");
  box.dataset.kind = x.kind;
  box.setAttribute("role", "status");
  box.append(el("p", null, x.text));
  if (x.acts.length) {
    const row = el("div", "btns");
    for (const [i, a] of x.acts.entries()) {
      const b = el("button", "btn" + (i ? "" : " primary"), a.label);
      b.type = "button";
      b.addEventListener("click", () => { location.hash = "#/settings/accounts"; });
      row.append(b);
    }
    box.append(row);
  }
  return [box];
}
