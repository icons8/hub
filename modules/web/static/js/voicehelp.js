// Settings → Modules → Voice: what hears the person, the dictation and voice control alike, as one row of the modules (the
// design of 2026-12-29). One switch; the model by default is the one of the hub's language (Parakeet Ultra where it knows the
// language); the other models are folded inside, a row each: its name, its size and what it differs by, and one press that
// installs or chooses it. Under the name stands one line, and only when something is not as usual: a download with its
// numbers, a failure in words, a model that is not the one by default.
// GET /api/voice/local tells how things are; POST {on: true, model?} turns the voice on or changes its model, {on: false,
// keep: true} turns it off and keeps the files, {remove: true} frees them, {cancel: true} stops a download
// (modules/web/voiceweb.py). In the team flavor the last row is the cloud one (ChatGPT): without the hub's Codex sign-in a
// press signs in - the link and the code stand under the row - and then turns it on.
import { el, icon } from "./dom.js";
import { post } from "./api.js";
import { t, locale } from "./i18n.js";
import { keepOpen } from "./keepopen.js";
import { saysNew } from "./answers.js";

const POLL = 1000;   // ms while a download runs
const CLOUD = "chatgpt";
const AGAIN = 400, NEAR = 24;   // ms and px: a second press at the same place is not for what came to stand there
const WHY = { broken: "why_broken", network: "why_net", http: "why_server", checksum: "why_damaged", space: "why_space", check: "why_start", check_later: "why_late",
  ffmpeg: "why_ffmpeg", cloud_login: "cloud_lost", cloud_limit: "cloud_limit", cloud_failed: "cloud_failed", cloud_blocked: "cloud_blocked" };
// what a model differs by, after its size. "More often", "faster", "more accurate" are against the language's model by
// default: that one is not compared with itself and has words of its own (the keys with _base)
const ABOUT = { "parakeet-ultra": "m_parakeet", "gigaam-v3-e2e-rnnt": "m_gigaam", "whisper-small": "m_whisper", "Qwen3-ASR-1.7B": "m_qwen17", "nemotron-3.5-asr-streaming-0.6b": "m_nemotron",
  "Fun-ASR-MLT-Nano-2512": "m_fun", "Qwen3-ASR-0.6B": "m_qwen06", "cohere-transcribe-arabic-07-2026": "m_cohere", [CLOUD]: "m_chatgpt" };
const BASE = { "Qwen3-ASR-1.7B": "m_qwen17_base", "nemotron-3.5-asr-streaming-0.6b": "m_nemotron_base" };
let local = null, poller = 0, guarded = false;
let refused = "";     // what the hub answered to the last press it did not do: said in the row's line, not swallowed
let failedAt = 0;     // a change of the model that failed while this page watched it: said while the voice works on, once
let signing = null;   // the cloud row's sign-in going on: {url, code} - when the row can be chosen, it is turned on
let said = "";        // what a screen reader was told last: the beginning and the end of a download, never its numbers

const tv = (key, args) => t(`web.voicehelp.${key}`, args);
const nb = (s) => s.replace(/(\d) (?=\S)/g, "$1\u00a0");   // a number and its unit stay on one line
const num = (n, digits = 0) => n.toLocaleString(locale, { minimumFractionDigits: digits, maximumFractionDigits: 1 });
const size = (n) => nb(n >= 1e9 ? tv("gb", { n: num(Math.round(n / 1e8) / 10) }) : tv("mb", { n: String(Math.round((n || 0) / 1e6)) }));
const base = () => (local?.models || [])[0]?.id;
const chosen = () => (local?.on || local?.off ? local.model : base());
const nameOf = (id) => (id === CLOUD ? "ChatGPT" : (local?.models || []).find((m) => m.id === id)?.name || id || "");
const job = () => local?.job || {};
const busy = () => job().state === "running" && job().step !== "ffmpeg";
// nothing can be turned on here, and nothing is: no engine for this machine, no model for the language. A voice that
// is on (or off with its files kept) keeps its switch whatever the hub's language has become since
const never = () => !local.on && !local.off && ["platform", "lang"].includes(local.why);
// the row without a switch and without a list: a recognition command of the person's own, or nothing to choose
const plain = () => !!local && !!(local.cmd || never() || (local.why === "ffmpeg" && !local.on));

