// The calendar of the schedule: a day, a week, a month. The rows of a day are the rows of the list (schedule.js jobRow); the
// week and the month are one grid of days with the jobs by name. What does not tell one day from another — the daily jobs of a
// full week, the ones that run many times a day — stands above the grid as one line each that unfolds.
// The runs come from the core (schedruns.js). The page is redrawn with every snapshot: the calendar keeps its nodes and replaces
// only what changed in them (keep), so a hover, a tooltip, the scroll and an open row stay.
import { el, lookSig } from "./dom.js";
import { S, render, renderLive } from "./state.js";
import { clock } from "./clock.js";
import { dir, locale, t } from "./i18n.js";
import { setOpen } from "./keepopen.js";
import { on, place, written } from "./parts.js";
import { focusOn, goTo, moved, onPhone, onWidth, settle, turnTo, viewNow, VIEWS, visit, wanted } from "./schedaddr.js";
import { dayIn, dayNo, dayShort, daysOf, dayTitle, firstDay, monthOf, shift, title, weekday, weekdayFull, zoneOk } from "./caldays.js";
import { runsFor, zoneNow } from "./schedruns.js";

const LIMIT = { week: 8, month: 3 };   // names of one day; the rest is "N more"
const zone = () => zoneOk(zoneNow());
const today = () => dayIn(Date.now() / 1000, zoneNow());
// what the person has open here: the line unfolded above the grid, "Already passed", the place of Tab in the grid.
// till — the moment the rows were opened: a run whose time came since stays where it is, above the line of now; since — the
// moment the day was opened: a session picked after midnight leaves the day on the screen
const open = { fold: "", past: false, till: 0, since: 0, grid: "" };
// an address without a day is the day it was opened on: midnight does not turn the page under the person, and the hub's
// zone, which comes with the first answer, says which day that is
const shownDay = () => S.schedAt?.date || (viewNow() === "list" ? today() : dayIn(open.since || Date.now() / 1000, zoneNow()));
const named = (d) => (d === today() ? null : d);   // today is not written into the address
const hm = (ts) => clock(ts, locale, zone() && { timeZone: zone() });

// ---- the switch, beside the session field
export function viewSwitch() {
  const seg = el("div", "seg sched-view");
  seg.setAttribute("role", "group");
  seg.setAttribute("aria-label", t("web.schedule.view"));
  for (const v of VIEWS) {
    const b = button("", `v:${v}`, () => { if (v !== viewNow()) goTo({ view: v, date: named(shownDay()) }); }, t(`web.schedule.view_${v}`));
    b.dataset.v = v;
    b.setAttribute("aria-pressed", String(v === viewNow()));
    seg.append(b);
  }
  return seg;
}
onWidth(() => { if (S.selected === ":schedule") render(); });

function button(cls, focus, act, text) {
  const b = el("button", cls || null, text);
  b.type = "button";
  if (focus) b.dataset.focus = focus;
  return on(b, "click", focus, act);
}

// ---- nodes kept across the redraws: by a key; when what one shows (sig) has changed, it is written into the node that stands
// (parts.js written); one not asked for in a draw goes
const kept = new Map();
let used = new Set();
function keep(key, sig, make) {
  used.add(key);
  const was = kept.get(key);
  if (was?.sig === sig) return was.node;
  const node = written(was?.node, make());
  kept.set(key, { sig, node });
  return node;
}
const put = (n, name, value) => { if (value == null ? n.hasAttribute(name) : n.getAttribute(name) !== value) value == null ? n.removeAttribute(name) : n.setAttribute(name, value); };
const say = (n, text) => { if (n.textContent !== text) n.textContent = text; };

let tick = null;
// the line of now, the passed ones and midnight move without a snapshot too
function minute() {
  if (tick) return;
  tick = setTimeout(() => { tick = null; if (S.selected === ":schedule" && viewNow() !== "list") renderLive(); }, 60050 - (Date.now() % 60000));
}

