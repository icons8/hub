// The selected half of a switch ("All | Now" over the list, .seg) stands out of its track in dark too. --background there is
// all but the track's own colour, so the plate was not seen (1.03:1); in light it stays the white plate. The dark plate is a
// soft grey: it reads against the track, and is darker than --c-line-strong, which is brighter than the rest of the dark page.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const css = fs.readFileSync(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "clean.css"), "utf8")
  .replace(/\r\n/g, "\n");
const rule = (sel) => {
  const at = css.indexOf(`\nhtml.th-clean ${sel} {`);
  assert.ok(at >= 0, sel);
  return css.slice(at, css.indexOf("}", at));
};
/** The dark value of a token: the white's alpha, `rgb(255 255 255 / 0.18)` -> 0.18. */
const darkAlpha = (name) => {
  const m = css.match(new RegExp(`${name}: light-dark\\(.*?, rgb\\(255 255 255 / ([\\d.]+)\\)\\);`));
  assert.ok(m, name);
  return Number(m[1]);
};
const over = (alpha, under) => 255 * alpha + under * (1 - alpha);
const lum = (v) => (v / 255 <= 0.04045 ? v / 255 / 12.92 : ((v / 255 + 0.055) / 1.055) ** 2.4);
const contrast = (a, b) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);

for (const sel of ['.active-bar button[aria-pressed="true"]', '.seg button[aria-pressed="true"]']) {
  test(`the selected ${sel} takes the switch's own plate`, () => assert.match(rule(sel), /background: var\(--c-seg-on\);/));
}

test("in light the plate stays white, in dark it reads against the track and is softer than a strong line", () => {
  assert.match(css, /--c-seg-on: light-dark\(var\(--background\), /);
  const track = over(darkAlpha("--c-fill"), 0x12);   // --c-shell in dark is #121214
  const plate = over(darkAlpha("--c-seg-on"), track);
  assert.ok(contrast(plate, track) >= 1.6, `${contrast(plate, track).toFixed(2)}:1`);
  assert.ok(plate < over(darkAlpha("--c-line-strong"), track));
});
