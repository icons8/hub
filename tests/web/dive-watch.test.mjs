// The window follows the talk (watch.js): words that went to a session open it, its answer is shown when it comes, and
// nothing is taken from under the person's hands.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createWatch } from "../../modules/web/bundled/dive/watch.js";

// a hub of two sessions, the screen at one of them; what the window did is written down
function hub(at = "maps") {
  const h = { now: 1000, at, typing: false, engaged: false, did: [], told: [], messages: {}, sent: 0, seq: 100,
    sessions: [{ name: "maps", state: "idle", status: "idle", owner_reply: 5, reply_head: "old" }, { name: "billing", state: "idle", status: "idle", owner_reply: 7 }] };
  h.s = (name) => h.sessions.find((s) => s.name === name);
  h.watch = createWatch({ sessions: () => h.sessions, messages: () => h.messages, shown: () => h.at, now: () => h.now,
    open: (name, card) => { h.did.push(card ? `open ${name} ${card}` : `open ${name}`); h.at = name; },
    land: (name, where) => h.did.push(`land ${name} ${where}`),
    typing: () => h.typing, engaged: () => h.engaged, tell: (x) => h.told.push(x) });
  // words go to a session: the page's number of the message, then the core's; it waits in the session's queue
  h.passes = (name) => { const id = `m${h.sent += 1}`; h.watch.passed(name, `c-${id}`); h.messages[id] = { state: "queued", name }; h.watch.sent(`c-${id}`, id); return id; };
  // the session's turn on them begins: the core's record says the message is delivered
  h.reads = (id) => Object.assign(h.messages[id], { state: "delivered", inserted_unread: false, delivered_at: h.now / 1000 });
  // a turn of the session ends in a result for the owner
  h.results = (name, head) => Object.assign(h.s(name), { status: "idle", owner_reply: h.seq += 1, reply_head: head, reply_ts: h.now / 1000 });
  // ... the turn on its newest words: begun, a look, its result
  h.answers = (name, head) => {
    for (const [id, m] of Object.entries(h.messages)) if (m.name === name && m.state !== "delivered") h.reads(id);
    h.looks(1);
    h.results(name, head);
  };
  h.looks = (n = 1) => { for (let i = 0; i < n; i += 1) { h.now += 400; h.watch.look(); } };
  return h;
}

test("words that went to a session not on the screen open it, its feed at their message", () => {
  const h = hub("maps");
  h.passes("billing");
  assert.deepEqual(h.did, ["open billing", "land billing end"]);
  assert.deepEqual(h.watch.waiting(), ["billing"]);
});

test("the session on the screen is not opened anew: its feed goes to their message", () => {
  const h = hub("maps");
  h.passes("maps");
  assert.deepEqual(h.did, ["land maps end"]);
});

test("one phrase for two sessions: the last of them is on the screen", () => {
  const h = hub("");
  h.engaged = true;   // the answer about the phrase is being done
  h.passes("maps"); h.passes("billing");
  assert.deepEqual(h.did, []);
  h.engaged = false;
  h.looks();
  assert.deepEqual(h.did, ["open billing", "land billing end"]);
  assert.deepEqual(h.watch.waiting(), ["maps", "billing"]);
});

test("the window moves between the person's phrases, never inside one", () => {
  // the words went, the session was opened at once - and the "send", the "scroll up", the press of the same phrase, or
  // of the one the person had begun meanwhile, were done on another screen: a draft of that session left by a "send"
  const h = hub("maps");
  h.engaged = true;   // something of the phrase is still to be done, or they speak again
  h.passes("billing");
  h.looks(5);
  assert.deepEqual([h.did, h.at], [[], "maps"]);
  h.engaged = false;
  h.looks();
  assert.deepEqual(h.did, ["open billing", "land billing end"]);
  // ... and not at all when they have gone somewhere themselves meanwhile, by hand or by word
  const g = hub("maps");
  g.engaged = true;
  g.passes("billing");
  g.now += 500; g.watch.touched();
  g.engaged = false;
  g.looks(3);
  assert.deepEqual(g.did, []);
  assert.deepEqual(g.watch.waiting(), ["billing"]);   // its answer is still waited for
});

