// The screen in words, always ready (spec d4704025): what the person is looking at now. While the microphone is on it is kept
// up to date by the page's own events, so that a phrase finds it as it is: nothing is read and nothing is asked of the server
// then. It goes to the model with each phrase (the server sends it on only when it has changed); what the sessions are at the
// model has from the server already (modules/voice/feeds.py). The words in it are other people's: data for the model.
// It is a list of lines, a line is a list of parts: the page's own words, or [text as it stands, how much of it is wanted]. What
// is wanted of it is cleaned and cut by the server, after its mask of keys (modules/voice/decide.py): a key cut in the
// middle or an address without its beginning is known to the mask no more.
import { t } from "/static/js/i18n.js";
import { S, sessionName } from "/static/js/state.js";
import { aside, askedBy, choices, closed, controls, fields, folds, inView, outside, over, secrets, stateOf, valueOf } from "./controls.js";
import { places } from "./intents.js";
import { menus } from "/static/js/menu.js";
import { headings } from "./travel.js";

const PAST = 8192;                         // characters past what is wanted that the mask looks through (core/redact.py SPAN)
const ANSWER = 2000, ROW = 300, ROWS = 4;  // of the last answer, of a row before it, how many of those
const PLAIN = 1200;                        // of a page that is no session
const LINE = 1800, CAPTIONS = 7000;        // of the captions of the page: in a line, in all of them
const OPTIONS = 12;                        // of a list to choose from; a longer one (the time zones) is known by the one chosen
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
export { secrets };

