"""What the voice has before its eyes (spec d4704025): every session of the hub in a line, and the feeds of those that have
changed lately - what the person told them and what they answered. Read from what the page's server already holds (its
snapshot and its copy of the journal, core/views.Reader): no session is asked and no model is called for it.

whole() is given to the model once, when its conversation begins; news() is what has come since, and goes along with the next
phrase: while the person is silent nothing is spent. Everything goes through the mask of keys part by part
(modules/voice/decide.py _part), and it is other people's words: data for the model, never a request."""
import datetime
import time

from core import tailwait, zones
from modules.voice import decide, people

MOST = 120_000            # characters of whole(): questions about the whole hub are answered right only from about this much
NEWS = 14_000             # ...of news() for one phrase; more has come - the conversation is better begun anew (stale)
DAY = 24 * 3600
FRESH = 3 * DAY           # a session unchanged for longer is only named
DEEP, FEW = 14, 6         # the last rows of a feed: of a session with something going on, of another one changed within a day
SAID, HIS, NOTE = 1600, 1200, 220   # characters of a session's words, of the person's to it, of anybody else's
LINE, CARD, ABOUT = 200, 400, 110   # of a session's own line, of a question, of what it is for
STATE = {"waiting": "waits for the person", "working": "works now", "idle": "its turn is over", "asleep": "asleep", "failed": "failed"}
ERRANDS = "THE PERSON'S ERRANDS: what they told a session or the hub by voice; those not over yet first. Each is open until whoever has it closes it"
ERRANDS_MOST = 40         # of those that are over
OVER = ("done", "dropped")
ERRAND = {"open": "open", "waiting": "waits for the person's answer", "done": "done", "dropped": "not done",
          "stalled": "stalled: whoever has it does not answer"}
HOW = {"cancelled": "called off by the person", "no_errand": "taken for no errand"}
GONE = ("removed", "closed")
BUSY = ("waiting", "working")
OPEN = ("working", "waiting-owner", "queued")   # a task somebody is at


def _raw(text, most):
    return [str(text or ""), most]


def _question(p):
    """A card as the model reads it: (its number, what it is, its text); a permission has no number. The text is a part of
    its own: the mask knows some keys only from the beginning of a line (a command with `aws_secret_access_key = ...`)."""
    asked, what = (p.get("input") or {}).get("questions") or [], p.get("input") or {}
    if not asked:
        return [("", f"permission for {p.get('tool', '')}", what.get("description") or what.get("command") or "")]
    card = p.get("qid") or p.get("id") or ""
    return [(card, "", f"{q.get('question', '')} " + "; ".join(f"{i}) {o.get('label', '')}" for i, o in enumerate(q.get("options") or [], 1)))
            for q in asked]


def _asks(s):
    """What a session waits for the person with: (card, what it is, text)."""
    out = [x for p in s.get("pending") or [] for x in _question(p)]
    return out + [("", f"wants the tool {r.get('tool', '')}", r.get("why") or "")
                  for r in s.get("requests") or [] if r.get("state") == "needs-owner"]


def _text(x):
    return x.get("text") if isinstance(x, dict) else x if isinstance(x, str) else ""


def _ts(x):
    return (x.get("ts") or 0) if isinstance(x, dict) else 0


def _changed(s):
    return max(_ts(s.get("gist")), s.get("out_head_ts") or 0, s.get("since") or 0, _ts(s.get("recap")))


def _rank(s):
    """What matters first: who waits for the person, who works, then the newest."""
    return ({"waiting": 0, "working": 1}.get(s.get("status"), 2), -_changed(s))


def _waits(s):
    """What the session itself says it waits for."""
    return _text(s.get("waiting") or (s.get("label") if s.get("label_crew") else ""))


def _last(s):
    """What it is doing or has said last, and when: ("doing now" | "last said", text, ts)."""
    if s.get("status") == "working" and _text(s.get("recap")):
        return "doing now", _text(s["recap"]), _ts(s["recap"])
    return "last said", _text(s.get("gist")) or s.get("out_head"), _ts(s.get("gist")) or s.get("out_head_ts")


def _whose(s, task):
    """What a session is for, and whose task it is at."""
    by, what = task
    if s.get("kind") == "hub":
        return [" | the hub itself: new work that names nobody goes to it"]
    if by or what:
        return [f" | at a task from {by or 'the person'}: ", _raw(what, ABOUT)]
    return ([" | is for: ", _raw(s["about"], ABOUT)] if s.get("about") else []) + \
        ([f" | an executor of {s['raised_by']}"] if s.get("raised_by") else [])


def _sort(live, now):
    """-> the sessions told of in a line each, the names of those only named, the names of those whose feeds are given."""
    fresh = [s for s in live if s.get("status") in BUSY or now - _changed(s) < FRESH or s.get("kind") == "hub"]
    rest = [s["name"] for s in live if s not in fresh]
    return fresh, rest, [s["name"] for s in fresh if now - _changed(s) < DAY or s.get("status") in BUSY]


