// The few phrases the page does by itself, without the model, because they must act at once: stop, turn off, send, take
// back. Only when the phrase is the form and nothing else; anything longer is the model's to read. The words of the page's
// language are in the catalogs (web.dive.say_*, forms split by "|"), the English ones work everywhere.
const EN = { stop: "stop|wait|hold on", off: "stop listening|voice off", send: "send|send it|send the message|send the remarks", undo: "undo|take it back" };

export const plain = (text) => text.toLowerCase().replaceAll("\u0451", "\u0435").replace(/[^\p{L}\p{M}\p{N}\s]/gu, " ").replace(/\s+/g, " ").trim();

export function createPhrases(t) {
  const forms = {};
  for (const [k, en] of Object.entries(EN)) forms[k] = new Set([...en.split("|"), ...t(`web.dive.say_${k}`).split("|")].map(plain).filter(Boolean));
  return {
    // "stop" | "off" | "send" | "undo" | ""
    exact: (text) => Object.keys(forms).find((k) => forms[k].has(plain(text))) || "",
    // the live words end with a stop said alone: "…  stop"
    stops: (text) => forms.stop.has(plain(text)),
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
