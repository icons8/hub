// The screen in words, always ready (spec d4704025): what the person is looking at now. While the microphone is on it is kept
// up to date by the page's own events, so that a phrase finds it as it is: nothing is read and nothing is asked of the server
// then. It goes to the model with each phrase (the server sends it on only when it has changed); what the sessions are at the
// model has from the server already (modules/voice/feeds.py). The words in it are other people's: data for the model.
// It is a list of lines, a line is a list of parts: the page's own words, or [text as it stands, how much of it is wanted]. What
// is wanted of it is cleaned and cut by the server, after its mask of keys (modules/voice/decide.py): a key cut in the
// middle or an address without its beginning is known to the mask no more.
import { S, sessionName } from "/static/js/state.js";
import { controls, stateOf } from "./controls.js";
import { places } from "./intents.js";

const PAST = 8192;                         // characters past what is wanted that the mask looks through (core/redact.py SPAN)
const ANSWER = 2000, ROW = 300, ROWS = 4;  // of the last answer, of a row before it, how many of those
const PLAIN = 1200;                        // of a page that is no session
const BUTTONS = 24;                        // captions
const EVERY = 400, OLD = 45_000;           // ms between two looks at a page that goes on changing; at one that does not: "just now" passes
const SECRET = '.sec-dlg, [data-secret], input[type="password"]';
const STATE = { waiting: "waits for the person", working: "works now", idle: "its turn is over", asleep: "asleep" };

