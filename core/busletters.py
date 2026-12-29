"""What became of the words the sessions gave for other hubs (snapshot key `letters`): the page's thread with a hub says
whether they have gone (js/busthread.js). Read from the bus's tables when a snapshot is made: a letter waits for the
liaison or for the owner's card long after its row of the feed was built, so the row itself carries nothing.

{row id: {"state", "at"?}} — `unsent`: with the liaison or on the owner's card; `failed`: declined, it never went;
`lost`: it went and was refused there or expired; `sent`, with the time it went. A letter that is not here went as soon
as it was written (and that hub wrote nothing in between), or is older than the bus's tables: the page shows it as sent
at its row's time."""
from bisect import bisect_left, bisect_right

from core import bustext, liaison

TIED = ("basis", "asker", "answers", "words_of", "decline")   # what says whose words an outgoing message carries
LATE = 10   # seconds from the words to their going, from which the time of the row is not the time they went


def _cards(st):
    """The liaison's questions the owner has not answered."""
    return {a.get("id") for a in ((st.get("sessions") or {}).get(liaison.NAME) or {}).get("asks") or ()}


class _Tables:
    """The bus's tables as one snapshot reads them, each passed over once."""

    def __init__(self, st):
        bus = st.get("bus") or {}
        self.messages, self.requests, self.out = st.get("messages") or {}, bus.get("requests") or {}, bus.get("out") or {}
        self.cards = _cards(st)
        self.heard, self.answered = {}, {}   # when each contact wrote, in order; when a thread last had its words
        for x in (bus.get("inbox") or {}).values():
            at, thread = x.get("ts") or 0, (x.get("contact"), x.get("thread"))
            self.heard.setdefault(x.get("contact"), []).append(at)
            self.answered[thread] = max(at, self.answered.get(thread, 0))
        for times in self.heard.values():
            times.sort()
        # letters the core tied to no request: with the words of some in them (busstate._words_of), or quite reworded
        # (one whose receipt alone was lost went)
        self.parts = {k: {**o, "status": "delivered"} if self.of_out(o) == "sent" else o
                      for k, o in self.out.items() if o.get("words_of")}
        self.loose = self.reworded()

    def went(self, contact, wrote, at):
        """Words that went at `at`; None — at once. That hub's words between the letter and its going are not an answer to
        it, so the page needs the time then too."""
        heard = self.heard.get(contact, ())
        between = bisect_left(heard, wrote) < bisect_right(heard, at)
        return {"state": "sent", "at": at} if at - wrote >= LATE or between else None

    def of_out(self, o):
        """The state of the words the outgoing message o carries, before the time they were written is looked at."""
        if o.get("status") in ("requested", "held"):
            return "unsent"
        if o.get("status") == "expired" and self.answered.get((o["contact"], o.get("thread")), 0) > (o.get("signed") or 0):
            return "sent"   # only the receipt was lost: that hub answered in the thread
        if o.get("status") in ("refused", "expired"):
            return "lost" if o.get("signed") else "failed"
        return "sent"

    def letter(self, o, contact, wrote):
        state = self.of_out(o)
        return self.went(contact, wrote, o.get("signed") or wrote) if state == "sent" else {"state": state}

    def request(self, mid, req):
        """The state of a session's request to the liaison. Its answer is the message in `out`, whatever that one's basis
        (the liaison may write the text anew after the owner's correction)."""
        o = self.out.get(req.get("out") or "")
        if o is not None:
            return self.letter(o, req["contact"], req["ts"])
        if req.get("outcome") == "sent":
            return None
        mine = [o for o in self.parts.values() if mid in o["words_of"]]
        if mine and bustext.went(self.parts, mid):
            return self.went(req["contact"], req["ts"], max(o.get("signed") or 0 for o in mine))
        return self.untied(mid, req, mine)

    def reworded(self):
        """{contact: when the latest letter in the liaison's own words, tied to nobody's, was written}, of those that went."""
        loose = {}
        for o in self.out.values():
            if o.get("source") == liaison.NAME and not any(o.get(k) for k in TIED) and self.of_out(o) == "sent":
                loose[o["contact"]] = max(o["ts"], loose.get(o["contact"], 0))
        return loose

    def untied(self, mid, req, mine):
        """A request whose words are not known to have gone; mine — the letters with a smaller part of them. None —
        nothing is claimed, the page shows it as before: a letter in the liaison's own words went to that hub since."""
        declined = req.get("outcome") == "declined"
        if declined and req.get("why") != "bus_off" or self.messages.get(mid, {}).get("state") == "failed":
            return {"state": "failed"}   # by the liaison, or the owner took it out of the queue
        if not declined and any(q["qid"] in self.cards for q in req.get("questions") or ()):
            return {"state": "unsent"}
        if mine:
            return self.partly(mid, req, sorted(mine, key=lambda o: o["ts"]), declined)
        if self.loose.get(req["contact"], 0) > req["ts"]:
            return None
        # the bus was turned off; or the core has dropped the message, a day old, and the liaison never asked about it
        never = declined or mid not in self.messages and not req.get("questions")
        return {"state": "failed" if never else "unsent"}

    def partly(self, mid, req, mine, declined):
        """The latest try of what did not go, then or later; none — the part that went may be all there was to send, the
        rest a note to the liaison."""
        gone, stuck = [], None
        for o in reversed(mine):
            if (state := self.of_out(o)) == "sent":
                gone.append(o["words_of"][mid])
            elif state == "unsent" or not bustext.again(o["words_of"][mid], gone):
                stuck = state
                break
        if stuck is None:
            return self.went(req["contact"], req["ts"], max(o.get("signed") or 0 for o in mine))
        return {"state": "failed" if declined and stuck == "unsent" else stuck}


def view(st):
    t = _Tables(st or {})
    got = {mid: t.request(mid, req) for mid, req in t.requests.items()}
    # words straight to an own hub have no request: their row is named by the event that sent them (views._items)
    got.update({f"m{o['of']}": t.letter(o, o["contact"], o["ts"]) for o in t.out.values() if o.get("direct") and o.get("of")})
    return {mid: x for mid, x in got.items() if x}


def _mark(st):
    """What a letter's state changes with, cheap to take: the fold edits the bus's tables in place and counts no edits. The
    fate of every outgoing message, the letter of every request; of those not decided also what `untied` reads."""
    bus = st.get("bus") or {}
    inbox, out, requests = (bus.get(k) or {} for k in ("inbox", "out", "requests"))
    messages, cards = st.get("messages") or {}, _cards(st)
    return ([(len(t), next(reversed(t), None)) for t in (inbox, out, requests)], [o.get("status") for o in out.values()],
            [(r.get("outcome"), r.get("out")) for r in requests.values()],
            [(m, (messages.get(m) or {}).get("state"), any(q["qid"] in cards for q in r.get("questions") or ()),
              bool(r.get("questions")))
             for m, r in requests.items() if r.get("outcome") is None or r.get("why") == "bus_off"])


def kept(st, last):
    """view(st), made anew only when the letters may have changed: a snapshot is made on every event of the hub, most of
    them not the bus's. last — the caller's dictionary with the previous one."""
    mark = _mark(st or {})
    if last.get("mark") != mark:
        last.update(view=view(st), mark=mark)
    return last["view"]
