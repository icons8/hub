// What stands between a person and the answer, in plain words: no network, a program that did not install, a sign-in code that ran
// out, an account the service does not let in, a spent limit. Only the words and which ways out there are: the first run's rows
// and its sign-in block draw them (js/first.js, firstsign.js, through firstplug.js), elsewhere troubleCard under the chat.
//   {kind, text, why?, saved?: the line that says the task is not lost, acts?: [{id, label}]}
import { S } from "./state.js";
import { el } from "./dom.js";
import { locale, t } from "./i18n.js";
import { setupNow } from "./setup.js";
import { firstPlug } from "./firstplug.js";

const ACTS = { retry: "web.trouble.retry", new_code: "web.trouble.new_code", other: "web.trouble.other", manual: "web.setup.manual",
  claude: "web.first.sign_claude", chatgpt: "web.first.sign_chatgpt" };
const ways = (...ids) => ids.map((id) => ({ id, label: t(ACTS[id]) }));
const saved = () => t("web.trouble.saved");

// a failed install tried again: each failure is counted once by the start of its step, a reload of the page forgets nothing
const TRIES = "hub.install.failed";
function failures(started) {
  let seen = [];
  try { seen = JSON.parse(sessionStorage.getItem(TRIES)) || []; } catch { /* no storage: this failure alone */ }
  if (started && !seen.includes(started)) { seen.push(started); try { sessionStorage.setItem(TRIES, JSON.stringify(seen)); } catch { /* the same */ } }
  return seen.length;
}

function notInstalled(band, job, gpt) {
  // the installer's own page once two more tries did not help: a person who has just come does not start with it
  const acts = ways("retry", ...(failures(job?.started) > 2 ? ["manual"] : []), gpt ? "claude" : "chatgpt"), need = Number(job?.need) || 0;
  if (job?.why === "disk" && need && !gpt) return { kind: "failed", acts, saved: saved(),
    text: t("web.trouble.failed_disk", { size: (need / 1e9).toLocaleString(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 }) }) };
  return { kind: "failed", acts, saved: saved(), text: t(gpt ? "web.trouble.failed_gpt" : "web.trouble.failed"), why: band.why || "" };
}

// band — what holds the hub, decided in one place (setup.js appBand); items — of GET /api/setup
export function signTrouble(band, items = []) {
  const job = (id) => items.find((i) => i.id === id)?.job;
  switch (band?.kind) {
    case "claude_net": return { kind: "net", saved: saved(), text: t("web.trouble.net") };
    case "codex_net": return { kind: "net", saved: saved(), text: t("web.trouble.net_gpt") };
    case "claude_failed": return notInstalled(band, job("claude"), false);
    case "codex_failed": return notInstalled(band, job("codex"), true);
    case "codex_login": return band.level === "fail" ? { kind: "expired", saved: saved(), text: t("web.trouble.expired"), acts: ways("new_code", "claude") } : null;
    case "login": {
      const j = job("login");
      if (j?.state === "running") return null;   // the way back in is open: its own words
      if (j?.state === "failed" && j.why === "code") return { kind: "expired", saved: saved(), text: t("web.trouble.expired"), acts: ways("new_code", "chatgpt") };
      return (S.snap?.sessions || []).map((s) => sessionTrouble(s, items)).find((x) => x?.kind === "plan") || null;
    }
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

// s — a row of the snapshot (its `trouble`: core/trouble.py). A 403 is said both of a plan without access and of a network the
// service refuses: with a paid plan of the sign-in it is the network
export function sessionTrouble(s, items = setupNow()?.items) {
  const x = s?.trouble, of = { service: service(x?.engine) };
  if (x?.kind === "limit") return { kind: "limit", text: x.until ? t("web.trouble.limit", { ...of, time: when(x.until) }) : t("web.trouble.limit_unknown", of) };
  if (x?.kind === "net") return { kind: "net", text: t("web.trouble.no_link", of) };
  if (x?.kind !== "plan") return null;
  const plan = (items || []).find((i) => i.id === "login")?.account?.subscriptionType;
  if (x.maybe && PAID.test(plan || "")) return { kind: "net", text: t("web.trouble.no_route", of) };
  return { kind: "plan", text: t("web.trouble.plan", of), saved: saved(), acts: x.engine === "codex" ? ways("claude") : ways("other", "chatgpt") };
}

// The same words under the chat of the session itself, on a new hub; the ways to sign in are in the band over the page then.
// last: the feed's last row; the short line of the same failure gives way to the card, and is back in its place after it
export function troubleCard(s, last) {
  const x = S.snap.first_run ? sessionTrouble(s) : null;
  if (!x) return [];
  if (last?.matches(".row.out.err")) last.hidden = true;
  const box = el("section", "trouble-card", x.text);
  box.dataset.kind = x.kind;
  box.setAttribute("role", "status");
  return [box];
}

firstPlug.signTrouble = signTrouble;
firstPlug.sessionTrouble = sessionTrouble;