export function calendar({ jobs, overview, sig, row, name }) {
  used = new Set();
  const now = Date.now() / 1000, change = moved(), was = document.activeElement;
  if (change) {
    Object.assign(open, { past: false, till: now, grid: "" }, change === "session" ? null : { since: now }, change === "place" || change === "enter" ? { fold: "" } : null);
  }
  const day = shownDay(), v = viewNow();
  if (change) {
    const run = /^run:.*:([\d.]+)$/.exec(wanted()?.focus || "");
    if (run && Number(run[1]) <= now && day === today()) open.past = true;   // the run asked for has passed: its fold is open
  }
  const feed = keep("feed", "", () => { const f = el("div", "feed"); f.append(el("div", "feed-inner sched-cal")); return f; });
  // asked for anew after the page was left: the time zone may have changed in Settings
  const days = daysOf(v, day, firstDay(locale)), of = `${visit()}|${today()}|` + jobs.filter((j) => j.state === "active").map((j) => [j.id, j.when, j.until, j.created].join("@")).join("|");
  const got = runsFor(days[0], days.at(-1), of), byId = new Map(jobs.map((j) => [j.id, j]));
  const c = { v, day, days, now, today: today(), small: onPhone(), row, name, got, net: got.data ? "" : got.failed ? "failed" : "loading",
    all: (got.data?.jobs || []).map((r) => ({ ...r, j: byId.get(r.id) })).filter((r) => r.j && (r.j.state === "active" || r.j.state === "done")) };
  sortOut(c, jobs);
  const focus = feed.contains(was) ? was.dataset.focus : "";
  place(feed.firstChild, [keep("overview", [sig, v, locale, lookSig()].join("|"), overview), ...head(c), ...body(c)]);
  if (focus && document.activeElement !== was) focusOn(focus);   // its node was made anew
  for (const k of [...kept.keys()]) if (!used.has(k)) kept.delete(k);
  settle(change, !c.net);
  minute();
  return feed;
}
export function calendarLeft() { kept.clear(); }

// ---- what goes where
const runsOn = (r, d) => r.days[d] || [];
const has = (r, days) => days.some((d) => runsOn(r, d).length);
// the run a cell shows: today the next one left, else the last passed; another day — the first
const pick = (r, d, c) => { const l = runsOn(r, d); return d === c.today ? l.find((x) => x > c.now) ?? l.at(-1) : l[0]; };
const byTime = (a, b) => a.ts - b.ts;
function sortOut(c, jobs) {
  c.live = c.days.filter((d) => d >= c.today);
  const of = (kind) => c.all.filter((r) => r.kind === kind && r.j.state === "active" && has(r, c.live)).sort((a, b) => (a.j.next || 9e15) - (b.j.next || 9e15));
  c.often = of("often");
  c.daily = of("daily");
  c.wait = jobs.filter((j) => j.state === "paused" || j.state === "expired").length;
  c.dated = (d) => c.all.filter((r) => r.kind === "date" && runsOn(r, d).length).map((r) => ({ r, ts: pick(r, d, c) }));
  c.dailyOn = (d) => c.daily.filter((r) => runsOn(r, d).length);
  // the daily ones by name only when they fit in every day of the week
  c.named = c.v === "week" && c.live.every((d) => c.dated(d).length + c.dailyOn(d).length <= LIMIT.week);
}

