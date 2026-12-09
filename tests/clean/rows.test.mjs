// The detailed session list: what a row shows comes from the snapshot only (out_head, since, state, cwd).
// No browser: the pure parts are rows.js, the rules of clean.css and the wiring in clean.js are read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const DIR = path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean");
const { AGO, agoText, flat, sessionFor, detailOf, liveLine, lastAt, byRecent } = await import(pathToFileURL(path.join(DIR, "rows.js")).href);
const css = fs.readFileSync(path.join(DIR, "clean.css"), "utf8");
const js = fs.readFileSync(path.join(DIR, "clean.js"), "utf8");
// a time of day and a weekday depend on the zone: the tests name one, so they read the same on every machine
process.env.TZ = "UTC";
const NOW = 1_800_000_000;   // Fri 2027-01-15 08:00:00 UTC
// the page's word comes from the catalog (web.clean.ago_now); here another language's, to see it is the one used
const WORDS = { now: "jetzt" };
const EN = "en";
const at = (sec, state = "idle", loc = EN) => agoText({ state, since: NOW - sec }, NOW, AGO, loc);

test("the preview is flat text: markup, images, list marks and line breaks are gone, one line, no trailing ellipsis", () => {
  assert.equal(flat("Done. **Board 81:35** is `outdated` — see [the doc](file:///a/b.md)."), "Done. Board 81:35 is outdated — see the doc.");
  assert.equal(flat("Ready. ![Overview](file:///a/b.png) Next: - first - second"), "Ready. Next: first second");
  assert.equal(flat("## Title\n\n> quote\n```js\nlet a = 1;\n```\ntail"), "Title quote js let a = 1; tail");
  assert.equal(flat("There was not enough room to read this thought to its very end and more…"), "There was not enough room to read this thought to its very end and more");
  assert.equal(flat("Pas assez de place pour lire cette pensée jusqu'au bout … "), "Pas assez de place pour lire cette pensée jusqu'au bout");
  assert.equal(flat("HANDOFF-DONE Done: the report is ready"), "Done: the report is ready", "the hand-off marker between sessions is not list text");
  assert.equal(flat("HANDOFF-ASK: Which branch?"), "Which branch?");
  assert.equal(flat("x".repeat(500)).length, 120);
  assert.equal(flat("   \n  "), "");
  assert.equal(flat(null), "");
  assert.equal(flat(undefined), "");
  assert.equal(flat("snake_case_name stays and a + b too"), "snake_case_name stays and a + b too");
});

test("time: a working session is \"now\", otherwise the time of the last change as a messenger writes it", () => {
  assert.equal(at(5), "7:59 AM", "today — the clock, from the first second: no \"now\", no minutes");
  assert.equal(at(14 * 60 + 20), "7:45 AM");
  assert.equal(at(8 * 3600), "12:00 AM");
  assert.equal(at(8 * 3600 + 60), "Thu", "yesterday and the days before — the short weekday");
  assert.equal(at(86400 * 5), "Sun");
  assert.equal(at(86400 * 5 + 99), "Sun");
  assert.equal(at(86400 * 6), "Sat");
  assert.equal(at(86400 * 7), "Jan 8", "a week back — the date, the weekday would be today's");
  assert.equal(at(86400 * 10), "Jan 5", "earlier — the date");
  assert.equal(at(86400 * 20), "Dec 26, 2026", "another year — the date with the year");
  assert.equal(at(7200, "busy"), "now", "since of a running turn is its start, not the last activity");
  assert.equal(at(7200, "starting"), "now");
  assert.equal(at(-30), "8:00 AM", "a clock a little ahead of the core never gives a negative time");
  assert.equal(agoText({ state: "idle" }, NOW, AGO, EN), "now", "no since: nothing to count");
});

test("the page's words: English by default (AGO), the page's when given; the clock, the weekday and the date follow the language", () => {
  assert.equal(AGO.now, "now");
  assert.equal(agoText({ state: "busy" }, NOW, AGO), agoText({ state: "busy" }, NOW));
  assert.equal(agoText({ state: "busy", since: NOW - 10 }, NOW, WORDS), "jetzt");
  assert.equal(at(5, "idle", "ru"), "07:59");
  assert.equal(at(86400 * 5, "idle", "es"), "dom");
  assert.equal(at(86400 * 10, "idle", "es"), "5 ene");
  assert.equal(at(86400 * 10, "idle", "de"), "5. Jan");
  assert.equal(at(86400 * 20, "idle", "de"), "26. Dez. 2026");
  assert.equal(at(5, "idle", "de"), "07:59");
});

