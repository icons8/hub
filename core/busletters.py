"""What became of the words the sessions gave for other hubs (snapshot key `letters`): the page's thread with a hub says
whether they have gone (js/busthread.js). Read from the bus's tables when a snapshot is made: a letter waits for the
liaison or for the owner's card long after its row of the feed was built, so the row itself carries nothing.

{row id: {"state", "at"?}} — `unsent`: with the liaison or on the owner's card; `failed`: declined, it never went;
`lost`: it went and was refused there or expired; `sent`, with the time it went. A letter that is not here went as soon
as it was written (and that hub wrote nothing in between), or is older than the bus's tables: the page shows it as sent
at its row's time."""
from bisect import bisect_left, bisect_right

from core import bustext

LATE = 10   # seconds from the words to their going, from which the time of the row is not the time they went


def _of_out(o, wrote, heard):
    """The state of the words an outgoing message carries; None — they went at once. heard — when that hub wrote, in order:
    its words between the letter and its going are not an answer to it, so the page needs the time."""
    if o.get("status") in ("requested", "held"):
        return {"state": "unsent"}
    if o.get("status") in ("refused", "expired"):
        return {"state": "lost" if o.get("signed") else "failed"}
    went = o.get("signed") or wrote
    between = bisect_left(heard, wrote) < bisect_right(heard, went)
    return {"state": "sent", "at": went} if went - wrote >= LATE or between else None


def _of_request(req, mid, out, parts, heard):
    """The state of a session's request to the liaison. Its answer is the message in `out`, whatever that one's basis (the
    liaison may write the text anew after the owner's correction). parts — the messages that hold the words of a request
    the core could not tie to them (busstate._words_of)."""
    o = out.get(req.get("out") or "")
    if o is not None:
        return _of_out(o, req["ts"], heard)
    if req.get("outcome") == "sent":
        return None
    if bustext.went(parts, mid):
        went = max(p.get("signed") or 0 for p in parts.values() if mid in p["words_of"])
        return _of_out({"signed": went}, req["ts"], heard)
    return {"state": "failed" if req.get("outcome") == "declined" else "unsent"}


def _heard(bus):
    """{contact: the times that hub wrote, in order}."""
    heard = {}
    for x in (bus.get("inbox") or {}).values():
        heard.setdefault(x.get("contact"), []).append(x.get("ts") or 0)
    return {name: sorted(times) for name, times in heard.items()}


def view(st):
    bus = (st or {}).get("bus") or {}
    out = bus.get("out") or {}
    parts = {k: o for k, o in out.items() if o.get("words_of")}
    heard = _heard(bus)
    got = {mid: _of_request(req, mid, out, parts, heard.get(req.get("contact"), ())) for mid, req in (bus.get("requests") or {}).items()}
    # words straight to an own hub have no request: their row is named by the event that sent them (views._items)
    got.update({f"m{o['of']}": _of_out(o, o["ts"], heard.get(o.get("contact"), ()))
                for o in out.values() if o.get("direct") and o.get("of")})
    return {mid: x for mid, x in got.items() if x}
