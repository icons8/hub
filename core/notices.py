"""Delivery of core notices. Only the producer of a notice can identify its request.

The hub used to queue each status as a separate turn. Never reinterpret that part of
the journal as mid-turn delivery: an old core did not type those messages.
"""
from core import chain, forms, mcpwatch, passive, tools
from core.machines import ENDED


def opt_in(config):
    return isinstance(config, dict) and config.get("coordination_efficiency") is True


def features(config, host):
    """Snapshot the protocol at startup. Automatic FYI delivery is replay-only."""
    if not opt_in(config):
        return {}
    from core import modelrecap
    return {"notice_delivery": 2, "passive_delivery": 1, "run_delivery": 1,
            "coord_delivery": 3, "coord_actions": 1, "coord_dispatch": 1, "coord_mail": 1,
            "coord_batch": 1, "coord_decisions": 1, "coord_evidence": 1, "coord_guard": 1,
            "coord_finish": 1, "coord_once": 1, "report_facts": 2, **modelrecap.features(host),
            "task_history": 1, "task_dependencies": 1, "service_facts": 1, "task_flow": 1, "usage_detail": 1}


def report_text(st, d, me, up, told, text):
    from core import ownerreview
    seq = ownerreview.report(st, d)
    if seq:
        return (f"#{seq}. Review hub show m{seq} --full and hub task show {d['id']}. "
                f"Report only changes. If complete: hub task done {d['id']} --report {seq}")
    if told and up.get("kind") == "hub" and coordination(st) and (me.get("turn_seq") or 0) > st["started_seq"]:
        return me["mail_sent"][d["for_session"]]
    return text if len(text) <= 300 else text[:300] + "…"


def status(d):
    """A copy of a task status, never the reply sent to the person or session waiting."""
    return {"kind": "delegation.status", "id": d["id"], "state": d["state"]}


def followups(st):
    """Version one also stored True in snapshots. Its manual deliveries must replay as such."""
    return st.get("notice_delivery") == 2


def run_delivery(st):
    """Run outcomes and held replies from the release that introduced them.
    A fresh fold uses current rules. Once a core has started, only its own
    marker enables them. An earlier binary writes its own started_seq but
    can carry unknown keys from a newer snapshot through a rollback."""
    # Public cores with numbered follow-ups already deliver command outcomes,
    # but never wrote the fork's run_delivery marker.
    return (not st.get("started_seq") or st.get("run_delivery_seq") == st["started_seq"]
            or public_tasks(st))


def public_tasks(st):
    about = st.get("task_about") or {}
    return bool(not st.get("notice_delivery") and about.get("version", 0) >= 2
                and about.get("start") == st.get("started_seq"))


def fyi_delivery(st):
    """Only starts which promised automatic FYI delivery. An older binary can preserve unknown snapshot keys."""
    return bool(st.get("started_seq") and st.get("fyi_delivery_seq") == st["started_seq"])


def coordination(st):
    """An old core can carry the marker through a snapshot, but will change started_seq."""
    return bool(st.get("started_seq") and st.get("coord_delivery_seq") == st["started_seq"])


def scoped(st):
    return coordination(st) and st.get("coord_scope_seq") == st["started_seq"]


def updates(st):
    return scoped(st) and st.get("coord_updates_seq") == st["started_seq"]


def actions(st):
    return updates(st) and st.get("coord_actions_seq") == st["started_seq"]


def dispatch(st):
    return actions(st) and st.get("coord_dispatch_seq") == st["started_seq"]


def mail(st):
    return dispatch(st) and st.get("coord_mail_seq") == st["started_seq"]


def decisions(st):
    return mail(st) and st.get("coord_decisions_seq") == st["started_seq"]


def dependencies(st):
    return actions(st) and st.get("task_dependencies_seq") == st["started_seq"]


def batches(st):
    return bool(decisions(st) and dependencies(st) and st.get("coord_batch_seq") == st["started_seq"]
                and st.get("service_facts_seq") == st["started_seq"])


