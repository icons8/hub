// Whose rows stand under whom (js/nested.js) is asked once per executor, however many rows ask.
import test from "node:test";
import assert from "node:assert/strict";
import { nestedBy } from "../../modules/web/static/js/nested.js";

test("each executor's parent is read once for the whole list, the order stays", () => {
  let asked = 0;
  const { kidsOf, kidsOfAll } = nestedBy((f) => { asked++; return f.up; });
  const forks = Array.from({ length: 200 }, (_, i) => ({ name: `e${i}`, up: `s${i % 50}` }));
  for (let i = 0; i < 50; i++) assert.deepEqual(kidsOf({ name: `s${i}` }, forks).map((f) => f.name), [0, 1, 2, 3].map((k) => `e${i + 50 * k}`));
  assert.deepEqual(kidsOf({ name: "nobody" }, forks), []);
  assert.deepEqual(kidsOfAll([{ name: "s2" }, { name: "s1" }], forks).slice(0, 3).map((f) => f.name), ["e1", "e2", "e51"]);
  assert.equal(asked, forks.length);
});

test("a new list is read anew: the parents of the next snapshot are its own", () => {
  const { kidsOf } = nestedBy((f) => f.up), one = { name: "e", up: "a" };
  assert.equal(kidsOf({ name: "a" }, [one]).length, 1);
  assert.deepEqual(kidsOf({ name: "a" }, [{ ...one, up: "b" }]), []);
});
