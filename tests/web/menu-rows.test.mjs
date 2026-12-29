// How a menu knows its items (static/js/menurows.js): by what they say, so a node is never handed over to a neighbour.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const messages = JSON.parse(readFileSync(new URL("../../i18n/en.json", import.meta.url)));
Object.assign(globalThis, { addEventListener() {}, document: { documentElement: { classList: [] }, getElementById: () => null }, localStorage: { getItem: () => null },
  fetch: async () => ({ ok: true, json: async () => ({ lang: "en", fallback: {}, messages }) }) });
const { idsOf } = await import("../../modules/web/static/js/menurows.js");
const act = (label, more = {}) => ({ label, onClick() {}, ...more });

test("an item keeps its name when others come, go or change, and its own tick or action is not in the name", () => {
  const [, tools] = idsOf([act("Files"), act("Tools")]);
  assert.equal(idsOf([act("Stop"), act("Files"), { sep: true }, act("Tools", { checked: true })])[3], tools);
  assert.ok(!idsOf([act("Files"), act("Sleep")]).includes(tools));
});

test("items that say the same are told apart by their hints; without them, one gone — none is taken for the rest", () => {
  const two = [act("Opus", { note: "5.6" }), act("Opus", { note: "5.5" })], ids = idsOf(two);
  assert.notEqual(ids[0], ids[1]);
  const twins = idsOf([act("Copy"), act("Copy")]), one = idsOf([act("Copy")]);
  assert.equal(new Set(twins).size, 2);
  assert.ok(!twins.includes(one[0]));
});

test("a level of one model is not the same level of another", () => {
  assert.notEqual(idsOf([act("high")], "opus")[0], idsOf([act("high")], "sonnet")[0]);
});
