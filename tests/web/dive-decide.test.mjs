// The model's answer → the things to do (modules/web/bundled/dive/decide.js). It answers in lines, a piece at a time: a line
// is done when it has ended, what it tells the person is shown as it grows, and nothing weighs its answer against the phrase.
import test from "node:test";
import assert from "node:assert/strict";
import { parse, told } from "../../modules/web/bundled/dive/decide.js";

const acts = (text) => parse(text).acts;

test("each line is one thing, in the order they were written", () => {
  assert.deepEqual(acts("open maps\npass maps | build the tiles anew\nsay Done."), [{ do: "open", id: "maps" },
    { do: "pass", id: "maps", words: "build the tiles anew" }, { do: "say", text: "Done." }]);
});
test("the words of every line", () => {
  assert.deepEqual(acts("back\nsend\nundo\noff\nok\nnote\n-\n...\n\u2026"), ["back", "send", "undo", "off", "ok", "note", "none", "more", "more"].map((x) => ({ do: x })));
  assert.deepEqual(acts("press Sounds (off)\npress \u00abBrief\u00bb\nfind price list\nscroll down\npass billing"), [{ do: "press", title: "Sounds", want: null },
    { do: "press", title: "Brief", want: null }, { do: "find", words: "price list" }, { do: "scroll", pane: "page", to: "down", little: false }, { do: "pass", id: "billing", words: "" }]);
  assert.deepEqual(acts("Open billing\nPASS hub | a | b"), [{ do: "open", id: "billing" }, { do: "pass", id: "hub", words: "a | b" }]);
});
test("what a hand does on the page", () => {
  assert.deepEqual(acts("close\nenter\nlook"), [{ do: "close" }, { do: "enter" }, { do: "look" }]);
  assert.deepEqual(acts("switch Sounds | off\nswitch Sounds (off) | ON\nswitch Sounds"), [{ do: "press", title: "Sounds", want: false }, { do: "press", title: "Sounds", want: true }]);
  assert.deepEqual(acts("fold Team (unfolded)\nunfold \u00abMore\u00bb"), [{ do: "fold", title: "Team", open: false }, { do: "fold", title: "More", open: true }]);
  assert.deepEqual(acts("choose Time zone | Europe/Paris\nchoose Time zone\ntype Search | a | b\ntype Search |\ntype Search"), [{ do: "choose", list: "Time zone", option: "Europe/Paris" },
    { do: "type", field: "Search", text: "a | b" }, { do: "type", field: "Search", text: "" }]);
  assert.deepEqual(acts("act interrupt maps\nact dismiss q12.\nact away"), [{ do: "act", what: "interrupt", whom: "maps" }, { do: "act", what: "dismiss", whom: "q12" }, { do: "act", what: "away", whom: "" }]);
  assert.deepEqual(acts("menu maps\nmenu group Team"), [{ do: "menu", id: "maps" }, { do: "menu", id: "group Team" }]);
  assert.deepEqual(acts("scroll down a little\nscroll list up\nscroll panel end.\nscroll to the last answer\nscroll to the question\nscroll to Old tiles"), [{ do: "scroll", pane: "page", to: "down", little: true },
    { do: "scroll", pane: "list", to: "up", little: false }, { do: "scroll", pane: "panel", to: "end", little: false }, { do: "scroll", at: "answer" }, { do: "scroll", at: "question" }, { do: "scroll", at: "Old tiles" }]);
});
test("more words about an errand are a pass to whoever has it, named by the errand", () => {
  assert.deepEqual(acts("add e12\nadd e7 | the costs too"), [{ do: "pass", errand: "e12", words: "" }, { do: "pass", errand: "e7", words: "the costs too" }]);
});
test("an answer to a card names its options or says that the words are their own", () => {
  const pick = (...n) => ({ own: false, picks: n }), own = { own: true, picks: [] };
  assert.deepEqual(acts("answer q7 2\nanswer q7 1, 3\nanswer billing own"), [{ do: "answer", card: "q7", parts: [pick(2)] },
    { do: "answer", card: "q7", parts: [pick(1, 3)] }, { do: "answer", card: "billing", parts: [own] }]);
  // a card of several questions: an answer to each
  assert.deepEqual(acts("answer q7 2 ; 1,3 ; own"), [{ do: "answer", card: "q7", parts: [pick(2), pick(1, 3), own] }]);
  // no option named: nothing is given, the page opens the card for their press
  assert.deepEqual(acts("answer q7 the good one\nanswer q7"), [{ do: "answer", card: "q7", parts: [pick()] }, { do: "answer", card: "q7", parts: [pick()] }]);
});
test("what it writes without a word for it is said to the person", () => {
  assert.deepEqual(acts("Maps has finished."), [{ do: "say", text: "Maps has finished." }]);
  assert.deepEqual(acts("say: so it is\nscroll sideways"), [{ do: "say", text: "so it is" }]);   // a line that names nothing to do is left out
  assert.deepEqual(acts("read docs/plan.md\nread \u201c/home/x/maps/My notes.txt\u201d"), [{ do: "read", path: "docs/plan.md" }, { do: "read", path: "/home/x/maps/My notes.txt" }]);
  // the file of a session named before it: its folder is looked in first
  assert.deepEqual(acts("read billing | README.md\nread maps|\u201cdocs/My plan.md\u201d\nread billing |"), [{ do: "read", id: "billing", path: "README.md" }, { do: "read", id: "maps", path: "docs/My plan.md" }]);
  assert.deepEqual(acts("ok.\nBack."), [{ do: "ok" }, { do: "back" }]);   // a full stop after the word: the plate showed "ok." as an answer
  assert.deepEqual(acts("```\nopen maps\n```"), [{ do: "open", id: "maps" }]);
});
test("a line still coming is not done, and what it tells is shown so far", () => {
  assert.deepEqual(parse("say Maps has fin", false), { acts: [], saying: "Maps has fin" });
  assert.deepEqual(parse("open ma", false), { acts: [], saying: "" });   // "open ma" may still become "open maps"
  assert.deepEqual(parse("pa", false), { acts: [], saying: "" });
  assert.deepEqual(parse("open maps\nsay It is op", false), { acts: [{ do: "open", id: "maps" }], saying: "It is op" });
  assert.deepEqual(parse("Maps has finished the", false), { acts: [], saying: "Maps has finished the" });
  assert.deepEqual(parse("open maps", true), { acts: [{ do: "open", id: "maps" }], saying: "" });
});
test("all it tells is one text", () => {
  const got = parse("say One.\nopen maps\nsay Two.\nsay Thr", false);
  assert.equal(told(got.acts, got.saying), "One. Two. Thr");
  assert.equal(told(acts("open maps")), "");
});
