// The words of the voice strip (modules/web/bundled/dive/words.js): after a stop the line says what was done and what was not.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { outcome, parts, undone } from "../../modules/web/bundled/dive/words.js";

const EN = JSON.parse(readFileSync(new URL("../../i18n/en.json", import.meta.url), "utf8"));
const text = EN.messages || EN;
const t = (key, p = {}) => { assert.ok(text[key], `no phrase ${key}`); return text[key].replace(/\{(\w+)\}/g, (_, k) => p[k] ?? ""); };
const plain = (s) => parts(s).map((x) => x.name || x).join("");
const step = (id, over = {}) => ({ id, name: "billing", text: "tiles", ...over });
const row = (id, result, over) => ({ id, result, step: step(id, over) });

test("two steps: the done one, then the one that did not happen", () => {
  assert.equal(plain(outcome(t, [row("open", "done"), row("write", "not")])), "Opened billing, the text is not in the field");
});
test("more than two: the count and the first not done", () => {
  const r = [row("open", "done"), row("find", "done"), row("write", "not"), row("scroll", "not")];
  assert.equal(plain(outcome(t, r)), "Done 2 of 4, the text is not in the field");
});
test("nothing done is said so", () => assert.equal(outcome(t, [row("open", "not"), row("write", "not")]), "Nothing has changed"));
test("an unknown step comes before everything", () => {
  assert.match(plain(outcome(t, [row("open", "done"), row("write", "unknown")])), /^I can't tell/);
});
test("every kind of step has all its words", () => {
  for (const id of ["open", "view", "back", "find", "scroll", "write"])
    for (const end of ["done", "not", "unknown"]) assert.ok(text[`web.dive.${id}_${end}`], `${id}_${end}`);
});
test("undo names what cannot come back", () => {
  assert.equal(undone(t, { undone: ["open"], kept: [], cannot: ["send"] }), "Everything is back. The sent message can't be recalled");
});
test("a name in the line is a part of its own", () => {
  assert.deepEqual(parts(outcome(t, [row("open", "done")])), ["Opened ", { name: "billing" }]);
});