def history(st):
    return (decisions(st) and dependencies(st) and
            st.get("task_history_seq") == st["started_seq"] == st.get("service_facts_seq"))


def evidence(st):
    return history(st) and st.get("coord_evidence_seq") == st["started_seq"]


def guarded(st):
    return evidence(st) and st.get("coord_guard_seq") == st["started_seq"]


def finish(st):
    return guarded(st) and st.get("coord_finish_seq") == st["started_seq"] == st.get("task_flow_seq")


def once(st):
    return passive.enabled(st) and finish(st) and st.get("coord_once_seq") == st["started_seq"]


def coordinator(sess):
    return bool(sess and (sess.get("kind") == "hub" or sess.get("role") == "agent" or sess.get("backlog")))


def _restore_delivery(st, data):
    if data.get("fyi_delivery") == 1 and data.get("notice_delivery") == 2:
        st["fyi_delivery_seq"] = st["started_seq"]
    else:
        st.pop("fyi_delivery_seq", None)
    if data.get("run_delivery"):
        st["run_delivery_seq"] = st["started_seq"]
    else:
        st.pop("run_delivery_seq", None)
    if not data.get("notice_delivery"):
        st.pop("notice_delivery", None)
        return
    st["notice_delivery"] = 2 if data["notice_delivery"] == 2 else True
    for msg in st["messages"].values():
        if msg["state"] in ("queued", "typing") and not msg.get("notice") and forms.is_core(msg):
            notice = _legacy(st, msg)
            if notice:
                msg["notice"] = notice
        note = msg.get("notice") or {}
        if run_delivery(st) and msg["state"] in ("queued", "typing") and note.get("kind") == "core.run_ended":
            # Group old queued outcomes on stop. Never infer a requesting turn.
            msg["hub_run"] = note["id"]


def _start_dispatch(st, data):
    if data.get("coord_delivery") in (2, 3) and coordination(st):
        st["coord_scope_seq"] = st["started_seq"]
    else:
        st.pop("coord_scope_seq", None)
    if data.get("coord_delivery") == 3 and scoped(st):
        st["coord_updates_seq"] = st["started_seq"]
    else:
        st.pop("coord_updates_seq", None)
    if data.get("coord_actions") == 1 and updates(st):
        st["coord_actions_seq"] = st["started_seq"]
    else:
        st.pop("coord_actions_seq", None)
    if data.get("coord_dispatch") == 1 and actions(st):
        st["coord_dispatch_seq"] = st["started_seq"]
    else:
        st.pop("coord_dispatch_seq", None)


def started(st, data):
    if data.get("coord_delivery") in (1, 2, 3) and data.get("notice_delivery") == 2 and data.get("run_delivery"):
        st["coord_delivery_seq"] = st["started_seq"]
    else:
        st.pop("coord_delivery_seq", None)
    _start_dispatch(st, data)
    if data.get("coord_mail") == 1 and dispatch(st):
        st["coord_mail_seq"] = st["started_seq"]
    else:
        st.pop("coord_mail_seq", None)
    if data.get("coord_decisions") == 1 and mail(st):
        st["coord_decisions_seq"] = st["started_seq"]
    else:
        st.pop("coord_decisions_seq", None)
        st.pop("decision_waits", None)
    if data.get("task_history") == 1:
        st["task_history_seq"] = st["started_seq"]
    else:
        st.pop("task_history_seq", None)
    if data.get("coord_evidence") == 1:
        st["coord_evidence_seq"] = st["started_seq"]
    else:
        st.pop("coord_evidence_seq", None)
    if data.get("coord_guard") == 1:
        st["coord_guard_seq"] = st["started_seq"]
    else:
        st.pop("coord_guard_seq", None)
    if data.get("coord_finish") == 1:
        st["coord_finish_seq"] = st["started_seq"]
    else:
        st.pop("coord_finish_seq", None)
    if data.get("task_dependencies") == 1 and actions(st):
        st["task_dependencies_seq"] = st["started_seq"]
    else:
        st.pop("task_dependencies_seq", None)
    if data.get("coord_batch") == 1:
        st["coord_batch_seq"] = st["started_seq"]
    else:
        st.pop("coord_batch_seq", None)
    return _restore_delivery(st, data)


