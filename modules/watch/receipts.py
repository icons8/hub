"""Receipts whose entire meaning is a launch and a wait tracked by the fold."""
import re

from core import executors, notices, taskflow, tools
from core.coordlang import RECEIPT as _FORMS
from modules.watch import pair_wait


# Closed clauses only. No wildcard for an author's explanation, even after
# a proven receipt. A subject identifier alone cannot attest a launch.
_TARGET = r"(?P<target>[A-Za-z0-9_-]+)"
_REQUEST = r"(?P<seq>[1-9][0-9]*)"
_TOPIC = _FORMS["topic"]
_SUBJECT = _FORMS["subject"]
_WAIT = _FORMS["wait"].format(topic=_TOPIC)
_RU = re.compile(
    _FORMS["receipt"].format(request=_REQUEST, subject=_SUBJECT, target=_TARGET, wait=_WAIT))
_EN = re.compile(
    rf"Hub accepted (?:the )?request #{_REQUEST} (?:for|to launch) {_TARGET}\."
    r"(?P<pending> (?:Launch|Assignment) not yet confirmed\.)? Waiting for (?:the )?worker's (?:question|report)\.")


def live_result(st, event, live):
    if not live or event["type"] != "turn.result" or event["data"].get("is_error"):
        return False
    if st.get("pair_guard_seq"):
        return not pair_wait.repeated(st, event)
    return True


def result(st, event, why):
    data = event["data"]
    res = dict(text=data["text"], after=event["ts"], of=event.get("seq"))
    if (why or event.get("src") != "host" or data.get("cut") or data.get("engine") != "codex"
            or data.get("subtype") != "success" or not data.get("turns") or not notices.once(st)):
        return res
    sess = st["sessions"][event["entity"]]
    if st.get("pair_guard_seq") or st.get("pair_guard_unknown"):
        res["pair_wait"] = pair_wait.result(st, sess, event)
        return res
    match = _RU.fullmatch(res["text"]) or _EN.fullmatch(res["text"])
    if match:
        res["receipt"] = _receipt(st, sess, match)
    return res


def _receipt(st, sess, match):
    w = tools.waiting_now(sess) or {}
    via = w.get("via")
    if not via or (match["seq"] and match["seq"] != str(via)):
        return None
    target = w.get("target")
    if not target or target.lower() != match["target"].lower():
        return None
    if match["pending"] and (not match["seq"] or w.get("task")):
        return None
    if _tracked(st, sess, w):
        return via, target


def _tracked(st, sess, w, now=None):
    turn, via, target = sess.get("turn_seq"), w["via"], w["target"]
    if not notices.once(st) or not turn or turn <= st["started_seq"] or w.get("turn") != turn:
        return False
    if not notices.coordinator(sess) or sess.get("background") or sess.get("pending") or sess.get("attention"):
        return False
    if w.get("task"):
        return _working(st, sess, w) or now is not None and _in_transit(st, sess, w, now)
    return _launch(st, sess, target, via)


def _working(st, sess, w):
    d = notices.pending_executor(st, sess)
    return bool(d and d["id"] == w["task"] and d["session"] == w["target"] and not d.get("timed_out")
                and d.get("requested_in") == sess["turn_seq"] and d.get("wait_seq") == w["via"] == d.get("dispatch_seq"))


def _launch(st, sess, target, via):
    run = st.get("runs", {}).get(target) or {}
    if run.get("by") != sess["name"] or run.get("requested_in") != sess["turn_seq"]:
        return False
    if run.get("wait_seq") != via or run.get("dispatch_seq") != via or notices.other_tasks(st, sess["name"], launch=target):
        return False
    if executors.module_hold(run) or run.get("after_error"):
        return False
    if run["state"] == "ready":
        return True
    return (run["state"] in ("after", "after_ready") and run.get("after") == {taskflow.VERSION: via}
            and not executors.after_wait(st, run))


def _in_transit(st, sess, w, now):
    # The receipt predated the assignment. Its first delivery is in
    # progress. Do not treat submission as proof of a read.
    d = st["delegations"].get(w.get("task"))
    if not notices.assignment(st, d, sess["name"]) or d.get("state") != "working" or d.get("timed_out"):
        return False
    if d.get("attempt_seq") or d.get("setter_sid") != sess.get("session_id") or d["session"] != w["target"]:
        return False
    if d.get("requested_in") != sess["turn_seq"] or d.get("wait_seq") != w["via"] or d.get("dispatch_seq") != w["via"]:
        return False
    letter = st["messages"].get(d["message"]) or {}
    return (letter.get("state") == "typing" and letter.get("attempt") == 1 and letter.get("deadline", 0) > now
            and not notices.other_tasks(st, sess["name"], did=d["id"]))


def check_time(watcher, res, now):
    if res.get("pair_wait"):
        # A journal fact still awaiting the core's verdict could cancel the wait.
        return None if watcher.hold.event else max(watcher.seen_at or now, now)
    return now


def confirmed(st, sess, res, now):
    """Refresh may have replaced the wait or progressed the same dispatch."""
    if st.get("pair_guard_seq"):
        return bool(now is not None and res.get("pair_wait") and pair_wait.confirmed(st, sess, res, now))
    if now is None or not res.get("receipt"):
        return False
    w = tools.waiting_now(sess) or {}
    if res["receipt"] != (w.get("via"), w.get("target")):
        return False
    return _tracked(st, sess, w, now)
