// The plate before the voice listens (start.js): the model that hears is offered, downloaded by a press, and then the
// microphone is asked for by one more press.
import assert from "node:assert/strict";
import { test } from "node:test";
import { createStart, words } from "../../modules/web/bundled/dive/start.js";

const t = (key, args = {}) => [key.split(".").at(-1), ...Object.values(args)].join(" ");
const MB = 1e6;
const nap = (ms = 0) => new Promise((r) => setTimeout(r, ms));

test("every state of the model has its one line and its one press", () => {
  const say = (st, more) => { const w = words(t, st, more); return [w.step, w.line, w.press || ""]; };
  assert.deepEqual(say({ state: "offer", size: 764 * MB }), ["offer", "get_offer 764", "get"]);
  assert.deepEqual(say({ state: "running" }), ["begin", "get_begin", "cancel"]);   // the first number has not come yet
  assert.deepEqual(say({ state: "running", done: 296.4 * MB, total: 740 * MB }), ["load", "downloading 296 740", "cancel"]);
  assert.deepEqual(say({ state: "running", done: 740 * MB, total: 740 * MB, phase: "check" }), ["check", "checking", "cancel"]);
  assert.deepEqual(say({ state: "running", done: 5, total: 9 }, { stopping: true }), ["stop", "get_stop", ""]);
  assert.deepEqual(say({ state: "running", other: true }), ["other", "get_other", ""]);   // somebody else's: nothing to cancel from here
  assert.deepEqual(say({ state: "ready" }), ["done", "get_done", "mic"]);
  assert.deepEqual(say({ state: "running", done: 1, total: 9 }, { lost: true }), ["lost", "why_network", ""]);
  for (const [why, key] of [["platform", "get_none"], ["lang", "get_lang"], ["ffmpeg", "get_ffmpeg"]]) assert.deepEqual(say({ state: "cannot", why }), ["cannot", key, ""]);
  for (const [why, key] of [["network", "why_net"], ["broken", "why_broken"], ["http", "why_server"], ["checksum", "why_damaged"], ["check", "why_start"], ["check_later", "why_late"],
    ["ffmpeg", "why_ffmpeg"], ["other", "why_other"]]) assert.deepEqual(say({ state: "failed", why }).slice(0, 1).concat(say({ state: "failed", why })[1].split(" ")[0], "again"), ["failed", key, "again"]);
  // the room it takes, up to a tenth of a gigabyte, as the language writes a number
  assert.equal(words(t, { state: "failed", why: "space", need: 840 * MB }, { lang: "en" }).line, "why_space 0.9");
  assert.equal(words(t, { state: "failed", why: "space", need: 840 * MB }, { lang: "ru" }).line, "why_space 0,9");
  // read aloud is the step, not a number every second
  assert.equal(words(t, { state: "running", done: 3 * MB, total: 9 * MB }).aloud, "get_begin");
});

// a hub that answers as told: the model's states in their order, and what was asked of it
function hub(states) {
  const asked = [], shown = [];
  let listened = 0, refused = "", can = { ok: true };
  const ask = async (path, body) => {
    asked.push(body ? `${path} ${Object.keys(body)[0]}` : path);
    if (path === "/api/dive") return can;
    if (!states.length) throw new Error("no network");
    return states.length > 1 ? states.shift() : states[0];
  };
  const start = createStart({ t, ask, show: (v) => shown.push(v), listen: () => { listened += 1; }, refused: (code) => { refused = code; } });
  return { start, asked, shown, states, last: () => shown.at(-1), get listened() { return listened; }, get refused() { return refused; }, set can(v) { can = v; } };
}

test("nothing is downloaded until the person says so, and the microphone waits for one more press", async () => {
  const h = hub([{ state: "offer", size: 764 * MB }]);
  assert.equal(h.start.wanted(), false);   // nothing is known of a missing model: the press is the microphone's
  h.start.know({ ok: false, why: "model", model: { state: "offer", size: 764 * MB } });
  assert.equal(h.start.wanted(), true);
  h.start.begin();
  assert.deepEqual([h.last().step, h.last().label], ["offer", "get"]);
  await nap();
  assert.deepEqual(h.asked, ["/api/dive/model"]);   // a look, no download
  h.states.splice(0, 1, { state: "running" }, { state: "running", done: 300 * MB, total: 764 * MB }, { state: "running", done: 764 * MB, total: 764 * MB, phase: "check" }, { state: "ready" });
  h.last().press();   // "Download"
  assert.equal(h.last().step, "begin");   // drawn at once, before the hub has answered
  assert.equal(h.asked.at(-1), "/api/dive/model get");
  await nap(2300);   // the looks of the download, a second apart
  assert.deepEqual(h.shown.map((v) => v.step).filter((s, i, all) => s !== all[i - 1]), ["offer", "begin", "load", "check"]);
  await nap(1100);
  // it is here: the hub is asked once more whether the voice can start, and only then the plate says so
  assert.deepEqual([h.last().step, h.last().label, h.asked.at(-1), h.listened, h.start.wanted()], ["done", "mic_on", "/api/dive", 0, false]);
  h.last().press();   // "Turn on the microphone": asked for inside this press
  assert.deepEqual([h.listened, h.start.open], [1, false]);
});

test("a download that ended behind a closed plate brings nothing up, and the next press is the microphone's", async () => {
  const h = hub([{ state: "running", done: 1, total: 9 }, { state: "ready" }]);
  h.start.know({ ok: false, why: "model", model: { state: "running", done: 1, total: 9 } });
  h.start.begin();
  h.start.close();   // the plate's cross: the download goes on
  const drawn = h.shown.length;
  await nap(3300);   // looked at more rarely, but looked at
  assert.deepEqual([h.shown.length, h.start.wanted(), h.listened], [drawn, false, 0]);
});

test("a cancel is said until the hub has heard it, and the plate is back at its offer", async () => {
  const h = hub([{ state: "running", done: 1, total: 9 }]);
  h.start.know({ ok: false, why: "model", model: { state: "running", done: 1, total: 9 } });
  h.start.begin();
  await nap();
  h.states.splice(0, 1, { state: "running", done: 2, total: 9, stopping: true }, { state: "offer", size: 9 });
  h.last().press();   // "Cancel"
  assert.deepEqual([h.last().step, h.last().press, h.asked.at(-1)], ["stop", undefined, "/api/dive/model cancel"]);
  await nap(1200);
  assert.deepEqual([h.last().step, h.last().label], ["offer", "get"]);
});

test("a failure is told with its press, and another reason the voice cannot start for is told as that reason", async () => {
  const h = hub([{ state: "failed", why: "space", need: 900 * MB }]);
  h.start.know({ ok: false, why: "model", model: { state: "offer", size: 9 } });
  h.start.begin(["not sent: tell maps to wait"]);   // a talk that broke off: its words stand over the step
  await nap();
  assert.deepEqual([h.last().step, h.last().line, h.last().label], ["failed", "why_space 0.9. not sent: tell maps to wait", "again"]);
  h.states.splice(0, 1, { state: "running", done: 1, total: 9 }, { state: "ready" });
  h.can = { ok: false, why: "no_login" };   // the model came, and the sign-in went meanwhile
  h.last().press();
  await nap(1300);
  assert.deepEqual([h.refused, h.start.open, h.listened], ["no_login", false, 0]);
});
