"""Resolve a session's --about before accepting its letter and keep the reply on that task."""
from core import executors, passive
from core.coordlang import TASK_ACK as _ACK
from core.coretext import T
from core.tools import Rejected

SEND_ABOUT = T("core.reducer.send_about",
               "That number does not match a task you can continue with {name}. Try hub send {name} --about <{ids}> \"<text>\"")


def started(st, version):
    """A rollback can leave newer fields in a snapshot, but updates started_seq on every start."""
    if isinstance(version, int) and version >= 2:
        st["task_about"] = {"version": version, "start": st["started_seq"]}
    else:
        st.pop("task_about", None)


def _enabled(st):
    rule = st.get("task_about") or {}
    return rule.get("version", 0) >= 2 and rule["start"] == st.get("started_seq")


def _mine(task, name, sender):
    """The raiser set the task (including --for mN) or receives its reports."""
    return task and task["session"] == name and sender in (task.get("for_session"), task.get("by"))


def _matches(task, about):
    return bool(about) and about in (task["id"], task.get("message"), task.get("for"))


def _find(st, name, about, sender):
    """One owner message can name several tasks. Prefer the addressee's own for a checked send.
    Keep the first match for forwarding via the parent, wakes and old journals."""
    if not name or not about:
        return None
    first = None
    for d in st["delegations"].values():
        if d["state"] == "done" or not _matches(d, about):
            continue
        if not sender or _mine(d, name, sender) or about == d["id"]:
            return d
        first = first or d
    return first


def _refuse(st, name, sender, about):
    from core import delegations, reducer
    rework = reducer.reworkable(st, name, sender)
    for did in reversed(rework):   # the latest if several closed tasks share one owner's message
        if _matches(st["delegations"][did], about):
            raise Rejected(reducer.WAKE_REWORK.format(name=name, ids=did))
    mine = sorted((d for d in st["delegations"].values() if d["state"] != "done" and _mine(d, name, sender)),
                  key=delegations.born)
    if mine:
        raise Rejected(SEND_ABOUT.format(name=name, ids="|".join(d["id"] for d in mine[-3:])))
    raise Rejected(reducer.WAKE_REWORK.format(name=name, ids="|".join(rework[-3:])) if rework
                   else reducer.WAKE_NO_TASK.format(name=name))


def _address(st, task, name):
    """An addition sent via the parent follows the task to its live executor."""
    holder = st["sessions"].get(task["session"]) or {}
    if task["session"] != name and holder.get("raised_by") == name \
            and holder.get("state") not in ("removed", "closed", "failed") and not executors.dormant(holder):
        return task["session"]
    return name


def route(st, data, name, origin):
    """Return the final address, origin and message fields. Only a raiser's numbered send gets
    checked_about. A wake has already taken its own path through the wake checks and _wake_task."""
    sender = data.get("sender") if "about" in data and data.get("channel") == "session" \
        and not data.get("wake") and _enabled(st) else None
    about = str(data.get("about") or "").strip()
    task = _find(st, name, about, sender)
    fields = {}
    if task:
        fields["about"] = task["id"]
        name = _address(st, task, name)
        origin += f", an addition to task {task['id']}"
    target = st["sessions"].get(name) or {}
    if sender and target.get("role") == "executor" and target.get("raised_by") == sender:
        if not _mine(task, name, sender):
            _refuse(st, name, sender, about)
        fields["checked_about"] = True
        if passive.enabled(st):
            fields["about_sid"] = st["sessions"][sender].get("session_id")
    return name, origin, fields


def answers(st, read, asked):
    """Check each letter before taking the first answer from its sender. A plain answer
    can ride with a letter about another task, even from the same sender."""
    from core import delegations
    for msg in read:
        who = delegations._letter_from(msg)
        if who not in asked:
            continue
        if msg.get("checked_about") and _enabled(st) and asked[who]["task"] != msg["about"]:
            continue
        yield who


def _direct(st, sess):
    waits = sess.get("answer_to")
    if waits and waits[0].get("closed_about") and _enabled(st):
        return waits[0]


def _keep_turn(st, sess, msg):
    """A plain insertion can bring back work set aside in service_held. Keep it
    for the next turn if this one already owes a direct reply."""
    if _direct(st, sess) and not any(msg.get(k) for k in ("delegation", "for_delegation", "task")):
        _attach(sess, None)
        return True
    return bool(sess.get("delegation"))


