// What the model answers (modules/voice/decide.txt) → the things to do, in order. Its answer comes a piece at a time: a line
// is done when it has ended, and what it tells the person is shown as it grows. Nothing here weighs the answer against the
// phrase: the model decides. No DOM here.

const BARE = new Set(["back", "close", "enter", "send", "undo", "off", "ok", "note", "look"]);
const WORDS = { say: "text", open: "id", press: "title", switch: "title", fold: "title", unfold: "title", choose: "list", type: "field", menu: "id", act: "what", find: "words", scroll: "to", pass: "id", add: "errand", answer: "card", read: "path" };
const VERBS = [...BARE, ...Object.keys(WORDS)];
const HANDS = /^(?:(list|panel)\s+)?(down|up|top|end)(?:\s+(?:a\s+)?(little|bit))?[.!]*$/i;
const unquoted = (s) => s.replace(/^[\u00ab"\u201c](.*)[\u00bb"\u201d]$/s, "$1");

// "Sound | the text": a name and what goes with it; null - there is no "|"
const two = (arg) => { const at = arg.indexOf("|"); return at < 1 ? null : [unquoted(arg.slice(0, at).trim()), unquoted(arg.slice(at + 1).trim())]; };
// a caption copied from the screen with the state it stands in: the state is not a part of it, and not what is wanted
const bare = (arg) => unquoted(arg.replace(/\s*\((?:on|off|folded|unfolded)\)\s*$/i, "")) || arg;
// the lines that touch the page itself (deeds.js, travel.js)
const ON_PAGE = {
  press: (arg) => ({ do: "press", title: bare(arg), want: null }),
  switch(arg) { const [name, state = ""] = two(arg) || []; return /^(on|off)$/i.test(state) ? { do: "press", title: bare(name), want: state.toLowerCase() === "on" } : null; },
  fold: (arg) => ({ do: "fold", title: bare(arg), open: false }), unfold: (arg) => ({ do: "fold", title: bare(arg), open: true }),
  choose: (arg) => { const [list, option] = two(arg) || []; return option ? { do: "choose", list, option } : null; },
  type: (arg) => { const got = two(arg); return got && { do: "type", field: got[0], text: got[1] }; },
  act: (arg) => { const [what, ...whom] = arg.replace(/[.!]+$/, "").split(/\s+/); return { do: "act", what: what.toLowerCase(), whom: whom.join(" ") }; },
  menu: (arg) => ({ do: "menu", id: unquoted(arg) }),
  scroll(arg) {
    const way = HANDS.exec(arg), to = /^(?:list\s+|panel\s+)?to\s+(.+)$/i.exec(arg)?.[1];
    if (way) return { do: "scroll", pane: (way[1] || "page").toLowerCase(), to: way[2].toLowerCase(), little: !!way[3] };
    return to ? { do: "scroll", at: { "the question": "question", "the last answer": "answer", "my last message": "mine" }[to.toLowerCase().replace(/[.!]$/, "")] || unquoted(to) } : null;
  },
};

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
  if (ON_PAGE[kind]) return ON_PAGE[kind](arg);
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
