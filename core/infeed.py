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
    if not asked(data) or not hub or hub == name:
        return False
    sess = st["sessions"][name]
    _own(st, sess, data)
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


def _own(st, sess, data):
    """Only the owner's page raises such a session, and one request is one: sent again after a lost answer, it is refused."""
    if not tools.from_owner(data):
        raise tools.Rejected("in_feed — only the owner's page raises a session into the hub's feed")
    cid = data.get("client_id")
    if cid and any(s.get("first_cid") == cid and s["state"] != "removed" for s in st["sessions"].values()):
        raise tools.Rejected("in_feed — this very request has its session already")
    if cid:
        sess["first_cid"] = cid


def quiet(st, ev, d, text):
    """A core note to the hub about such a task that wakes it for nothing: its reply is in the hub's feed already, or it
    stands on the sign-in, a limit or the network - the feed says so, and the core gives it its words again (core/trouble.py)."""
    from core import netcut, trouble
    if not d.get(FIELD):
        return False
    data = ev.get("data") or {}
    if st.get("first_run") and str(text).startswith("STOPPED") and trouble.stands(data) \
            and not netcut.spent(st["sessions"].get(d["session"]) or {}, data):   # spent: nobody goes on, the hub hears it now
        d["untold"] = text
        return True
    return str(text).startswith("REPLIED")


def gave_up(st, sess, ev):
    """The core goes on by itself no more (reducer.NET_TRIES cuts in a row): the hub hears now what it was not told."""
    from core import forms, reducer
    hub = reducer._hub(st)
    for did, d in st["delegations"].items():
        # broke: back in work for the core's own tries, this failed turn ends it again (core/brokenoff.py)
        if hub and d.get("session") == sess["name"] and (d["state"] == "stopped" or d.get("broke")) and d.get("untold"):
            reducer.new_message(st, f"m{ev['seq']}n", hub, d.pop("untold"), ev["ts"], origin=forms.ORIGIN_CORE, task=did, cause=forms.RESULT)


def timeout(st, ev, ctx):
    """A task's timer: while its session has not come up yet (the program, the sign-in) the task's clock stands."""
    d = st["delegations"].get(ev.get("entity")) or {}
    if d.get(FIELD) and d["deadline"] <= ev["ts"] and not (st["sessions"].get(d["session"]) or {}).get("ever_started"):
        d["deadline"] = ev["ts"] + delegations.TIMEOUT_SECONDS
        return
    delegations.timeout(st, ev, ctx)
    if landed(st, ev["seq"]):   # a reply held for its background command came out now
        firstrun.end(st, ev["ts"], "answer")


def landed(st, seq):
    """The replies this event put into the hub's feed: the person has them, and no session has to close such a task, so
    nobody is asked about an open one (delegations.quiet). -> is there one."""
    got = [d for d in st["delegations"].values() if d.get(FIELD) and d.get("replied_seq") == seq]
    for d in got:
        d["open_fact"] = True
    return bool(got)


def label(st, ev, hub):
    """For the label of the person's words to the hub: the replies in its feed that no message of theirs has told it yet
    (one taken back or failed told nothing). On one line and without brackets: the label is read up to "] ", and a reply
    may carry the words of a file."""
    out, mid = [], f"m{ev['seq']}"
    if str((ev.get("data") or {}).get("text") or "").lstrip().startswith("/"):
        return ""   # a command is typed as it is, with no label
    for d in st["delegations"].values():
        if not d.get(FIELD) or not d.get("replied_seq"):
            continue
        told = d.get("hub_told") or {}
        if told.get("seq") == d["replied_seq"] and (st["messages"].get(told["message"]) or {}).get("state") != "failed":
            continue
        d["hub_told"] = {"seq": d["replied_seq"], "message": mid}
        line = " ".join(str(d.get("reply") or "").split()).replace("[", "(").replace("]", ")").replace('"', "'")
        out.append(f"; above in this chat {d['session']} (its own session, hub show {d['session']}) answered them: "
                   f"\"{line[:TOLD]}{'…' if len(line) > TOLD else ''}\"")
    return "".join(out)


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
