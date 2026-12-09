// The time in a row of the session list, as a messenger writes it (Telegram): today — the clock ("16:58", "4:58 PM" in a 12-hour
// locale), the last six days — the short weekday ("Mon"), earlier — the day and the short month ("3 Dec"), another year — with the
// year ("3 Dec 2025"). Words come from the browser's Intl in the page's language, so there is nothing to translate; the rule is
// one for every list the page draws (the core's "Now" list, Clean's detailed list). "A day" is a calendar day in the time zone,
// not 24 hours: a message of 23:50 is "yesterday" at 00:10.
// No DOM: Clean's tests import it in Node, with a fixed `now` and an explicit time zone.
import { clockOptions } from "./clock.js";

// one set of formatters per locale and zone; made again after a minute: a formatter keeps the zone it was made in, and the
// computer may have moved to another one (the same as dom.js and clock.js do)
let sets = new Map(), setsAt = 0;
function formats(locale, timeZone) {
  if (Math.abs(Date.now() - setsAt) > 60000) { sets = new Map(); setsAt = Date.now(); }
  const key = `${locale || ""}|${timeZone || ""}`;
  let f = sets.get(key);
  if (!f) {
    const make = (o) => new Intl.DateTimeFormat(locale || undefined, { timeZone, ...o });
    f = {
      hm: make(clockOptions(locale)),
      weekday: make({ weekday: "short" }),
      date: make({ day: "numeric", month: "short" }),
      dateYear: make({ day: "numeric", month: "short", year: "numeric" }),
      ymd: new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }),   // 2026-12-09: the calendar day
    };
    sets.set(key, f);
  }
  return f;
}

// the calendar day of a moment: [year, number of the day since 1970], in the zone of the formatters
const dayOf = (f, date) => {
  const [y, m, d] = f.ymd.format(date).split("-").map(Number);
  return [y, Date.UTC(y, m - 1, d) / 86400000];
};

// a short label has no dot at its end ("Dec." → "Dec", "Mo." → "Mo"); a date with a year is left as the locale writes it
const trim = (s) => s.replace(/\.$/, "");

// ts, now — seconds; locale — the page's language; timeZone — the zone of the page unless a test names one. Not a time — ""
export function listTime(ts, now, locale, timeZone) {
  if (typeof ts !== "number" || !Number.isFinite(ts) || !Number.isFinite(now)) return "";
  const f = formats(locale, timeZone), date = new Date(ts * 1000);
  const [y, day] = dayOf(f, date), [ny, nowDay] = dayOf(f, new Date(now * 1000));
  const back = nowDay - day;   // calendar days ago; a clock a little ahead of the core gives today, not a negative
  if (back <= 0) return f.hm.format(date);
  if (back < 7) return trim(f.weekday.format(date));
  return y === ny ? trim(f.date.format(date)) : f.dateYear.format(date);
}
