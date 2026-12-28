// What the plate says: its sign and its line, or one word where there is no line, from the runner's state. Names of sessions
// stand as in the list, never declined: a phrase carries them after a preposition or on their own.
const DONE = "done", UNKNOWN = "unknown";
export const NAME = "\u0001";   // where a name goes, so that the line can show it as a button

const cap = (s) => (s.startsWith(NAME) ? s : s.charAt(0).toLocaleUpperCase() + s.slice(1));
// a section's title, a button's or a field's caption is not a session's name: there is nothing to press
const args = (step) => ({ name: step.name && !["view", "press", "type"].includes(step.id) ? NAME + step.name + NAME : step.name || "", text: step.text || "" });

// a finished step, or one that did not happen, as a part of a sentence
const fact = (t, r) => t(r.step.asking ? `web.dive.${r.id}_asking` : `web.dive.${r.id}_${r.result === DONE ? "done" : r.result === UNKNOWN ? "unknown" : "not"}`, args(r.step));

export function outcome(t, results) {
  const done = results.filter((r) => r.result === DONE), left = results.filter((r) => r.result !== DONE);
  const unknown = left.find((r) => r.result === UNKNOWN);
  if (unknown) return cap(fact(t, unknown));
  if (!done.length) return ["send", "pass", "pass_hub"].includes(left[0]?.id) ? cap(fact(t, left[0])) : t("web.dive.nothing");
  if (!left.length) return cap(fact(t, done[done.length - 1]));
  if (results.length > 2) return cap(t("web.dive.count", { n: done.length, all: results.length, what: fact(t, left[0]) }));
  return cap(t("web.dive.two", { done: fact(t, done[0]), left: fact(t, left[0]) }));
}

export function undone(t, r) {
  const cannot = !r.cannot.length ? "" : r.cannot.includes("send") ? t("web.dive.undo_cannot") : r.undone.length ? "" : t("web.dive.nothing");
  const kept = r.kept.length ? t("web.dive.undo_kept") : "";
  return [r.undone.length ? t("web.dive.undo_done") : "", kept, cannot].filter(Boolean).join(". ");
}

// the runner's state → { mode, word, sign, line, more, act }: act — the hub is acting, any press on the plate is a stop
export function said(t, st, { first = false, touch = false } = {}) {
  const how = () => t(touch ? "web.dive.how_touch" : "web.dive.how");
  if (st.mode === "acting" && st.step.asking) {
    return { mode: "checking", word: t("web.dive.checking"), sign: "none", line: cap(t(`web.dive.${st.step.id}_asking`, args(st.step))), more: t("web.dive.too_late"), act: true };
  }
  if (st.mode === "acting") {
    const line = cap(t(`web.dive.${st.step.id}_doing`, args(st.step)));
    const ring = st.step.send || st.step.ring;
    return { mode: ring ? "sending" : "acting", word: t(ring ? "web.dive.sending" : "web.dive.acting"),
      sign: ring ? "ring" : "stop", line, more: ring ? t("web.dive.can_stop") : first ? how() : "", act: true, ...st.step.aside?.() };
  }
  if (st.mode === "frozen") return { mode: "waiting", word: t("web.dive.waiting"), sign: "stop", line: t("web.dive.go_on_later"), more: "", act: true };
  if (st.mode === "stopped") {
    const line = st.why === "changed" ? t("web.dive.page_changed") : outcome(t, st.results), own = st.why === "asked" || st.why === "send";
    // stopped by the person: the word, then what was done and what was not; a plan that broke off by itself says only the latter
    return { mode: "stopped", word: t("web.dive.stopped"), sign: "wave", stay: true, line: own ? t("web.dive.stopped") : line, more: own ? line : "" };
  }
  // a step may tell its own end (told): "Snapped, 2 in all"
  if (st.mode === "done") return { mode: "answer", word: t("web.dive.answer"), sign: "wave", line: outcome(t, st.results), more: "", ...st.results.at(-1)?.step.told?.() };
  return null;   // nothing of the runner to say
}

// "Which one: billing or mail?" — each name is a press, the word for "or" is of the page's language
export function which(t, names, lang = globalThis.document?.documentElement.lang) {
  const all = names.map((n) => NAME + n + NAME);
  let list = all.join(", ");
  try { list = new Intl.ListFormat(lang || "en", { type: "disjunction" }).format(all); } catch {}
  return t("web.dive.which", { names: list });
}
// what was heard is shown only here: it was not understood
export const unheard = (t, text) => ({ line: t("web.dive.unheard", { text }), more: t("web.dive.unheard_more"), how: "unheard" });

// "text ·name· text" → ["text ", { name }, " text"]
export const parts = (line) => line.split(NAME).map((x, i) => (i % 2 ? { name: x } : x)).filter((x) => x !== "");
