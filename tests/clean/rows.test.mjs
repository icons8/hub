// The detailed session list: what a row shows comes from the snapshot only (out_head, since, state, cwd).
// No browser: the pure parts are rows.js, the rules of clean.css and the wiring in clean.js are read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const DIR = path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean");
const { AGO, agoText, flat, sessionFor, detailOf, liveLine, lastAt, byRecent } = await import(pathToFileURL(path.join(DIR, "rows.js")).href);
const { pairLine } = await import(pathToFileURL(path.join(DIR, "../js/rowpreview.js")).href);
const css = fs.readFileSync(path.join(DIR, "clean.css"), "utf8").replace(/\r\n/g, "\n");   // a Windows checkout: CRLF
const js = fs.readFileSync(path.join(DIR, "clean.js"), "utf8").replace(/\r\n/g, "\n");
const NOW = 1_800_000_000;
// the page's words come from the catalogs (web.clean.ago_*); here another language's, to see they are the ones used
const WORDS = { now: "jetzt", m: (n) => `${n} Min.`, h: (n) => `${n} Std.`, d: (n) => `${n} T.` };

test("the Classic and Clean previews keep live state and unrelated owner replies", () => {
  const gist = { pair: true, text: "Report ready. Release blocked.", ts: NOW };
  const s = { state: "idle", since: NOW, unread: true, owner_reply: 10, seen: 9, owner_out: 12,
    reply_head: "Review the other task.", out_head: "The worker started.", gist };
  const clean = (row) => detailOf(row, NOW, WORDS, liveLine(row, "Live status")).prev;
  assert.equal(pairLine(s, true, NOW), s.reply_head);
  assert.equal(clean(s), s.reply_head);
  const current = { ...s, gist: { ...gist, follows: 10 } };
  assert.equal(pairLine(current, true, NOW), gist.text);
  assert.equal(clean(current), gist.text);
  assert.equal(pairLine({ ...s, gist: undefined }, true, NOW), null);
  assert.equal(pairLine({ ...s, gist: { text: "Ordinary gist." } }, true, NOW), null);
  for (const live of [
    { state: "asleep", stopped: { by: "owner", ts: NOW } }, { mcp_wait: { until: 4_000_000_000 } },
    { state: "busy" }, { state: "dialog" }, { waiting: { text: "Approval" } }, { pending: [{ id: "q2" }] },
    { background: [{ kind: "run" }] }, { compacting: true }, { terminal: true }, { attention: { ask: "Decide" } },
  ]) {
    const row = { ...current, ...live };
    assert.equal(pairLine(row, true, NOW), "");
    assert.equal(clean(row), "Live status");
  }
});

test("the verified pair line survives a stale result head, including the last restriction", () => {
  const text = "確認しました。".repeat(26) + "No release.";
  const s = { state: "idle", since: NOW, out_head: "Waiting for assignment.", gist: { text, pair: true } };
  assert.equal(detailOf(s, NOW, WORDS).prev, text);
  assert.equal(detailOf(s, NOW, WORDS, "Choose.").prev, "Choose.");
  assert.equal(detailOf({ ...s, unread: true, owner_reply: 4, owner_out: 5, reply_head: "Earlier reply." }, NOW, WORDS).prev, "Earlier reply.");
  const updated = { ...s, unread: true, owner_reply: 4, owner_out: 5, reply_head: "Still waiting.", gist: { ...s.gist, follows: 4 } };
  assert.equal(detailOf(updated, NOW, WORDS).prev, text);
  assert.equal(detailOf({ ...updated, owner_reply: 3 }, NOW, WORDS).prev, "Still waiting.");
  assert.equal(detailOf(updated, NOW, WORDS, "Choose.").prev, "Choose.");
  assert.equal(detailOf({ ...s, gist: { text } }, NOW, WORDS).prev, s.out_head);
});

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

