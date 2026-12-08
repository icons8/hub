// The blocks the theme builds out of the core's rows (the queue plate, the board's summary line) are made in the same microtask
// as the core's redraw, not only in the frame sweep: for the frame in between the rows stood as the core made them (the strip rows
// wrapped, 116 px instead of 32; the board without its 44 px summary line) and the field and the columns jumped there and back at
// every snapshot. Browserless: the structure of clean.js is read as text; tests/test_web_e2e.py (CleanTheme) watches it in a page.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const js = fs.readFileSync(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean", "clean.js"), "utf8");

test("a microtask observer builds the plate and the board summary, apart from the frame sweep", () => {
  const at = js.indexOf("const early = new MutationObserver");
  assert.ok(at > 0, "the observer is there");
  const body = js.slice(at, js.indexOf("early.observe(", at) + 80);
  assert.doesNotMatch(body, /requestAnimationFrame/, "it must not wait for a frame");
  assert.match(body, /queuePlate\(\)/);
  assert.match(body, /boardRecap\(\)/);
  assert.match(body, /early\.takeRecords\(\)/, "its own edits do not wake it again");
  assert.match(body, /if \(!on\(\)\) return;/, "only while the theme is on");
});

test("the frame sweep still runs both, for the changes the observer does not see", () => {
  const from = js.indexOf("const sweep = () => {"), sweep = js.slice(from, js.indexOf("\n  };", from));
  assert.match(sweep, /queuePlate\(\)/);
  assert.match(sweep, /boardRecap\(\)/);
});