test("clean.js takes the working word from the catalog (web.clean.ago_now) with English as the fallback, the time from the page's language", () => {
  assert.match(js, /import \{[^}]*\bAGO\b[^}]*\} from "\.\/rows\.js"/);
  assert.match(js, /now: T\("web\.clean\.ago_now", AGO\.now\)/);
  assert.doesNotMatch(js, /web\.clean\.ago_[mhd]\b/, "no minutes, hours, days: the time is the clock, the weekday, the date");
  assert.match(js, /detailOf\(s, now, WORDS, liveLine\(s, captionOf\(r\)\), hub\.locale, phone\(\)\)/);
});

test("the row finds its session by the shown name, a child under its parent too, but never by a guess", () => {
  const list = [{ name: "maps-dev" }, { name: "maps-dev-api" }, { name: "x-api" }, { name: "docs-api" }];
  assert.equal(sessionFor("maps-dev", list).name, "maps-dev");
  assert.equal(sessionFor("maps-dev-api", list).name, "maps-dev-api");
  assert.equal(sessionFor("api", list), null, "two sessions end with -api: no guess");
  assert.equal(sessionFor("dev", list).name, "maps-dev");
  assert.equal(sessionFor("", list), null);
  assert.equal(sessionFor("nope", list), null);
});

test("what a row shows: the hub has the preview but no time (on a phone it has), an empty chat has no second line, the full path goes to the tooltip", () => {
  const s = { name: "flash", kind: "work", state: "idle", since: NOW - 120, cwd: "/u/dev/p/.claude/worktrees/flash-fix", out_head: "Fixed **the flash** on reload…" };
  assert.deepEqual(detailOf(s, NOW, AGO, "", EN), { prev: "Fixed the flash on reload", ago: "7:58 AM", cwd: s.cwd });
  assert.deepEqual(detailOf(s, NOW, WORDS, "", "de"), { prev: "Fixed the flash on reload", ago: "07:58", cwd: s.cwd }, "the clock is the page's language's");
  assert.equal(detailOf({ ...s, state: "busy" }, NOW, WORDS, "", "de").ago, "jetzt", "a working session: the page's word");
  assert.equal(detailOf({ ...s, out_head: null, gist: { text: "The gist of the turn" } }, NOW, AGO).prev, "The gist of the turn", "an executor that never wrote to the owner: the gist of its turn");
  assert.deepEqual(detailOf({ ...s, out_head: null }, NOW, AGO, "", EN), { prev: "", ago: "7:58 AM", cwd: s.cwd });
  assert.deepEqual(detailOf({ ...s, cwd: "", out_head: undefined }, NOW, AGO, "", EN), { prev: "", ago: "7:58 AM", cwd: "" });
  const ans = { ...s, unread: true, owner_reply: 7, seen: 5, reply_head: "Opened the MR" };
  assert.equal(detailOf(ans, NOW, AGO).prev, "Opened the MR", "an unread answer to the owner: the answer, not a later result");
  assert.equal(detailOf({ ...ans, seen: 7 }, NOW, AGO).prev, "Fixed the flash on reload", "the answer read: the last result");
  assert.equal(detailOf({ ...ans, owner_out: 7 }, NOW, AGO).prev, "Fixed the flash on reload", "the answer is the last result: its own line");
  assert.deepEqual(detailOf({ ...s, kind: "hub" }, NOW, AGO, "", EN), { prev: "Fixed the flash on reload", ago: "", cwd: "" });
  assert.deepEqual(detailOf({ ...s, kind: "hub" }, NOW, AGO, "", EN, true), { prev: "Fixed the flash on reload", ago: "7:58 AM", cwd: "" }, "on a phone every row has its time, the hub's too");
  assert.equal(detailOf(null, NOW, AGO), null);
});