function link(text, href) {
  const a = el("a", null, text);
  a.href = href;
  a.target = "_blank";
  a.rel = "noopener";
  return a;
}

async function load() {
  const was = local?.on;
  try {
    const r = await fetch("/api/voice/local", { headers: { "X-Hub": "1" } });
    if (r.ok) local = await r.json();
  } catch { /* the page's server restarts: what was known stands, and is asked for again */ }
  // turned on or off: the group the row stands in comes with the modules list - ask for it again
  if (was !== undefined && local && local.on !== was) window.dispatchEvent(new Event("hub-modules"));
}

async function act(card, body) {
  const was = local?.on;
  const r = await post("/api/voice/local", body);
  refused = r.error ? (typeof r.error === "string" ? r.error : tv("why_other")) : "";
  if (r.data && typeof r.data === "object" && "on" in r.data) local = r.data;
  if (body.model && !refused && !busy()) failedAt = 0;   // chosen at once: the failure of a download before it is history
  else await load();
  if (local && was !== undefined && local.on !== was) window.dispatchEvent(new Event("hub-modules"));
  draw(card);
}

function button(label, key, press) {
  const b = el("button", "btn small", label);
  b.type = "button";
  b.dataset.k = key;
  // a press on a button of the summary does not fold the row; one that is shown and not available keeps the focus
  b.addEventListener("click", (e) => { e.stopPropagation(); e.preventDefault(); if (b.getAttribute("aria-disabled") !== "true") press(); });
  return b;
}

// the words of a download: the model by default of a voice that is not on yet - the numbers alone; any other - with its name
function loading() {
  const j = job(), p = Array.isArray(j.progress) && j.progress[1] > 0 ? j.progress : null;
  if (j.phase === "check") return tv("checking");
  if (!p) return tv("say_load");
  // megabytes for a big model too: one measure in the promise and in the count, as on the voice's plate
  const done = Math.round(p[0] / 1e6), total = Math.max(1, Math.round(p[1] / 1e6)), id = j.model || base();
  return nb(id === base() && !local.on ? tv("downloading", { done, total }) : tv("downloading_name", { name: nameOf(id), done, total }));
}
const share = () => { const p = job().progress; return job().phase === "check" ? 100 : Array.isArray(p) && p[1] > 0 ? Math.min(100, (100 * p[0]) / p[1]) : 0; };

function refusal() {   // the cloud row's last refusal, and the model on the hub that listens meanwhile
  // (a refusal that is none of the cloud's own codes - it hung, its process failed - is "did not answer")
  const c = local.cloud || {}, key = WHY[c.why] || (c.why ? "cloud_failed" : "");
  if (!key) return null;
  const text = c.by ? tv("cloud_stand_in", { why: tv(key), name: c.by }) : tv(key);
  return c.why === "cloud_login" ? { text, act: button(tv("login"), "now", () => sign(null, { act: "login" })) } : { text };
}

// the one line under the name: what is not as usual now, the most important first; null - nothing to say
function now(card) {
  const j = job();
  // a download first: its numbers and «Cancel» are not hidden by what the hub refused meanwhile
  if (busy()) return { text: loading(), bar: share(), act: button(tv("cancel"), "now", () => { tell(tv("say_cancel")); act(card, { cancel: true }); }) };
  if (refused) return { text: refused };
  if (local.cmd) return local.control === true ? { text: tv("untried_command") } : null;
  if (never()) return { text: tv(local.why === "platform" ? "no_platform" : "no_lang") };
  if (local.why === "ffmpeg" && !local.on) return { text: tv("need_ffmpeg") };
  if (j.state === "failed" && j.step === "ffmpeg" && local.on) return { text: tv("ffmpeg_paused"), act: button(tv("again"), "now", () => act(card, { ffmpeg: true })) };
  // a download that failed: of a voice that is not on - until it is tried again; of another model while the voice works
  // on - only the one this page has just watched fail (an old failure does not stand in the row for ever)
  if (j.state === "failed" && j.step !== "ffmpeg" && (!local.on || failedAt === j.ts)) {
    const gb = nb(tv("gb", { n: num(Math.ceil((j.need || 0) / 1e8) / 10, 1) }));
    return { text: tv(WHY[j.why] || "why_other", { gb }), act: button(tv("again"), "now", () => start(card, retried())) };
  }
  if (local.missing && local.on) {
    const m = (local.models || []).find((x) => x.id === local.model);
    return { text: tv("missing"), act: button(tv("get", { size: size(m?.size || local.size) }), "now", () => start(card, local.model)) };
  }
  if (local.on && local.model === CLOUD && refusal()) return refusal();
  if (local.on && local.hears === false)
    return { text: tv("not_this_language", { model: local.name || "" }), act: button(tv("pick"), "now", () => { card.open = true; card.querySelector(".voice-list button")?.focus(); }) };
  if (!local.on && !local.off) return local.get > 0 ? { text: tv("will_download", { size: size(local.get) }) } : null;
  if (local.model && local.model !== base()) return { text: tv("model_now", { name: local.name || nameOf(local.model) }) };
  return null;
}

