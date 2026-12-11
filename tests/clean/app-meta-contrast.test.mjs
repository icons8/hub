// The time of a message and the header's "idle" word are pale on a phone: 2:1 and 2.3:1 against what they stand on. On a phone
// (max-width: 760px) both take their own tokens, one step darker (3:1 and better), and a computer keeps the values it had:
// --c-meta is --c-t3 and --c-free-t is --c-free outside the phone's block. clean.css is read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const css = fs.readFileSync(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "clean.css"), "utf8").replace(/\r\n/g, "\n");   // a Windows checkout: CRLF
const phone = (() => {
  const i = css.indexOf("@media (max-width: 760px) {\n  html.th-clean { --c-meta:");
  assert.ok(i >= 0, "the phone's block of the two tokens");
  return css.slice(i, css.indexOf("\n}", i));
})();
const rule = (sel) => {
  const out = [];
  for (let i = css.indexOf(sel + " {"); i >= 0; i = css.indexOf(sel + " {", i + 1)) out.push(css.slice(i, css.indexOf("}", i)));
  assert.ok(out.length, sel);
  return out.join("\n");
};
const lum = (rgb) => {
  const [r, g, b] = rgb.map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const over = (fg, alpha, bg) => fg.map((v, i) => v * alpha + bg[i] * (1 - alpha));

test("on a phone the time is 3:1 and better on every plate it stands on, in light and in dark", () => {
  const m = /--c-meta: light-dark\(rgb\(0 0 0 \/ ([\d.]+)\), rgb\(255 255 255 \/ ([\d.]+)\)\)/.exec(phone);
  assert.ok(m, "light black, dark white, both with an alpha");
  const [whiteInk, blackInk] = [[255, 255, 255], [0, 0, 0]];
  // light: the white card and your own bubble (5.5% black over it, the darkest plate); dark: black and the bubble (#2a2a2c)
  for (const bg of [[255, 255, 255], [241, 241, 241]]) assert.ok(ratio(over(blackInk, +m[1], bg), bg) >= 3, `light over ${bg}`);
  for (const bg of [[0, 0, 0], [42, 42, 44]]) assert.ok(ratio(over(whiteInk, +m[2], bg), bg) >= 3, `dark over ${bg}`);
});

test("on a phone the idle word is #168a33 in light (3:1 on its plate) and the dark theme's green as it was", () => {
  assert.match(phone, /--c-free-t: light-dark\(#168a33, #4cd46a\)/);
  assert.match(css, /--c-free: light-dark\(#1fb141, #4cd46a\)/, "dark stays the same green");
  const plate = over([31, 177, 65], 0.10, [255, 255, 255]);
  assert.ok(ratio([0x16, 0x8a, 0x33], plate) >= 3);
});

test("a computer keeps what it had: outside the phone's block the tokens are --c-t3 and --c-free", () => {
  const root = css.slice(css.indexOf("html.th-clean {"), css.indexOf("\n}", css.indexOf("html.th-clean {")));
  assert.match(root, /--c-meta: var\(--c-t3\); --c-free-t: var\(--c-free\);/);
  assert.match(root, /--c-t3: light-dark\(rgb\(0 0 0 \/ 0\.28\), rgb\(255 255 255 \/ 0\.30\)\)/, "--c-t3 itself is not changed");
});

test("the time of a message and the idle word read the tokens; the unavailable keep --c-t3", () => {
  assert.match(rule("html.th-clean .row .meta"), /color: var\(--c-meta\)/);
  assert.match(rule("html.th-clean :is(.row.from > .b, .reply-box) > .meta"), /color: var\(--c-meta\)/);
  assert.match(rule('html.th-clean main > .head .pill:is([data-s="idle"], .idle, .free)'), /color: var\(--c-free-t\)/);
  assert.match(rule("html.th-clean .btn:disabled"), /color: var\(--c-t3\)/);
});
