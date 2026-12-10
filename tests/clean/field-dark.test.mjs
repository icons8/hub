// The message field in dark Clean sits one step lighter than the feed and has no border: the card was the same #1c1c1f as the
// feed, so its edge showed only by the shadow (1.08:1). Light Clean keeps the card color. No browser: read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const DIR = path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean");
const css = fs.readFileSync(path.join(DIR, "clean.css"), "utf8");
const palette = fs.readFileSync(path.join(DIR, "palette.css"), "utf8");
const dark = palette.split(":root.th-clean.th-clean-dark")[1].split("}")[0];
const darkBackground = /--background: (#[0-9a-f]{6})/i.exec(dark)?.[1];
const darkCard = /--card: (#[0-9a-f]{6})/i.exec(dark)?.[1];
const field = /--c-field-bg: light-dark\(([^,]+), (#[0-9a-f]{6})\)/i.exec(css);

test("the field fill is a light-dark token: the card in light, #2c2c2e in dark", () => {
  assert.ok(field, "--c-field-bg is a light-dark pair");
  assert.equal(field[1], "var(--card)", "light keeps the card color");
  assert.equal(field[2].toLowerCase(), "#2c2c2e");
  assert.notEqual(field[2].toLowerCase(), darkBackground, "dark: not the feed color");
  assert.notEqual(field[2].toLowerCase(), darkCard, "dark: not the card color");
});

test("the composer takes the token, keeps the shadow and has no border", () => {
  const rule = /^html\.th-clean \.composer \{([^}]*)\}/m.exec(css)?.[1];
  assert.ok(rule, "the .composer rule is found");
  assert.match(rule, /background: var\(--c-field-bg\)/);
  assert.match(rule, /box-shadow: var\(--c-field\)/);
  assert.match(rule, /border: 0/);
});

test("no composer rule takes its fill from the card: the field's states keep the field color", () => {
  const rules = [...css.matchAll(/^[ \t]*(html\.th-clean (?:form)?\.composer[^{]*)\{([^}]*)\}/gm)];
  assert.ok(rules.length > 10, "the composer rules are found");
  const bad = rules.filter(([, , body]) => /background[^;]*var\(--card\)/.test(body)).map(([, sel]) => sel.trim());
  assert.deepEqual(bad, []);
});

test("the shadow token is the one it was", () => {
  assert.match(css, /--c-field: 0 0 2px light-dark\(#18181b12, #00000066\), 0 2px 4px light-dark\(#18181b0a, #0000004d\), 0 8px 20px light-dark\(#18181b1f, #00000080\);/);
});
