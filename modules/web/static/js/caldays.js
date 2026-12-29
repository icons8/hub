// The days of the schedule's calendar as "YYYY-MM-DD": what a week and a month hold, the way back and forth, and their
// names in the page's language. A day is a day of the hub's owner (the time zone comes with the runs), not the browser's:
// the arithmetic goes over dates in UTC, where every day has 24 hours. No page modules: tests/clean import it in Node.
const DAY = 86400000;
const utc = (iso) => new Date(iso + "T00:00:00Z");
const isoOf = (d) => d.toISOString().slice(0, 10);

export const dayOk = (iso) => /^2\d{3}-\d\d-\d\d$/.test(iso || "") && !Number.isNaN(utc(iso).getTime()) && isoOf(utc(iso)) === iso && iso < "2100";
export const addDays = (iso, n) => isoOf(new Date(utc(iso).getTime() + n * DAY));
export const dayNo = (iso) => utc(iso).getUTCDate();
export const monthOf = (iso) => iso.slice(0, 7);

// a time zone the browser does not know: its own (undefined)
const zones = new Map();
export function zoneOk(tz) {
  if (!zones.has(tz)) {
    let ok = !!tz;
    try { if (ok) new Intl.DateTimeFormat("en", { timeZone: tz }); } catch { ok = false; }
    zones.set(tz, ok);
  }
  return zones.get(tz) ? tz : undefined;
}

// the day a moment (seconds) falls on in the zone
export function dayIn(ts, tz) {
  const p = Object.fromEntries(new Intl.DateTimeFormat("en-US-u-ca-gregory-nu-latn", { timeZone: zoneOk(tz), year: "numeric", month: "2-digit", day: "2-digit" })
    .formatToParts(ts * 1000).map((x) => [x.type, x.value]));
  return `${p.year}-${p.month}-${p.day}`;
}

// the first day of a week, 1 (Monday) … 7: Monday for English and where the browser cannot tell
export function firstDay(locale) {
  if (/^en\b/.test(locale || "en")) return 1;
  try { const l = new Intl.Locale(locale); return (l.getWeekInfo?.() || l.weekInfo)?.firstDay || 1; } catch { return 1; }
}
const weekOf = (iso, first) => addDays(iso, -((utc(iso).getUTCDay() - first + 7) % 7));

// the days a view shows: one, seven, or the whole weeks of a month
export function daysOf(view, iso, first = 1) {
  if (view === "day") return [iso];
  if (view === "week") return Array.from({ length: 7 }, (_, i) => addDays(weekOf(iso, first), i));
  const a = weekOf(`${monthOf(iso)}-01`, first), end = addDays(shift("month", `${monthOf(iso)}-01`, 1), -1), out = [];
  for (let d = a; d <= end || out.length % 7; d = addDays(d, 1)) out.push(d);
  return out;
}

// the same place a period back or forth: the 31st goes to the last day of a shorter month
export function shift(view, iso, n) {
  if (view !== "month") return addDays(iso, view === "day" ? n : 7 * n);
  const d = utc(iso), y = d.getUTCFullYear(), m = d.getUTCMonth() + n, last = new Date(Date.UTC(y, m + 1, 0)).getUTCDate();
  return isoOf(new Date(Date.UTC(y, m, Math.min(d.getUTCDate(), last))));
}

// ---- names. The year stands only when the whole period is in another one; the word a language puts after it ("the year")
// is dropped: the title is a heading, not a sentence
const formats = new Map();
function format(locale, o) {
  const key = locale + JSON.stringify(o);
  if (!formats.has(key)) formats.set(key, new Intl.DateTimeFormat(locale, { ...o, timeZone: "UTC" }));
  return formats.get(key);
}
function text(parts) {
  if (parts.at(-1)?.type === "literal" && parts.at(-2)?.type === "year") parts = parts.slice(0, -1);
  return parts.map((p) => p.value).join("");
}
const say = (locale, iso, o) => text(format(locale, o).formatToParts(utc(iso)));
const year = (iso, today) => (iso.slice(0, 4) === today.slice(0, 4) ? {} : { year: "numeric" });
// tight — a phone's column: a language whose short name is a whole word (Arabic) gives its letter
export function weekday(locale, iso, tight = false) {
  const name = say(locale, iso, { weekday: "short" });
  return tight && name.length > 4 ? say(locale, iso, { weekday: "narrow" }) : name;
}
export const weekdayFull = (locale, iso) => say(locale, iso, { weekday: "long" });
export const dayShort = (locale, iso) => say(locale, iso, { day: "numeric", month: "short" });
export const dayTitle = (locale, iso, today) =>
  say(locale, iso, { weekday: "long", day: "numeric", month: "long", ...year(iso, today) }).replace(/(\d+) (?=\p{L})/u, "$1\u00a0");
function weekTitle(locale, a, z, today) {
  const o = { day: "numeric", month: "long" };
  // on the join of two years Intl adds both years by itself: the ends are joined here
  if (a.slice(0, 4) !== z.slice(0, 4)) return `${say(locale, a, o)} – ${say(locale, z, o)}`;
  return text(format(locale, { ...o, ...year(a, today) }).formatRangeToParts(utc(a), utc(z)));
}
export function title(view, locale, iso, days, today) {
  if (view === "day") return dayTitle(locale, iso, today);
  return view === "week" ? weekTitle(locale, days[0], days.at(-1), today) : say(locale, `${monthOf(iso)}-01`, { month: "long", year: "numeric" });
}