test("time: a working session is \"now\", otherwise minutes, hours, days since the last change", () => {
  const at = (sec, state = "idle") => agoText({ state, since: NOW - sec }, NOW);
  assert.equal(at(5), "now");
  assert.equal(at(59), "now");
  assert.equal(at(60), "1m");
  assert.equal(at(14 * 60 + 20), "14m");
  assert.equal(at(3599), "59m");
  assert.equal(at(3600), "1h");
  assert.equal(at(86399), "23h");
  assert.equal(at(86400 * 5 + 99), "5d");
  assert.equal(at(7200, "busy"), "now", "since of a running turn is its start, not the last activity");
  assert.equal(at(7200, "starting"), "now");
  assert.equal(at(-30), "now", "a clock a little ahead of the core never gives a negative time");
  assert.equal(agoText({ state: "idle" }, NOW), "now", "no since: nothing to count");
});

test("time: a time that cannot be read gives no label and never throws, so one bad row does not stop the rows after it", () => {
  const bad = (since) => agoText({ state: "idle", since }, NOW);
  assert.equal(bad(NOW * 1000), "", "milliseconds where seconds are meant: far ahead of the core");
  assert.equal(bad(NaN), "");
  assert.equal(bad(Infinity), "");
  assert.equal(bad("soon"), "");
  assert.equal(bad(NOW + 3600), "now", "a clock an hour ahead of the core is still a skew, not a bad time");
  assert.equal(bad(NOW + 3 * 86400), "now", "a phone whose clock is days behind the core keeps its rows: the time is a skew, not a bad time");
  assert.equal(agoText({ state: "idle", out_head_ts: NOW + 86400 * 2 }, NOW), "now", "the same for the reply's time");
  assert.equal(agoText({ state: "idle", since: NOW - 120 }, NaN), "", "no 'now' of the page: nothing to count from");
  const s = { name: "x", kind: "work", state: "idle", since: NOW * 1000, out_head: "Done" };
  assert.deepEqual(detailOf(s, NOW, AGO), { prev: "Done", ago: "", cwd: "" }, "the row still gets its preview");
});

