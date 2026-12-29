"""A session whose work stands in the hub's own feed (`in_feed`): the page raised it for the person's words or for a deal
they picked, with no turn of the hub in between. Its words come there as its reply under theirs (core/views._task_reply),
with its own face, and the hub neither wakes on them nor retells them; what it missed is told in the label of the next
words the person writes to the hub (label).

session.requested from the owner with in_feed: true, task, deliver (hub_event). words: true - the task is the person's
own words, a row of theirs in the hub's feed; else `said`, what they answered (a card's row says it already), and task
is the brief. The words are a message of the hub's chat that no session has to take (delivered at once), and a task on
them (delegations.created): one record of the work, its question and its reply, the same as `hub task new --for`."""
from core import delegations, firstrun, tools

FIELD = "in_feed"
ROW = "in_feed"     # asiderows' kind of a record with no row of its own (a card's answer says it)
TOLD = 300          # characters of a reply in the hub's label


def asked(data):
    return data.get(FIELD) is True and data.get("deliver") is True and bool(str(data.get("task") or "").strip())


def task(st, ev, data, name, hub, ctx):
    """Its task: the person's words in the hub's chat and the task on them. -> False: not such a session, or no hub to
    show it in: the task is a plain message to the session."""
    if not asked(data):
        return False
    if not tools.from_owner(data):
        raise tools.Rejected("in_feed — only the owner's page raises a session into the hub's feed")
    sess = st["sessions"].get(name) or {}
    if not hub or hub == name or not sess:
        return False
    sess[FIELD] = hub
    brief, words = str(data["task"]).strip(), data.get("words") is True
    who = {k: data[k] for k in ("channel", "owner") if k in data}
    msg = ctx["new_message"](st, f"m{ev['seq']}x1", sess[FIELD], brief if words else str(data.get("said") or "").strip(),
                             ev["ts"], from_owner=True, channel=data.get("channel"), in_feed=name,
                             attachments=list(data.get("attachments") or []))
    msg["state"] = "delivered"
    delegations.created(st, ev, {**who, "session": name, "for": msg["id"], "context": None if words else brief}, ctx)
    st["delegations"][f"d{ev['seq']}"][FIELD] = True
    return True


def quiet(d, text):
    """A core note to the hub about such a task that wakes it for nothing: its reply is in the hub's feed already."""
    return bool(d.get(FIELD)) and str(text).startswith("REPLIED")


def timeout(st, ev, ctx):
    """A task's timer: while its session has not come up yet (the program, the sign-in) the task's clock stands."""
    d = st["delegations"].get(ev.get("entity")) or {}
    if d.get(FIELD) and d["deadline"] <= ev["ts"] and not (st["sessions"].get(d["session"]) or {}).get("ever_started"):
        d["deadline"] = ev["ts"] + delegations.TIMEOUT_SECONDS
        return
    delegations.timeout(st, ev, ctx)


def label(st, hub):
    """For the label of the person's words to the hub: the replies in its feed since its last turn, which it has not read."""
    since = (st["sessions"].get(hub) or {}).get("turn_seq") or 0
    got = [d for d in st["delegations"].values() if d.get(FIELD) and (d.get("replied_seq") or 0) > since]
    return "".join(f"; above in this chat {d['session']} (its own session, hub show {d['session']}) answered them: "
                   f"\"{delegations.short_text(str(d.get('reply') or ''), TOLD)}\"" for d in got)


def view(sess):
    """The snapshot's field of such a session: whose feed it stands in."""
    return {FIELD: sess[FIELD]} if sess.get(FIELD) else {}


def reply(d, row):
    """The reply's row (core/views._task_reply): of such a task an ordinary message with its face, no quote of the words."""
    if not d.get(FIELD):
        return row
    return {**{k: v for k, v in row.items() if k not in ("quote", "task")}, "again": True, FIELD: True}


def row(st, event):
    """session.requested: the person's words in the hub's feed ((session, record), as core/views._items); a record with no
    row when they are a card's answer."""
    data = event.get("data") or {}
    msg = st["messages"].get(f"m{event['seq']}x1") if event["type"] == "session.requested" and asked(data) else None
    if not msg or msg.get(FIELD) != event.get("entity"):
        return []
    return [(msg["session"], {"seq": event["seq"], "ts": event["ts"], "kind": "in", "id": msg["id"], "text": msg["text"],
                              "attachments": msg["attachments"], "channel": data.get("channel"), "sender": None,
                              "from": {"kind": "owner"}, FIELD: msg[FIELD],
                              **({} if data.get("words") is True else {"aside": ROW})})]


def produced(reader, event, items):
    """The rows an event makes (core/views._items), once the row it takes back is gone."""
    taken_back(reader, event)
    return items(reader.state, event)


def taken_back(reader, event):
    """The person took their words back before anybody read them ("Remove" before the sign-in): their row leaves the feed
    for good, the archive's too (core/views.Reader). Only in the first run: later a removed message stays, marked."""
    kind, who = event["type"], event.get("entity")
    if kind not in ("in_feed.dropped", "message.cancel") or not firstrun.on(reader.state):
        return
    for name, line in reader.timelines.items():
        gone = [it for it in line if it.get("kind") == "in" and (it.get(FIELD) == who if kind == "in_feed.dropped" else it.get("id") == who)]
        for it in gone:
            line.remove(it)
        if gone:
            reader.touch(name)


def dropped(st, ev, data, session_event, actions):
    """in_feed.dropped: the person takes the task back before anything ran (the page's "Remove"): their words, the task
    and the session go. Nothing has read them, so there is nothing to stop."""
    name = ev.get("entity")
    sess = st["sessions"].get(name) or {}
    if not tools.from_owner(data):
        raise tools.Rejected("in_feed.dropped — the owner takes their own task back")
    if not sess.get(FIELD) or sess.get("state") != "starting" or sess.get("ever_started") or sess.get("spawned"):
        raise tools.Rejected("in_feed.dropped — the session is up already")
    for did in [d["id"] for d in st["delegations"].values() if d["session"] == name and d.get(FIELD)]:
        d = st["delegations"].pop(did)
        for mid in (d["for"], d["message"]):
            if mid in st["messages"]:
                st["messages"][mid].update(state="failed", since=ev["ts"], reason="removed by owner")
    session_event(st, ev, data, actions)