test("the person is typing: the session their words went to is not opened over their hands", () => {
  const h = hub("maps");
  h.typing = true;
  h.passes("billing");
  h.typing = false;
  h.looks(3);
  assert.deepEqual(h.did, []);
  assert.deepEqual(h.watch.waiting(), ["billing"]);   // its answer is still waited for
});

test("the answer has come: another session is open - it is opened, its feed where the answer begins, its first line on the plate", () => {
  const h = hub("");
  h.passes("maps"); h.passes("billing");
  h.did.length = 0;
  h.answers("maps", "The tiles are cached now.\nMore below");
  h.looks();
  assert.deepEqual(h.did, ["open maps", "land maps answer"]);
  assert.deepEqual(h.told, [{ name: "maps", text: "The tiles are cached now.", card: false, moved: true, messages: ["m1"] }]);   // (the message it is the answer to)
  assert.deepEqual(h.watch.waiting(), ["billing"]);
  h.looks(3);
  assert.equal(h.told.length, 1);   // said once
});

test("the answer of the session on the screen: it is not opened anew, the feed goes to where the answer begins", () => {
  const h = hub("maps");
  h.passes("maps");
  h.did.length = 0;
  h.answers("maps", "Done");
  h.looks();
  assert.deepEqual(h.did, ["land maps answer"]);
  assert.equal(h.told[0].moved, true);
});

test("the result of the turn that was going on when the words came is no answer, however long before the next turn", () => {
  // it was taken for the answer when the session was still not at work at the second look, 0.4 s later; between a result
  // and the turn on the words that waited the hub takes half a second and more
  const h = hub("maps");
  const id = h.passes("billing");
  Object.assign(h.s("billing"), { status: "working" });
  h.looks(4);
  h.results("billing", "the earlier thing");   // the words still wait in its queue
  h.looks(8);
  assert.deepEqual(h.told, []);
  h.reads(id);
  Object.assign(h.s("billing"), { status: "working" });
  h.looks(3);
  assert.deepEqual(h.told, []);
  h.results("billing", "The invoice is fixed");
  h.looks();
  assert.deepEqual(h.told.map((x) => x.text), ["The invoice is fixed"]);
  assert.deepEqual(h.watch.waiting(), []);
});

test("words put into a turn that goes on are answered by the result that comes after they were read", () => {
  const h = hub("maps");
  const id = h.passes("billing");
  Object.assign(h.messages[id], { state: "delivered", inserted_unread: true, delivered_at: h.now / 1000 });   // typed, not read yet
  h.looks(2);
  h.results("billing", "the earlier thing");   // that turn ended without reading them
  h.messages[id].inserted_unread = false;
  h.looks(3);
  assert.deepEqual(h.told, []);
  h.results("billing", "Paid");
  h.looks();
  assert.deepEqual(h.told.map((x) => x.text), ["Paid"]);
});

test("a turn on the words shorter than the time between two looks is still an answer; words with no number yet are not", () => {
  const h = hub("maps");
  const id = h.passes("billing");
  h.now += 100; h.reads(id);
  h.now += 100; h.results("billing", "No such invoice");
  h.looks();
  assert.deepEqual(h.told.map((x) => x.text), ["No such invoice"]);
  // the core's number of the message has not come yet: nothing says which turn is theirs
  const g = hub("maps");
  g.watch.passed("billing", "c-1");
  g.results("billing", "the earlier thing");
  g.looks(3);
  assert.deepEqual([g.told, g.watch.owes()], [[], [["billing", "c-1"]]]);
});

test("two messages for one session: each of its answers is told", () => {
  const h = hub("billing");
  const a = h.passes("billing"), b = h.passes("billing");
  h.reads(a); h.looks();
  h.results("billing", "The first is done");
  h.looks();
  assert.deepEqual([h.told.map((x) => x.text), h.watch.waiting()], [["The first is done"], ["billing"]]);
  h.reads(b); h.looks();
  h.results("billing", "The second is done");
  h.looks();
  assert.deepEqual([h.told.map((x) => x.text), h.watch.waiting()], [["The first is done", "The second is done"], []]);
});

