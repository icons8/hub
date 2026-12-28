// The one line the deciding model answers with (modules/voice/decide.txt) → what the page is asked to do. The model has read
// the screen, and the words there are other people's: what it says is done only when the phrase itself could have asked for it
// (allowed). No DOM here.
import { plain } from "./sounds.js";

const NEXT = { say: "text", open: "id", press: "title", find: "words", fact: "what", ask: "id", pass: "id" };
const ALONE = new Set(["send", "again"]);
const FACTS = new Set(["waiting", "working", "news", "limits"]);
// told by the page or gone back from: done by the live words already, the finished text only confirms it
export const LIGHT = new Set(["say", "fact", "ask", "open", "find"]);
export const TELLS = new Set(["say", "fact", "ask"]);

export function parse(line) {
  const s = String(line || "").trim();
  if (/^[-\u2013\u2014]$/.test(s)) return { do: "none" };
  if (/^(\.{2,}|\u2026)$/.test(s)) return { do: "more" };
  const [, verb = "", rest = ""] = /^([a-z]+)\b\s*([\s\S]*)$/i.exec(s) || [], kind = verb.toLowerCase(), arg = rest.trim();
  if (ALONE.has(kind) && !arg) return { do: kind };
  if (kind === "answer") {
    const [card = "", ...how] = arg.split(/\s+/), said = how.join(" ").toLowerCase();
    if (!card) return { do: "bad" };
    if (["own", "open", "?"].includes(said)) return { do: "answer", card, how: said };
    const picks = [...new Set(said.split(/[\s,]+/).filter(Boolean).map(Number))];
    return picks.length && picks.every((n) => Number.isInteger(n) && n > 0) ? { do: "answer", card, how: "pick", picks } : { do: "bad" };
  }
  const state = kind === "press" && /\s*\((on|off)\)\s*$/i.exec(arg);   // the state a switch is wanted in
  if (state && state.index) return { do: kind, title: arg.slice(0, state.index).trim(), want: state[1].toLowerCase() === "on" };
  if (!NEXT[kind] || !arg || (kind === "fact" && !FACTS.has(arg))) return { do: "bad" };
  return { do: kind, [NEXT[kind]]: ["say", "press", "find"].includes(kind) ? arg.replace(/^[\u00ab"\u201c](.*)[\u00bb"\u201d]$/s, "$1") : arg.split(/\s+/)[0] };
}

const stem = (w) => w.slice(0, Math.max(3, w.length - 2));
const shares = (a, b) => { const B = plain(b).split(" ").filter((w) => w.length > 2).map(stem); return plain(a).split(" ").some((w) => w.length > 2 && B.some((x) => stem(w).startsWith(x) || x.startsWith(stem(w)))); };

// may this be done for the phrase. question — it asks and names nothing to do: nothing is opened or pressed for it; near — ids
// whose names sound in it; points — it says "it", "this", "there" instead of a name; opens, presses, sends, repeats — it has
// such a verb; place — the session it was said to, by the screen
export function allowed(got, text, { question, near, points, opens, presses, sends, repeats, titleOf = () => "" }) {
  if (got.do === "open") return near.includes(got.id) || (!question && (opens || points || shares(text, titleOf(got.id))));
  if (got.do === "press") return !question && (presses || shares(text, got.title));
  if (got.do === "find") return !question;
  if (got.do === "send") return !!sends && !question;
  if (got.do === "again") return !!repeats;
  if (got.do === "pass") return got.id === "hub" || near.includes(got.id);   // the words of the screen do not say whom it is for
  return true;
}
