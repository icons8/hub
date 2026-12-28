"""Errands of the voice control (spec d4704025, section 5): what the owner told a session or the hub by voice stays open
until its holder closes it by its number. A task closed, an answer given or "I'll do it" closes nothing.

A message.received with `errand: true` (the owner's words, spoken "voice") starts one: e<seq> beside the message m<seq>;
`errand: "e123"` adds to one that is there: more of the request, a call-off, "no, it is not done". The holder is whoever
got the message; it closes the errand, names the time to ask again or gives it to the hub (`hub errand`, core/errandcli.py).

st["errands"][id] = {id, message, to, state, since, created, next, misses, rev, shown, adds: [mN], asks: [qN],
                     answers: [mN], news?, check?, passed?: [{from, ts, why}], result?, how?}
adds — what the owner said more, and the copy a new holder got; answers — the messages that closed its cards: a turn on
them is of the errand, but they are no words of it (one may be a refusal, or the hub's).
state: open → waiting (a card that grew out of it is open) | done | dropped | stalled (its holder is gone, or two checks
brought no command). rev grows with every state the page tells the owner about, shown is the last
one a page has told.

The core asks by itself (pending, on_timer): QUIET after the last turn on the request, a message to the holder. While a
turn on it runs, nobody is asked. The words are read from the messages themselves: they stay in the state as long as the
record does (keeps), also past the day the core keeps the others.

What an event means for the errands is read after it (follow), in one place: a turn, a card, a session gone, a rename.
A turn is of an errand when the messages it took began with the errand's words (core/chain.py)."""
from core import chain, forms, identity, sessionrows, spoken, tools
from core.coretext import T
from core.dispatch import NEXT
from core.machines import step

MARK = "errands_on"             # core.started and the state: this core keeps errands
FEATURE = "errands"             # the snapshot's features (core/modclaims.CORE_FEATURES)
VOICE = "voice"                 # the value of `spoken` an errand comes with (core/spoken.py)
CODE, MOVED_CODE, SHOWN_CODE = "errand_bad", "errand_moved", "errand_shown"
TIMER = "errand:"
OVER = ("done", "dropped")
GONE = ("removed", "closed", "failed")
UNREAD = ("queued", "typing", "aside")
QUIET = 600                     # silence after the last turn on the request before the core asks
AGAIN = 2 * 3600                # and after a check that brought no command
HOLD = 2 * 3600                 # a turn of another session on it holds the check this long at most
KEEP = 86400                    # a closed one stays this long: "no, it is not done" opens it again
MISSES = 2
LATER_MAX = 7 * 24 * 60         # minutes
LINE = 300                      # a result, a reason: one line
HOW = {"done": "_done", "not_done": "_dropped", "no_errand": "_dropped", "cancelled": "_dropped"}
WORKS = ("working", "waiting-owner")
ANSWERS = ("answers_question", "hub_answers", "deputy_reply")   # the card a message closes

# A state machine as those of core/machines.py; here, because a process of the previous release reads new modules with its
# own machines in memory. "told": the page tells the owner of the new state.
_ON = ("open", "waiting", "stalled")
ERRAND = {
    "initial": "absent",
    "transitions": {
        "_taken": {"absent": ("open", [])},
        "_added": {"open": ("open", []), "waiting": ("waiting", []),   # the owner said more: a closed one is open again
                   **{s: ("open", []) for s in ("stalled", "done", "dropped")}},
        "_card": {s: ("waiting", ["told"]) for s in _ON},
        "_card_gone": {"waiting": ("open", [])},
        "_stuck": {s: ("stalled", ["told"]) for s in ("open", "waiting")},
        "_done": {s: ("done", ["told"]) for s in _ON},
        "_dropped": {s: ("dropped", ["told"]) for s in _ON},
        "errand.later_requested": {"open": ("open", []), "waiting": ("waiting", []), "stalled": ("open", [])},
        "errand.pass_requested": {s: ("open", []) for s in _ON},
    },
}

