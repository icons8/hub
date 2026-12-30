"""Feed routes: the rows an event puts into a feed other than its own session's, kept by hubd as it folds.

A journal rotation carries each live session's share of its own events (journal.session_of) and the common tail. A row
the event puts into another session's feed - a task's reply in the setter's feed, a core message to its addressee, a
mini-hub executor's file - depends on the state at the event, and the carry's base is older: folded again there, the
row is lost, changed or made up. hubd keeps those rows as the feed reader makes them (views.core_rows), next to the
state, not in it (a reader's fold has none, and the state stays what any reader folds): in its box {KEY: routes}, in
the "routes" field of its snapshots and of the state file (journal.save_state) - a core without them writes neither, and
the routes start anew (loaded):

- rows - [[seq, feed, row], ...] by seq; the feed is the session's name when the row was made;
- feeds - {feed: {"b": the floor of the last rotation, "cut": the newest row evicted, "n", "bytes"}};
- from - the seq the rows are complete from; a reset (another language, another parse) moves it on, resets counts them
  for `hub doctor`, broken - events whose rows failed; both since the last rotation: it empties them;
- lang, parse - of the rows.

The rotation (carry) gives each live feed two floors: lo - below it the reader drops every row, from it it keeps all
(no own event of the feed at or above it is left behind); full - from it a foreign row comes only from the kept ones, below
it the reader folds it as an older core does. An event of a live feed outside its share and the tail is not carried as
the source of its foreign rows: they go into the "rotate-start" snapshot without it (alone), and an older core reading the
journal cuts each feed where it always did.
"""
import json
import os

KEY = "feed_routes"
ROWS, BYTES, TOTAL = 500, 256 << 10, 8 << 20   # a feed's rows and bytes, all the feeds' bytes
HEAD = ("starts", "rows", "lo", "full", "alone", "renames", "lang", "parse")   # the "rotate-start" fields carry adds
BROKEN = 50


def _lang():
    from core import i18n
    return i18n.current()


def _parse():
    from core import history
    return history.PARSE


def fresh(start):
    return {"lang": _lang(), "parse": _parse(), "from": start, "rows": [], "feeds": {}, "bytes": 0, "resets": {},
            "broken": []}


def reset(fr, why, start):
    """The kept rows are no longer what a reader would make: gone, complete again from start; counted for `hub doctor`."""
    fr.update(lang=_lang(), parse=_parse(), rows=[], renames=[], bytes=0, **{"from": start})
    fr["feeds"] = {f: {"b": m["b"]} for f, m in fr["feeds"].items() if m.get("b")}
    n, _ = fr["resets"].get(why) or (0, None)
    fr["resets"][why] = [n + 1, start]


def of(hub):
    """The snapshot's field of hubd's feed routes ({} without them)."""
    return field((getattr(hub, "feeds", None) or {}).get(KEY))


def reduced(reduce, state, ev, known, box):
    """reducer.reduce(state, ev, known), the rows an accepted event puts into other sessions' feeds noted into box -
    hubd's box of the feed routes (None: reduce alone)."""
    if box is None or known == "rejected":
        return reduce(state, ev, known)
    before = set(state["messages"])
    new, actions, why = reduce(state, ev, known)
    if why is None:
        note(box, new, ev, before)
    return new, actions, why


def note(box, st, ev, before):
    """After the fold of an accepted event (reduced): its foreign rows (before - the message ids the state had before
    it); a failure costs the rows of this event only (broken), never the verdict."""
    seq = ev.get("seq", st["seq"])
    fr = box.get(KEY)
    if not isinstance(fr, dict):
        fr = box[KEY] = fresh(seq)
    elif fr.get("parse") != _parse() or fr.get("lang") != _lang():
        reset(fr, "parse" if fr.get("parse") != _parse() else "lang", seq)
    try:
        _keep(st, fr, ev, before)
    except Exception as e:  # noqa: BLE001 — the reader fails on the same event the same way
        print(f"hubd: feed rows of event {seq} ({ev.get('type')}) not kept — {e!r}", flush=True)   # a fault of the code
        fr["broken"] = (fr["broken"] + [seq])[-BROKEN:]


