import assert from "node:assert/strict";
import { test } from "node:test";

import { LINKS, cameraRefused, firstTime, forgetOldLinks, pairError, pairedHub, parseOpen, parsePair } from "../shell/pair.mjs";

const R = "abcdefghijklmnopqrstuvwxyz";
const K = "qX45uK3k7fz-mWhn-5nxtbCyYso2VhkTrAVrxuPgFxM";
const T = "Zm9vYmFyYmF6cXV4MTIzNA";
const link = (extra = "") => `icons8-hub://pair?v=1&s=s1.hub-connect.example.test&r=${R}&k=${K}&t=${T}&n=maps%20hub${extra}`;

const https = (extra = "") => `https://hub-connect.example.test/pair#v=1&s=s1.hub-connect.example.test&r=${R}&k=${K}&t=${T}&n=maps%20hub${extra}`;

test("the hub's QR is an https link, the code after #; the app's own scheme is marked as such", () => {
  // the audit (08.12): icons8-hub:// may be claimed by any app, and the camera hands the code to it. The QR is now
  // https://<the hub-connect host>/pair#…: the system gives it only to this app, and the shell reads the part after #
  assert.deepEqual(parsePair(https()), { s: "s1.hub-connect.example.test", r: R, k: K, t: T, n: "maps hub", legacy: false });
  assert.equal(parsePair(https("&dial=127.0.0.1:18943")).dial, "127.0.0.1:18943");
  assert.equal(parsePair(`http://127.0.0.1:8080/pair#${https().split("#")[1]}`).legacy, false);   // a test stand's server
  assert.equal(parsePair(link()).legacy, true);
  for (const bad of [https().replace("/pair#", "/pair?"), https().replace("/pair", "/other"),
    https().replace("https://", "http://"), https().replace("https://", "https://x:y@"), https().replace("#", "?a=1#")]) {
    assert.ok(parsePair(bad).error, bad);
  }
  assert.equal(parseOpen(https()), null);
});

test("a pairing link of the hub's QR is read whole, or not at all", () => {
  assert.deepEqual(parsePair(link()), { s: "s1.hub-connect.example.test", r: R, k: K, t: T, n: "maps hub", legacy: true });
  assert.equal(parsePair(link("&dial=127.0.0.1:18943")).dial, "127.0.0.1:18943");
  assert.equal(parsePair(link("&dial=203.0.113.5:443")).dial, undefined);
  assert.equal(parsePair(link().replace("v=1", "v=2")).error, "version");
  for (const bad of [link().replace(R, R.slice(1)), link().replace(K, K + "x"), link().replace(T, "short"),
    link().replace("s1.hub-connect.example.test", "evil.example/x"), link().replace("s1.hub-connect", "-s1")]) {
    assert.equal(parsePair(bad).error, "bad", bad);
  }
  assert.equal(parsePair("https://example.test/pair?v=1").error, "not_pair");
  assert.equal(parsePair(`icons8-hub://open?hub=${R}`).error, "not_pair");
  // control characters of a name never reach the screen
  assert.equal(parsePair(link().replace("maps%20hub", "a%0Ab%07")).n, "a b");
});

test("an open link only navigates, to a session or its question", () => {
  assert.deepEqual(parseOpen(`icons8-hub://open?hub=${R}&to=s/maps/q12`), { hub: R, to: "s/maps/q12" });
  assert.deepEqual(parseOpen(`icons8-hub://open?hub=${R}`), { hub: R, to: "" });
  for (const bad of [`icons8-hub://open?hub=x&to=s/maps`, `icons8-hub://open?hub=${R}&to=../settings`,
    `icons8-hub://open?hub=${R}&to=s/maps/q1?x=1`, link()]) {
    assert.equal(parseOpen(bad), null, bad);
  }
});