// ---- the title, the way back and forth, the lines above the grid
function head(c) {
  const top = keep("top", "", () => {
    const box = el("div", "cal-top"), h = el("div", "cal-head"), name = el("h3", "cal-title"), move = el("div", "cal-move");
    name.setAttribute("aria-live", "polite");
    move.append(button("btn quiet cal-step prev", "prev", () => turnTo({ date: shift(viewNow(), shownDay(), -1) })),
      button("btn quiet", "today", () => turnTo({ date: S.schedAt?.date ? null : today() }), t("web.schedule.today")),
      button("btn quiet cal-step next", "next", () => turnTo({ date: shift(viewNow(), shownDay(), 1) })));
    h.append(name, move);
    box.append(h, el("div", "cal-folds"));
    return box;
  });
  c.title = title(c.v, locale, c.day, c.days, c.today);
  say(top.querySelector(".cal-title"), c.title);
  for (const way of ["prev", "next"]) for (const a of ["title", "aria-label"]) put(top.querySelector("." + way), a, t(`web.schedule.${way}_${c.v}`));
  const folds = { daily: c.v !== "day" && !c.named && !c.small ? c.daily : [], often: c.often }, lines = [];
  if (c.wait) lines.push(line("cal-fold warn", "decide", t("web.schedule.decide_n", { count: c.wait }), () => goTo({ view: "list", date: named(shownDay()) }, { focus: ":first" })));
  if (!c.net) for (const k of ["daily", "often"]) if (folds[k].length) {
    const b = line("cal-fold", `fold:${k}`, t(`web.schedule.${k}_n`, { count: folds[k].length }), () => { open.fold = open.fold === k ? "" : k; render(); });
    put(b, "aria-expanded", String(open.fold === k));
    lines.push(b);
  }
  const box = top.lastChild;
  place(box, lines);
  box.hidden = !lines.length;
  return [top, ...(!c.net && folds[open.fold]?.length ? [list("folded", folds[open.fold].map((r) => folded(r, c)))] : [])];
}
function line(cls, key, text, act) {
  const b = keep(key, cls, () => button(cls, key, act));
  say(b, text);
  return b;
}
function list(key, rows) {
  const ul = keep(key, "", () => el("ul", "jobs"));
  place(ul, rows);
  return ul;
}
// a row of an unfolded line: with today in the period — its next run, as in the list; otherwise the first one there, with its date
function folded(r, c) {
  const key = `${r.kind}:${r.id}`;
  if (c.live.includes(c.today)) return jobLine(r, key, r.j.next, "in", (r.j.upcoming || []).slice(1), c);
  const ts = c.live.flatMap((d) => runsOn(r, d))[0];
  return jobLine(r, key, ts, c.v === "day" ? "" : "date", following(r, ts, c), c);
}
// the runs after this one: those of the period and those the core gives beyond it (for a job of many runs — after its first)
function following(r, ts, c) {
  if (r.kind === "often" && !c.got.whole) return [];   // from a wider period: its runs are not the ones after this
  return [...Object.values(r.days).flat(), ...r.after].filter((x) => x > ts).sort((a, b) => a - b).filter((x, i, l) => x !== l[i - 1]).slice(0, 4);
}
// one row (schedule.js jobRow): made again when what it shows changed; "in 2 h" is ticked by the page's clock
function jobLine(r, key, ts, rel, next, c) {
  const j = r.j, past = !!ts && ts <= c.now, at = { ts, zone: zone(), past, next,
    rel: past || !ts ? "" : rel === "date" ? dayShort(locale, dayIn(ts, zoneNow())) : rel };
  const sig = JSON.stringify([at, S.scheduleFor, c.name(j), ["id", "state", "prompt", "command", "when", "check", "by", "session", "last_exit", "label"].map((k) => j[k]), lookSig(), S.schedAt]);
  return keep(key, sig, () => c.row(j, key, at));
}

function body(c) {
  if (!c.net) return c.v === "day" ? dayRows(c) : [grid(c), ...(c.small ? chosen(c) : [])];
  const failed = c.net === "failed", note = failed || c.got.slow ? [keep("net", c.net, () => {
    const n = el("div", "cal-none", t(failed ? "web.schedule.runs_failed" : "web.schedule.runs_loading"));
    n.setAttribute("role", "status");
    if (failed) n.append(" ", button("btn", "again", () => { c.got.again(); focusOn("next"); }, t("web.schedule.runs_again")));
    return n;
  })] : [];
  return c.v === "day" ? note : [...note, grid(c)];
}