def _keep(st, fr, ev, before):
    from core import journal, views
    if ev["type"] == "session.renamed":
        _renamed(st, fr, ev)
    own = journal.session_of(ev)
    got = [(who, _plain(item)) for who, item in views.core_rows(st, ev, before, views._items(st, ev)) if who != own]
    for who in {w for w, _ in got}:
        _group(fr, ev["seq"], who, [r for w, r in got if w == who])
    while fr["bytes"] > TOTAL:
        _evict(fr, None)


def _renamed(st, fr, ev):
    """A rename the core did (a journal may hold a refused one without core.rejected): the floors and counts go with the
    name; rows keep theirs (a reader places a row under the name at its event) and count under the final one (_final)."""
    seq, new = ev.get("seq", st["seq"]), (ev.get("data") or {}).get("to")
    fr["renamed"] = fr.get("renamed", []) + [seq]
    fr["renames"] = fr.get("renames", []) + [[seq, ev.get("entity"), new]]
    if ev.get("entity") in fr["feeds"]:
        fr["feeds"][new] = fr["feeds"].pop(ev["entity"])


def _final(fr):
    """A kept row's feed now: name, seq -> its name after fr's renames."""
    return final(fr.get("renames") or [])


def _group(fr, seq, who, mine):
    """The rows of one event in feed who kept; the oldest go while the feed holds too many."""
    meta = fr["feeds"].setdefault(who, {})
    size = sum(map(_size, mine))
    if len(mine) > ROWS or size > BYTES:   # a group too big to keep: the feed's floor goes above it
        meta["cut"] = seq
        return
    fr["rows"] += [[seq, who, r] for r in mine]
    meta["n"], meta["bytes"] = meta.get("n", 0) + len(mine), meta.get("bytes", 0) + size
    fr["bytes"] += size
    while meta["n"] > ROWS or meta["bytes"] > BYTES:
        _evict(fr, who)


def _plain(item):
    return json.loads(json.dumps({k: v for k, v in item.items() if k not in ("k", "rev", "mod")}, default=str))


def _size(row):
    return len(json.dumps(row, ensure_ascii=False))


def _evict(fr, who):
    """The oldest group (one event's rows) of feed who (None - of any feed) goes; its feeds' floor rises above it."""
    name_of = _final(fr)
    mine = lambda r: who is None or name_of(r[1], r[0]) == who  # noqa: E731
    seq = next((r[0] for r in fr["rows"] if mine(r)), None)
    if seq is None:   # counted rows it has none of: the count is wrong, not the event
        fr["feeds"].setdefault(who, {}).update(n=0, bytes=0)
        return
    gone = [r for r in fr["rows"] if r[0] == seq and mine(r)]
    fr["rows"] = [r for r in fr["rows"] if not (r[0] == seq and mine(r))]
    for _, w, row in gone:
        meta = fr["feeds"].setdefault(name_of(w, seq), {})
        size = _size(row)
        meta.update(n=meta.get("n", 1) - 1, bytes=meta.get("bytes", size) - size, cut=max(meta.get("cut", 0), seq))
        fr["bytes"] -= size


def taken(box, data):
    """A snapshot or the state file restored (reducer.fold, journal.load_state): its routes, or none - one a core
    without them wrote (the first start after an update, an older core that ran meanwhile). box None: a reader's load."""
    import copy
    if box is not None:
        got = data.get("routes")
        box[KEY] = copy.deepcopy(got) if isinstance(got, dict) else None


def loaded(box, seq):
    """hubd loaded its state up to seq: without routes they start complete from the next event (box None: none kept)."""
    if box is not None and not isinstance(box.get(KEY), dict):
        box[KEY] = fresh(seq + 1)
    return box