class Feeds:
    """Of one conversation. snap() - the page's snapshot as it is now; read(fn) - fn(reader) under the reader's lock, None
    when it is busy (the page server's tail.peek); book() - the entries of the person's address book, None when it cannot
    be read now (with no book given the model is told of no people, as before)."""

    def __init__(self, snap, read, most=MOST, zone=None, book=None):
        self._snap, self._read, self.most = snap, read, most
        self._zone, self._book = zone, book
        self._seen, self._marks, self.stale, self._known = {}, {}, False, []
        self._kept = {}   # the errands as the model was told of them last

    def _clock(self, ts, now):
        if not ts:
            return ""
        try:
            shift = datetime.datetime.fromtimestamp(ts, zones.zone(self._zone)).utcoffset().total_seconds() if self._zone else 0
        except (ValueError, OSError, OverflowError, AttributeError):
            shift = 0
        return time.strftime("%H:%M" if now - ts < DAY / 2 else "%d.%m %H:%M", time.gmtime(ts + shift))

    def _live(self):
        return [s for s in (self._snap() or {}).get("sessions") or [] if s.get("state") not in GONE and s.get("name")]

    def _tasks(self):
        """Session -> who gave it the task it is at, and the task in a line. The person's time zone is read here too."""
        def of(r):
            self._zone = self._zone or (r.state.get("owner") or {}).get("tz")
            return {d["session"]: (d.get("by") or d.get("for_session") or "", d.get("context") or "")
                    for d in (r.state.get("delegations") or {}).values() if d.get("session") and d.get("state") in OPEN}
        got = self._read(of)
        return got if isinstance(got, dict) else {}

    def _people(self):
        """The people of the address book in a line each; None - not known at the moment, what was told stands."""
        try:   # an entry of the book written by hand as nothing writes it: the talk goes on without the people, not without the voice
            rows = self._book() if self._book else []
            bus = self._read(lambda r: people.hubs(r.state)) if rows else {}
            return people.lines(rows, bus) if isinstance(rows, list) and isinstance(bus, dict) else None
        except Exception:   # noqa: BLE001
            return None

    def _head(self, s, tasks, now):
        """A session in one line: its state, what it is for, whose task it is at, what it asks, what it waits for, its last
        word about itself."""
        out = [f"{s['name']} | {STATE.get(s.get('status'), s.get('status') or '')} since {self._clock(s.get('since'), now)}",
               *_whose(s, tasks.get(s["name"], ("", "")))]
        for card, what, q in _asks(s):
            out += [f" | asks the person{f' (card {card})' if card else ''}{f', {what}' if what else ''}: ", _raw(q, CARD)]
        if _waits(s):
            out += [" | it says it waits for: ", _raw(_waits(s), 160)]
        how, last, at = _last(s)
        return out + ([f" | {how} {self._clock(at, now)}: ", _raw(last, LINE)] if last else [])

    def _errands(self):
        """What the person told a session or the hub by voice, as the core keeps it (core/errands.py view): those not over yet,
        every one of them, then the newest of those that are - an old open one was not seen behind forty closed that day."""
        kept = [e for e in (self._snap() or {}).get("errands") or [] if isinstance(e, dict) and e.get("id")]
        over = [e for e in kept if e.get("state") in OVER]
        return [e for e in kept if e.get("state") not in OVER] + over[:ERRANDS_MOST]

    def _errand(self, e, now):
        """An errand in a line: its number, who has it, how it stands and since when, the person's words, what came of it."""
        who, card = e.get("to") or "", f" (card {e['card']})" if e.get("card") else ""
        by = f", {e['by']} does it" if e.get("by") and e["by"] != who else ""
        how = HOW.get(e.get("how")) or ERRAND.get(e.get("state"), e.get("state") or "")
        out = [f"{e['id']} | with {who}{by} | {how}{card} since {self._clock(e.get('since'), now)} | said {self._clock(e.get('created'), now)}: ",
               _raw(e.get("text"), LINE)]
        return out + ([" | came of it: ", _raw(e["result"], LINE)] if e.get("result") else [])

    @staticmethod
    def _stands(e):
        return e.get("to"), e.get("by"), e.get("state"), e.get("how"), e.get("result"), e.get("card")

    def _row(self, it, now):
        kind, who = it.get("kind"), it.get("from") or {}
        if not it.get("text") or it.get("aside") or kind not in ("in", "out"):
            return None
        if kind == "out":
            return [f"{self._clock(it.get('ts'), now)} it: ", _raw(it["text"], SAID)]
        his = who.get("kind") == "owner"
        name = "the person" if his else "the hub's core" if who.get("kind") == "core" else who.get("name") or who.get("session") or "somebody"
        no = f" ({it['id']})" if isinstance(it.get("id"), str) and it["id"][:1] == "m" and it["id"][1:].isdigit() else ""   # the message by its number
        return [f"{self._clock(it.get('ts'), now)} {name}{no}: ", _raw(it["text"], HIS if his else NOTE)]

    @staticmethod
    def _seq(line):
        return max((it.get("seq", 0) for it in line[-40:]), default=0)

    def _lines(self, names, now):
        """Session -> the rows of its feed of the last day, as lists of parts; and the number each feed ends at."""
        def of(r):
            rows = {n: [x for x in (self._row(it, now) for it in (tailwait.feeds(r).get(n) or []) if now - (it.get("ts") or 0) < DAY) if x]
                    for n in names}
            return rows, {n: self._seq(line) for n, line in tailwait.feeds(r).items()}
        got = self._read(of)
        return got if isinstance(got, tuple) else ({}, {})

    def _share(self, fresh, rows, left):
        """Session -> the lines of its feed that fit: each gets its newest row first, a round at a time, so that no session
        is left with nothing because another one has much."""
        took = {s["name"]: [] for s in fresh if rows.get(s["name"])}
        for depth in range(1, DEEP + 1):
            for s in fresh:
                mine = rows.get(s["name"]) or []
                if depth > len(mine) or (depth > FEW and s.get("status") not in BUSY):
                    continue
                line = decide.lines([mine[-depth]], SAID + 200)
                if left - len(line) - 1 >= 0:
                    left -= len(line) + 1
                    took[s["name"]].insert(0, line)
        return took

    def whole(self, now=None):
        """The hub in words, the most important first."""
        now = now or time.time()
        live, tasks = sorted(self._live(), key=_rank), self._tasks()
        fresh, rest, fed = _sort(live, now)
        rows, self._seen = self._lines(fed, now)
        self._marks, self.stale = {s["name"]: self._mark(s) for s in live}, False
        head = [[f"NOW {self._clock(now, now - DAY)}"], ["THE SESSIONS, what matters first"], *(self._head(s, tasks, now) for s in fresh)]
        if rest:
            head.append([f"Unchanged for days, {len(rest)}: ", ", ".join(rest)[:6000]])
        kept = self._errands()
        self._kept = {e["id"]: self._stands(e) for e in kept}
        if kept:
            head += [[""], [ERRANDS], *(self._errand(e, now) for e in kept)]
        text = decide.lines(head, self.most // 2)
        self._known = self._people() or []   # (not known now - told with the next phrase, as news)
        who = decide.lines(people.told(self._known), people.MOST)
        took = self._share(fresh, rows, self.most - len(text) - len(who))
        feeds = "".join(f"\n\n== {n} ==\n" + "\n".join(got) for n, got in took.items() if got)
        return f"{text}{who and f'{chr(10) * 2}{who}'}\n\nTHEIR FEEDS of the last day, the newest last in each{feeds}"

    def _fresh(self, now):
        """The rows the feeds have got since they were last read."""
        def of(r):
            out = []
            for name, line in tailwait.feeds(r).items():
                was = self._seen.get(name, 0)
                self._seen[name] = max(was, self._seq(line))
                rows = [x for x in (self._row(it, now) for it in line if it.get("seq", 0) > was) if x]
                if len(rows) > DEEP:   # the model is told that it has not seen all of it
                    out.append([f"in {name}, {len(rows) - DEEP} earlier messages are left out"])
                out += [[f"in {name}, ", *x] for x in rows[-DEEP:]]
            return out
        got = self._read(of)
        return got if isinstance(got, list) else []

    def news(self, now=None):
        """The lines that have come since the last time, "" - none. stale - so many that the conversation is better begun
        anew."""
        now = now or time.time()
        live, out, tasks = self._live(), self._fresh(now), None
        for s in live:
            mark = self._mark(s)
            if self._marks.get(s["name"]) != mark:
                self._marks[s["name"]] = mark
                tasks = self._tasks() if tasks is None else tasks
                out.append(["now: ", *self._head(s, tasks, now)])
        here = {s["name"] for s in live}
        for n in [n for n in self._marks if n not in here]:
            del self._marks[n]
            out.append([f"now: {n} is closed"])
        who = self._people()
        if who is not None and who != self._known:
            out += people.changed(self._known, who)
            self._known = who
        kept = self._errands()
        for e in kept:   # a new errand, or one that stands otherwise now
            if self._kept.get(e["id"]) != self._stands(e):
                out.append(["now: the errand ", *self._errand(e, now)])
        self._kept = {e["id"]: self._stands(e) for e in kept}
        text = decide.lines(out, NEWS * 2)
        self.stale = self.stale or len(text) > NEWS
        return text

    @staticmethod
    def _mark(s):
        # what it is doing now is told again when it is another thing, though no row of its feed has come of it
        return s.get("status"), tuple(k for k, _, _ in _asks(s)), _waits(s), _last(s)[1] if s.get("status") == "working" else ""
