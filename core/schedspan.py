"""The runs of the schedule's jobs over a span of days, for the calendar of the page (GET /api/schedule/runs?from&to).

A day is a day of the owner's time zone: on a clock change it has 23 or 25 hours. The runs come from the same count as
everything else about a job (schedule.next_due: cron, every, start, until), so the calendar and "next" cannot disagree.

What a job is to a calendar (`kind`), by its busiest day:
- date: once, or a repeat of up to 3 runs a day on fewer than 5 days a week — it tells one day from another;
- daily: up to 3 runs a day, 5 days a week or more (weekdays too);
- often: 4 runs a day or more.

The past: the hub keeps no history of the runs of a repeating job, so the days before today hold only the one-off jobs
that fired (kept for a week, schedule.KEEP_DONE). Today's earlier runs of a repeating job are its plan, from the moment
it was set. Paused, expired and removed jobs have no runs here, and the checks of `hub wait` are not jobs of a person."""
import datetime
import functools
import time

from core import forms, schedule
from core.zones import zone

MAX_DAYS = 42          # six weeks: the longest month a page shows
MAX_SLOTS = 20_000     # runs in one answer; past it a job gives only the first run of each day
YEARS = (2000, 2100)   # a day outside is nobody's schedule (and some systems have no timestamp for it)
OFTEN = 4              # runs a day
WEEK = 5               # days a week that make a job daily
AFTER = 5              # runs beyond those shown ("Next: ...")
CYCLE = 364            # days a cron line is counted over: 52 whole weeks, "on weekdays" is exactly 5 of 7


class Bad(ValueError):
    """The span is not one the calendar asks for."""


def _day(text):
    try:
        day = datetime.date.fromisoformat(str(text))
    except ValueError:
        raise Bad("from, to: YYYY-MM-DD") from None
    if str(text) != day.isoformat() or not YEARS[0] <= day.year < YEARS[1]:
        raise Bad("from, to: YYYY-MM-DD")
    return day


def span(first, last):
    """The days from first to last (YYYY-MM-DD, both included); Bad — not days, the wrong way round, over MAX_DAYS."""
    a, b = _day(first), _day(last)
    count = (b - a).days + 1
    if not 1 <= count <= MAX_DAYS:
        raise Bad(f"from, to: 1 to {MAX_DAYS} days")
    return [a + datetime.timedelta(days=i) for i in range(count)]


def midnight(day, tz):
    """The first moment of a day in the zone (a day whose midnight a clock change skips starts right after the gap)."""
    return datetime.datetime.combine(day, datetime.time(), zone(tz)).timestamp()


@functools.lru_cache(maxsize=1024)
def _cron_kind(expr):
    match = schedule.matcher(expr)
    minutes, hours, months = match.sets
    if len(minutes) * len(hours) >= OFTEN:
        return "often"
    start = datetime.date(2026, 1, 5)
    days = (start + datetime.timedelta(days=i) for i in range(CYCLE))
    on = sum(1 for d in days if d.month in months and match.day_ok(d))
    return "daily" if on * 7 >= WEEK * CYCLE else "date"


def kind(job):
    if job["kind"] == "at":
        return "date"
    if job["kind"] == "cron":
        return _cron_kind(job["cron"])
    if -(-86400 // job["every"]) >= OFTEN:   # the busiest day: every 7 hours fits four times
        return "often"
    return "daily" if 7 * 86400 / job["every"] >= WEEK else "date"


def shown(job):
    """The calendar has this job: live, or a one-off that fired; not a check of `hub wait`."""
    if schedule.WAIT_ID.match(job["id"]) and (job.get("wait") or forms.wait_gist(job.get("prompt"))):
        return False
    return job["state"] == "active" or (job["state"] == "done" and job["kind"] == "at")


def _runs(job, after, end, tz, most):
    """Up to `most` runs of a repeating job in (after, end)."""
    until = min(schedule.end(job), end)   # a rare cron line is not searched for a year; None — next_due's own limit
    bounded = {**job, "until": None if until == float("inf") else until}
    out = []
    while len(out) < most:
        due = schedule.next_due(bounded, after, tz)
        if due is None or due >= end or due <= after:
            break
        out.append(due)
        after = due
    return out


def _row(job, days, edges, now, tz, brief):
    """One job over the days: {id, kind, days: {day: [runs]}, after: [runs]} or None when it has none there. An `often`
    job (and any job when brief) gives the first run of a day; after: for `often` the runs next to the first shown
    one, for the others the runs next to the last."""
    what = kind(job)
    row = {"id": job["id"], "kind": what, "days": {}, "after": []}
    if job["kind"] == "at":
        for day, start, end in zip(days, edges, edges[1:]):
            if start <= job["at"] < end:
                row["days"][day.isoformat()] = [job["at"]]
        return row if row["days"] else None
    today = datetime.datetime.fromtimestamp(now, zone(tz)).date()
    most = 1 if what == "often" or brief else OFTEN + 1   # one more on a 25-hour day
    since = job.get("created", 0) - 60   # as schedule.slot_due: the minute it was set in still fires
    for day, start, end in zip(days, edges, edges[1:]):
        if day < today or start > schedule.end(job):
            continue
        slots = _runs(job, max(start - 1, since), end, tz, most)
        if slots:
            row["days"][day.isoformat()] = slots
    if not row["days"]:
        return None
    all_slots = [s for slots in row["days"].values() for s in slots]
    row["after"] = _runs(job, all_slots[0 if what == "often" else -1], float("inf"), tz, AFTER)
    return row


def rows(jobs, first, last, tz, now=None):
    """The answer of the route: {tz, now, days, jobs}."""
    now = time.time() if now is None else now
    days = span(first, last)
    edges = [midnight(d, tz) for d in days] + [midnight(days[-1] + datetime.timedelta(days=1), tz)]
    out, count = [], 0
    for job in jobs:
        row = _row(job, days, edges, now, tz, brief=count > MAX_SLOTS)
        if row:
            out.append(row)
            count += sum(len(x) for x in row["days"].values()) + len(row["after"])
    return {"tz": tz, "now": now, "from": days[0].isoformat(), "to": days[-1].isoformat(), "jobs": out}


def picked(st):
    """(the jobs of the state the calendar has, the owner's zone) — copies: the caller holds the reader's lock only
    for this."""
    return [dict(j) for j in (st.get("schedule") or {}).values() if shown(j)], (st.get("owner") or {}).get("tz") or "UTC"