def end_wait(st, request, ts):
    """A cancelled or failed request only ends the wait it created."""
    if not actions(st):
        return
    w = (st["sessions"].get(request.get("by")) or {}).get("waiting") or {}
    if w.get("via") and (w["via"] == request.get("wait_seq") or w.get("task") and w["task"] == request.get("id")):
        w.setdefault("stale", ts)


def awaited(st, w, msg):
    """A combined wait names a particular recipient and, when available, task."""
    if msg.get("late_attempt"):
        return False
    if not actions(st) or not w.get("target"):
        return True
    sender = (forms.sender(msg) or {}).get("name")
    if msg.get("relay_on") and passive.enabled(st) and w.get("via"):
        request = st["messages"].get(msg["relay_on"]) or {}
        if request.get("checked_about"):
            return _wait_matches(w, request, sender)
    return sender == w["target"] and (not w.get("task") or
                                      (msg.get("task") or chain.turn_task(st, sender)) == w["task"])


def _wait_matches(wait, request, sender):
    return (sender == wait["target"] == request["session"] and request.get("wait_seq") == wait["via"]
            and request.get("about") == wait.get("task") and bool(request.get("read_seq")))


def tracks_read(st, msg):
    return (msg.get("sender") or msg.get("delegation") or msg.get("wait_seq")
            or batches(st) and (msg.get("batch_sessions") or msg.get("batch_sid")))


def letter_receipt(st, mid):
    """The queue's delivered state alone is not proof of a read."""
    m = st["messages"].get(mid)
    if not m:
        return f"{mid} accepted, no current delivery receipt"
    if m.get("merged_into"):
        return f"{mid} recorded with {m['merged_into']}"
    if m.get("read_seq"):
        state = f"read at #{m['read_seq']}"
    else:
        stage = "submitted" if m["state"] == "delivered" else m["state"]
        state = f"{stage}, read unconfirmed"
    return f"{mid} to {m['session']} ({state})"


def dispatch_record(st, d, ev):
    data = ev["data"]
    request = st["sessions"][d["session"]].pop("task_dispatch", None)
    if dispatch(st) and d.get("by") == d.get("for_session") and not d.get("for") \
            and not (d.get("via_schedule") or data.get("schedule_job")) and data.get("channel") == "session" \
            and coordinator(st["sessions"].get(d.get("by"))):
        d["dispatch_seq"] = request["seq"] if request and request["by"] == d["by"] else ev["seq"]
        if decisions(st):
            _track_brief(st, d, request)


def _track_brief(st, d, request):
    from core import taskrec
    statement = (d.get("context") or "")[:d.get("lead")]
    if not request or (request.get("by") == d["by"] and request.get("brief") == taskrec.requested(st, d["by"], statement)):
        d["brief_context"] = taskrec.context(st, d)
        if history(st):
            d["history_mail"] = []


def assignment(st, d, setter):
    """The return path belongs to the direct setter, never to a router or another task's parent."""
    return bool(dispatch(st) and d and d.get("dispatch_seq") and d.get("by") == d.get("for_session") == setter
                and coordinator(st["sessions"].get(setter)) and not d.get("for") and not d.get("via_schedule"))


def _executor_state(st, sess, d):
    worker = st["sessions"].get(d["session"]) or {}
    letter = st["messages"].get(d["message"]) or {}
    sent = st["messages"].get((sess.get("mail_sent") or {}).get(d["session"])) or {}
    source = st["messages"].get(sent.get("reply_input")) or {}
    replied = (mail(st) and sent.get("reply_task") == d["id"] and sent.get("sent_in") == sess.get("turn_seq")
               and sent.get("read_seq") and source.get("read_seq") and source.get("sent_in") == d.get("attempt_seq")
               and source.get("sender") == d["session"] and (source.get("wait_seq") or source.get("mail_kind")))
    return letter, replied, worker