// the model a failed download was of, while it is still a row of the hub's language (the language may have changed since)
const retried = () => { const j = job(); return j.state === "failed" && (local.models || []).some((m) => m.id === j.model) ? j.model : undefined; };
function tell(text) { said = text; for (const n of document.querySelectorAll(".mod-voice .voice-said")) n.textContent = text; }
function start(card, model) {
  tell(tv("say_load"));
  return act(card, { on: true, ...(model ? { model } : {}) });
}

function head(card, flat) {
  const out = [], l = el("div", "sp-l"), r = el("span", "sp-r"), n = now(card);
  const gives = local.cmd || flat ? t("web.modinfo.voice_gives") : tv(chosen() === CLOUD ? "gives_cloud" : "gives_hub");
  l.append(el("span", "sp-lb", t("web.modinfo.voice_title")), el("span", "sp-h", gives));
  if (local.cmd) r.append(el("span", "sp-v", tv("own_command")));
  else if (!flat) {
    const sw = el("input", "switch module-toggle");
    sw.type = "checkbox"; sw.dataset.k = "sw"; sw.checked = !!local.on || busy();
    sw.setAttribute("role", "switch"); sw.setAttribute("aria-label", t("web.modinfo.voice_title"));
    if (n) sw.setAttribute("aria-describedby", "voice-now");
    if (busy()) sw.setAttribute("aria-disabled", "true");   // shown as not available, the focus stays on it
    sw.addEventListener("click", (e) => { e.stopPropagation(); if (busy()) e.preventDefault(); });
    sw.addEventListener("change", () => {
      // (a page server of the release before would remove the files: with one that does not say it keeps them the switch
      // stays as it was, until that server is the new one)
      if (!sw.checked) { signing = null; return local.keeps ? act(card, { on: false, keep: true }) : draw(card); }
      start(card, local.off ? undefined : retried());   // off with its files kept: back on, whatever failed before
    });
    r.append(sw);
  }
  const chev = el("span", "sp-chev");
  chev.append(icon("chevron"));
  chev.setAttribute("aria-hidden", "true");
  r.append(chev);
  out.push(l, r);
  if (n) {
    const line = el("span", "voice-now"), text = el("span", "sp-h", n.text);
    text.id = "voice-now";
    if (n.bar !== undefined) {
      const box = el("span", "voice-load"), bar = el("span", "voice-bar"), fill = el("i");
      fill.style.width = `${n.bar}%`;
      bar.setAttribute("aria-hidden", "true");
      bar.append(fill); box.append(text, bar); line.append(box);
    } else line.append(text);
    if (n.act) { n.act.setAttribute("aria-describedby", "voice-now"); line.append(n.act); }
    out.push(line);
  }
  const status = el("span", "sr voice-said", said);
  status.setAttribute("role", "status");
  out.push(status);
  return out;
}

function codeBox(url, code) {
  const box = el("div", "cx-code");
  box.append(el("p", null, t("web.codex.open")), link(url, url), el("p", null, t("web.codex.enter_code")),
    el("code", "cx-usercode", code), el("p", "ac-muted", t("web.codex.waiting")));
  return box;
}

