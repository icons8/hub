"""Timeline rows between the core and a session that are no words for the owner: the core's order to the hub session to
greet a new owner, and a handover of work before sleep (the request, the turn it took, the line to the hub).

A row gets the field `aside` (its kind: "invite" or "handover"). It stays in the timeline: `hub show` prints it, and the
page needs its place — a message begins a turn. The page draws no such row (static/js/asides.js)."""
from core import forms, machines, reducer

INVITE = str(reducer.INVITE).split("{", 1)[0]


def mark(msg):
    """{"aside": kind} for a message the core or the hub's closing wrote (views.core_row), {} for any other."""
    kind = (forms.sender(msg) or {}).get("kind")
    text = str(msg.get("text") or "")
    if kind == "core" and text.startswith(INVITE):
        return {"aside": "invite"}
    if kind == "core" and text.startswith(reducer.DONE_MARK) or kind == "hub" and text.startswith(reducer.HANDOFF_MARK):
        return {"aside": "handover"}
    return {}


def handed_over(reader, name, event):
    """turn.result of a session that handed its work over and went to sleep: the turn's words and steps are aside. Not
    when the turn is the owner's as well (his message, his task) or the result answers a task: then it is the only
    place of that answer."""
    st, seq = reader.state, event["seq"]
    sess = st["sessions"].get(name) or {}
    if reducer.done_body((event.get("data") or {}).get("text")) is None or sess.get("state") not in machines.SLEEP \
            or sess.get("owner_reply") == seq or any(d.get("replied_seq") == seq for d in st["delegations"].values()):
        return False
    for row in reversed(reader.timelines.get(name) or []):
        if row["seq"] < (sess.get("turn_seq") or 0):
            break
        if row["kind"] == "tool" or row["kind"] == "out" and not row.get("error"):
            row["aside"] = "handover"
            reader.touch(name, row)
    return True
