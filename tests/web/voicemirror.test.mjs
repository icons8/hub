// Where the words of a dictation stand after an edit of the text around them (voicemirror.js moved), and that the late answer of a
// recording without a draft does not end the draft of another one (voicedraft.js).
import test from "node:test";
import assert from "node:assert/strict";

globalThis.document = { addEventListener() {}, createElement: () => ({}) };
globalThis.window = { addEventListener() {} };
const src = (await import("node:fs")).readFileSync(new URL("../../modules/web/static/js/voicemirror.js", import.meta.url), "utf8");
const moved = new Function(`${src.slice(src.indexOf("export function moved"), src.indexOf("function view(field)")).replace("export ", "")}; return moved;`)();

test("typed before the words, they move; typed after them, they stay", () => {
  assert.equal(moved(3, "foo bar", "so foo bar", 3), 6);
  assert.equal(moved(3, "foo bar", "foo bar!", 8), 3);
});
test("typed right at them, it stands before them, also when it begins as the text after does", () => {
  assert.equal(moved(3, "foo bar", "foo b bar", 5), 5);
});
test("deleted before them, they move back; deleted over them, they stand where it was", () => {
  assert.equal(moved(6, "one two", "o two", 1), 4);
  assert.equal(moved(3, "foo bar", "fr", 1), 1);
});
test("an edit made by code, with the caret elsewhere", () => {
  assert.equal(moved(9, "Look here", "Look at here", null), 12);
  assert.equal(moved(4, "Look here", "Look here [Image #1]", null), 4);
});
test("a recording without a draft ends none", () => {
  const d = new URL("../../modules/web/static/js/voicedraft.js", import.meta.url);
  return import("node:fs").then(({ readFileSync }) => {
    const s = readFileSync(d, "utf8"), end = s.slice(s.indexOf("export function draftEnd"), s.indexOf("export function draftDrop")).replace("export ", "");
    const run = new Function("now", "draftDrop", `${end}; return draftEnd;`);
    let ended = 0;
    const drop = () => { ended += 1; };
    run({ id: "a" }, drop)(undefined);
    run(null, drop)(undefined);
    run({ id: "a" }, drop)("b");
    assert.equal(ended, 0);
    run({ id: "a" }, drop)("a");
    assert.equal(ended, 1);
  });
});
