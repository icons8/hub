// The loading skeletons' band: how long one sweep takes is one value, the CSS variable --sk-sweep; the animation runs on it and
// js/skeleton.js reads it for the phase of a rebuilt band, so the two cannot drift apart. clean.css and skeleton.js are read as text.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const STATIC = path.join(import.meta.dirname, "..", "..", "modules", "web", "static");
const css = fs.readFileSync(path.join(STATIC, "clean", "clean.css"), "utf8");
const js = fs.readFileSync(path.join(STATIC, "js", "skeleton.js"), "utf8");

test("the early track is hidden outside a phone by a rule that outweighs the track's own display, not by the order of the files", () => {
  const bare = css.replace(/\/\*[\s\S]*?\*\//g, "");
  assert.match(bare, /(^|\n)\.sk-list, \.sk-lim, \.active-bar\.sk-tabs \{ display: none; \}/, "off by default with two classes");
  const phone = bare.slice(bare.indexOf("@media (max-width: 760px) {", bare.indexOf(".active-bar.sk-tabs")));
  assert.match(phone, /html\.th-clean \.active-bar\.sk-tabs \{ display: flex; \}/, "on again on a phone, heavier than the rule that hides it");
});

test("the length of a sweep is written once, in the variable, and the animation and the script both take it from there", () => {
  const set = css.match(/--sk-sweep:\s*([\d.]+m?s)/g) || [];
  assert.equal(set.length, 1, "one place sets it");
  assert.match(css, /animation:\s*sk-shine var\(--sk-sweep\) linear infinite/, "the band runs on the variable");
  const bare = css.slice(css.indexOf("Loading skeletons")).replace(/\/\*[\s\S]*?\*\//g, "");
  assert.doesNotMatch(bare.replace(/--sk-sweep:[^;]*;/, ""), /\b1\.4s\b|\b1400ms\b/, "no second copy of the length in the skeleton rules");
  assert.match(js, /getPropertyValue\("--sk-sweep"\)/, "the script reads the same variable");
  assert.doesNotMatch(js.replace(/\/\/.*$/gm, ""), /\b1400\b|\b1\.4\b/, "and has no number of its own");
});
