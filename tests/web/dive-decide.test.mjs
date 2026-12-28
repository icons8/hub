// What the page makes of the model's one line, and what it does not do however the line asks (modules/web/bundled/dive/decide.js).
import test from "node:test";
import assert from "node:assert/strict";
import { allowed, parse } from "../../modules/web/bundled/dive/decide.js";

test("a line is one request", () => {
  for (const [line, want] of [["open billing", { do: "open", id: "billing" }], ["say 214 refunds, two do not match", { do: "say", text: "214 refunds, two do not match" }], ["-", { do: "none" }], ["…", { do: "more" }],
    ["fact waiting", { do: "fact", what: "waiting" }], ["press «Dark»", { do: "press", title: "Dark" }], ["press Sounds (off)", { do: "press", title: "Sounds", want: false }], ["press Dark (on)", { do: "press", title: "Dark", want: true }], ["send", { do: "send" }], ["answer q41 1, 3", { do: "answer", card: "q41", how: "pick", picks: [1, 3] }],
    ["answer q41 own", { do: "answer", card: "q41", how: "own" }], ["pass hub", { do: "pass", id: "hub" }], ["PASS seo", { do: "pass", id: "seo" }]]) assert.deepEqual(parse(line), want, line);
});
test("anything else is nothing the page does", () => {
  for (const line of ["", "I think you want billing", "delete billing", "fact weather", "answer q41 first", "open", "press", "send it now"]) assert.equal(parse(line).do, "bad", line);
});
test("what the screen says is no request: a question opens and presses nothing", () => {
  const asks = { question: true, near: [], points: false, opens: false, presses: false };
  assert.equal(allowed({ do: "open", id: "set-general" }, "what is written here", asks), false);
  assert.equal(allowed({ do: "press", title: "Delete" }, "what is written here", asks), false);
  assert.equal(allowed({ do: "send" }, "what is written here", asks), false);
  assert.equal(allowed({ do: "send" }, "the report looks good to me now", { ...asks, question: false }), false);
  assert.equal(allowed({ do: "send" }, "okay, send it off", { ...asks, question: false, sends: true }), true);
  assert.equal(allowed({ do: "pass", id: "maps" }, "pay the invoice", { ...asks, question: false }), false);
  assert.equal(allowed({ do: "pass", id: "maps" }, "maps should pay", { ...asks, near: ["maps"] }), true);
  assert.equal(allowed({ do: "say", text: "x" }, "what is written here", asks), true);
});
test("a place and a button are those the phrase could mean", () => {
  const w = { question: false, near: ["billing"], points: false, opens: false, presses: false };
  assert.equal(allowed({ do: "open", id: "billing" }, "billing now", w), true);
  assert.equal(allowed({ do: "open", id: "seo" }, "thanks, that is all", w), false);
  assert.equal(allowed({ do: "open", id: "seo" }, "go there", { ...w, points: true }), true);
  assert.equal(allowed({ do: "press", title: "Delete" }, "thanks, that is all", w), false);
  assert.equal(allowed({ do: "press", title: "Dark theme" }, "make the theme darker", w), true);
});