def _matching_assignments(st, name):
    return ([d for d in st["delegations"].values() if d.get("for_session") == name and d["state"] not in ENDED])


def pending_executor(st, sess):
    """A single dispatch taken in this turn, still being worked on. No
    inference about which reply is next when several workers are involved."""
    name = sess["name"]
    if any(run.get("by") == name for run in (st.get("runs") or {}).values()):
        return None
    current = _matching_assignments(st, name)
    if len(current) != 1:
        return None
    d = current[0]
    letter, replied, worker = _executor_state(st, sess, d)
    if assignment(st, d, name) and (d.get("requested_in") == sess.get("turn_seq") or replied) and d["state"] == "working" \
            and worker.get("raised_by") == name and worker.get("delegation") == d["id"] and worker["state"] == "busy" \
            and letter.get("read_seq") and letter["read_seq"] == d.get("attempt_seq") and not worker.get("pending"):
        return d


TRACKED = ("Hub tracks questions, failures and results. No separate hub waiting or polling needed. "
           "If no independent work remains, end this turn.")


def launch_hint(st):
    if once(st):
        return ("Task card after assignment. Hub tracks questions, failures and results. "
                "Skip polling and hub waiting. If idle, end this turn.")
    return TRACKED


def other_tasks(st, name, did=None, launch=None):
    """Only direct assignments and launches of this setter, never the global list."""
    rows = [f"{x['id']} {x['session']} {x['state']}" for x in st["delegations"].values()
            if x["id"] != did and x.get("by") == x.get("for_session") == name
            and x["state"] not in ("done", "archived")]
    rows.extend(f"{w} {r['state']}" for w, r in (st.get("runs") or {}).items() if r.get("by") == name and w != launch)
    return rows


def board_line(rows):
    line = ", others " + (", ".join(rows[:5]) or "none")
    return line + (f" (+{len(rows) - 5}, hub task list)" if len(rows) > 5 else "")


def _direct_receipt(st, name, m):
    if m.get("sender") == name and not (m.get("fyi") or m.get("routing_note") or m.get("via_schedule")):
        d = st["delegations"].get(m.get("about") or m.get("reply_task") or m.get("sent_for"))
        if d and ((d["session"] == name and assignment(st, d, m["session"])) or
                  (d["session"] == m["session"] and assignment(st, d, name))):
            return f"Hub #{st['seq']}, {d['id']} {d['state']}, {letter_receipt(st, m['id'])}"


def _pending_receipt(st, name, seq, head):
    for who, run in (st.get("runs") or {}).items():
        if run.get("by") == name and run.get("dispatch_seq") == seq:
            if decisions(st):
                from core import taskrec
                head += ", brief " + taskrec.fingerprint(run["task"])
            others = board_line(other_tasks(st, name, launch=who))
            return f"{head}, {who} launch {run['state']}, no assignment confirmed yet{others}. {launch_hint(st)}"
    for who, worker in st["sessions"].items():
        dispatching = worker.get("task_dispatch") or {}
        if dispatching.get("seq") == seq and dispatching.get("by") == name:
            if decisions(st) and dispatching.get("brief"):
                head += ", brief " + dispatching["brief"]["sha"][:12]
            return f"{head}, {who} starting, no assignment confirmed yet. {launch_hint(st)}"


def dispatch_receipt(st, name, seq):
    """A task is its own outstanding request. No singleton session wait to overwrite
    or clear, and no new message merely to announce that a launch was accepted."""
    if not dispatch(st) or not name:
        return ""
    head = f"Hub #{st['seq']}, request #{seq}"
    m = st["messages"].get(f"m{seq}") or {}
    direct = _direct_receipt(st, name, m)
    if direct:
        return direct
    if (m and not m.get("delegation")) or not coordinator(st["sessions"].get(name)):
        return ""
    pending = _pending_receipt(st, name, seq, head)
    if pending:
        return pending
    d = next((x for x in st["delegations"].values() if x.get("dispatch_seq") == seq), None)
    if not assignment(st, d, name):
        return ""
    worker = st["sessions"].get(d["session"]) or {}
    if decisions(st):
        from core import taskrec
        head += ", brief " + taskrec.statement_version(d)
    line = f"{head}, {d['id']} {d['state']}, {d['session']} {worker.get('state', 'unknown')}"
    line += ", " + letter_receipt(st, d["message"]) + board_line(other_tasks(st, name, d["id"]))
    return line + (". " + TRACKED if d["state"] == "working" else "")


