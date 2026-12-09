// The time of a row of a list (js/listtime.js): the clock today, the short weekday for the last six days, the date earlier, the year
// when it is another one. The Intl words are the page's language's; the zone is named in each call, so the tests read the same on
// every machine and at every hour (the "now" is a fixed number, not the wall clock).
import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";

const { listTime } = await import(pathToFileURL(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "js", "listtime.js")).href);
const at = (iso) => Date.parse(iso) / 1000;
const NOW = at("2026-12-09T16:58:00Z");   // a Wednesday
const L = (iso, locale = "en", zone = "UTC", now = NOW) => listTime(at(iso), now, locale, zone);

test("today is the clock, in the page's hour cycle: 24-hour for most languages, 12-hour for English", () => {
  assert.equal(L("2026-12-09T16:58:00Z", "ru"), "16:58");
  assert.equal(L("2026-12-09T00:00:00Z", "ru"), "00:00");
  assert.equal(L("2026-12-09T16:58:00Z", "de"), "16:58");
  assert.equal(L("2026-12-09T16:58:00Z", "en"), "4:58 PM");
  assert.equal(L("2026-12-09T09:05:00Z", "en"), "9:05 AM");
});

test("the last six days are the short weekday, in the page's language", () => {
  assert.equal(L("2026-12-08T10:00:00Z", "en"), "Tue");
  assert.equal(L("2026-12-08T10:00:00Z", "es"), "mar");
  assert.equal(L("2026-12-08T10:00:00Z", "de"), "Di");
  assert.equal(L("2026-12-08T10:00:00Z", "fr"), "mar");
  assert.equal(L("2026-12-03T23:59:00Z", "es"), "jue", "six days back is still the weekday");
});

test("a week back and earlier is the date with the short month; another year has the year; no dot at the end of a short label", () => {
  assert.equal(L("2026-12-02T10:00:00Z", "en"), "Dec 2", "the same weekday as today would read as today: a date");
  assert.equal(L("2026-12-02T10:00:00Z", "es"), "2 dic");
  assert.equal(L("2026-12-02T10:00:00Z", "de"), "2. Dez");
  assert.equal(L("2026-01-31T10:00:00Z", "es"), "31 ene");
  assert.equal(L("2025-12-31T10:00:00Z", "en"), "Dec 31, 2025");
  assert.equal(L("2025-12-31T10:00:00Z", "de"), "31. Dez. 2025");
});

test("a day is the calendar day of the zone, not 24 hours: the late evening of yesterday is a weekday after midnight", () => {
  const now = at("2026-12-09T00:10:00Z");
  assert.equal(L("2026-12-08T23:50:00Z", "en", "UTC", now), "Tue", "20 minutes ago, but yesterday");
  assert.equal(L("2026-12-09T00:05:00Z", "en", "UTC", now), "12:05 AM");
  // the same two moments in Tokyo (UTC+9) are both the morning of the 9th
  assert.equal(L("2026-12-08T23:50:00Z", "en", "Asia/Tokyo", now), "8:50 AM");
  // and in Los Angeles (UTC-8) "now" is the afternoon of the 8th: a message of 02:00 that day is today there, and a Tuesday only in UTC
  assert.equal(L("2026-12-08T10:00:00Z", "en", "America/Los_Angeles", now), "2:00 AM");
  assert.equal(L("2026-12-08T10:00:00Z", "en", "UTC", now), "Tue");
});

test("a clock a little ahead of the core and a time that is not one never break the list", () => {
  assert.equal(L("2026-12-09T17:00:00Z", "en"), "5:00 PM", "two minutes ahead: today");
  assert.equal(listTime(NaN, NOW, "en", "UTC"), "");
  assert.equal(listTime(undefined, NOW, "en", "UTC"), "");
  assert.equal(listTime("123", NOW, "en", "UTC"), "");
  assert.equal(listTime(at("2026-12-09T10:00:00Z"), NaN, "en", "UTC"), "");
});

test("one rule for the page: Clean's rows and the core's list both take their time from listtime.js", async () => {
  const fs = await import("node:fs");
  const root = path.join(import.meta.dirname, "..", "..", "modules", "web", "static");
  const rows = fs.readFileSync(path.join(root, "clean", "rows.js"), "utf8");
  const dom = fs.readFileSync(path.join(root, "js", "dom.js"), "utf8");
  const side = fs.readFileSync(path.join(root, "js", "sidebar.js"), "utf8");
  assert.match(rows, /import \{ listTime \} from "\.\.\/js\/listtime\.js"/);
  assert.match(dom, /export const listAgo = \(ts\) => listTime\(ts, Date\.now\(\) \/ 1000, locale\)/);
  assert.match(side, /el\("span", "now-ago list-time", listAgo\(since\)\)/, "the core's list uses the same rule as Clean's");
  assert.doesNotMatch(side, /now-ago[^\n]*\bago\(since\)/);
});
