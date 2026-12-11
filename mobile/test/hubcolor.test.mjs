import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { COLORS, PALETTE, assign, hubColor, hubColors } from "../shell/hubcolor.mjs";
import { check, contrast, SURFACES } from "../tools/hubcolors.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const read = (...p) => fs.readFileSync(path.join(here, "..", ...p), "utf8");

test("the palette holds: 3:1 on every surface of the app and under the white mark, apart for the eye", () => {
  assert.ok(PALETTE.length >= 8 && PALETTE.length <= 10, "eight to ten colours");
  assert.equal(new Set(PALETTE).size, PALETTE.length);
  assert.deepEqual(check(), []);
});

test("the check itself fails what it should: a pale colour, and two that are one", () => {
  assert.ok(check(["#ffd54f"]).some((m) => m.includes("light card")), "yellow vanishes on white");
  assert.ok(check(["#222233"]).some((m) => m.includes("dark card")), "near black vanishes on the dark plate");
  assert.ok(check(["#3b6fe0", "#3d70e1"]).some((m) => m.includes("and")), "twins");
  assert.ok(contrast("#000000", "#ffffff") > 20.9 && contrast("#777777", "#777777") === 1);
  assert.deepEqual(Object.keys(SURFACES), ["light bg", "light card", "dark bg", "dark card"]);
});

test("a hub's colour comes from its id alone: the same id, the same colour, on any phone", () => {
  // fixed values: the shell hands this colour to iOS and Android, so a change here recolours every hub of every phone
  const golden = { alpha: "#8a4fd6", beta: "#0a8a78", gamma: "#c76a00", delta: "#d03a3a",
    abcdefghijklmnopqrstuvwxyz: "#d0489c", "https://hub.example.test": "#0a8a78", "héllo": "#3b6fe0" };
  for (const [id, want] of Object.entries(golden)) assert.equal(hubColor(id), want, id);
  assert.equal(hubColor("alpha"), hubColor("alpha"));
  assert.ok(PALETTE.includes(hubColor("")) && PALETTE.includes(hubColor(null)), "no id: still a colour of the palette");
});

test("the colours spread over the palette evenly enough", () => {
  const n = {};
  for (let i = 0; i < 2000; i++) n[hubColor(`hub-${i}`)] = (n[hubColor(`hub-${i}`)] || 0) + 1;
  assert.equal(Object.keys(n).length, PALETTE.length, "every colour is used");
  for (const [c, k] of Object.entries(n)) assert.ok(k > 120 && k < 280, `${c}: ${k} of 2000`);
});

const memory = (start = {}) => {
  const m = new Map(Object.entries(start));
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), m };
};
// ids whose first choice is the same colour (found by the hash, so the cases below stand on it): 4 of them
const same = (() => {
  const by = {};
  for (let i = 0; i < 200; i++) (by[hubColor(`h${i}`)] ||= []).push(`h${i}`);
  return Object.values(by).find((l) => l.length >= 4).slice(0, 4);
})();

test("a phone's hubs get different colours: a hub whose colour is held takes the next free one round from its own", () => {
  const ids = ["alpha", ...same.slice(0, 2), "beta", same[3]];
  const got = assign({}, ids);
  assert.equal(new Set(Object.values(got)).size, ids.length, "five hubs, five colours");
  assert.equal(got[same[0]], hubColor(same[0]), "the first of a pair keeps its first choice");
  const i = PALETTE.indexOf(got[same[1]]), j = PALETTE.indexOf(hubColor(same[1]));
  assert.ok(i !== j && ((i - j + 10) % 10) <= 3, "the second of a pair stands a few steps on, round the palette");
  assert.deepEqual(assign({}, ["alpha"]), { alpha: hubColor("alpha") }, "one hub: its own first choice, as before");
});

test("what was given stays: a hub removed gives its colour back and the others keep theirs, a new one takes the freed one", () => {
  const [a, b, c, d] = same;
  const four = assign({}, [a, b, c, d]);
  const without = assign(four, [a, c, d]);   // b is gone
  assert.deepEqual(without, { [a]: four[a], [c]: four[c], [d]: four[d] }, "the others do not move");
  const again = assign(without, [a, c, d, b]);   // b comes back: the free colour of the same first choice is its own again
  assert.equal(again[b], four[b]);
  assert.deepEqual(assign(four, []), {}, "none left, none kept");
  assert.deepEqual(assign(four, [a, a, c]), { [a]: four[a], [c]: four[c] }, "an id twice is one hub");
  // a kept colour that is not of the palette (a hand-edited store, a later palette) is given anew
  assert.ok(PALETTE.includes(assign({ x: "#123456" }, ["x"]).x));
  assert.ok(PALETTE.includes(assign({ x: 7 }, ["x"]).x));
});