def _wait_message(st, name, seq):
    msg = next((m for m in st["messages"].values() if m.get("wait_seq") == seq), None)
    if dispatch(st) and msg and (forms.sender(msg) or {}).get("name") != name:
        msg = None
    return msg


def receipt(st, name, seq):
    """A point-in-time CLI receipt. A write to the host is not a read."""
    w = (st["sessions"].get(name) or {}).get("waiting") or {}
    state = "waiting recorded" if w.get("via") == seq and "stale" not in w else "wait no longer current"
    tracked = dispatch_receipt(st, name, seq)
    if tracked:
        return f"{state}. {tracked}"
    parts = [f"Hub #{st.get('seq', 0)}", state]
    for who, run in (st.get("runs") or {}).items():
        if run.get("by") == name and run.get("wait_seq") == seq:
            return ", ".join(parts + [f"{who} launch {run['state']}", "no assignment confirmed yet"])
    msg = _wait_message(st, name, seq)
    if not msg:
        return ", ".join(parts + ["no current delivery receipt"])
    task = st["delegations"].get(msg.get("delegation") or msg.get("about")) or {}
    if task:
        parts.append(f"{task['id']} {task['state']}")
    parts.append(letter_receipt(st, msg["id"]))
    return ", ".join(parts)


def _legacy_connection(st, msg, key):
    if key == "core.msg.connected":
        for _, _, part, fields in msg["l10n"]:
            if part == "core.msg.connected_task" and isinstance(fields, dict):
                msg.update(connected_task(st, msg["session"], fields.get("did"), msg["created"]))
                break


def _old_run_notice(key, args, msg):
    if key == "core.msg.run_failed" and args.get("name"):
        return {"kind": "task.run_failed", "name": args["name"], "parent": msg.get("for_delegation")}
    if key == "core.msg.run_queued" and args.get("name"):
        return {"kind": "task.run_queued", "name": args["name"]}
    if key == "core.hubrun.ended" and args.get("id"):
        return {"kind": "core.run_ended", "id": args["id"], "parent": msg.get("for_delegation")}


def _old_status(key, args):
    if key in ("core.tools.approved", "core.tools.approved_had", "core.tools.approved_asleep"):
        return {"kind": "tools.approved"}
    if key == "core.tools.asks" and args.get("name") and args.get("tool"):
        return {"kind": "tools.requested", "name": args["name"], "tool": args["tool"]}
    if key in ("core.mcpwatch.auth", "core.mcpwatch.auth_confirm") and args.get("server"):
        return {"kind": "mcp.auth", "server": args["server"]}
    if key == "core.mcpwatch.down_hub" and args.get("server"):
        return {"kind": "mcp.down", "server": args["server"]}
    state = {"core.delegations.passed": "working", "core.delegations.replied": "replied",
             "core.delegations.replied_more": "replied", "core.delegations.stopped_hub": "stopped",
             "core.delegations.stopped_session": "stopped"}.get(key)
    if state and args.get("id"):
        return {"kind": "delegation.status", "id": args["id"], "state": state}


def _legacy(st, msg):
    """Old snapshots have the core's structured phrase id and arguments, but no turn of
    the requester. Recover only what they say. Never match words or guess a turn."""
    for start, _, key, args in msg.get("l10n") or ():
        if start or not isinstance(args, dict):
            continue
        if followups(st):
            if key == "core.msg.handoff_slept" and args.get("name"):
                return closed_handoff(st, args["name"])
            if key == "core.delegations.close_it" and args.get("id") == msg.get("task") and msg.get("task"):
                return {"kind": "delegation.close", "id": msg["task"]}
            _legacy_connection(st, msg, key)
        run = _old_run_notice(key, args, msg)
        if run:
            return run
        status = _old_status(key, args)
        if status:
            return status
    return None