// ---- the day: a row for each run
const none = (key) => keep(key, "", () => el("p", "cal-none", t(`web.schedule.${key}`)));
const noneOn = (d, c) => none(d < c.today ? "day_past_empty" : c.often.some((r) => runsOn(r, d).length) ? "day_only_often" : "day_empty");
const runRow = (x, d, c) => jobLine(x.r, `run:${x.r.id}:${x.ts}`, x.ts, d === c.today ? "in" : "", following(x.r, x.ts, c), c);
function dayRows(c) {
  const d = c.day, all = c.all.filter((r) => r.kind !== "often").flatMap((r) => runsOn(r, d).map((ts) => ({ r, ts }))).sort(byTime), row = (x) => runRow(x, d, c);
  if (d !== c.today) return [all.length ? list("day", all.map(row)) : noneOn(d, c)];
  const gone = all.filter((x) => x.ts <= open.till), since = all.filter((x) => x.ts > open.till && x.ts <= c.now), rest = all.filter((x) => x.ts > c.now), rows = [];
  if (gone.length) {
    const b = line("cal-fold", "passed", t("web.schedule.passed_n", { count: gone.length }), () => { open.past = !open.past; render(); }), li = keep("passed-li", "", () => el("li", "cal-passed"));
    put(b, "aria-expanded", String(open.past));
    place(li, [b]);
    rows.push(li, ...(open.past ? gone.map(row) : []));
  }
  const at = keep("now", "", () => { const li = el("li", "cal-now"); li.append(el("span")); return li; });
  say(at.firstChild, hm(c.now));
  put(at, "aria-label", t("web.schedule.now", { time: hm(c.now) }));
  rows.push(...since.map(row));
  if (at.previousSibling !== (rows.at(-1) || null)) at.remove();   // a run has come: the line goes under its row, not the row over the line
  rows.push(at, ...rest.map(row));
  return [list("day", rows), ...(rest.length ? [] : [none("day_rest_empty")])];
}
// a phone's month: under the grid — the rows of the chosen day
function chosen(c) {
  const d = c.day, rows = c.dated(d).sort(byTime), daily = c.dailyOn(d).length, h = keep("chosen", "", () => el("h3", "day"));
  say(h, dayTitle(locale, d, c.today));
  const out = [h];
  if (rows.length) out.push(list("day", rows.map((x) => runRow(x, d, c))));
  else if (!daily) out.push(noneOn(d, c));
  if (daily) out.push(line("cal-fold cal-to", "to", t(rows.length ? "web.schedule.daily_more" : "web.schedule.daily_only", { count: daily }), () => goTo({ view: "day", date: shownDay() }, { focus: "next" })));
  return out;
}

