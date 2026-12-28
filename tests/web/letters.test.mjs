// A thread with another hub in a session's feed: that hub's words are not an answer to a letter that had not gone by then.
import test from "node:test";
import assert from "node:assert/strict";
import { joinLetters, letterOf } from "../../modules/web/static/js/letters.js";

const letter = (id, ts, contact = "north") => ({ kind: "bus", id, ts, contact, text: "Are the tiles ready?" });
const word = (id, ts, contact = "north") => ({ kind: "in", id, ts, hubbus: { contact, body: "They are" } });
const drawn = (list, letters) => joinLetters(list, letters).map((x) => (x._req ? `${x._req.id}+${x.id}` : x.id));

test("the answer joins the letter that went", () => {
  assert.deepEqual(drawn([letter("m1", 10), word("m2", 20)], {}), ["m1+m2"]);
  assert.deepEqual(drawn([letter("m1", 10), word("m2", 20)], undefined), ["m1+m2"]);   // a server from before `letters`
});

test("words that came before the letter went, or for one that never went, stand apart", () => {
  const list = [letter("m1", 10), word("m2", 20)];
  for (const state of ["unsent", "failed", "lost"]) assert.deepEqual(drawn(list, { m1: { state } }), ["m1", "m2"], state);
  assert.deepEqual(drawn(list, { m1: { state: "sent", at: 30 } }), ["m1", "m2"]);
  assert.deepEqual(drawn([...list, word("m3", 40)], { m1: { state: "sent", at: 30 } }), ["m2", "m1+m3"]);
});

test("words written before the letter went and passed on after it stand apart", () => {
  const late = word("m2", 40);
  late.hubbus.at = 20;
  assert.deepEqual(drawn([letter("m1", 10), late], { m1: { state: "sent", at: 30 } }), ["m1", "m2"]);
});

test("the answer goes past an unsent letter to the one before it", () => {
  const list = [letter("m1", 10), letter("m2", 15), word("m3", 20)];
  assert.deepEqual(drawn(list, { m2: { state: "unsent" } }), ["m2", "m1+m3"]);
  assert.deepEqual(drawn([letter("m1", 10, "south"), word("m3", 20)], {}), ["m1", "m3"]);
});

test("a letter the snapshot does not name went when its row says", () => {
  assert.deepEqual(letterOf({ id: "m1" }, {}), { state: "sent" });
});
