// The few phrases the page does by itself, without the model, because they must act at once: stop, turn off, send, take
// back; and "show my errands", which opens their list (a line about it in the model's instruction made it act on words
// said to somebody else). Only when the phrase is the form and nothing else; anything longer is the model's to read. The words of the page's
// language are in the catalogs (web.dive.say_*, forms split by "|"), the English ones work everywhere.
const EN = { stop: "stop|wait|hold on", off: "stop listening|voice off", send: "send|send it|send the message|send the remarks", undo: "undo|take it back",
  no: "cancel|cancel it|no|no no|don't|do not|don't send|do not send|don't send it|do not send it|no don't send it|never mind",
  errands: "errands|my errands|show my errands|show the errands|the list of errands|show the list of errands|open my errands" };

export const plain = (text) => text.toLowerCase().replaceAll("\u0451", "\u0435").replace(/[^\p{L}\p{M}\p{N}\s]/gu, " ").replace(/\s+/g, " ").trim();

export function createPhrases(t) {
  const forms = {};
  for (const [k, en] of Object.entries(EN)) forms[k] = new Set([...en.split("|"), ...t(`web.dive.say_${k}`).split("|")].map(plain).filter(Boolean));
  return {
    // "stop" | "off" | "send" | "undo" | "no" (only while words wait on the plate to leave: main.js) | "errands" | ""
    exact: (text) => Object.keys(forms).find((k) => forms[k].has(plain(text))) || "",
  };
}

// The phrases of a talk a message the model wrote is made of: the one that asked for it, and those said right before it,
// back to the first that has no word of the message in it or went with a message already - what was talked over is said in
// a row. The talk has other phrases in it - a question to the voice itself, "no, never mind", a cough the recognition made
// a word of, what was sent an hour ago - and they went to the session as the owner's own words behind the message, every
// time. A word alone does not tell ("need", "why" are in any talk): the row does. Two words are one when
// they begin alike up to their last two letters (an ending changes with the place of a word in a sentence); where a script
// has no spaces, a pair of characters is a word.
const CJK = /[\u3040-\u30ff\u3400-\u9fff]/;
const wordsOf = (text) => plain(text).split(" ").flatMap((w) => (CJK.test(w) ? [...w].slice(0, -1).map((c, i) => c + w[i + 1]) : w.length >= 4 ? [w] : []));
function alike(a, b) {
  if (CJK.test(a) || CJK.test(b)) return a === b;
  let same = 0;
  while (same < a.length && a[same] === b[same]) same += 1;
  return same >= Math.max(4, Math.min(a.length, b.length) - 2);
}
// phrases - the talk, in its order: [{ no, text, gone - it went with a message already }]; asked - the number of the phrase
// the model answers. → their numbers, in their order
export function madeOf(message, phrases, asked) {
  const mine = wordsOf(message), upto = phrases.findIndex((p) => p.no === asked), got = [asked];
  for (let i = upto - 1; i >= 0; i -= 1) {
    const p = phrases[i];
    if (p.gone || !wordsOf(p.text).some((w) => mine.some((m) => alike(w, m)))) break;
    got.unshift(p.no);
  }
  return got;
}

// the same thing said again: other words, another order, and yet most of `part` is in `whole`. What tells one request from
// another like it - a number, a name (a capital inside a sentence) - must be there, and of a few words the very words
const LIKE = 0.6;
export function again(whole, part) {
  const want = [...new Set(wordsOf(part))], have = wordsOf(whole);
  if (want.length < 3) return !!plain(part) && ` ${plain(whole)} `.includes(` ${plain(part)} `);
  const names = [...part.matchAll(/[\p{L}\p{M}\p{N}]+/gu)].filter((m) => /\p{N}/u.test(m[0]) || (/^\p{Lu}/u.test(m[0]) && !/(^|[.!?\u2026:])[^\p{L}\p{M}\p{N}]*$/u.test(part.slice(0, m.index)))).map((m) => m[0]).join(" ");
  return holds(whole, names) && want.filter((w) => have.some((m) => alike(w, m))).length / want.length >= LIKE;
}
// every word of `part` is in `whole`, the short ones and the numbers too: nothing of it is lost when `whole` takes its place
export function holds(whole, part) {
  const all = (text) => plain(text).split(" ").filter(Boolean).flatMap((w) => (CJK.test(w) && w.length > 1 ? [...w].slice(0, -1).map((c, i) => c + w[i + 1]) : [w]));
  const have = all(whole), long = (w) => w.length >= 4 && !/\p{N}/u.test(w);
  return all(part).every((w) => have.some((m) => m === w || (long(w) && long(m) && alike(w, m))));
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
