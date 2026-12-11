import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { PALETTE, hubColor } from "../shell/hubcolor.mjs";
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

test("the list's tile and the colours given to the hub's window", () => {
  const page = read("shell", "index.html"), app = read("shell", "app.js");
  assert.match(page, /\n {2}\.hubicon \{ background: var\(--hc, var\(--primary\)\) url\("hubmark\.svg"\)/);
  assert.match(app, /el\("span", \{ class: "hubicon", style: `--hc: \$\{hubColor\(r\.id\)\}`/, "the row's tile");
  assert.match(app, /\.map\(\(h\) => \(\{ id: h\.id, name: h\.name \|\| h\.id, color: hubColor\(h\.id\) \}\)\)/, "the window's list of hubs");
  assert.ok(fs.existsSync(path.join(here, "..", "shell", "hubmark.svg")));
});