BAD = T("core.errands.bad", "This is no errand of yours that can be added to: say it anew")
MOVED = T("core.errands.moved", "The errand is with {name} now")
NONE = T("core.errands.none", "no errand {id} — yours: hub errand list")
NOT_YOURS = T("core.errands.not_yours", "errand {id} is with {name}: only {name} closes it")
OVER_WHY = T("core.errands.over", "errand {id} is closed already")
ADDED = T("core.errands.added", "errand {id}: the owner has said more about it: \"{text}\". It is in your queue: do that too, "
                                "then close the errand in the turn that reads it")
NEEDS_LINE = T("core.errands.needs_line", "say in one line what came out of it or why not")
HUB_KEEPS = T("core.errands.hub_keeps", "the hub has nobody to give an errand to: hand out the work, the errand stays yours")
OWNER_ONLY = T("core.errands.owner_only", "the owner does this on the page")
WHEN = T("core.errands.when", "when to ask again: 1 minute to 7 days")
TOLD = T("core.errands.told", "the owner has been told already")
GIVEN = T("core.errands.given", "The owner gave errand {id}, \"{text}\", to {name}: stop your work on it, take back your card "
                                "on it if one is open (hub question withdraw), and tell {name} what is done already.")
CHECK = T("core.errands.check",
          "Errand {id} is still open. The owner asked, by voice: \"{text}\"\n\nIs everything they asked for done? Look, then end "
          "this turn with one command:\nall done — `hub errand done {id} \"<what came out, one line>\"`;\nnot yet — push it "
          "on and `hub errand later {id} 40m` (40m, 3h: when to ask again);\nit will not be done — `hub errand drop {id} "
          "\"<why>\"`.\nNothing new for the owner — answer with one line «—».",
          shown="The core asks whether the errand is done: \"{text}\"")

YOURS = ("This is errand {id}. The core keeps it open until you close it by this number: `hub errand done {id} \"<what came "
         "out, one line>\"` in the turn where everything asked for is really done, a question answered included. A promise, a "
         "task handed out, a part of it done do not close it. Waiting for something — `hub errand later {id} 40m`, the core "
         "asks then. It will not be done — `hub errand drop {id} \"<why>\"`. The words are plainly not to you (a talk with "
         "someone else picked up by the microphone) — start nothing, `hub errand drop {id} --no-errand`.")
PASS_ON = " Not your work — leave it and `hub errand pass {id} \"<why>\"`: the hub takes it over."
MORE = ("The owner adds to errand {id}, \"{text}\": it is one matter, still open, with the same number. They call it off — stop "
        "and `hub errand drop {id} --cancelled`. Everything done, this too — `hub errand done {id} \"<what came out>\"`.")
PASSED = "{name} gave you this errand{why}; the words are the owner's own, `--for {message}` names them. "
ANSWERED = "The owner has answered cards about it: {cards} (`hub show qN`). "


def records(st):
    return st.get("errands") or {}


def words_of(e):
    """Ids of the errand's own words: the request, what was added, a new holder's copy."""
    return (e["message"], *e["adds"])


def links(e):
    """Ids of the messages a turn on which is a turn on the errand: its words and the answers to its cards."""
    return (*words_of(e), *e["answers"])


def text_of(st, e):
    """The owner's words, whole: the request and what they added (not the copy a new holder got)."""
    said = [m for m in map(st["messages"].get, words_of(e)) if m and not m.get("errand_copy")]
    return "\n".join(str(m.get("text") or "") for m in said)


def _cut(text, most):
    line = " ".join(str(text or "").split())
    return line if len(line) <= most else line[:most - 1] + "…"


def _move(e, event, ts):
    to = step(ERRAND, e["state"], event)
    if to is None:
        raise tools.Rejected(OVER_WHY.format(id=e["id"]))
    if to[0] != e["state"]:
        e["state"], e["since"] = to[0], ts
        e["rev"] += "told" in to[1]


# --- the owner's words ----------------------------------------------------------------------------------------------

