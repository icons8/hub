// What the plate says of the steps of the page that were done, and of those that were not. Names of sessions stand as in the
// list, never declined: a phrase carries them after a preposition or on their own.
const DONE = "done", UNKNOWN = "unknown";
export const NAME = "\u0001";   // where a name goes, so that the line can show it as a button

const cap = (s) => (s.startsWith(NAME) ? s : s.charAt(0).toLocaleUpperCase() + s.slice(1));
// a section's title, a button's or a field's caption is not a session's name: there is nothing to press
const args = (step) => ({ name: step.name && !step.plain && !["view", "press", "type", "choose", "fold", "unfold"].includes(step.id) ? NAME + step.name + NAME : step.name || "", text: step.said ?? step.text ?? "" });   // said — the short of a long answer, for the line about it

const AS = { fold: "press", unfold: "press" };   // what did not fold was not pressed
// a finished step, or one that did not happen, as a part of a sentence
const fact = (t, r) => t(r.step.asking ? `web.dive.${r.id}_asking` : r.result === DONE ? `web.dive.${r.id}_done` : `web.dive.${AS[r.id] || r.id}_${r.result === UNKNOWN ? "unknown" : "not"}`, args(r.step));

export function outcome(t, results) {
  const done = results.filter((r) => r.result === DONE), left = results.filter((r) => r.result !== DONE);
  const unknown = left.find((r) => r.result === UNKNOWN);
  if (unknown) return cap(fact(t, unknown));
  if (!done.length) return ["send", "reply"].includes(left[0]?.id) ? cap(fact(t, left[0])) : t("web.dive.nothing");
  if (!left.length) return cap(fact(t, done[done.length - 1]));
  if (results.length > 2) return cap(t("web.dive.count", { n: done.length, all: results.length, what: fact(t, left[0]) }));
  return cap(t("web.dive.two", { done: fact(t, done[0]), left: fact(t, left[0]) }));
}

export function undone(t, r) {
  const cannot = !r.cannot.length ? "" : r.cannot.some((x) => ["send", "reply"].includes(x)) ? t("web.dive.undo_cannot") : r.undone.length ? "" : t("web.dive.nothing");
  const kept = r.kept.length ? t("web.dive.undo_kept") : "";
  return [r.undone.length ? t("web.dive.undo_done") : "", kept, cannot].filter(Boolean).join(". ");
}

// "text ·name· text" → ["text ", { name }, " text"]
export const parts = (line) => line.split(NAME).map((x, i) => (i % 2 ? { name: x } : x)).filter((x) => x !== "");
