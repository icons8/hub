// The queue plate above the tokens tab (mockup "Queue strip"): in dark it has the tab's fill, and its expand arrow is a Forma chevron drawn by
// the theme, not a text symbol of the core. No browser: read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const ROOT = path.join(import.meta.dirname, "..", "..", "modules", "web", "static");
const css = fs.readFileSync(path.join(ROOT, "clean", "clean.css"), "utf8");
const strip = fs.readFileSync(path.join(ROOT, "js", "strip.js"), "utf8");

test("the plate takes the tab's fill in dark and the page in light, through its own token", () => {
  assert.match(css, /--c-queue-fill: light-dark\(transparent, var\(--c-tab-fill\)\)/);
  const plates = [...css.matchAll(/^[ \t]*html\.th-clean \.clean-queue \{([^}]*)\}/gm)].map((m) => m[1]).filter((b) => /background:/.test(b));
  assert.equal(plates.length, 2, "the plain and the blurred background of the plate");
  for (const body of plates) {
    assert.match(body, /linear-gradient\(var\(--c-queue-fill\), var\(--c-queue-fill\)\)/);
    assert.doesNotMatch(body, /var\(--c-fill\)/, "no longer the search/tab grey");
  }
});

test("the plate has no border and no shadow of its own", () => {
  const body = /^html\.th-clean \.clean-queue \{([^}]*)\}/m.exec(css)[1];
  assert.doesNotMatch(body, /border:\s*[^;]*\d|box-shadow:\s*(?!none)/);
});

test("the queue rows: a 16 icon and Geist 13.5/18", () => {
  assert.match(css, /\.clean-queue \.strip-row\[data-k="queue"\]::before \{ width: 16px; height: 16px;/);
  assert.match(css, /\.clean-queue \.strip-row\[data-k="queue"\] \{[^}]*font: 400 calc\(13\.5px \* var\(--c-rel\)\)\/calc\(18px \* var\(--c-rel\)\)/);
  assert.match(css, /\.clean-queue \.strip-toggle \{[^}]*font: 400 calc\(13\.5px \* var\(--c-rel\)\)\/calc\(18px \* var\(--c-rel\)\)/);
});

test("the expand arrow is the chevron node the theme draws as a Forma mask, not a symbol typed into the label", () => {
  const toggle = /function toggle\([^)]*\) \{([\s\S]*?)\n\}/.exec(strip)[1];
  assert.match(toggle, /chevron\(open\)/);
  assert.doesNotMatch(toggle, /▾|▸|CLOSED/, "no arrow symbol in the label");
  const rule = /^html\.th-clean :is\(([^)]*)\) \.chev, html\.th-clean \.chat-chev \{([^}]*)\}/m.exec(css);
  assert.ok(rule, "the shared chevron rule");
  assert.match(rule[1], /\.strip-toggle/);
  assert.match(rule[2], /font-size: 0/);
  assert.match(rule[2], /mask: url\("next-page\.svg"\)/);
});