def admitted(st, data, ts):
    """The data of a message.received (after spoken.admitted) the core goes on with. Rejected: an errand that is not the
    owner's word by voice, one it does not know, one that is with another session by now."""
    if "errand" not in data or not st.get(MARK):
        return data
    e = records(st).get(str(data["errand"]))
    if data.get("spoken") != VOICE or not tools.from_owner(data) or not (data["errand"] is True or e):
        raise tools.Rejected(forms.Why(BAD, CODE))
    if e and identity.address(st, str(data.get("to") or "").strip()) != e["to"]:
        raise tools.Rejected(forms.Why(MOVED.format(name=e["to"]), MOVED_CODE))
    return data


def note(st, ev, data, name):
    """The service notes the message starts with: the errand's number and how its holder (session name) closes it."""
    if "errand" not in data or not st.get(MARK):
        return []
    e = records(st).get(str(data["errand"]))
    if e:
        return [MORE.format(id=e["id"], text=_cut(text_of(st, e), 80))]
    return [_yours(st, f"e{ev['seq']}", name)]


def _yours(st, eid, name):
    return (YOURS + ("" if _is_hub(st, name) else PASS_ON)).format(id=eid)


def _is_hub(st, name):
    return (st["sessions"].get(name) or {}).get("kind") == "hub"


def _taken(st, ev, data):
    """The message went through: a new record, or more words of one that is there."""
    mid, ts = f"m{ev['seq']}", ev["ts"]
    msg, e = st["messages"].get(mid), records(st).get(str(data["errand"]))
    if msg and e:
        e["adds"].append(mid)
        _move(e, "_added", ts)
        _heard(st, e, ts)
        for k in ("result", "how"):
            e.pop(k, None)
    elif msg:
        eid = f"e{ev['seq']}"
        st.setdefault("errands", {})[eid] = {
            "id": eid, "message": mid, "to": msg["session"], "state": step(ERRAND, ERRAND["initial"], "_taken")[0],
            "since": ts, "created": ts, "next": ts + QUIET, "misses": 0, "rev": 0, "shown": 0, "adds": [], "asks": [], "answers": []}


def _heard(st, e, ts, after=QUIET):
    """The holder or the owner said something about it: the count of unanswered checks starts anew, and one not read yet
    is taken back."""
    e["misses"], e["next"] = 0, ts + after
    _take_back(st, [e.pop("check", None)], e["to"], ts, "the errand moved on")


def _take_back(st, mids, name, ts, why):
    from core import reducer
    for m in map(st["messages"].get, filter(None, mids)):
        if m and m["session"] == name and m["state"] in ("queued", "aside"):
            reducer._msg_move(m, "_fail", ts)
            m["reason"] = why


# --- the holder's and the owner's commands ----------------------------------------------------------------------------

def apply(st, ev, kind, data, actions, ctx):
    """errand.* events and the timer of a check (reducer.APPLY)."""
    if kind == "timer.fired" and str(ev.get("entity")).startswith(TIMER):
        return on_timer(st, ev)
    if kind.startswith("errand.") and kind in ACTS:
        e = records(st).get(str(ev.get("entity")))
        if not e:
            raise tools.Rejected(NONE.format(id=ev.get("entity")))
        return _pass(st, ev, e, data, actions) if kind == PASS else ACTS[kind](st, ev, e, data)
    return NEXT


def _holds(e, data):
    if not tools.from_owner(data) and (data.get("channel") != "session" or data.get("sender") != e["to"]):
        raise tools.Rejected(NOT_YOURS.format(id=e["id"], name=e["to"]))


def _closed(st, ev, e, data):
    _holds(e, data)
    how, said = data.get("how"), _cut(data.get("text"), LINE)
    if how not in HOW or not said and how in ("done", "not_done"):
        raise tools.Rejected(NEEDS_LINE)
    fresh = [m for m in map(st["messages"].get, links(e)[1:]) if m and m["session"] == e["to"] and m["state"] in UNREAD]
    if fresh and not tools.from_owner(data):
        raise tools.Rejected(ADDED.format(id=e["id"], text="\n".join(m["text"] for m in fresh)))
    _move(e, HOW[how], ev["ts"])
    _heard(st, e, ev["ts"])
    e.update(how=how, result=said, asks=[])