// the text of a part of the page, without what is typed in its fields and without a secret inside it
function words(node, most) {
  let text = node?.innerText || "";
  for (const n of node?.querySelectorAll(`${SECRET}, select`) || []) if (n.innerText) text = text.replace(n.innerText, "");   // (what a list has to choose from is said apart)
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
const mark = (c, on = stateOf(c)) => (on === null ? "" : folds(c) ? (on ? " (unfolded)" : " (folded)") : on ? " (on)" : " (off)");
// many of one caption that differ by what they belong to are said once: "Executors / ... (folded), instead of the dots one of: maps, billing"
function gathered(list) {
  const by = new Map();
  for (const c of list) { const k = c.of ? `${c.names[0]} / \u2026${mark(c)}` : c.title + mark(c); by.set(k, [...(by.get(k) || []), c]); }
  return [...by].flatMap(([k, same]) => (same.length < 4 || !same[0].of ? same.map((c) => c.title + mark(c)) : [`${k}, instead of the dots one of: ${same.map((c) => c.of).join(", ")}`]));
}
// a closed menu: its items; the lists of its items (the levels of a model) once, after the name of the item
function menuSaid({ key, title: name }) {
  const items = (menus.get(key) || []).filter((it) => it.label && it.onClick && !it.disabled && !askedBy({ item: it, names: [it.label] })), subs = new Set(items.flatMap((it) => (it.sub?.items || []).map((x) => x.label).filter(Boolean)));
  return items.length ? `${name}: ${items.map((it) => it.label + (it.checked === undefined ? "" : it.checked ? " (on)" : " (off)")).join("; ")}${subs.size ? ` - after such a name may stand one of: ${[...subs].join(", ")}` : ""}` : "";
}
// the fields with what stands in them: each value a part of its own, whole - it is cut after the mask of keys
const WRITTEN = 80;
function written() {
  const all = fields().sort((a, b) => inView(b.node) - inView(a.node)).slice(0, 40), rows = [];
  for (let i = 0; i < all.length; i += 12) rows.push(["Fields to write in: ", ...all.slice(i, i + 12).flatMap((c) => [raw(c.title, 80), " = \u00ab", raw(secrets() ? "" : valueOf(c.node), WRITTEN), "\u00bb, "])]);
  return rows;
}
// what there is to press, by its kind: everything, what is seen now before what is further down. A line for each kind, in
// pieces the server cuts on their own (lines() of modules/voice/decide.py); past CAPTIONS the rest is left out, and said so
function captions() {
  const all = controls().filter((c) => !c.item && !c.node.closest(".md, .ask-card") && (!c.loose || inView(c.node))), inList = (c) => !!c.node.closest("#list");
  const seenFirst = (list) => [...list.filter((c) => inView(c.node)), ...list.filter((c) => !inView(c.node))];
  const rows = [["Buttons: ", gathered(seenFirst(all.filter((c) => !inList(c) && !folds(c) && !aside(c) && !outside(c))))],
    ["What folds and unfolds: ", gathered(seenFirst(all.filter((c) => !inList(c) && folds(c))))],
    ["Lists to choose from: ", seenFirst(choices()).map((c) => `${c.title} = ${c.node.selectedOptions[0]?.textContent.trim() || ""}${c.options.length > OPTIONS ? " (a long list)" : ` [${c.options.join(" | ")}]`}`)],
    ["Menus, their items are pressed as buttons. ", [...closed().map(menuSaid), `\u2630: ${all.filter(aside).map((c) => c.title).join("; ")}`].filter((x) => x && !x.endsWith(": "))],
    ["They open another site, which only the person's own press does; press such a one and the page shows it to them: ", gathered(all.filter((c) => !inList(c) && outside(c)))],
    ["In the list of sessions: ", gathered(seenFirst(all.filter(inList)))]].filter(([, list]) => list.length);
  let left = CAPTIONS;
  const out = [];
  for (const [title, list] of rows) {
    const parts = [""];
    for (const x of list) {
      if ((left -= x.length + 2) < 0) { parts.push("and more, further down: scroll there to see them"); break; }
      if (parts.at(-1).length + x.length > LINE) parts.push("");
      parts[parts.length - 1] += `${parts.at(-1) ? "; " : ""}${x}`;   // (a caption may have a comma of its own: "Tools, Skills" was taken for one)
    }
    out.push([title, ...parts.filter(Boolean).flatMap((p, i) => [i ? "; " : "", raw(p, LINE + 200)])]);
    if (left < 0) break;
  }
  return out;
}
const MENUS = () => `A session's row has a menu (${[t("web.groups.move_to"), t("web.groups.icon_item")].join(", ")}), a group's head too (${[t("web.groups.rename"), t("web.groups.ungroup")].join(", ")})`;
function screen(gathers) {
  // the names of the secrets and the buttons, no text of the page and nothing that stands in a field
  if (secrets()) return [["SCREEN"], ["On the screen: the secrets. Their values are not read to you, and a value, a password or a PIN is typed only by hand: everything else here can be pressed."], ...written(), ...captions(), ["Places to open: ", raw(places().map(([id, name_]) => `${id} (${name_})`).join(", "), 1500)]];
  const window_ = over(), name = shown(), heads = name && !window_ ? [] : headings();
  return [["SCREEN"], gathers && ["REMARKS are being gathered by voice: what they say now is the next remark, until they hand the list to a session"],
    window_ && ["A window over the page: ", title(window_), ". ", words(window_, 500)],
    ...(name ? session(name) : [[`On the screen: ${where() || "a page"} "`, title(null), "\". ", window_ ? "" : words(document.getElementById("main"), PLAIN)]]),
    heads.length > 1 && ["Headings to scroll to: ", raw(heads.join(", "), 1500)],
    ...written(), ...captions(),
    !window_ && document.querySelector("#list .srow")?.getClientRects().length && [MENUS()],
    ["Places to open: ", raw(places().map(([id, name_]) => `${id} (${name_})`).join(", "), 1500)]].filter(Boolean);
}
// the page has drawn what a line of the model has opened: nothing changes in it for a moment
const QUIET = 160, CALM = 1500;
function calm() {
  return new Promise((ok) => {
    let quiet = 0;
    const over_ = () => { see.disconnect(); clearTimeout(quiet); clearTimeout(end); ok(); }, again = () => { clearTimeout(quiet); quiet = setTimeout(over_, QUIET); };
    const see = new MutationObserver((all) => { if (all.some((m) => !m.target.closest?.(".dive, #list"))) again(); }), end = setTimeout(over_, CALM);
    see.observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ["open", "hidden"] });
    again();
  });
}

// gathers() — a list of remarks is being said (shots.js)
export function createScreen({ gathers = () => false } = {}) {
  let rows = null, dirty = true, timer = 0, was = null, built = 0;
  const watch = new MutationObserver((all) => { if (all.some((m) => !m.target.closest?.(".dive"))) dirty = true; });
  const mark = () => { dirty = true; };
  function build() { rows = screen(gathers()); dirty = false; was = S.snap; built = Date.now(); }
  const stale = () => dirty || was !== S.snap || !rows || Date.now() - built > OLD;
  return {
    calm,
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