test("more hubs than colours: every colour is used before one is used twice", () => {
  const ids = Array.from({ length: 11 }, (_, i) => `hub-${i}`);
  const got = assign({}, ids), n = {};
  for (const c of Object.values(got)) n[c] = (n[c] || 0) + 1;
  assert.equal(Object.keys(n).length, PALETTE.length, "all ten in use");
  assert.equal(Math.max(...Object.values(n)), 2, "the eleventh makes one repeat");
  const many = assign({}, Array.from({ length: 25 }, (_, i) => `hub-${i}`)), m = {};
  for (const c of Object.values(many)) m[c] = (m[c] || 0) + 1;
  assert.ok(Math.max(...Object.values(m)) - Math.min(...Object.values(m)) <= 1, "25 hubs: five colours twice at most three times");
});

test("the colours are kept in a key of their own; a list from before the colours gets them once", () => {
  const ids = [...same, "alpha"];
  const s = memory({ "hubs.v1": JSON.stringify(ids.map((id) => ({ id, web: "http://127.0.0.1:1" }))) });   // no colours yet
  const first = hubColors(s, ids);
  assert.equal(new Set(Object.values(first)).size, 5);
  assert.deepEqual(JSON.parse(s.m.get(COLORS)), first, "kept");
  assert.deepEqual(hubColors(s, ids), first, "the same on the next look");
  // an older build rewrites the list of hubs whole (hubs.v1) and knows nothing of the key: the colours are still there
  s.setItem("hubs.v1", JSON.stringify(ids.map((id) => ({ id, web: "http://127.0.0.1:2" }))));
  assert.deepEqual(hubColors(s, ids), first, "after an older build's rewrite");
  // ... and it removed a hub meanwhile, then the hub is paired again: the others keep their colours
  const rest = ids.slice(1);
  assert.deepEqual(hubColors(s, rest), Object.fromEntries(rest.map((id) => [id, first[id]])));
  assert.deepEqual(hubColors(s, ids), first, "the hub is back: its old colour was free, it takes it again");
  // a broken or foreign value in the key is no colours kept; a storage that fails still gives colours
  for (const bad of ["{not json", "[1,2]", "null", "7"]) assert.deepEqual(hubColors(memory({ [COLORS]: bad }), ids), first, bad);
  const broken = { getItem() { throw new Error("blocked"); }, setItem() { throw new Error("full"); } };
  assert.deepEqual(hubColors(broken, ids), first);
});

test("no hubs read is no hubs removed; names of Object are ids; a colour held twice is given anew while another is free", () => {
  const ids = [...same, "alpha"];
  const s = memory({});
  const first = hubColors(s, ids);
  assert.deepEqual(hubColors(s, []), {}, "a list that read as empty gives no colours ...");
  assert.deepEqual(JSON.parse(s.m.get(COLORS)), first, "... and does not wipe the kept ones: they come back with the list");
  assert.deepEqual(hubColors(s, ids), first);
  const odd = assign({}, ["constructor", "toString", "__proto__", "hasOwnProperty"]);
  assert.equal(Object.keys(odd).length, 4);
  for (const c of Object.values(odd)) assert.ok(PALETTE.includes(c), String(c));
  assert.equal(new Set(Object.values(odd)).size, 4);
  const twice = assign({ a: PALETTE[0], b: PALETTE[0], c: PALETTE[0] }, ["a", "b", "c"]);
  assert.equal(twice.a, PALETTE[0], "the first keeps it");
  assert.equal(new Set(Object.values(twice)).size, 3, "the others are given anew");
  const full = assign(Object.fromEntries(Array.from({ length: 12 }, (_, i) => [`h${i}`, PALETTE[i % 10]])), Array.from({ length: 12 }, (_, i) => `h${i}`));
  assert.equal(full.h10, PALETTE[0], "no free colour left: what was kept stays, twice");
});

test("the list's tile and the colours given to the hub's window", () => {
  const page = read("shell", "index.html"), app = read("shell", "app.js");
  assert.match(page, /\n {2}\.hubicon \{ background: var\(--hc, var\(--primary\)\) url\("hubmark\.svg"\)/);
  assert.match(app, /el\("span", \{ class: "hubicon", style: `--hc: \$\{color\}`/, "the row's tile");
  assert.match(app, /const colors = hubColors\(localStorage, hubs\.map\(\(h\) => h\.id\)\);/, "the list's colours");
  assert.match(app, /color: colors\[h\.id\] \}\)\);/, "the window's list of hubs");
  assert.ok(fs.existsSync(path.join(here, "..", "shell", "hubmark.svg")));
});