def _later(st, ev, e, data):
    _holds(e, data)
    n = data.get("minutes")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= LATER_MAX:
        raise tools.Rejected(WHEN)
    _move(e, "errand.later_requested", ev["ts"])
    _heard(st, e, ev["ts"], n * 60)


def _pass(st, ev, e, data, actions):
    from core import reducer
    _holds(e, data)
    hub = reducer._hub(st)
    if not hub or e["to"] == hub:
        raise tools.Rejected(HUB_KEEPS)
    _move(e, "errand.pass_requested", ev["ts"])
    was = None if data.get("channel") == "session" else e["to"]
    _give(st, ev, e, hub, _cut(data.get("text"), LINE))
    if was:
        _tell_former(st, ev, e, was, actions)


def _tell_former(st, ev, e, was, actions):
    """The owner gave it over from the page: the former holder may be at it, and two would do the same. In a turn on it, or
    with its words on their way in — at once, between its steps; background work runs there — a message; else with
    whatever it gets next (an answer to its card, say): no turn for the sake of it."""
    from core import reducer
    sess = st["sessions"].get(was) or {"state": "removed"}
    if sess["state"] in GONE:
        return
    typed = any(m and m["session"] == was and m["state"] == "typing" for m in map(st["messages"].get, links(e)))
    at_it = typed or sess["state"] in chain.BUSY and e in _of_turn(st, sess)
    works = sess["state"] in reducer.LIVE and sess.get("background")
    msg = reducer.new_message(st, f"m{ev['seq']}", was, GIVEN.format(id=e["id"], name=e["to"], text=_cut(text_of(st, e), 80)),
                              ev["ts"], origin=forms.ORIGIN_CORE, **({} if at_it or works else {"fyi": True}))
    if at_it:
        reducer._rush(st, msg, ev["ts"], actions)


def _give(st, ev, e, name, why=""):
    """The errand goes to session name: it gets the owner's words as the owner's, and what the former holder has not read
    yet is taken from its queue, so that two do not do the same."""
    from core import reducer
    was, ts, first = e["to"], ev["ts"], st["messages"].get(e["message"]) or {}
    text = text_of(st, e)
    _heard(st, e, ts)
    _take_back(st, links(e), was, ts, f"given to {name}")
    if e["state"] == "waiting":   # its card is the former holder's
        _move(e, "_card_gone", ts)
    e.setdefault("passed", []).append({"from": was, "ts": ts, "why": why})
    e.update(to=name, asks=[])
    cards = [m["answers_question"] for m in map(st["messages"].get, e["answers"]) if m and m.get("answers_question")]
    msg = reducer.new_message(
        st, f"m{ev['seq']}", name, text, ts, origin=forms.owner_origin(first) + spoken.tail(first), from_owner=True,
        attachments=[f for m in map(st["messages"].get, words_of(e)) if m for f in m.get("attachments") or []],
        channel=first.get("channel"), **spoken.fields(first), errand_copy=e["id"],
        said=first.get("created", ts),   # when the owner said it: not a live word, whenever it is given over
        routing_note=PASSED.format(name=was, why=f": \"{why}\"" if why else "", message=e["message"])
        + (ANSWERED.format(cards=", ".join(cards)) if cards else "") + _yours(st, e["id"], name))
    e["adds"].append(msg["id"])


def _forget(st, ev, e, data):
    if not tools.from_owner(data):
        raise tools.Rejected(OWNER_ONLY)
    _take_back(st, [e.get("check")], e["to"], ev["ts"], "the errand moved on")
    del st["errands"][e["id"]]


def _shown(st, ev, e, data):
    rev = data.get("rev")
    if not tools.from_owner(data) or isinstance(rev, bool) or not isinstance(rev, int) or rev > e["rev"]:
        raise tools.Rejected(OWNER_ONLY)
    if rev <= e["shown"]:
        raise tools.Rejected(forms.Why(TOLD, SHOWN_CODE))
    e["shown"] = rev


PASS = "errand.pass_requested"
ACTS = {"errand.closed_requested": _closed, "errand.later_requested": _later, PASS: _pass,
        "errand.forget_requested": _forget, "errand.shown": _shown}


# --- what an event changed --------------------------------------------------------------------------------------------