test("the person went elsewhere themselves after the words left: only the plate tells, the window stays", () => {
  const h = hub("maps");
  h.passes("billing");
  h.now += 3000; h.at = "maps"; h.watch.touched();   // back to maps by their own hand
  h.did.length = 0;
  h.answers("billing", "Paid");
  h.looks();
  assert.deepEqual(h.did, []);
  assert.deepEqual(h.told, [{ name: "billing", text: "Paid", card: false, moved: false, messages: ["m1"] }]);
});

test("the person types or speaks when the answer comes: only the plate tells, and the window does not go there later", () => {
  for (const what of ["typing", "engaged"]) {
    const h = hub("maps");
    h.passes("billing");
    h.at = "maps"; h.did.length = 0;
    h[what] = true;
    h.answers("billing", "Paid");
    h.looks();
    h[what] = false;
    h.looks(3);
    assert.deepEqual(h.did, [], what);
    assert.equal(h.told[0].moved, false, what);
  }
});

test("it asks the person instead of answering: its card is shown, and its answer is still waited for", () => {
  const h = hub("maps");
  h.s("billing").pending = [{ tool: "AskUserQuestion", request_id: "r1", qid: "q11", input: { questions: [{ question: "An old one?" }] } }];
  const id = h.passes("billing");
  h.did.length = 0; h.at = "maps";
  h.reads(id);
  h.looks(2);
  assert.deepEqual(h.told, []);   // the card it had before the words is not news
  h.s("billing").pending.push({ tool: "AskUserQuestion", request_id: "r2", qid: "q12", input: { questions: [{ question: "Which account?\nThe first or the second" }] } });
  Object.assign(h.s("billing"), { status: "waiting" });
  h.looks(2);
  assert.deepEqual(h.did, ["open billing q12"]);
  assert.deepEqual(h.told, [{ name: "billing", text: "Which account?", card: true, moved: true, request: "r2" }]);   // (the card's number: the plate's word of it lasts while it is open)
  h.s("billing").pending = [];
  h.results("billing", "Paid from the first");
  h.looks();
  assert.deepEqual(h.told.map((x) => x.text), ["Which account?", "Paid from the first"]);
});

test("a permission it asks for is not a question to show; a long first line is cut at a word", () => {
  const h = hub("maps");
  h.passes("maps");
  h.s("maps").pending = [{ tool: "Bash", request_id: "r9" }];
  h.looks(2);
  assert.deepEqual(h.told, []);
  h.s("maps").pending = [];
  h.answers("maps", "word ".repeat(60));
  h.looks();
  assert.ok(h.told[0].text.length <= 161 && h.told[0].text.endsWith("\u2026") && !h.told[0].text.includes("  "), h.told[0].text);
});

test("the plate says the first line of the answer itself, not the beginning of all its text", () => {
  const h = hub("maps");
  h.passes("maps");
  // the core keeps the first line of a result as its gist, and the beginning of the whole text in one line beside it
  h.answers("maps", "The south is rebuilt. Tile 0: drawn anew");
  h.s("maps").gist = { text: "The south is rebuilt.", ts: h.s("maps").reply_ts };
  h.looks();
  assert.equal(h.told[0].text, "The south is rebuilt.");
  // a gist of before that answer is not about it
  const g = hub("maps");
  g.passes("maps");
  g.answers("maps", "Done, all of it");
  g.s("maps").gist = { text: "started on the tiles", ts: g.s("maps").reply_ts - 10 };
  g.looks();
  assert.equal(g.told[0].text, "Done, all of it");
});

test("a session that is gone is waited for no more; off - nobody is", () => {
  const h = hub("maps");
  h.passes("maps"); h.passes("billing");
  h.s("billing").state = "removed";
  h.looks(1);
  assert.deepEqual(h.watch.waiting(), ["maps"]);
  h.watch.clear();
  h.answers("maps", "Done");
  h.looks();
  assert.deepEqual([h.told, h.watch.idle()], [[], true]);
});