def field(fr):
    """The "routes" field of a snapshot or the state file ({} without routes)."""
    return {"routes": fr} if fr is not None else {}


def to_carry(box, fresh_start, load):
    """The routes a rotation carries. fresh_start (a scrub: the rows were made of the events before the cleaning; a
    backfill: their floors are of the journal without its archive): none go on, the feeds read as an older core. A
    caller without hubd's box (None): the routes as a hubd starting now holds them (load fills a box)."""
    if fresh_start:
        return None
    if box is None:
        box = {}
        load(box)
    return box.get(KEY)


def final(renames):
    """name, seq -> the name a session of that name at seq bears after the renames ([[seq, old, new], ...])."""
    by = {}
    for seq, old, new in renames:
        by.setdefault(old, []).append((seq, new))

    def name_of(name, seq):
        for _ in range(len(renames) + 1):
            nxt = next(((s, n) for s, n in by.get(name, ()) if s > seq), None)
            if nxt is None:
                return name
            seq, name = nxt
        return name
    return name_of


def carry(state, fr, body, keep, per_session, refused):
    """journal.rotate: (the event numbers to carry, the fields of the "rotate-start" snapshot, the routes fr of the
    state go on as - the "rotate" snapshot's - or None). A live feed's own events are journal.session_of through its
    renames, not an agent's steps (journal.agent_steps); its share - the last per_session of them."""
    fr = fr if isinstance(fr, dict) else None
    live = {n for n, s in (state.get("sessions") or {}).items() if s.get("state") != "removed"}
    renames = _renames(fr, body, refused)
    name_of = final(renames)
    own, chosen, shares = _shares(body, live, name_of, keep, per_session)
    lo, full = _floors(fr, body, live, own, chosen)
    rows, alone, kept = _sources(fr, body, live, name_of, chosen, lo, full)
    head = {"starts": {f: seqs[0] for f, seqs in shares.items()}, "rows": rows, "lo": lo, "full": full,   # HEAD
            "alone": alone, "renames": [r for r in renames if name_of(r[2], r[0]) in live],
            "lang": (fr or {}).get("lang") or _lang(), "parse": (fr or {}).get("parse") or _parse()}
    return chosen, head, None if fr is None else _after(fr, kept, lo, chosen)


def _renames(fr, body, refused):
    """carry: the renames in body the core did ([[seq, old, new], ...]): not refused, and, with routes, one they saw
    (a journal may hold a refused one without core.rejected) or one before them."""
    return [[e["seq"], e.get("entity"), (e.get("data") or {}).get("to")] for e in body
            if e["type"] == "session.renamed" and e["seq"] not in refused
            and (fr is None or e["seq"] in set(fr.get("renamed", ())) or e["seq"] < fr["from"])]


def _after(fr, kept, lo, chosen):
    """carry: the routes fr goes on as after the rotation - the rows kept, each feed's floor its lo; a rename stays
    while a kept row is older (its row counts under the name it led to)."""
    name_of = _final(fr)
    first = min((seq for seq, _, _ in kept), default=None)
    after = {**fr, "rows": kept, "bytes": 0, "resets": {}, "broken": [], "feeds": {f: {"b": lo[f]} for f in lo},
             "renamed": [s for s in fr.get("renamed", ()) if s in chosen],
             "renames": [r for r in fr.get("renames", ()) if first is not None and r[0] > first]}
    for seq, who, row in kept:
        meta = after["feeds"].setdefault(name_of(who, seq), {})
        size = _size(row)
        meta["n"], meta["bytes"] = meta.get("n", 0) + 1, meta.get("bytes", 0) + size
        after["bytes"] += size
    return after