test("the second line: a working or waiting session shows the core caption, the rest — the start of the last result", () => {
  const s = { name: "flash", kind: "work", state: "idle", since: NOW - 120, out_head: "Fixed the flash", gist: { text: "gist" } };
  assert.equal(detailOf(s, NOW, AGO, "waiting: review of the branch").prev, "waiting: review of the branch");
  assert.equal(detailOf(s, NOW, AGO, "").prev, "Fixed the flash", "no caption given — as before");
  assert.equal(detailOf({ ...s, out_head: null, gist: null }, NOW, AGO, "Fixing **the feed**").prev, "Fixing the feed", "an executor without a result: the caption too");
  assert.equal(detailOf({ ...s, kind: "hub" }, NOW, AGO, "main session: working").prev, "main session: working");
  // liveLine: what the session says it does, else the core caption; "" for a session that does not work or wait itself
  const w = { name: "b", state: "busy", since: 100, status: "working", gist: { text: "Checking invoices", ts: 101 } };
  assert.equal(liveLine(w, "working, Billing"), "Checking invoices", "the gist of this turn");
  assert.equal(liveLine({ ...w, gist: { text: "old", ts: 99 } }, "working, Billing"), "working, Billing", "a gist of the previous turn: the caption");
  assert.equal(liveLine({ ...w, gist: null }, "working, Billing"), "working, Billing");
  assert.equal(liveLine({ ...w, state: "starting" }, "x"), "Checking invoices");
  assert.equal(liveLine({ ...w, status: "waiting" }, "waiting: a card"), "waiting: a card", "waits for the owner: the caption, not the gist");
  assert.equal(liveLine({ ...w, state: "idle", status: "idle", attention: { ask: "Deploy?" } }, "Deploy?"), "Deploy?",
    "the watchdog's \"reply?\": the action (the caption), not the result");
  assert.equal(liveLine({ ...w, state: "dialog" }, "waiting"), "waiting");
  assert.equal(liveLine({ name: "i", state: "idle", waiting: { text: "a reply" }, gist: { text: "g", ts: 5 }, since: 1 }, "waiting: a reply"), "waiting: a reply");
  assert.equal(liveLine({ name: "i", state: "idle", background: [{ id: "b1" }], since: 1 }, "running: build"), "running: build", "background work");
  assert.equal(liveLine({ name: "p", state: "idle", status: "idle", since: 1 }, "idle, executors: 1"), "", "a free parent that spins for its executors");
  assert.equal(liveLine({ name: "a", state: "asleep", waiting: { text: "a reply" } }, "x"), "", "asleep — the result, as the owner asked");
  assert.equal(liveLine(null, "x"), "");
  assert.equal(liveLine(w, ""), "Checking invoices");
  // compacting its conversation: free but busy — the core caption ("Compacting…"), not the result it ended with
  assert.equal(liveLine({ name: "c", state: "idle", status: "working", compacting: 150, since: 1, out_head: "Done" }, "Compacting…"), "Compacting…");
  assert.equal(liveLine({ name: "c", state: "idle", status: "working", compacting: 150, since: 1, attention: { ask: "Deploy?" } }, "Deploy?"), "Deploy?",
    "a question to the owner is still what the row says");
  // a new process that waits for its MCP servers: free, but it reads no input — the caption, not the result it ended with
  assert.equal(liveLine({ name: "m", state: "idle", status: "idle", mcp_wait: { servers: ["a"], until: Date.now() / 1000 + 60 }, since: 1, out_head: "Done" }, "Waiting for MCP…"),
    "Waiting for MCP…");
  assert.equal(liveLine({ name: "m", state: "idle", status: "idle", mcp_wait: null, since: 1, out_head: "Done" }, "x"), "", "no wait — as before");
  assert.equal(liveLine({ name: "m", state: "idle", status: "idle", mcp_wait: { servers: [], until: 9 }, since: 1, out_head: "Done" }, "x"), "",
    "a wait whose time ran out is an old snapshot's: as before");
});