def connected_task(st, name, did, ts):
    """The tool restart explicitly continues this task. While a child is working the
    parent never left 'working', so continued() did not replace its original marker."""
    d = st["delegations"].get(did) or {}
    first = st["messages"].get(d.get("message")) or {}
    # An assignment still in the queue will have its own turn, even if the
    # restart named it. On upgrade it may have been read since the restart.
    if followups(st) and d.get("session") == name and d.get("state") == "working" \
            and first.get("session") == name and first.get("state") == "delivered" \
            and first.get("delivered_at") is not None and first["delivered_at"] <= ts:
        return {"for_delegation": did}
    return {}


def closed_handoff(st, name):
    """Only the coordinator's sleep receipt for an executor whose tasks are all closed.
    Its actual reports to the setter, and handovers of other sessions, are separate."""
    if followups(st) and (st["sessions"].get(name) or {}).get("role") == "executor":
        tasks = [d for d in st["delegations"].values() if d["session"] == name]
        if tasks and all(d["state"] in ENDED for d in tasks):
            return {"kind": "handoff.closed", "name": name}
    return None


def requester(st, sess):
    """The actual turn at request time, including turns without an owner message."""
    if st.get("notice_delivery") and sess.get("state") in chain.BUSY and sess.get("turn_seq"):
        return {"requested_in": sess["turn_seq"]}
    return {}


def _superseded_launch(st, msg, note, name):
    parent, root = note.get("parent"), note.get("root")
    if parent and (st["delegations"].get(parent) or {}).get("state") in ENDED:
        return True
    who = msg["to"]
    target = st["sessions"].get(name) or {}
    if target.get("raised_by") == who and target.get("role") == "executor":
        return any(d["session"] == name and d.get("for_session") == who and d.get("by") == who
                   and d["created"] >= msg["created"] and (not parent or d.get("parent") == parent)
                   and (not root or d.get("root") == root) for d in st["delegations"].values())
    return False


def _stale_service(st, msg, kind, note, name):
    if kind == "mcp.down":
        server = note["server"]
        return "mcp_down_told" in st and server not in st["mcp_down_told"] and not mcpwatch.failed_at(st, server)
    if kind == "task.run_queued":
        run = (st.get("runs") or {}).get(name)
        return not run or run.get("state") != "queued" or run.get("ts") != msg["created"]
    if kind == "tools.requested":
        sess = st["sessions"].get(name) or {}
        tool = tools.resolve(st, sess, note["tool"])
        return not any(r["state"] == "requested" and r["since"] == msg["created"]
                       and tools.resolve(st, sess, r["tool"]) == tool for r in sess.get("requests") or ())
    if kind != "task.run_failed":
        return False   # outcomes of different commands never supersede one another
    return _superseded_launch(st, msg, note, name)


def superseded(st, msg):
    """A fact that removes a decision from the queue. A retry alone proves nothing."""
    note = msg["notice"]
    kind, name = note["kind"], note.get("name")
    if kind == "mail.overdue" and mail(st):
        from core import taskmail
        q = st["messages"].get(note["id"])
        return not q or bool(q.get("answer")) or not taskmail.current(st, q)
    if kind == "handoff.closed":
        return True
    if kind == "delegation.close":
        return (st["delegations"].get(note["id"]) or {}).get("state") != "replied"
    if kind == "tools.approved":
        return True   # the grant itself is in the recipient's history
    if kind == "delegation.status":
        d = st["delegations"].get(note["id"])
        if not d or note["state"] == "replied" and not d.get("for"):
            return False   # without an owner reply this may be the only copy of the result
        return d["state"] != note["state"]
    if kind == "mcp.auth":
        return "mcp_waits" in st and not st["mcp_waits"].get(note["server"])
    return _stale_service(st, msg, kind, note, name)


