"""Reading a journal rotation's carry (journal.rotate) in views.Reader.

The carry is the new journal's head: a "rotate-start" snapshot with the state before the first carried event, the carried
events, then the "rotate" snapshot with the core's state. The carried events are the common tail and each live session's
share of its own events, plus the events of foreign rows hubd kept (core/routes.py) whose feed would not cut there. The
rows depend on the state at the event and the carry's base is older: the snapshot gives the kept ones (rows - at their
carried event; alone - without one, by seq), and each feed its floors: lo - nothing below it, everything of the feed
from it; full - a foreign row from it only as kept, below it folded here, as an older core reads it.
"""
from core import journal, routes


def begin(data):
    """What the reader keeps while it reads a carry, from its "rotate-start" snapshot. A carry without floors (an older
    core's): from - the start of the common tail, own - session -> the start of its share (count: its first event in it).
    Kept rows of another parse or language: none of them, the floors neither - the feeds read as an older core's."""
    starts, lo = data.get("starts"), data.get("lo")
    out = {"from": data.get("from"), "own": dict(starts or {}), "count": starts is None, "rows": data.get("rows") or {}}
    if isinstance(lo, dict) and not routes.fits(data):
        out["rows"] = {}
    elif isinstance(lo, dict):
        renames = data.get("renames") or []
        out.update(lo=lo, full=data.get("full") or {}, alone=list(data.get("alone") or []),
                   renamed={r[0] for r in renames}, name_of=routes.final(renames))
    return out


def seen(reader, carried, event):
    """A carried event (carried None - not a carry): the kept rows without an event before it go in first; an older
    carry counts each session's first event in it as the start of its share."""
    if not carried:
        return
    _alone(reader, carried, event["seq"])
    if carried["count"]:
        carried["own"].setdefault(journal.session_of(event), event["seq"])


def _alone(reader, carried, upto):
    rows = carried.get("alone") or []
    while rows and rows[0][0] < upto:
        _, who, row = rows.pop(0)
        reader.keys += 1
        item = {**row, "k": reader.keys}
        reader.touch(who, item)
        reader.timelines.setdefault(who, []).append(item)


def rows(carried, event, produced):
    """The rows of a carried event (None - not a carry): its own session's from the reader; a foreign feed's from the
    kept ones at or above that feed's full, the reader's below it."""
    if not carried:
        return produced
    kept, own, seq = carried["rows"].get(str(event["seq"])), journal.session_of(event), event["seq"]
    if "lo" in carried:
        full, name_of = carried["full"], carried["name_of"]
        cold = [(w, it) for w, it in produced if w == own or seq < full.get(name_of(w, seq), seq + 1)]
        return cold + [(w, dict(it)) for w, it in kept or ()]
    if kept is None:
        return produced
    return [(w, it) for w, it in produced if w == own] + [(w, dict(it)) for w, it in kept]


def renamed(carried, event):
    """A rename the reader carries out though its base refused it: hubd renamed the session then."""
    return bool(carried) and event["seq"] in carried.get("renamed", ())


def _floor(carried, name, line):
    """Where the feed name (its rows line) starts after the carry (trim)."""
    start, lo = carried.get("from"), carried.get("lo") or {}
    if name in lo:
        return lo[name]
    if "lo" in carried:   # not live at the rotation: no share, its rows below the common tail were only sources
        return start
    return start if start is not None and any(it.get("seq", 0) >= start for it in line) else carried["own"].get(name)


def trim(reader, carried, seq):
    """The carry ended (at the "rotate" snapshot seq). A feed with floors keeps what is at or above its lo. Otherwise a
    session timeline has no holes: from the common tail, if it has rows of this session, otherwise from the start of its
    share; what is earlier is in the archive (core/history.py). An old foreign event (the result of a sleeping executor)
    gave a row in the assigner's timeline too: a lone one, hours earlier than the rest — loading the past would go only
    older than it, and everything between them was lost. None: the reader's carried."""
    _alone(reader, carried, seq)
    for name, line in reader.timelines.items():
        floor = _floor(carried, name, line)
        if floor is None or not line or line[0].get("seq", 0) >= floor:
            continue
        for item in line:
            if item.get("seq", 0) < floor and item.get("kind") == "tool":
                reader.tools.pop(item.get("id"), None)
        line[:] = [it for it in line if it.get("seq", 0) >= floor]
        reader.cut.add(name)
        reader.touch(name)