test("the preview is regular sans in the preview token, one line with an ellipsis; the token keeps 4.5:1 or more", () => {
  const rule = /\[data-clean-prev\]::after \{ content: attr\(data-clean-prev\)[^}]*\}/.exec(css)?.[0] || "";
  assert.ok(rule, "the preview rule exists");
  assert.match(rule, /font: 400 var\(--c-fs-s\)\/var\(--c-lh-s\) var\(--font\)/);
  assert.match(rule, /color: var\(--c-preview\)/);
  assert.match(rule, /white-space: nowrap/);
  assert.match(rule, /text-overflow: ellipsis/);
  assert.doesNotMatch(rule, /mono|font-code/);
  // token: light 55%, dark 50%; contrast against the card (#fff / #1c1c1f) and the list (#f1f1f3 / #121214)
  const m = /--c-preview: light-dark\(rgb\(0 0 0 \/ ([\d.]+)\), rgb\(255 255 255 \/ ([\d.]+)\)\)/.exec(css);
  assert.ok(m, "token --c-preview exists");
  const lin = (c) => ((c /= 255) <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4);
  const lum = (r, g, b) => 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b);
  const ratio = (a, b) => (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
  const on = (fg, a, bg) => fg.map((c, i) => c * a + bg[i] * (1 - a));
  for (const bg of [[255, 255, 255], [241, 241, 243]]) assert.ok(ratio(lum(...on([0, 0, 0], +m[1], bg)), lum(...bg)) >= 4.5, "light " + bg);
  for (const bg of [[28, 28, 31], [18, 18, 20]]) assert.ok(ratio(lum(...on([255, 255, 255], +m[2], bg)), lum(...bg)) >= 4.5, "dark " + bg);
});

test("the detailed rules live behind the setting class and use no bare :hover", () => {
  const rules = css.split("\n").filter((l) => l.includes("th-clean-detail"));
  assert.ok(rules.length > 5);
  for (const l of rules) {
    assert.match(l, /html\.th-clean\.th-clean-detail/, "every rule needs both classes: the theme and the setting");
    assert.doesNotMatch(l, /:hover/, "hover of a row stays the compact one, inside its media query");
  }
});

test("last message: the later of the state change and the last result for the owner", () => {
  assert.equal(lastAt({ since: 100, out_head_ts: 90 }), 100, "a turn the owner started or the moment it fell asleep");
  assert.equal(lastAt({ since: 100, out_head_ts: 130 }), 130, "a result that arrived while the state did not change");
  assert.equal(lastAt({ since: 100 }), 100);
  assert.equal(lastAt({}), 0);
  assert.equal(lastAt(null), 0);
});

test("sort by last message: the freshest chat on top, the hub stays first, ties keep the given order, the input is not touched", () => {
  const rows = [{ name: "a", since: 10 }, { name: "hub", kind: "hub", since: 1 }, { name: "b", since: 30 }, { name: "c", since: 5, out_head_ts: 30 }, { name: "d" }];
  const copy = rows.slice();
  assert.deepEqual(byRecent(rows).map((r) => r.name), ["hub", "b", "c", "a", "d"]);
  assert.deepEqual(rows, copy);
  assert.deepEqual(byRecent([]), []);
});

test("sort by last message: the option is off by default (owner, 10.11), the order goes through the core hook, nothing but the list is anchored", () => {
  assert.match(js, /key: "recent", on: false/);
  assert.match(js, /hub\.addOrder\(/);
  assert.match(css, /html\.th-clean\.th-clean-recent #list \{ overflow-anchor: none; \}/);
});

test("time in a row is the time the list is sorted by: a result that arrived without a state change is its time, not the old since", () => {
  assert.equal(agoText({ state: "idle", since: NOW - 20 * 86400, out_head_ts: NOW - 30 }, NOW, AGO, EN), "7:59 AM");
  assert.equal(agoText({ state: "idle", since: NOW - 3 * 3600, out_head_ts: NOW - 7200 }, NOW, AGO, EN), "6:00 AM", "the later of the two wins");
  assert.equal(agoText({ state: "idle", since: NOW - 3600, out_head_ts: NOW - 7200 }, NOW, AGO, EN), "7:00 AM", "an older result does not make it older");
  assert.equal(agoText({ state: "idle", since: NOW - 3 * 3600, out_head_ts: NOW - 60 }, NOW, AGO, EN), "7:59 AM");
});