test("the detailed rows of a phone and of a computer share no gap: at every width, 760.5 included, exactly one side applies", () => {
  // a fractional width comes with a zoom or a device pixel ratio; `min-width: 761px` against `max-width: 760px` leaves (760, 761) to neither
  // side and the rows lose their time and status there (a frame of Chrome snaps to whole pixels, so the queries are evaluated here)
  const holds = (q, w) => {
    const not = q.match(/^not all and (.*)$/);
    if (not) return !holds(not[1], w);
    const m = q.match(/^\((min|max)-width: ([\d.]+)px\)$/);
    assert.ok(m, `a query this test reads: ${q}`);
    return m[1] === "min" ? w >= Number(m[2]) : w <= Number(m[2]);
  };
  const phone = "(max-width: 760px)";
  assert.match(css, /Rows of the list on a phone \(≤760;[^]*?@media \(max-width: 760px\) \{\n/, "the phone's block");
  // every media block that styles the detailed rows of the computer: the queries in front of a rule of th-clean-detail ... #list ... srow
  const desktop = [...css.matchAll(/@media ((?:not all and )?\((?:min|max)-width: [\d.]+px\)) \{\s*(?:\/\*[^]*?\*\/\s*)*html\.th-clean\.th-clean-detail[^{]*#list[^{]*\.(?:srow|forks)/g)].map((m) => m[1]).filter((q) => q !== phone);
  assert.ok(desktop.length >= 3, `the computer's blocks are found: ${desktop}`);
  for (const q of new Set(desktop)) {
    for (const w of [320, 759.9, 760, 760.01, 760.5, 760.99, 761, 1440]) {
      assert.notEqual(holds(q, w), holds(phone, w), `at ${w}px: the computer's ${q} and the phone's ${phone} must exclude each other, not both fail`);
    }
  }
  assert.match(js, /matchMedia\("\(max-width: 760px\)"\)/, "the page's phone is the other side of the same query");
});

// the selectors of the rules that no @media gates: comments, strings and url(...) are cut out first, so a "}" or a ";" inside a value
// does not split the sheet; any at-rule but @media is looked through
const ungated = (text) => {
  const src = text.replace(/\/\*[\s\S]*?\*\//g, "").replace(/"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'/g, '""').replace(/url\([^)]*\)/g, "url()");
  const out = [], stack = [];
  let from = 0;
  for (let i = 0; i < src.length; i++) {
    const c = src[i];
    if (c === "{") {
      const head = src.slice(from, i).trim();
      if (!head.startsWith("@") && !stack.includes("media")) out.push(head);
      stack.push(head.startsWith("@media") ? "media" : "other"); from = i + 1;
    } else if (c === "}") { stack.pop(); from = i + 1; } else if (c === ";") from = i + 1;
  }
  return out;
};

test("a rule of the detailed list outside every @media applies to the phone and the computer alike: only the known shared ones", () => {
  // the sheet reader itself: a rule outside @media is found, one inside is not, and a "}" or ";" in a value does not move the edge
  const sample = '.a { content: "}"; background: url(data:image/svg+xml;utf8,<svg/>); }\n@media (max-width: 760px) { .in { top: 0; } }\n.out { top: 1px; }\n@supports (x: y) { .sup { top: 2px; } }';
  assert.deepEqual(ungated(sample), [".a", ".out", ".sup"]);
  // what the two sides of the media query leave to both: the variables of the avatar sizes (the phone's block sets its own over them)
  const shared = ungated(css).filter((sel) => /th-clean-detail/.test(sel) && /#list|\.srow|\.forks|\.sgroup/.test(sel));
  assert.deepEqual(shared, [
    "html.th-clean.th-clean-detail.th-clean-av #list .srow[data-clean-k]",
    "html.th-clean.th-clean-detail.th-clean-av #list .forks .srow[data-clean-k]",
    "html.th-clean.th-clean-detail.th-clean-av #list .bus-srow",
  ], "a new rule of the detailed list goes into the phone's block or the computer's @media; if it is meant for both, add it here");
});

test("the room for the time is the measured width of its text in the time's own font, with a probe in the stylesheet", () => {
  assert.match(js, /agoWidth\(d\.ago\)/);
  assert.doesNotMatch(js, /d\.ago\.length \* 7/);
  assert.match(css, /html\.th-clean\.th-clean-detail \.clean-ago-probe \{[^}]*font: 400 var\(--c-fs-s\)/);
});

test("the hint of \"Detailed session list\" says the switch does not apply on a phone, in every language, and ends without a full stop", () => {
  const dir = path.join(DIR, "..", "..", "..", "..", "i18n");
  const english = JSON.parse(fs.readFileSync(path.join(dir, "en.json"), "utf8"))["web.clean.detail_hint"];
  assert.match(english, /phone/);
  const ready = JSON.parse(fs.readFileSync(path.join(dir, "stage.json"), "utf8")).ready;
  assert.ok(ready.length >= 2, "the ready languages are read");
  for (const lang of ready) {
    const hint = JSON.parse(fs.readFileSync(path.join(dir, `${lang}.json`), "utf8"))["web.clean.detail_hint"];
    assert.ok(hint, `${lang}: the hint is there`);
    assert.doesNotMatch(hint, /[.。]$/, `${lang}: a short hint ends without a full stop`);
    if (lang !== "en") assert.notEqual(hint, english, `${lang}: translated`);
  }
});

// the phone's rows (the block of clean.css that begins with its own comment) and the place where the composer's block starts
const PHONE_ROWS = css.slice(css.indexOf("/* ---- Rows of the list on a phone"), css.indexOf("/* the phone app's composer at rest"));

test("the right column of a phone row stands on one edge: the time, the status and the plate are 8 from the row's end (16 from the screen), the plate is the second line's 20", () => {
  assert.ok(PHONE_ROWS.length > 1000);
  assert.match(PHONE_ROWS, /min-height: 64px; padding: 10px 8px 10px 12px;/);   // the row keeps 8 at its end, not the 84 of a reserved slot
  assert.match(PHONE_ROWS, /::before \{ content: attr\(data-clean-ago\); position: absolute; top: 10px; inset-inline-end: 8px;/);
  assert.match(PHONE_ROWS, /\.glyph:not\(\[data-s="idle"\], \[data-s="dialog"\], \[data-task\]\)\) \{\n    position: absolute; inset-inline-end: 8px; bottom: 10px; margin: 0; \}/);
  assert.match(PHONE_ROWS, /li\.has-forks > \.fork-toggle \{ position: absolute; top: auto; bottom: 10px; transform: none; inset-inline-end: 8px; box-sizing: border-box;\n    height: 20px;/);
  assert.match(PHONE_ROWS, /li\.has-forks > \.fork-toggle::after \{ content: ""; position: absolute; inset: -12px -8px; \}/);   // a 44 × 44 touch round a 20 plate
  assert.doesNotMatch(PHONE_ROWS, /84px/);   // an executor row ends where the agents' do too
  assert.match(PHONE_ROWS, /padding: 6px 8px 6px 96px/);
});

test("the status stands beside the plate by the plate's measured width, and the second line stops short of the plate, the status or both", () => {
  assert.match(PHONE_ROWS, /li\.has-forks > \.srow:not\(\.nav, \.queued\) > :is\(\.tag, \.dot, \.glyph:not\(\[data-s="idle"\], \[data-s="dialog"\], \[data-task\]\)\) \{\n    inset-inline-end: calc\(8px \+ var\(--clean-plate-w, 44px\) \+ 8px\); \}/);
  const at = (re) => PHONE_ROWS.search(re);
  const plate = at(/li\.has-forks > \.srow > \.txt\[data-clean-prev\]::after \{ margin-inline-end: calc\(var\(--clean-plate-w, 44px\) \+ 12px\)/);
  const mark = at(/> \.txt\[data-clean-prev\]::after \{ margin-inline-end: calc\(var\(--clean-mark-w, 20px\) \+ 12px\)/);
  const both = at(/li\.has-forks > \.srow:has\(.*> \.txt\[data-clean-prev\]::after \{ margin-inline-end: calc\(var\(--clean-plate-w, 44px\) \+ 8px \+ var\(--clean-mark-w, 20px\) \+ 12px\)/);
  assert.ok(plate > 0 && mark > plate && both > mark, [plate, mark, both]);   // the rule for both comes last: the same weight, so the later wins
});

test("clean.js measures the plate and the status of a phone row before any edit of the pass, writes a width only when it changed, and clears them with the row", () => {
  assert.match(js, /const MARK = /);
  assert.match(js, /const ends = phone\(\) \? new Map\(\[\.\.\.rows\]\.map\(\(r\) => \[r, endWidths\(r\)\]\)\) : null;\n    for \(const r of rows\) \{/);   // all the reads, then the edits
  assert.match(js, /"--clean-plate-w"/);
  assert.match(js, /"--clean-mark-w"/);
  assert.match(js, /r\.style\.getPropertyValue\(name\) !== v/);   // a style write wakes the list's observer: not twice the same
  assert.match(js, /for \(const k of \["--clean-ago-w", "--clean-plate-w", "--clean-mark-w"\]\) r\.style\.removeProperty\(k\);/);
  assert.match(js, /new ResizeObserver\(/);   // a list that was off the screen measures again when it comes back
  assert.match(js, /if \(w !== lw\) \{ lw = w; if \(on\(\) && phone\(\)\) rowDetail\(\);/);
});

test("a counter of more than 99 reads 99+ on a phone only", () => {
  assert.match(js, /n = phone\(\) && k > 99 \? "99\+" : String\(k\)/);
});

test("the unread dot of a phone row is the list's 3 px in a 20 px box, not a bigger one", () => {
  assert.match(css, /html\.th-clean\.th-clean-detail #list \.srow > \.dot \{ width: 20px; height: 20px; \}/);
  assert.doesNotMatch(css, /th-clean-detail #list \.srow > \.dot::before \{ width: 8px/);
});

test("time words: English by default (AGO), the page's words when given, the count passed to them", () => {
  assert.equal(AGO.now, "now");
  assert.deepEqual([AGO.m(3), AGO.h(4), AGO.d(5)], ["3m", "4h", "5d"]);
  assert.equal(agoText({ state: "idle", since: NOW - 180 }, NOW, AGO), agoText({ state: "idle", since: NOW - 180 }, NOW));
  assert.equal(agoText({ state: "idle", since: NOW - 180 }, NOW, WORDS), "3 Min.");
  assert.equal(agoText({ state: "idle", since: NOW - 3 * 3600 }, NOW, WORDS), "3 Std.");
  assert.equal(agoText({ state: "idle", since: NOW - 2 * 86400 }, NOW, WORDS), "2 T.");
  assert.equal(agoText({ state: "idle", since: NOW - 10 }, NOW, WORDS), "jetzt");
  assert.equal(agoText({ state: "busy", since: NOW - 7200 }, NOW, WORDS), "jetzt");
});

test("clean.js takes the time words from the catalogs (web.clean.ago_*) with English as the fallback", () => {
  assert.match(js, /import \{[^}]*\bAGO\b[^}]*\} from "\.\/rows\.js"/);
  assert.match(js, /now: T\("web\.clean\.ago_now", AGO\.now\)/);
  for (const k of ["m", "h", "d"]) assert.match(js, new RegExp(`${k}: \\(count\\) => T\\("web\\.clean\\.ago_${k}", AGO\\.${k}\\(count\\), \\{ count \\}\\)`));
  assert.match(js, /detailOf\(s, now, WORDS, liveLine\(s, captionOf\(r\)\), phone\(\)\)/);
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
  assert.deepEqual(detailOf(s, NOW, AGO), { prev: "Fixed the flash on reload", ago: "2m", cwd: s.cwd });
  assert.deepEqual(detailOf(s, NOW, WORDS), { prev: "Fixed the flash on reload", ago: "2 Min.", cwd: s.cwd });
  assert.equal(detailOf({ ...s, out_head: null, gist: { text: "The gist of the turn" } }, NOW, AGO).prev, "The gist of the turn", "an executor that never wrote to the owner: the gist of its turn");
  assert.deepEqual(detailOf({ ...s, out_head: null }, NOW, AGO), { prev: "", ago: "2m", cwd: s.cwd });
  assert.deepEqual(detailOf({ ...s, cwd: "", out_head: undefined }, NOW, AGO), { prev: "", ago: "2m", cwd: "" });
  const ans = { ...s, unread: true, owner_reply: 7, seen: 5, reply_head: "Opened the MR" };
  assert.equal(detailOf(ans, NOW, AGO).prev, "Opened the MR", "an unread answer to the owner: the answer, not a later result");
  assert.equal(detailOf({ ...ans, seen: 7 }, NOW, AGO).prev, "Fixed the flash on reload", "the answer read: the last result");
  assert.equal(detailOf({ ...ans, owner_out: 7 }, NOW, AGO).prev, "Fixed the flash on reload", "the answer is the last result: its own line");
  assert.deepEqual(detailOf({ ...s, kind: "hub" }, NOW, AGO), { prev: "Fixed the flash on reload", ago: "", cwd: "" });
  assert.deepEqual(detailOf({ ...s, kind: "hub" }, NOW, AGO, "", true), { prev: "Fixed the flash on reload", ago: "2m", cwd: "" }, "on a phone every row has its time, the hub's too");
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

test("time in a row is the time the list is sorted by: a result that arrived without a state change is \"now\", not the old since", () => {
  assert.equal(agoText({ state: "idle", since: NOW - 20 * 86400, out_head_ts: NOW - 30 }, NOW), "now");
  assert.equal(agoText({ state: "idle", since: NOW - 3 * 3600, out_head_ts: NOW - 7200 }, NOW), "2h", "the later of the two wins");
  assert.equal(agoText({ state: "idle", since: NOW - 3600, out_head_ts: NOW - 7200 }, NOW), "1h", "an older result does not make it older");
  assert.equal(agoText({ state: "idle", since: NOW - 3 * 3600, out_head_ts: NOW - 60 }, NOW), "1m");
});
