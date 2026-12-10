import assert from "node:assert/strict";
import { test } from "node:test";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { MAX_BYTES, base64Of, chooseCode, pictureOf } from "../shell/qrpick.mjs";
import { collect } from "../tools/i18n.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const PIN = "A".repeat(43);
const PAIR = `https://connect.example.test/pair#v=1&s=s1.example.test&r=${"abcdefghijklmnopqrstuvwxyz"}&k=${PIN}&t=${"b".repeat(22)}&n=Maps`;
const OPEN = "icons8-hub://open?hub=abcdefghijklmnopqrstuvwxyz";

test("the first picture among the files is taken, a file that is not one is skipped", () => {
  const png = { type: "image/png", size: 1000 };
  assert.equal(pictureOf([{ type: "text/plain", size: 5 }, png]), png);
  assert.equal(pictureOf([{ type: "application/pdf", size: 5 }]), null);
  assert.equal(pictureOf([]), null);
  assert.equal(pictureOf(null), null);
  assert.equal(pictureOf(undefined), null);
  assert.equal(pictureOf([{ size: 1 }, null]), null, "no type: not a picture");
});

test("a picture bigger than the app reads is refused whole, not skipped for the next one", () => {
  const big = { type: "image/png", size: MAX_BYTES + 1 };
  const ok = { type: "image/png", size: MAX_BYTES };
  assert.equal(pictureOf([big, { type: "image/png", size: 10 }]), null);
  assert.equal(pictureOf([ok]), ok);
});

test("of the codes in a picture the hub's own goes on; a foreign one only when it is alone", () => {
  assert.equal(chooseCode([PAIR]), PAIR);
  assert.equal(chooseCode(["https://example.test/menu", PAIR]), PAIR, "a code of the room beside the hub's");
  assert.equal(chooseCode(["https://example.test/menu", OPEN]), OPEN);
  assert.equal(chooseCode(["https://example.test/menu", "second"]), "https://example.test/menu", "none is the hub's: the first, refused later as the scanner's string is");
  assert.equal(chooseCode([]), undefined);
  assert.equal(chooseCode(null), undefined);
  assert.equal(chooseCode([42, "", null, PAIR]), PAIR);
  const old = `icons8-hub://pair?v=1&s=s1.example.test&r=${"abcdefghijklmnopqrstuvwxyz"}&k=${PIN}&t=${"b".repeat(22)}`;
  assert.equal(chooseCode([old, PAIR]), PAIR, "the old scheme is refused off a picture: the https code beside it wins");
  assert.equal(chooseCode([old]), old, "alone it goes on, to be refused in words");
});

test("the base64 of a data URL, nothing else", () => {
  assert.equal(base64Of("data:image/png;base64,iVBORw0KGgo="), "iVBORw0KGgo=");
  assert.equal(base64Of("data:;base64,QQ=="), "QQ==");
  assert.equal(base64Of("data:image/png,rawtext"), "");
  assert.equal(base64Of("https://x.example.test/;base64,QQ=="), "");
  assert.equal(base64Of(null), "");
});

test("the Mac's pairing words are in every language the app speaks", () => {
  const keys = ["mobile.pair.drop_title", "mobile.pair.drop_hint", "mobile.pair.paste", "mobile.pair.choose",
    "mobile.pair.err_image"];
  const all = collect(path.join(here, "..", "..", "i18n"));
  for (const [lang, texts] of Object.entries(all)) {
    for (const k of keys) assert.ok(texts[k], `${lang}: ${k}`);
    // the middle dot is not a separator in the app's texts
    for (const k of keys) assert.ok(!texts[k].includes(String.fromCharCode(0xb7)), `${lang}: ${k} has a middle dot`);
  }
  assert.ok(Object.keys(all).length >= 12);
});