def _shares(body, live, name_of, keep, per_session):
    """carry: each live feed's own events, the events carried (the common tail and the shares), the shares."""
    from core import journal
    steps, own = journal.agent_steps(body), {}
    for e in body:
        n = journal.session_of(e)
        if n is not None and e["seq"] not in steps and name_of(n, e["seq"]) in live:
            own.setdefault(name_of(n, e["seq"]), []).append(e["seq"])
    chosen = {e["seq"] for e in body[-keep:]} if keep else set()
    shares = {f: seqs[-per_session:] for f, seqs in own.items()} if per_session else {}
    for seqs in shares.values():
        chosen.update(seqs)
    return own, chosen, shares


def _floors(fr, body, live, own, chosen):
    """carry: each live feed's lo (above its last own event not carried and the rows it lost) and full."""
    end = body[-1]["seq"] + 1 if body else 0
    feeds, lo, full = (fr or {}).get("feeds") or {}, {}, {}
    for f in sorted(live):
        meta = feeds.get(f) or {}
        left = [s for s in own.get(f, ()) if s not in chosen]
        lo[f] = max(meta.get("b", 0), left[-1] + 1 if left else 0, meta.get("cut", -1) + 1)
        full[f] = max(meta.get("b", 0), fr["from"] if fr else end)
    return lo, full


def _sources(fr, body, live, name_of, chosen, lo, full):
    """carry: the kept rows that go on - at their event (carried for them, added to chosen) or alone - and all of them."""
    from core import corewrite, journal
    at = {e["seq"]: e for e in body}
    rows, alone, kept = {}, [], []
    for seq, who, row in (fr or {}).get("rows", ()):
        f = name_of(who, seq)
        if f not in live or seq < max(lo[f], full[f]):
            continue
        e = at.get(seq)
        src = e and journal.session_of(e)
        if e is not None and (seq in chosen or src is None or name_of(src, seq) not in live):
            chosen.add(seq)   # its own feed does not cut there: no live feed's, or carried anyway
            rows.setdefault(str(seq), []).append([who, row])
        else:   # without its event: the badge now, as the reader would put it
            mod = corewrite.author(e) if e is not None else None
            row = {**row, "mod": mod} if mod else row
            alone.append([seq, who, row])
        kept.append([seq, who, row])
    return rows, alone, kept


def fits(data):
    """Whether a reader takes a carry's kept rows: the same parse, and the language it reads in (a session's process
    reads in English and takes them as they are - its feed is in two languages anyway)."""
    return data.get("parse") == _parse() and (data.get("lang") == _lang() or bool(os.environ.get("HUB_SESSION")))


def doctor(state_dir):
    """`hub doctor`: the rows of the routes as hubd saved them - a reset since then shows after its next save."""
    from core import journal
    try:
        fr = journal.read_state_file(state_dir).get("routes")
        if not doctor_rows(fr):   # the usual case: the journal is not read
            return []
        return doctor_rows(fr, _rotated_at(os.path.join(state_dir, "journal.jsonl")))
    except (OSError, ValueError, AttributeError):
        return []


def _rotated_at(path):
    """The number of the last rotation's "rotate" snapshot in the journal path; 0 - the journal began without one."""
    from core import journal
    with open(path, "rb") as f:
        got = journal._carry(f)
        if not got:
            return 0
        f.seek(got[1])
        return int(journal._SEQ.match(f.read(64))[1])


def doctor_rows(fr, since=0):
    """`hub doctor` (fr - the state file's routes): a line when the kept rows were reset or failed to be made at event
    since or later - since the last rotation: the counts of an older core went through rotations and never left. Not a
    warning: a few old rows of a feed are all it costs, and there is nothing to do about it."""
    from core import i18n
    if not isinstance(fr, dict):
        return []
    at = [r[1] for r in (fr.get("resets") or {}).values()] + list(fr.get("broken") or [])
    if not any(seq >= since for seq in at):
        return []
    return [("ok", i18n.t("cli.doctor.what_feeds"), i18n.t("cli.doctor.feed_resets"))]
