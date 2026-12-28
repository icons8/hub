// The page in words, always ready (spec d4704025): what the person sees now, what was said and done by voice, what the
// sessions are at. While the microphone is on it is kept up to date by the page's own events, so that a phrase finds it as it
// is: nothing is read and nothing is asked of the server then. It goes to the model that decides with each phrase, the screen
// first; the feeds and names in it are other people's words, and decide.js does nothing because of them.
// It is a list of lines, a line is a list of parts: the page's own words, or [text as it stands, how much of it is wanted]. What
// is wanted of it is cleaned and cut by the server, after its mask of keys (modules/voice/decide.py state): a key cut in the
// middle or an address without its beginning is known to the mask no more.
import { S, sessionName } from "/static/js/state.js";
import { controls, stateOf } from "./controls.js";
import { ago, stateLine } from "./known.js";

const PAST = 8192;                         // characters past what is wanted that the mask looks through (core/redact.py SPAN)
const MOST = 160;                          // sessions; the server takes as many lines as there is room for
const ANSWER = 1100, ROW = 220, ROWS = 4;  // of the last answer, of a row before it, how many of those
const PLAIN = 1200;                        // of a page that is no session
const BUTTONS = 24, TALK = 6, LINE = 170;  // captions; phrases kept; a session's line
const EVERY = 400, OLD = 45_000;           // ms between two looks at a page that goes on changing; at one that does not: "just now" passes
const SECRET = '.sec-dlg, [data-secret], input[type="password"]';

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

// the question card of a session, as the model reads it: { id, session, question, options, several, all }; a question the
// session still stands at has no number: its name does for one; null — there is none
export function cardOf(name) {
  const s = live().find((x) => x.name === name), p = (s?.pending || []).find((r) => r.tool === "AskUserQuestion" && (r.input?.questions || []).length);
  if (!p) return null;
  const q = p.input.questions[0];
  return { id: p.qid || p.id || name, session: name, question: raw(q.question, 500), options: (q.options || []).map((o) => raw([o.label, o.description].filter(Boolean).join(" — "), 200)), several: !!q.multiSelect, all: p.input.questions.length };
}