def follow(st, ev):
    """After an accepted event: what it means for the errands."""
    kind, data = ev["type"], ev.get("data") or {}
    if kind == "message.received" and "errand" in data and st.get(MARK):
        _taken(st, ev, data)
    if not st.get("errands"):
        st.pop("errands", None)
        return
    if kind in ("turn.started", "turn.result", "turn.stopped"):
        _turn(st, ev, data)
    elif kind == "permission.requested":
        _asked(st, ev)
    elif kind == "message.cancel":
        _withdrawn(st, ev)
    for e in list(st["errands"].values()):
        _where(st, ev, e)
        if e["state"] not in OVER:
            _settle(st, ev, e)
        elif ev["ts"] - e["since"] >= KEEP:
            del st["errands"][e["id"]]


def _of_turn(st, sess):
    """The errands the session's turn is on: one of the messages it took is theirs, or began with theirs."""
    return [e for e in records(st).values() if any(_theirs(st, sess, links(e)))]


def _theirs(st, sess, ids):
    """For each matter the turn took (a turn without a message goes on with the former one): is it one of ids?"""
    from core import reducer
    took = [{m, chain.root(st, m)} for m in reducer._took(sess) if chain.root(st, m) or m in ids]
    return [bool(x & set(ids)) for x in took or [{sess.get("turn_root")}]]


def _turn(st, ev, data):
    from core import reducer
    sess = st["sessions"].get(ev.get("entity"))
    if not sess:
        return
    ts, took = ev["ts"], reducer._took(sess)
    end = "turn.stopped" if st.get("host") == "tmux" else "turn.result"   # tmux sends no results
    for e in _of_turn(st, sess):
        if e["state"] in OVER:
            continue
        e["news"], e["next"] = ts, max(e["next"], ts + QUIET)
        if ev["type"] != end or data.get("is_error") or data.get("turns") == 0 or sess["name"] != e["to"]:
            continue   # a cut turn is no answer: it goes on, and the check comes again at its time
        if e.get("check") in took:
            _missed(e, ts)
        elif not e.get("check"):
            e["misses"] = 0   # it works on it: "does not answer" would not be true


def _missed(e, ts):
    e.pop("check")
    e["misses"] += 1
    if e["state"] == "open" and e["misses"] >= MISSES:
        _move(e, "_stuck", ts)
    e["next"] = ts + AGAIN


def _asked(st, ev):
    """The turn's question went to the owner as a card: the errand the turn is on waits for them."""
    sess = st["sessions"].get(ev.get("entity")) or {}
    qid = f"q{ev['seq']}"
    if not any(a.get("id") == qid for a in sess.get("asks") or []):
        return
    for e in _of_turn(st, sess):   # two requests read in one turn: which of them it is about is not guessed
        if e["state"] not in OVER and all(_theirs(st, sess, links(e))):
            e["asks"].append(qid)
            _heard(st, e, ev["ts"])
            _move(e, "_card", ev["ts"])


def _withdrawn(st, ev):
    """The owner took the words out of the queue before they were read: the request itself — the errand goes with it."""
    mid = ev.get("entity")
    for e in list(st["errands"].values()):
        if mid == e["message"] or (st["messages"].get(mid) or {}).get("errand_copy") == e["id"]:
            del st["errands"][e["id"]]
        elif mid in e["adds"]:
            e["adds"].remove(mid)


def _where(st, ev, e):
    """The holder is where its last words are: a session renamed, an executor stopped before it read them (its queue went
    to whoever raised it). Only an addition went there — the new holder gets the whole."""
    words = [m for m in map(st["messages"].get, words_of(e)) if m]
    now = words[-1]["session"] if words else e["to"]
    if now == e["to"]:
        return
    whole = next((m for m in reversed(words) if m.get("errand_copy")), words[0])
    if whole["session"] == now or e["state"] in OVER:
        e["to"] = now
        return
    _take_back(st, words_of(e), now, ev["ts"], "given whole")
    _give(st, ev, e, now, "it was stopped")


