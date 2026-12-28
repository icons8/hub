// The phrases the page understands by itself, before any model: stop, turn off, send, take back, go on, yes, no. The words
// of the page's language are in the catalogs (web.dive.say_*, forms split by "|"), the English ones work everywhere.
import { breaks } from "./join.js";
import { plain } from "./sounds.js";

const EN = { stop: "stop|wait|hold on", off: "stop listening|voice off", send: "send|send it|send the message|send the remarks",
  undo: "undo|take it back", resume: "go on|finish it", yes: "yes|yeah", no: "no" };
const EN_OPEN = "for|or|and|the|of|because|if|but";   // a request that ends with these breaks off, a question may; the page's own words: say_unfinished

export { plain };
// the last n words off a text as it was written: the same words plain() counts
export const without = (text, n) => text.replace(new RegExp(`(?:[^\\p{L}\\p{M}\\p{N}]*[\\p{L}\\p{M}\\p{N}]+){${n}}[^\\p{L}\\p{M}\\p{N}]*$`, "u"), "");

// the last n words of a text as they were written, with what stands between them ("shop-site" is two)
export const ending = (text, n) => text.match(new RegExp(`(?:[\\p{L}\\p{M}\\p{N}]+[^\\p{L}\\p{M}\\p{N}]*){${n}}$`, "u"))?.[0].replace(/[\s.!?,;]+$/u, "") || "";

export function createPhrases(t) {
  const forms = {};
  for (const [k, en] of Object.entries(EN)) forms[k] = new Set([...en.split("|"), ...t(`web.dive.say_${k}`).split("|")].map(plain).filter(Boolean));
  const open = `${EN_OPEN}|${t("web.dive.say_unfinished")}`.split("|").map(plain).filter(Boolean);
  const cut = (kind, text) => whole(kind, text) || [...forms[kind]].some((f) => new RegExp(`^${f}\\s*[.,!?\u0964\u060c\u3001\u3002\uff01\uff1f]`, "u").test(text.trim().toLowerCase().replaceAll("\u0451", "\u0435")));
  const whole = (kind, text) => forms[kind].has(plain(text));
  const heads = (kind, text) => { const p = plain(text) + " "; return [...forms[kind]].some((f) => p.startsWith(f + " ")); };
  return {
    // a stop is the word alone, or the word at the start and a break after it: "stop the session" is a request about a session
    stops: (text) => cut("stop", text),
    // "no" the same way: "no new cards" goes on with the words before it, "no, open maps" does not
    denies: (text) => cut("no", text) || whole("undo", text),
    // the beginning of one of the forms: "go" of "go on"
    leads: (text) => { const p = plain(text); return !!p && Object.values(forms).some((all) => [...all].some((f) => f.startsWith(p))); },
    // the kind of a finished phrase that is one of the forms and nothing else, or ""
    kind: (text) => Object.keys(forms).find((k) => k !== "stop" && whole(k, text)) || "",
    // the first words of a form that takes back ("bring" of "bring it all back"): alone they may be a request of their own, so
    // by the live words nothing is done before the next one comes
    undoing: (text) => { const p = plain(text); return !!p && [...forms.undo].some((f) => f.startsWith(p + " ")); },
    // it breaks off in the middle: "open the card for"
    broken: (text) => !/[?!\uff1f]\s*$/u.test(text) && breaks(plain(text), open),
    refuses: (text) => heads("no", text),
    begins: (text) => heads("stop", text),
    // the word for sending glued to the end of dictated words: how many words it takes there, 0 — none
    glued: (text) => { const p = plain(text); return Math.max(0, ...[...forms.send].filter((f) => p !== f && p.endsWith(" " + f)).map((f) => f.split(" ").length)); },
  };
}

// the person's own words from where the model says they begin: found once, else null. The model may have read the live words, and
// the finished text has other capitals and commas: then by the words themselves
export function tail(text, anchor) {
  const at = text.indexOf(anchor);
  if (at >= 0) return text.indexOf(anchor, at + 1) >= 0 ? null : text.slice(at).trim();
  const all = [...text.matchAll(/[\p{L}\p{M}\p{N}]+/gu)], want = plain(anchor).split(" ").filter(Boolean);
  const hits = want.length ? all.filter((_, i) => want.every((w, k) => all[i + k] && plain(all[i + k][0]) === w)) : [];
  return hits.length === 1 ? text.slice(hits[0].index).trim() : null;
}