// the cloud row cannot be chosen yet: Codex is installed (the setup step) or the hub signs in to it; then the row is
// turned on by itself (cloudReady). «Cancel» forgets the intent: a sign-in ended ten minutes later would switch the voice
async function sign(card, m) {
  if (m.act === "codex") {
    await post("/api/setup/run", { step: "codex" });
    signing = { url: "", code: "" };   // after Codex comes, the press signs in
  } else {
    const r = await post("/api/codex/login", { for: "voice" });
    if (r.data && r.data.code) signing = { url: r.data.url, code: r.data.code };
    else if (r.data && r.data.ok) signing = { url: "", code: "", done: true };   // signed in without a code (core/codexshared.py)
    else refused = (typeof r.error === "string" && r.error) || tv("why_other");
  }
  const at = card || document.querySelector(".mod-voice");
  if (at) { at.open = true; draw(at); watch(at, 2000); }
}
function cloudReady(card) {
  const m = (local?.models || []).find((x) => x.cloud);
  if (!signing || !m) return false;
  if (m.act) {   // still waiting for Codex or the sign-in
    if (m.act === "login" && !signing.code && !signing.done) sign(card, m);
    else watch(card, 2000);
    return false;
  }
  signing = null;
  start(card, m.id);
  return true;
}

// voice control is on and hears with the same model: of one it was not tried with that is said (a page server of the release
// before says nothing of it)
const untried = (m) => local.control === true && m.tried === false;

function aboutOf(m) {
  const lang = String(m.lang || "");
  const key = (m.id === base() && BASE[m.id]) || (m.id === "nemotron-3.5-asr-streaming-0.6b" && lang === "uk" ? "m_nemotron_uk" : ABOUT[m.id]);
  return [m.cloud ? tv(key) : size(m.size), !m.cloud && key && nb(tv(key)), untried(m) && tv("untried")].filter(Boolean).join(", ");
}

function word(m) {
  if (!m.cloud) return m.here ? "choose" : "install";
  if (signing) return "cancel";
  return m.act === "codex" ? "install_codex" : m.act === "login" ? "login" : "choose";
}

function body(card) {
  const models = local.models || [];
  const box = el("div", "voice-list"), label = el("p", "sp-h", tv("list_all"));
  label.id = "voice-list-label";
  box.setAttribute("role", "group");
  box.setAttribute("aria-labelledby", label.id);
  for (const m of models) {
    const row = el("div", "sp-row"), l = el("div", "sp-l"), right = el("div", "sp-r"), nm = el("span", "sp-lb", m.name);
    nm.id = `voice-m-${m.id}`;
    nm.translate = false;
    l.append(nm, el("span", "sp-h", aboutOf(m)));
    if (m.id === chosen() && !(m.cloud && signing)) {
      const v = el("span", "sp-v", tv("chosen"));
      v.dataset.k = `m:${m.id}`;
      v.tabIndex = -1;   // the focus comes here from the button that became this word
      right.append(v);
    } else {
      const w = word(m);
      const b = button(tv(w), `m:${m.id}`, () => {
        if (w === "cancel") { signing = null; return draw(card); }
        if (w === "login" || w === "install_codex") return sign(card, m);
        start(card, m.id);
      });
      b.id = `voice-b-${m.id}`;
      b.setAttribute("aria-labelledby", `${b.id} ${nm.id}`);
      if (busy()) b.setAttribute("aria-disabled", "true");
      right.append(b);
    }
    row.append(l, right);
    box.append(row);
    if (m.cloud && signing?.code) box.append(codeBox(signing.url, signing.code));
  }
  const disk = local.disk || {};
  if (!local.on && !busy() && disk.count > 0) {   // off, and its files are kept: what «Remove» frees
    const row = el("div", "sp-row"), l = el("div", "sp-l"), right = el("div", "sp-r");
    l.append(el("span", "sp-h", tv(disk.count > 1 ? "on_disk_many" : "on_disk", { size: size(disk.size) })));
    right.append(button(tv("remove"), "del", () => act(card, { remove: true })));
    row.append(l, right);
    box.append(row);
  }
  return [label, box];
}