def followup(st, sess, msg, fresh, default):
    """A named letter can start a turn on a working task, even without a hold or with a
    question still open. An insertion into an ongoing task stays with that turn."""
    if not fresh and _keep_turn(st, sess, msg):
        return
    if not msg.get("checked_about") or not _enabled(st):
        if not sess.get("delegation"):
            default(st, sess, msg)
        return
    d = st["delegations"].get(msg["about"])
    if not _mine(d, sess["name"], msg.get("sender")) or d["created"] > msg["created"]:
        return
    if d["state"] == "done":
        # The send was accepted before the task closed. The default could pick another
        # task. Keep the sender and letter even if its answer waits for the next input.
        if fresh and msg["sender"] == sess.get("raised_by"):
            _attach(sess, None)
            sess["answer_to"] = [{"to": msg["sender"], "msg": msg["id"], "closed_about": True}]
        return
    if sess.get("delegation") == d["id"] and not sess.get("also_tasks"):
        return   # already on this task, do not pin it to the next unmarked turn
    _attach(sess, d["id"])


def _attach(sess, task):
    # After an empty result, keep any other work for the next turn. Pinning this
    # reply in last_task would take the following unmarked turn away from it too.
    held = sess.pop("service_held", [])
    if isinstance(held, str):
        held = [held]   # older snapshots held one ID
    carried = [*held, sess.pop("delegation", None), *sess.pop("also_tasks", [])]
    pending = [did for did in dict.fromkeys(carried) if did and did != task]
    if pending:
        sess["service_held"] = pending
    sess["last_task"] = None if pending else task
    if task:
        sess["delegation"] = task


def _letter(st, sess, target):
    """Only the session that sent the letter can get its reply, including across a restart."""
    sender = target["to"]
    msg = st["messages"].get(target["msg"]) or {}
    up = st["sessions"].get(sender) or {}
    if not (sender == sess.get("raised_by") == msg.get("sender") and msg.get("session") == sess["name"]
            and msg.get("checked_about") and msg.get("state") == "delivered" and msg.get("read_seq")):
        return None
    sid = msg.get("about_sid") or (msg.get("order_sessions") or [None])[0]
    if not sid or sid != up.get("session_id") or up["state"] in ("removed", "closed", "failed"):
        return None
    return msg


def _direct_reply(st, sess, target, data, default):
    msg = _letter(st, sess, target)
    if not msg:
        return []
    up = st["sessions"][target["to"]]
    wait = up.get("waiting") or {}
    if executors.dormant(up) or wait.get("ts", 0) < msg["created"]:
        return []
    if wait.get("target") and wait["target"] != sess["name"] or wait.get("task") and wait["task"] != msg["about"]:
        return []
    if up.get("kind") == "hub" and not msg.get("wait_seq"):
        return []
    return [w for w in default(st, sess, data) if w == target]


def finish_turn(st, sess, ev, data, waits, skip):
    """No synthetic message, no implied wait. Preserve useful changes after a shorter manual update."""
    target = _direct(st, sess)
    sess.pop("answer_to", None)
    if not target or waits or target["to"] in skip or not passive.enabled(st) or data.get("is_error"):
        return
    msg = _letter(st, sess, target)
    text = (data.get("text") or "").strip()
    if not msg or text.casefold().rstrip(".!") in ("", "—", _ACK, "ok", "ack", "noted", "thanks"):
        return
    if _sent(st, sess, target["to"], text):
        return
    line = f"{sess['name']} on closed {msg['about']} ({msg['id']})"
    if len(text) <= 240:
        line += " — " + text
    passive.keep(st, target["to"], ev, line)


def _sent(st, sess, to, text):
    if to not in (sess.get("sent_in_turn") or ()):
        return False
    return any(m.get("sent_in") == sess.get("turn_seq") and m.get("sender") == sess["name"] and m["session"] == to
               and m["state"] in ("queued", "typing", "delivered") and m["text"].strip() == text
               for m in st["messages"].values())


def relay_targets(st, sess, data, default):
    """New cores keep the ordinary wait rules. Earlier journals relayed even short replies without a wait."""
    from core import delegations
    target = _direct(st, sess)
    if not target:
        return default(st, sess, data)
    if passive.enabled(st):
        return _direct_reply(st, sess, target, data, default)
    sender = target["to"]
    up = st["sessions"].get(sender)
    text = (data.get("text") or "").strip()
    if not text or delegations.got_result(sess, sender, text) or sender != sess.get("raised_by"):
        return []
    if not up or up["state"] in ("removed", "closed", "failed") or executors.dormant(up):
        return []   # new_message would redirect a sleeping executor's mail to its own raiser
    return [target]