def _settle(st, ev, e):
    """The holder gone, its cards closed: by any event, so it is looked at, not listened for."""
    ts = ev["ts"]
    if e["state"] != "stalled" and (st["sessions"].get(e["to"]) or {"state": "removed"})["state"] in GONE:
        e["asks"] = []
        _move(e, "_stuck", ts)
    if e["asks"]:
        _cards(st, ev, e)


def _cards(st, ev, e):
    from core import owner
    ts, mid = ev["ts"], f"m{ev['seq']}" if ev["type"] == "question.withdrawn" else None   # its notice names no card
    live = {a["id"] for _, s in sessionrows.listed(st) if s.get("asks") and s["state"] not in GONE
            for a in owner.open_asks(s, ts)}
    for qid in [q for q in e["asks"] if q not in live]:
        e["asks"].remove(qid)
        # the work goes on with the answer: the owner's, or the hub's or a deputy's while they are away
        for m in st["messages"].values():
            if (qid in map(m.get, ANSWERS) or m["id"] == mid) and m["id"] not in e["answers"]:
                e["answers"].append(m["id"])
                m.setdefault("root", e["message"])   # what begins in the turn on it is of the errand too
    if not e["asks"] and e["state"] == "waiting":
        _heard(st, e, ts)
        _move(e, "_card_gone", ts)


# --- the check ----------------------------------------------------------------------------------------------------------

def _held(st, e, now):
    """Not now: the holder has not read the words or the check yet, or a turn on the errand runs — the holder's own, or
    another session's (whom it gave the work to) that began less than HOLD ago."""
    for mid in (*links(e), e.get("check")):
        m = st["messages"].get(mid)
        if m and m["session"] == e["to"] and m["state"] in ("queued", "typing"):
            return True
    return any(s["state"] in chain.BUSY and (name == e["to"] or now - (s.get("turn_ts") or s["since"]) < HOLD)
               and e in _of_turn(st, s) for name, s in sessionrows.listed(st))


def pending(st, now=None):
    """The times of the checks: hubd fires errand:<id> at each (core/reducer.pending_timers)."""
    return [(e["next"], TIMER + e["id"], 0) for e in records(st).values()
            if e["state"] == "open" and not (now is not None and e["next"] <= now and _held(st, e, now))]


def on_timer(st, ev):
    from core import reducer
    e, ts = records(st).get(str(ev["entity"])[len(TIMER):]), ev["ts"]
    if not e or e["state"] != "open" or ts < e["next"] or _held(st, e, ts):
        return
    lands = reducer._lands_at(st, e["to"])
    if lands != e["to"]:   # an executor that handed in and sleeps: what is written to it goes to whoever raised it
        return _give(st, ev, e, lands, "it has handed in its work and is asleep")
    e["check"] = reducer.new_message(st, f"m{ev['seq']}", e["to"], CHECK.format(id=e["id"], text=text_of(st, e)), ts,
                                     origin=forms.ORIGIN_CORE, root=e["message"], errand=e["id"])["id"]
    e["next"] = ts + AGAIN


# --- for the rest of the core -----------------------------------------------------------------------------------------

def keeps(st):
    """Messages the core does not clean away (core.pruned) while their errand is there."""
    return {m for e in records(st).values() for m in links(e)}


def word_for(st, msg, sender):
    """The owner's words of an open errand are a word for its holder (`--for mN`), though they were said to another
    session and longer than a day ago (tools.owner_word)."""
    return any(e["to"] == sender.get("name") and e["state"] not in OVER and msg.get("id") in words_of(e)
               for e in records(st).values())


def view(st):
    """The page's rows, the newest first; no key without errands."""
    rows = [_row(st, e) for e in reversed(records(st).values())]
    return {"errands": rows} if rows else {}


def _row(st, e):
    mine = set(links(e))
    does = {d["session"] for d in st["delegations"].values() if d["state"] in WORKS and d.get("root") in mine}
    return {**{k: e.get(k) for k in ("id", "to", "state", "how", "result", "created", "since", "news", "rev", "shown")},
            "text": str((st["messages"].get(e["message"]) or {}).get("text") or "")[:200],
            "by": does.pop() if len(does) == 1 else e["to"], "card": e["asks"][0] if e["asks"] else None}