export function ago(ts, now = Date.now() / 1000) {
  if (!ts) return "";
  const m = Math.max(0, Math.round((now - ts) / 60));
  return m < 1 ? "just now" : m < 120 ? `${m} min ago` : m < 2880 ? `${Math.round(m / 60)} h ago` : `${Math.round(m / 1440)} days ago`;
}
// the session whose feed is on the screen; the hub's own stands at the page's bare address, where a phone has the list instead
export const shown = () => (/^#\/s\//.test(location.hash) || (["", "#", "#/"].includes(location.hash) && [...document.querySelectorAll("#main form.composer")].some(seen)) ? S.cur?.name || "" : "");
const raw = (text, most) => [String(text ?? "").slice(0, most * 3 + PAST), most];
const live = () => (S.snap?.sessions || []).filter((s) => !["closed", "failed", "removed"].includes(s.state));
const seen = (n) => n.getClientRects().length > 0;
const top = () => [...document.querySelectorAll("dialog[open]")].at(-1) || null;
export const secrets = () => /^#\/settings\/secrets\b/.test(location.hash) || !!document.querySelector(".sec-dlg[open]") || !!document.querySelector('[data-settings-tab="secrets"][aria-selected="true"]');

// the text of a part of the page, without what is typed in its fields and without a secret inside it
function words(node, most) {
  let text = node?.innerText || "";
  for (const n of node?.querySelectorAll(SECRET) || []) if (n.innerText) text = text.replace(n.innerText, "");
  return raw(text, most);
}
const title = (node) => raw([...(node || document).querySelectorAll(node ? "h1, h2, h3" : "#main h1, #main h2")].find(seen)?.textContent || document.title, 80);

// the question card of a session, as the model reads it: { id, session, asks: [{ question, options, several }] }; a question
// the session still stands at has no number: its name does for one; null — there is none
export function cardOf(name) {
  const s = live().find((x) => x.name === name), p = (s?.pending || []).find((r) => r.tool === "AskUserQuestion" && (r.input?.questions || []).length);
  if (!p) return null;
  const asks = p.input.questions.map((q) => ({ question: raw(q.question, 500), options: (q.options || []).map((o) => raw([o.label, o.description].filter(Boolean).join(" — "), 200)), several: !!q.multiSelect }));
  return { id: p.qid || p.id || name, session: name, asks };
}

function session(name) {
  const s = live().find((x) => x.name === name), items = (S.snap?.timelines?.[name] || []).filter((i) => ["in", "out"].includes(i.kind) && i.text && !i.aside), last = items.findLast((i) => i.kind === "out");
  const who = (i) => (i.kind === "out" ? "it said" : { owner: "the person", core: "the hub's core" }[i.from?.kind] || i.from?.name || "somebody");
  const card = cardOf(name), draft = (S.drafts[name] || "").trim(), files = (S.pending[name] || []).map((f) => f.name).filter(Boolean);
  return [[`On the screen: the session ${name}${sessionName(name) === name ? "" : ` (${sessionName(name)})`}, ${s ? `${STATE[s.status] || s.status || ""}, ${ago(s.since)}` : ""}`],
    ...(card ? card.asks.map((q, n) => [`Its question to the person, card ${card.id}${card.asks.length > 1 ? `, question ${n + 1} of ${card.asks.length}` : ""}${q.several ? " (several options may be chosen)" : ""}: `, q.question,
      ...q.options.flatMap((o, i) => [`${i ? ";" : ""} ${i + 1}) `, o])]) : []),
    ...items.filter((i) => i !== last).slice(-ROWS).map((i) => [`${ago(i.ts)} ${who(i)}: `, raw(i.text, ROW)]),
    last && [`Its last message, ${ago(last.ts)}: `, raw(last.text, ANSWER)],
    draft && ["In its message field, not sent: \u00ab", raw(draft, 300), "\u00bb"], files.length && ["Attached in the field, not sent: ", raw(files.join(", "), 200)]];
}
function where() {
  const section = /^#\/settings\/([\w-]+)/.exec(location.hash)?.[1];
  if (section) return `set-${section}`;
  return { "#/settings": "to-settings", "#/schedule": "to-schedule", "#/sessions": "to-sessions" }[location.hash.split("?")[0]] || "";
}
function screen(gathers) {
  if (secrets()) return [["SCREEN"], ["On the screen: the secrets. It is not read."]];
  const over = top(), name = shown();
  const caps = (over ? [...controls()] : controls()).filter((c) => !c.node.closest(".md, .ask-card, #list")).slice(0, BUTTONS).map((c) => { const on = stateOf(c); return c.title + (on === null ? "" : on ? " (on)" : " (off)"); });
  return [["SCREEN"], gathers && ["REMARKS are being gathered by voice: what they say now is the next remark, until they hand the list to a session"],
    over && ["A window over the page: ", title(over), ". ", words(over, 500)],
    ...(name ? session(name) : [[`On the screen: ${where() || "a page"} "`, title(null), "\". ", over ? "" : words(document.getElementById("main"), PLAIN)]]),
    caps.length && ["Buttons: ", raw(caps.join(", "), 900)],
    ["Places to open: ", raw(places().map(([id, name_]) => `${id} (${name_})`).join(", "), 1500)]].filter(Boolean);
}

// gathers() — a list of remarks is being said (shots.js)
export function createScreen({ gathers = () => false } = {}) {
  let rows = null, dirty = true, timer = 0, was = null, built = 0;
  const watch = new MutationObserver((all) => { if (all.some((m) => !m.target.closest?.(".dive"))) dirty = true; });
  const mark = () => { dirty = true; };
  function build() { rows = screen(gathers()); dirty = false; was = S.snap; built = Date.now(); }
  const stale = () => dirty || was !== S.snap || !rows || Date.now() - built > OLD;
  return {
    // as it is now; what has changed within the last moment is taken in, nothing is waited for
    rows() { if (stale()) build(); return rows; },
    start() {
      dirty = true;
      watch.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["open", "hidden", "aria-checked", "aria-pressed", "aria-selected", "aria-expanded"] });
      addEventListener("input", mark, true); addEventListener("hashchange", mark);
      clearInterval(timer); timer = setInterval(() => { if (stale()) build(); }, EVERY);
    },
    stop() { watch.disconnect(); removeEventListener("input", mark, true); removeEventListener("hashchange", mark); clearInterval(timer); rows = null; },
  };
}
