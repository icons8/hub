// The days of the schedule's calendar (js/caldays.js): what a week and a month hold, a step back and forth, the names.
import test from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { pathToFileURL } from "node:url";

const D = await import(pathToFileURL(path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "js", "caldays.js")).href);

test("a week crosses the year, a month takes whole weeks", () => {
  const week = D.daysOf("week", "2026-12-30");
  assert.deepEqual([week[0], week[6]], ["2026-12-28", "2027-01-03"]);
  assert.deepEqual([D.daysOf("week", "2026-12-30", 7)[0], D.daysOf("week", "2026-12-30", 6)[0]], ["2026-12-27", "2026-12-26"]);
  const month = (iso) => { const l = D.daysOf("month", iso); return [l.length, l[0], l.at(-1)]; };
  assert.deepEqual(month("2026-12-30"), [35, "2026-11-30", "2027-01-03"]);
  assert.deepEqual(month("2027-02-10"), [28, "2027-02-01", "2027-02-28"]);
  assert.deepEqual(month("2027-05-31"), [42, "2027-04-26", "2027-06-06"]);
});

test("a step of a month stays inside the month it goes to", () => {
  assert.equal(D.shift("month", "2027-01-31", 1), "2027-02-28");
  assert.equal(D.shift("month", "2026-12-31", 1), "2027-01-31");
  assert.equal(D.shift("month", "2027-01-15", -1), "2026-12-15");
  assert.equal(D.shift("week", "2026-12-30", 1), "2027-01-06");
  assert.equal(D.shift("day", "2027-03-01", -1), "2027-02-28");
});

test("a day belongs to the owner's zone, a clock change included", () => {
  const at = (iso) => Date.parse(iso) / 1000;
  assert.equal(D.dayIn(at("2026-12-30T23:30:00Z"), "Europe/Paris"), "2026-12-31");
  assert.equal(D.dayIn(at("2026-12-30T23:30:00Z"), "America/New_York"), "2026-12-30");
  assert.equal(D.dayIn(at("2027-03-28T21:59:00Z"), "Europe/Paris"), "2027-03-28");
  assert.equal(D.dayIn(at("2027-03-28T22:00:00Z"), "Europe/Paris"), "2027-03-29");
  assert.equal(D.zoneOk("Nowhere/Land"), undefined);
});

test("the year stands only for another year, and never twice on the join of two", () => {
  const week = (iso, today) => D.title("week", "en", iso, D.daysOf("week", iso), today);
  assert.equal(week("2026-12-30", "2026-12-30"), "December 28 – January 3");
  assert.match(week("2027-01-05", "2026-12-30"), /^January 4\s*–\s*10, 2027$/);
  assert.equal(D.dayTitle("en", "2026-12-30", "2026-12-29"), "Wednesday, December 30");
  assert.match(D.dayTitle("en", "2027-01-01", "2026-12-29"), /2027$/);
  for (const lang of ["ru", "uk"]) assert.match(D.title("month", lang, "2026-12-30", [], "2026-12-29"), / 2026$/, lang);   // no word after the year
});

test("only a real day is a day", () => {
  assert.deepEqual(["2026-12-30", "2026-02-30", "today", "", null, "1999-12-31", "2100-01-01"].map(D.dayOk), [true, false, false, false, false, false, false]);
});
