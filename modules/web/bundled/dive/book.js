// What became of each phrase that was heard. It keeps two promises: no phrase ends in silence — when the plate says nothing
// about it for a moment, `silent` says so for the page — and the hub's log has a line for each: how long it was, how it
// ended and by which rule. Never a word of it, no name and no sound: numbers and the codes below (modules/web/diveweb.py
// writes no others). No DOM here.
const SOON = 1200;     // ms the plate may say nothing about a phrase whose text has come

// log(line) — to the hub's log; quiet() — the plate says only that it listens; silent(entry) — says something instead
export function createBook({ log = () => {}, began = () => {}, closed = () => {}, quiet, silent, clock = () => Date.now() }) {
  // ended — when the last sound stopped; shown — when the plate first said something after it; sounds — in a row, with no text
  let n = 0, ended = 0, shown = 0, sounds = 0, open = [];
  function close(e, how, rule = "") {
    if (!e || e.how) return;
    e.how = how; open = open.filter((x) => x !== e); closed(e, how);
    log({ k: "phrase", n: e.n, len: e.len, wait: e.wait, ms: Math.max(0, (e.at || clock()) - e.from), first: e.first, pieces: e.pieces, pause: e.pause, alike: e.alike, kind: e.kind, act: e.act ? Math.max(0, e.act - e.from) : 0, how, rule: rule || e.rule || "" });
  }
  function look(e) {
    if (e.how) return;
    if (quiet(e)) { e.rule = "nothing_shown"; silent(e); return close(e, "unheard"); }
    e.timer = setTimeout(() => look(e), SOON);   // it is being worked on; its end may still be a silent one
  }
  return {
    close,
    get open() { return [...open]; },
    // still — ms since the last sound itself: the end of it is known only after a silence
    sound(on, still = 0) { if (!on) { ended = clock() - Math.round(still); shown = 0; } },
    seen() { if (ended && !shown) shown = clock(); },
    // the text of a phrase has come → its entry; pieces — in how many parts it was said, pause — the longest
    // between them, alike — the live words were the same (null: there were none)
    text(text, rule = "", { pieces = 1, pause = 0, alike = null } = {}) {
      const from = ended && clock() - ended < 30_000 ? ended : clock(), e = { n: ++n, len: text.length, wait: clock() - from, from, first: shown > from ? shown - from : 0, pieces, pause, alike, kind: "", act: 0, came: clock(), text, rule, how: "" };
      ended = 0; sounds = 0; open.push(e); began(e);
      setTimeout(() => look(e), SOON);
      return e;
    },
    // a sound like speech came to no text → how many in a row
    nothing(ms) { log({ k: "sound", len: 0, wait: ms, how: "no_text", ms }); return ++sounds; },
    all(how) { for (const e of [...open]) close(e, how); sounds = 0; ended = 0; },
    turned(on, why = "") { if (!on) this.all("off"); else n = 0; log({ k: on ? "on" : "off", how: why }); },
  };
}
