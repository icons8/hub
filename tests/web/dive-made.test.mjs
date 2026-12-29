// The phrases of a talk that a message written by the voice's model is made of (phrases.js madeOf): they go with the message
// as the owner's own words, so only they must.
import assert from "node:assert/strict";
import { test } from "node:test";
import { madeOf } from "../../modules/web/bundled/dive/phrases.js";

const talk = (...texts) => texts.map((text, i) => ({ no: i + 1, text }));

test("a question to the voice itself, a \"never mind\" and what went before are no words behind the message", () => {
  // every message to a session brought all the phrases of the talk along as the owner's own words, nine of them by the evening
  const said = talk("Tell maps that the release needs the address book.", "What prompt are you given at the start?", "No no, never mind.",
    "Do you have the whole address book, to know whom I mean when I speak of people?", "Ask maps to make that better.");
  said[0].gone = true;   // it went with a message of its own
  const message = "Make the voice better: it needs the address book, to know which people the owner means.";
  assert.deepEqual(madeOf(message, said, 5), [4, 5]);
  // a word alone does not tell: "need" is in the message, and "no need" was said to the voice. The row before the asking does
  assert.deepEqual(madeOf("We need a banner.", talk("No no, no need.", "And why?", "Tell design we need a banner."), 3), [3]);
});

test("the phrase that asked for the message is its words whatever it says, with what was talked over right before it", () => {
  assert.deepEqual(madeOf("Rebuild the tiles of the north.", talk("Is it late?", "Are the northern tiles old?", "And the tiles of the south?", "All right, let them."), 4), [2, 3, 4]);
  // endings change with the place of a word in a sentence
  const el = (...codes) => String.fromCharCode(...codes);
  const maps = el(0x3c7, 0x3ac, 0x3c1, 0x3c4, 0x3b5, 0x3c2), map = el(0x3c7, 0x3ac, 0x3c1, 0x3c4, 0x3b7);   // "maps", "map"
  assert.deepEqual(madeOf(`${map} ok`, talk("and what else", `${maps} now`, "go"), 3), [2, 3]);
  // what went with a message already is not said again, to the same session either
  const sent = talk("Count the tiles of the north.", "And rebuild the tiles.");
  sent[0].gone = true;
  assert.deepEqual(madeOf("Rebuild the tiles of the north.", sent, 2), [2]);
});

test("a script without spaces is compared by its pairs of characters", () => {
  const zh = (...codes) => String.fromCharCode(...codes);
  const rebuild = zh(0x91cd, 0x5efa), south = zh(0x5357, 0x90e8), hello = zh(0x4f60, 0x597d);
  assert.deepEqual(madeOf(rebuild + south, talk(south + rebuild, hello, hello + hello), 3), [3]);
  assert.deepEqual(madeOf(rebuild + south, talk(hello, south + rebuild, south), 3), [2, 3]);
});