function session(name) {
  const s = live().find((x) => x.name === name), items = (S.snap?.timelines?.[name] || []).filter((i) => ["in", "out"].includes(i.kind) && i.text), last = items.findLast((i) => i.kind === "out");
  const who = (i) => (i.kind === "out" ? "it said" : { owner: "the person", core: "the hub itself" }[i.from?.kind] || i.from?.name || "somebody");
  const card = cardOf(name), draft = (S.drafts[name] || "").trim(), files = (S.pending[name] || []).map((f) => f.name).filter(Boolean);
  return [[`On the screen: the session ${name}${sessionName(name) === name ? "" : ` (${sessionName(name)})`}, ${s ? stateLine(s) : ""}`],
    card && [`Its question to the person, card ${card.id}: `, card.question, ...card.options.flatMap((o, i) => [`${i ? ";" : ""} ${i + 1}) `, o]), card.all > 1 ? ` (the first of ${card.all} questions)` : ""],
    last && [`Its last message, ${ago(last.ts)}: `, raw(last.text, ANSWER)],
    ...items.filter((i) => i !== last).slice(-ROWS).map((i) => [`${ago(i.ts)} ${who(i)}: `, raw(i.text, ROW)]),
    draft && ["In its message field, not sent: \u00ab", raw(draft, 300), "\u00bb"], files.length && ["Attached in the field, not sent: ", raw(files.join(", "), 200)]];
}
export function where() {
  const section = /^#\/settings\/([\w-]+)/.exec(location.hash)?.[1];
  if (section) return `set-${section}`;
  const page = { "#/settings": "to-settings", "#/schedule": "to-schedule", "#/sessions": "to-sessions" }[location.hash];
  return page || (/^#\/s\//.test(location.hash) && S.cur?.name) || "";
}
function screen() {
  if (secrets()) return [["On the screen: the secrets. It is not read."]];
  const over = top(), at = where(), name = shown();
  const caps = (over ? [...controls()] : controls()).filter((c) => !c.node.closest(".md, .ask-card, #list")).slice(0, BUTTONS).map((c) => { const on = stateOf(c); return c.title + (on === null ? "" : on ? " (on)" : " (off)"); });
  return [over && ["A window over the page: ", title(over), ". ", words(over, 500)],
    ...(name ? session(name) : [[`On the screen: ${at || "a page"} "`, title(null), "\". ", over ? "" : words(document.getElementById("main"), PLAIN)]]),
    caps.length && ["Buttons: ", raw(caps.join(", "), 900)]];
}
// what a session waits for, or its last line
function row(s) {
  const p = (s.pending || [])[0], ask = p?.input?.questions?.[0]?.question, need = (s.requests || []).find((r) => r.state === "needs-owner");
  if (s.status === "waiting") return ask || (p && ["permission", p.tool, p.input?.description || p.input?.command].filter(Boolean).join(": ")) || (need && `tool ${need.tool}: ${need.why || ""}`) || s.label || s.gist?.text || s.out_head;
  return (s.status === "working" && s.recap?.text) || s.gist?.text || s.out_head || s.about;
}
// what waits, what works, what has changed since the last phrase, then the rest from the newest
function sessions(since) {
  const rank = (s) => (s.status === "waiting" ? 0 : s.status === "working" ? 1 : 2), last = (s) => Math.max(s.gist?.ts || 0, s.out_head_ts || 0, s.since || 0);
  return live().filter((s) => s.name !== shown()).sort((a, b) => rank(a) - rank(b) || last(b) - last(a)).slice(0, MOST).map((s) => {
    const card = cardOf(s.name);
    return [`${s.name} | ${stateLine(s)}${since && last(s) > since ? " | new since the last phrase" : ""}${card ? ` | card ${card.id}` : ""} | `, raw(row(s), LINE)];
  });
}

// gathers() — a list of remarks is being said (shots.js)
export function createScreen({ gathers = () => false } = {}) {
  let rows = null, dirty = true, timer = 0, was = null, built = 0, talk = [], last = 0;
  const watch = new MutationObserver((all) => { if (all.some((m) => !m.target.closest?.(".dive"))) dirty = true; });
  const mark = () => { dirty = true; };
  function build(but = null) {
    const before = talk.filter((x) => x !== but);
    rows = [["SCREEN"], ...(gathers() ? [["REMARKS are being gathered by voice"]] : []), ...screen().filter(Boolean),
      ...(before.length ? [["TALK, the newest last"], ...before.map((x) => [`${ago(x.at)} \u00ab`, raw(x.text, 200), "\u00bb \u2192 ", raw(x.did || "nothing yet", 160)])] : []),
      ["SESSIONS"], ...sessions(but ? but.since : last)];
    dirty = !!but; was = S.snap; built = Date.now();
  }
  const stale = () => dirty || was !== S.snap || !rows || Date.now() - built > OLD;
  function tick() { if (stale()) build(); }
  return {
    // as it is now; what has changed within the last moment is taken in, nothing is waited for
    // but — the phrase of now: it is not among those said before it
    rows(but = null) { if (but || stale()) build(but); return rows; },
    // a phrase and what became of it; the same phrase again only says what became of it
    heard(phrase) { const x = { at: Date.now() / 1000, text: phrase, did: "", since: last }; talk = [...talk, x].slice(-TALK); last = x.at; dirty = true; return x; },
    did(x, what) { if (x && what) { x.did = what; dirty = true; } },
    get talk() { return talk; },
    start() {
      dirty = true;
      watch.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ["open", "hidden", "aria-checked", "aria-pressed", "aria-selected", "aria-expanded"] });
      addEventListener("input", mark, true); addEventListener("hashchange", mark);
      clearInterval(timer); timer = setInterval(tick, EVERY);
    },
    stop() { watch.disconnect(); removeEventListener("input", mark, true); removeEventListener("hashchange", mark); clearInterval(timer); talk = []; rows = null; last = 0; },
  };
}
