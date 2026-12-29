// What the model answers (modules/voice/decide.txt) → the things to do, in order. Its answer comes a piece at a time: a line
// is done when it has ended, and what it tells the person is shown as it grows. Nothing here weighs the answer against the
// phrase: the model decides. No DOM here.

const BARE = new Set(["back", "send", "undo", "off", "ok", "note"]);
const WORDS = { say: "text", open: "id", press: "title", find: "words", scroll: "to", pass: "id", add: "errand", answer: "card", read: "path" };
const VERBS = [...BARE, ...Object.keys(WORDS)];
const unquoted = (s) => s.replace(/^[\u00ab"\u201c](.*)[\u00bb"\u201d]$/s, "$1");

function one(raw) {
  const s = raw.trim();
  if (!s) return null;
  if (/^[-\u2013\u2014]$/.test(s)) return { do: "none" };
  if (/^(\.{2,}|\u2026)$/.test(s)) return { do: "more" };
  const [, verb = "", rest = ""] = /^([a-z]+)\b[:\s]*([\s\S]*)$/i.exec(s) || [], kind = verb.toLowerCase(), arg = rest.trim();
  if (BARE.has(kind) && /^[.!]*$/.test(arg)) return { do: kind };   // "ok." is the word too, not a text for the plate
  if (!WORDS[kind] || !arg) return { do: "say", text: s };   // it has written to the person without the word for it
  if (kind === "say") return { do: "say", text: arg };
  if (kind === "pass" || kind === "add") {   // words for a session; more words about an errand, for whoever has it now
    const [id, ...own] = arg.split("|"), whom = id.trim().split(/\s+/)[0], words = unquoted(own.join("|").trim());
    return kind === "add" ? { do: "pass", errand: whom, words } : { do: "pass", id: whom, words };
  }
  if (kind === "read") {   // a file, or the file of a session named before it: "read billing | README.md"
    const at = arg.indexOf("|"), path = unquoted(arg.slice(at + 1).trim());
    return at < 0 ? { do: "read", path } : path ? { do: "read", id: arg.slice(0, at).trim().split(/\s+/)[0], path } : null;
  }
  if (kind === "answer") {   // a question card: for each of its questions the options by their numbers, or the person's own words
    const [card = "", ...how] = arg.split(/\s+/);
    const one_ = (said) => {
      const picks = [...new Set(said.split(/[\s,]+/).filter(Boolean).map(Number))];
      // no option named: the card is opened for their press
      return said === "own" ? { own: true, picks: [] } : { own: false, picks: picks.every((n) => Number.isInteger(n) && n > 0) ? picks : [] };
    };
    return { do: "answer", card, parts: how.join(" ").toLowerCase().split(";").map((x) => one_(x.trim())) };
  }
  if (kind === "press") {
    const state = /\s*\((on|off)\)\s*$/i.exec(arg);   // the state a switch is wanted in
    return state && state.index ? { do: "press", title: unquoted(arg.slice(0, state.index).trim()), want: state[1].toLowerCase() === "on" } : { do: "press", title: unquoted(arg), want: null };
  }
  if (kind === "scroll") return ["down", "up", "top", "end"].includes(arg.toLowerCase()) ? { do: "scroll", to: arg.toLowerCase() } : null;
  return { do: kind, [WORDS[kind]]: kind === "open" ? arg.split(/\s+/)[0] : unquoted(arg) };
}

// whole — the answer has ended. → { acts: the lines that have ended, saying: what the line still coming tells so far, "" — it
// is not known yet to be told }
export function parse(text, whole = true) {
  const lines = String(text || "").replace(/^\s*```\w*\s*|\s*```\s*$/g, "").split("\n"), last = whole ? "" : lines.pop();
  const acts = lines.map(one).filter(Boolean);
  const head = last.trimStart(), told = /^say\b[:\s]+([\s\S]*)$/i.exec(head);
  // a line that begins like none of the words is said to the person; a beginning of one of them may still become it
  const plain = !told && head.length > 6 && !VERBS.some((v) => head.toLowerCase().startsWith(v) || v.startsWith(head.toLowerCase())) && !/^[-\u2013\u2014.\u2026]+$/.test(head);
  return { acts, saying: told ? told[1] : plain ? head : "" };
}

// what the lines tell the person, one text
export const told = (acts, saying = "") => [...acts.filter((a) => a.do === "say").map((a) => a.text), saying].filter(Boolean).join(" ");
