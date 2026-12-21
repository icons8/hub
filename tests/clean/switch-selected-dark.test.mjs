// The selected half of a switch ("All | Now" over the list, .seg) stands out of its track in dark too. --background there is
// all but the track's own colour, so the plate was not seen (1.03:1); in light it stays the white plate.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const css = fs.readFileSync(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "clean.css"), "utf8")
  .replace(/\r\n/g, "\n");

for (const sel of ['.active-bar button[aria-pressed="true"]', '.seg button[aria-pressed="true"]', '.cu-seg[aria-pressed="true"]']) {
  test(`the selected ${sel} has a plate of its own in dark`, () => {
    const at = css.indexOf(`\nhtml.th-clean ${sel} {`);
    assert.ok(at >= 0, sel);
    assert.match(css.slice(at, css.indexOf("}", at)), /background: light-dark\(var\(--background\), var\(--c-line-strong\)\)/);
  });
}