// a download counts: only the words and the bar change - no node is drawn anew, «Cancel» stands where it stood
function progress(card) {
  const text = card.querySelector(".voice-load > .sp-h"), fill = card.querySelector(".voice-bar > i");
  if (!text || !fill) return false;
  text.textContent = loading();
  fill.style.width = `${share()}%`;
  return true;
}

function watch(card, wait = POLL) {
  clearTimeout(poller);
  poller = setTimeout(async () => {
    if (!card.isConnected) return;
    const was = busy(), on = local?.on;
    await load();
    if (!local) return;
    if (was) refused = "";   // a press the hub refused over a download that went on: the row showed that download instead
    if (was && !busy()) tell(local.on && !on ? tv("say_done") : said);
    if (was && job().state === "failed") failedAt = job().ts;
    if (cloudReady(card)) return;
    if (!(was && busy() && progress(card))) draw(card);
    else watch(card);
  }, wait);
}

// the row is drawn anew only when its state changes; the focus stays at the same place, or goes to the switch
function draw(card) {
  if (!local) return;
  const k = card.contains(document.activeElement) ? document.activeElement.dataset.k : null;
  const flat = card.tagName !== "DETAILS";
  card.firstChild.replaceChildren(...head(card, flat));
  if (!flat) card.lastChild.replaceChildren(...body(card));
  if (k) (card.querySelector(`[data-k="${k}"]`) || card.querySelector('[data-k="sw"]'))?.focus({ preventScroll: true });
  if (busy() || signing) watch(card, signing && !busy() ? 2000 : POLL);
}

// a second press at the same place within a moment is not for what came to stand there: «Try again» would cancel its own
// download, «Remove» would open the module below
function guard() {
  if (guarded) return;
  guarded = true;
  let last = null;
  const again = (e) => last && e.timeStamp - last.t < AGAIN && Math.hypot(e.clientX - last.x, e.clientY - last.y) < NEAR;
  document.addEventListener("mousedown", (e) => { if (e.target.closest?.(".modules") && again(e)) e.preventDefault(); }, true);
  document.addEventListener("click", (e) => {
    if (!e.detail || !e.target.closest?.(".modules")) return;   // the keyboard, or elsewhere on the page
    if (again(e)) { e.preventDefault(); e.stopPropagation(); return; }
    last = e.target.closest(".mod-voice :is(.btn, .switch)") ? { t: e.timeStamp, x: e.clientX, y: e.clientY } : null;
  }, true);
}

// the row of the module "Voice": a row that folds - or, where there is nothing to choose (a recognition command of the
// person's own, no model for this machine or this language), a plain one with its right edge in the column of the others
export function voiceCard(m = {}) {
  guard();
  const flat = plain();
  if (kept?.flat === flat) { bring(kept.card, flat); return kept.card; }   // the same row: it draws itself, and stays where it is (parts.js stay)
  const card = el(flat ? "div" : "details", flat ? "mod-item module-card mod-voice" : "sp-fold mod mod-item module-card mod-voice");
  const top = el(flat ? "div" : "summary", `sp-row mod-row${flat ? " mod-flat" : " sp-link"}`);
  card.append(top);
  if (!flat) { keepOpen(card, "mod:voice"); card.append(el("div", "sp-fold-body mod-body")); }
  if (local) draw(card);
  else {   // the hub has not said how things are yet: the name, as the list knows it
    const l = el("div", "sp-l");
    l.append(el("span", "sp-lb", m.title || t("web.modinfo.voice_title")), el("span", "sp-h", m.gives || ""));
    top.append(l, el("span", "sp-r"));
  }
  kept = { flat, card };
  bring(card, flat);
  return card;
}
let kept = null, asked = 0;
function bring(card, flat) {
  if (Date.now() - asked < POLL) return;
  asked = Date.now();
  load().then(() => {
    if (!card.isConnected || !local) return;
    if (plain() !== flat) return window.dispatchEvent(new Event("hub-modules"));   // another kind of row: the list draws it
    if (saysNew("voice", local) || !card.childElementCount) draw(card);
    else if (busy() || signing) watch(card, signing && !busy() ? 2000 : POLL);   // the row was away: it looks on
  });
}