// ---- the week and the month
function grid(c) {
  const key = `grid:${c.v}`, box = keep(key, "", () => {
    const b = el("div", `cal-grid cal-${c.v}`);
    b.setAttribute("role", "grid");
    on(b, "keydown", "walk", (g, e) => arrows(e, g));
    return on(b, "focusin", "stop", (g, e) => { const n = e.target.closest("button"); if (n) { open.grid = n.dataset.focus; rove(g); } });
  }), rows = [];
  put(box, "aria-label", c.title);
  if (c.v === "month") rows.push(keep("names", c.days[0] + c.small, () => {
    const r = el("div", "cal-row names");
    r.setAttribute("role", "row");
    for (const d of c.days.slice(0, 7)) {
      const h = el("div", null, weekday(locale, d, c.small));
      h.setAttribute("role", "columnheader");
      h.setAttribute("aria-label", weekdayFull(locale, d));
      r.append(h);
    }
    return r;
  }));
  for (let i = 0; i < c.days.length; i += 7) {
    const week = c.days.slice(i, i + 7), r = keep(`week:${i}`, "", () => { const n = el("div", "cal-row"); n.setAttribute("role", "row"); return n; });
    // a past week with no record is a low row
    r.classList.toggle("gone", c.v === "month" && week.every((d) => d < c.today && (c.net || !c.dated(d).length)));
    place(r, week.map((d) => cell(d, c)));
    rows.push(r);
  }
  place(box, rows);
  rove(box);
  return box;
}
function cell(d, c) {
  const all = c.net ? [] : c.dated(d), daily = c.named && !c.net ? c.dailyOn(d) : [], lim = LIMIT[c.v], count = all.length + daily.length;
  // today the ones ahead take the places first; "1 more" is never said: the one is shown instead
  const first = [...all].sort((a, b) => (a.ts <= c.now) - (b.ts <= c.now) || byTime(a, b)).slice(0, all.length === lim + 1 ? lim + 1 : lim);
  const names = c.small ? [] : [...first, ...daily.map((r) => ({ r, ts: pick(r, d, c), quiet: true }))].sort(byTime)
    .map((x) => ({ id: x.r.id, ts: x.ts, time: hm(x.ts), name: c.name(x.r.j), quiet: !!x.quiet, past: x.ts <= c.now }));
  const at = { d, small: c.small, v: c.v, names, more: c.small ? 0 : all.length - first.length, dots: c.small ? Math.min(3, all.length) : 0, today: d === c.today, past: d < c.today,
    out: c.v === "month" && monthOf(d) !== monthOf(c.day), on: c.small && d === c.day, title: dayTitle(locale, d, c.today), count };
  return keep(`cell:${d}`, JSON.stringify(at), () => drawCell(at));
}
function drawCell({ d, small, v, names, more, dots, today: isToday, past, out, on, title: name, count }) {
  const box = el("div", ["cal-cell", isToday && "today", past && "past", out && "out", on && "on"].filter(Boolean).join(" "));
  box.setAttribute("role", "gridcell");
  const num = button("cal-date", `d:${d}`, () => (small ? turnTo({ date: d }) : goTo({ view: "day", date: d })));
  if (v === "week") num.append(el("span", "wd", weekday(locale, d)));
  num.append(el("span", "n", new Intl.NumberFormat(locale).format(dayNo(d))));
  num.setAttribute("aria-label", count ? `${name}, ${t("web.schedule.jobs_n", { count })}` : name);
  if (isToday) num.setAttribute("aria-current", "date");
  if (small) {
    num.setAttribute("aria-pressed", String(on));
    const box2 = el("span", "cal-dots");
    for (let i = 0; i < dots; i++) box2.append(el("i"));
    num.append(box2);
  }
  box.append(num);
  for (const x of names) {
    const b = button("cal-job" + (x.quiet ? " quiet" : "") + (x.past ? " past" : ""), `r:${x.id}:${d}`, () => openRun(x, d)), s = el("span");
    s.append(el("span", "t", x.time), " ", x.name);
    b.append(s);
    b.title = `${x.time} ${x.name}`;
    box.append(b);
  }
  if (more) {
    const b = button("cal-more", `m:${d}`, () => goTo({ view: "day", date: d }, { focus: "next" }), t("web.schedule.more_n", { count: more }));
    b.setAttribute("aria-label", `${t("web.schedule.more_n", { count: more })}, ${name}`);
    box.append(b);
  }
  return box;
}
// a job pressed in the grid: its day, with the row open, in sight and in focus
function openRun(x, d) {
  const key = `run:${x.id}:${x.ts}`;
  setOpen("sched:" + key);
  goTo({ view: "day", date: d }, { focus: key, reveal: true });
}

// the grid is one stop of Tab; the arrows walk the days and the lines of a day, Home and End — the edges of the week
function rove(box) {
  const all = [...box.querySelectorAll("button")], main = all.find((b) => b.dataset.focus === open.grid) || box.querySelector(onPhone() ? ".on button" : ".today button") || all[0];
  for (const b of all) { const i = b === main ? 0 : -1; if (b.tabIndex !== i || !b.hasAttribute("tabindex")) b.tabIndex = i; }
}
function arrows(e, box) {
  const b = e.target.closest("button"), cells = [...box.querySelectorAll(".cal-cell")], i = cells.indexOf(b?.closest(".cal-cell"));
  if (i < 0 || e.altKey || e.ctrlKey || e.metaKey) return;
  const of = (k) => [...(cells[k]?.querySelectorAll("button") || [])], n = of(i).indexOf(b), side = dir === "rtl" ? -1 : 1;
  const to = (k, m) => { const l = of(k); return l[Math.min(m, l.length - 1)]; }, edge = i - (i % 7);
  const go = { ArrowRight: () => to(i + side, n), ArrowLeft: () => to(i - side, n), ArrowDown: () => of(i)[n + 1] || to(i + 7, 0),
    ArrowUp: () => of(i)[n - 1] || to(i - 7, 99), Home: () => to(edge, 0), End: () => to(edge + 6, 0) }[e.key];
  if (!go) return;
  e.preventDefault();
  go()?.focus();
}