def active_task(st, sess, did):
    """A repeat turn may be answering a task which already has its first reply."""
    task = st["delegations"].get(did) or {}
    return (did == sess.get("delegation") and task.get("session") == sess["name"]
            and task.get("state") in ("working", "replied", "stopped", "spec"))


def other_assignment(st, msg):
    """A setter's explicit correction cannot jump ahead of its own brief
    or be read as part of a different assignment to the same worker."""
    did = msg.get("about")
    if not did or not scoped(st):
        return False
    task = st["delegations"].get(did) or {}
    if task.get("session") != msg["session"] or not msg.get("sender") or msg["sender"] != task.get("by"):
        return False
    sess = st["sessions"][msg["session"]]
    first = st["messages"].get(task.get("message")) or {}
    return first.get("state") in ("queued", "typing") or bool(sess.get("delegation") and sess["delegation"] != did)


def answers(st, sess, msg):
    """A plain letter in response to mail actually read in the sending turn.
    A write receipt by itself does not prove that the process took the input."""
    sender = st["sessions"].get(msg.get("sender")) or {}
    last = (sender.get("mail_read") or {}).get(sess["name"])
    read = st["messages"].get(last) or {}
    return bool(msg.get("sent_in") and msg["sent_in"] == sender.get("turn_seq")
                and read.get("sent_in") == sess.get("turn_seq") and read.get("sender") == sess["name"]
                and read.get("session") == sender.get("name") and read.get("state") == "delivered"
                and read.get("sent_for") == sess.get("delegation") and not read.get("about"))


def _same_chain_exchange(st, sess, msg, who, name, turn):
    if chain.root(st, msg["id"]) != sess.get("turn_root"):
        return False    # even a live request can predate an urgent change of subject
    if answers(st, sess, msg):
        return True
    did = msg.get("task") or msg.get("sent_for")
    if did:
        d = st["delegations"].get(did) or {}
        if d.get("session") != who or d.get("for_session") != name or d.get("by") != name:
            return False
        if d.get("parent") or sess.get("delegation"):
            return bool(d.get("parent") and active_task(st, sess, d["parent"]))
        # The setter can already be in a new turn on an earlier report from this very job.
        head = st["messages"].get(sess.get("turn_head")) or {}
        return d.get("requested_in") == turn or (head.get("sent_for") == did and head.get("sender") == who)
    return False


def _answering_in_turn(st, sess, msg, question, name, who, turn):
    return (question.get("sender") == name and question.get("session") == who
            and question.get("state") == "delivered" and question.get("sent_in") == turn
            and question.get("sent_for") == sess.get("delegation")
            and chain.root(st, msg["relay_on"]) == sess.get("turn_root")
            and not (question.get("about") or question.get("via_schedule") or question.get("routing_note")))


def exchange(st, sess, msg):
    """Bind the reply at creation, never by a shared owner root, message text or elapsed time.
    The inbox still checks ordering, the sender and whether this input can enter the turn."""
    turn, name = sess.get("turn_seq") or 0, sess["name"]
    if sess["state"] != "busy" or turn <= st["started_seq"] or msg["session"] != name or msg.get("routing_note"):
        return False
    who = (forms.sender(msg) or {}).get("name")
    if not who or who == name:
        return False
    if msg.get("relay_on") and updates(st):
        question = st["messages"].get(msg["relay_on"]) or {}
        return _answering_in_turn(st, sess, msg, question, name, who, turn)
    if msg.get("about"):
        return active_task(st, sess, msg["about"]) and who == st["delegations"][msg["about"]].get("by")
    return _same_chain_exchange(st, sess, msg, who, name, turn)


def awaiting_write(st, msg):
    """The core rechecks this exchange on completion of the preceding write.
    A model score must not let it overtake that write."""
    if not mail(st) or not msg.get("coord_turn") or msg.get("attempt"):
        return False
    sess = st["sessions"].get(msg["session"]) or {}
    return bool(msg["coord_turn"] == sess.get("turn_seq") and exchange(st, sess, msg)
                and any(m["state"] == "typing" and m["session"] == msg["session"] for m in st["messages"].values()))