test("a link is acted on once: the stale launch intent of a cold start does not come back", async () => {
  const m = new Map();
  const s = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
  assert.equal(await firstTime(s, link()), true);
  assert.equal(await firstTime(s, link()), false);
  assert.equal(await firstTime(s, link("&x=1")), true);
  for (let i = 0; i < 30; i++) await firstTime(s, `icons8-hub://open?hub=${R}&to=s/m${i}`);
  assert.equal(JSON.parse(m.get(LINKS)).length, 20);
  m.set(LINKS, "{broken");
  assert.equal(await firstTime(s, link()), true);
});

test("the links seen are kept as hashes, and the whole links of earlier builds go", async () => {
  // the audit (08.12): a pairing link the person declined lay in storage whole, its code in it
  const m = new Map([["links.v1", JSON.stringify([https()])]]);
  const s = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
  await forgetOldLinks(s);
  assert.equal(m.has("links.v1"), false);
  const kept = m.get(LINKS);
  assert.ok(!kept.includes(T) && !kept.includes(K) && !kept.includes("pair"), kept);
  assert.match(JSON.parse(kept)[0], /^[0-9a-f]{64}$/);
  // the link of before is still seen: a cold start's replayed launch intent is not acted on again
  assert.equal(await firstTime(s, https()), false);
  assert.equal(await firstTime(s, https("&x=1")), true);
});

test("without the WebView's SHA-256 the links are still kept as hashes", async () => {
  const subtle = Object.getOwnPropertyDescriptor(globalThis.crypto, "subtle");
  Object.defineProperty(globalThis.crypto, "subtle", { value: undefined, configurable: true });
  try {
    const m = new Map();
    const s = { getItem: (k) => m.get(k) ?? null, setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k) };
    assert.equal(await firstTime(s, https()), true);
    assert.equal(await firstTime(s, https()), false);
    assert.match(JSON.parse(m.get(LINKS))[0], /^[0-9a-f]{64}$/);
  } finally {
    if (subtle) Object.defineProperty(globalThis.crypto, "subtle", subtle);
    else delete globalThis.crypto.subtle;
  }
});

test("the paired hub keeps the channel, the hub's name and its status address", () => {
  const h = pairedHub(parsePair(link("&dial=127.0.0.1:18943")), { device: "d".repeat(26), hub: "Main hub",
    status: "https://hub-connect.example.test/v1/route/" + R });
  assert.deepEqual(h, { id: R, name: "Main hub", channel: { s: "s1.hub-connect.example.test", k: K, dial: "127.0.0.1:18943" },
    device: "d".repeat(26), status: "https://hub-connect.example.test/v1/route/" + R });
  assert.equal(pairedHub(parsePair(link()), { status: "http://x" }).status, null);
});

test("the scanner's refusal of the camera is told from a closed scanner or another failure", () => {
  assert.equal(cameraRefused({ code: "OS-PLUG-BARC-0007", message: "anything" }), true);
  assert.equal(cameraRefused(new Error("Couldn't scan because camera access wasn't provided. Check your camera permissions")), true);
  assert.equal(cameraRefused(new Error("User denied camera permission")), true);
  assert.equal(cameraRefused({ code: "OS-PLUG-BARC-0006", message: "Couldn't scan because the process was cancelled." }), false);
  assert.equal(cameraRefused({ code: "OS-PLUG-BARC-0004", message: "Error while trying to scan code." }), false);
  assert.equal(cameraRefused(new Error("Permission denied to write the file")), false, "no camera in it");
  assert.equal(cameraRefused(undefined), false);
});

test("a pairing that failed says why in the words of its cause: no network on the phone is not a silent hub", () => {
  assert.equal(pairError("offline"), "mobile.shell.err_offline");
  assert.equal(pairError("unreachable"), "mobile.shell.err_unreachable");
  assert.equal(pairError("pair_token"), "mobile.pair.err_token");
  assert.equal(pairError("pair_rate"), "mobile.pair.err_rate");
  assert.equal(pairError("key_changed"), "mobile.shell.err_key_changed");
  assert.equal(pairError("whatever"), "mobile.pair.err_failed");
  assert.equal(pairError(undefined), "mobile.pair.err_failed");
});