def _follows_assignment(st, sess, msg, d, previous, did):
    return bool(assignment(st, d, sess["name"]) and previous.get("session") == sess["name"]
                and previous.get("sender") == d["session"] and (msg.get("task") or msg.get("sent_for")) == did
                and previous.get("sent_in") == d.get("attempt_seq") == (msg.get("report_turn") or msg.get("sent_in"))
                and d.get("attempt_seq") and exchange(st, sess, msg))


def follows_read(st, sess, msg, ev):
    """Mail can arrive while the first letter is being typed. Hand one more
    item to that turn on its actual read, never on a write or an elapsed timer."""
    if ev["type"] != "turn.started" or ev.get("entity") != sess["name"] or not dispatch(st) \
            or msg.get("attempt") or msg.get("late_attempt") or msg.get("fyi"):
        return False
    marker = (ev.get("data") or {}).get("marker")
    previous = st["messages"].get(marker) if isinstance(marker, str) else None
    if not previous or previous.get("read_seq") != ev["seq"] or previous.get("late_attempt"):
        return False
    did = previous.get("sent_for")
    d = st["delegations"].get(did) or {}
    return _follows_assignment(st, sess, msg, d, previous, did)


def _run_in_turn(st, sess, msg, note, turn):
    if note["kind"] not in ("task.run_failed", "core.run_ended"):
        return False
    parent = note.get("parent")
    if followups(st):
        if note.get("turn") != turn or msg["session"] != sess["name"]:
            return False
        if parent:
            return active_task(st, sess, parent)
    if parent:
        task = st["delegations"].get(parent) or {}
        return (sess.get("delegation") == parent and task.get("session") == sess["name"]
                and task.get("state") == "working")
    return (not sess.get("delegation") and note.get("turn") == turn
            and (not msg.get("root") or msg["root"] == sess.get("turn_root")))


def _stopped_in_turn(sess, note, d):
    if note["state"] != "stopped" or d.get("state") != "stopped" or d.get("by") != sess["name"] \
            or d.get("for_session") != sess["name"]:
        return False
    if d.get("parent"):
        return d["parent"] == sess.get("delegation")
    return not sess.get("delegation") and bool(d.get("root") and d["root"] == sess.get("turn_root"))


def in_turn(st, sess, msg):
    """Only to the session doing the work that requested this action. Never forward a
    mid-turn insertion to a raiser, a different assignment or a pre-restart process."""
    note = msg["notice"]
    turn = sess.get("turn_seq") or 0
    if msg["to"] != sess["name"] or turn <= st.get("started_seq", 0) or not forms.is_core(msg):
        return False
    if note["kind"] == "mail.overdue" and mail(st):
        q = st["messages"].get(note["id"]) or {}
        return q.get("sender") == sess["name"] and note["turn"] == turn and not superseded(st, msg)
    if note["kind"] == "delegation.status":
        d = st["delegations"].get(note["id"]) or {}
        return _stopped_in_turn(sess, note, d)
    return _run_in_turn(st, sess, msg, note, turn)


def timed(st, sess, msg):
    """At the ordinary inbox deadline, only known, still actionable service messages.
    A continuation for another task must start its own turn."""
    note = msg.get("notice") or {}
    if msg["to"] != sess["name"] or not note:
        return False
    if note["kind"] in ("task.run_failed", "core.run_ended"):
        parent = note.get("parent")
        if parent or followups(st):
            return in_turn(st, sess, msg)
        return not sess.get("delegation")
    if note["kind"] == "delegation.status":
        d = st["delegations"].get(note["id"]) or {}
        if d.get("parent") and d["parent"] != sess.get("delegation"):
            return False
        return d.get("state") == note["state"] and note["state"] in ("replied", "stopped")
    return note["kind"] in ("mcp.auth", "mcp.down", "tools.requested", "task.run_queued")
