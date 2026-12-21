"""Tasks a worker carries across an empty result or sets aside for a service turn."""
from core import forms


def address(msg, task):
    """A continuation or a new command answers its task, otherwise the owner's message."""
    if task:
        return {"for_delegation": task}
    re_ = msg["id"] if msg.get("from_owner") else msg.get("re")
    return {"re": re_} if re_ else {}


def cut_fields(cut):
    """Copy only the cut turn's routing fields into the core's continuation."""
    return {k: cut[k] for k in ("re", "for_delegation", "run_continuation") if cut.get(k)}


def run_turn(msg):
    """The outcome itself or a continuation, including after another cut."""
    return bool(msg.get("hub_run") or msg.get("run_continuation")) and forms.is_core(msg)


def _open(st, sess, ids):
    """A closed, handed-in or reassigned task cannot be resumed from a hold."""
    return [did for did in ids if (st["delegations"].get(did) or {}).get("session") == sess["name"]
            and st["delegations"][did]["state"] in ("working", "waiting-owner", "spec")]


def _resume_service(st, sess):
    # A service note displaced one turn, including any urgent tasks inserted into it.
    held = sess.pop("service_held")
    held = _open(st, sess, [held] if isinstance(held, str) else held)   # old snapshots held a single id
    if held:
        sess["delegation"] = held[0]
        rest = [did for did in held[1:] if did not in sess.get("also_tasks", [])]
        if rest:
            sess.setdefault("also_tasks", []).extend(rest)


def _set_aside(st, sess, did):
    """Keep earlier holds first. A command or a reminder can take one task
    while a later empty turn has left another to resume."""
    carried = [*sess.pop("run_held", []), sess.pop("delegation", None), *sess.pop("also_tasks", [])]
    held = _open(st, sess, [task for task in dict.fromkeys(carried) if task and task != did])
    if held:
        sess["run_held"] = held


def forget(sess, did):
    """A closed task no longer waits for a turn. A departing executor drops all holds."""
    if sess and sess.get("run_held"):
        held = [task for task in sess.pop("run_held") if did is not None and task != did]
        if held:
            sess["run_held"] = held


def _resume_run(st, sess, msg):
    held = _open(st, sess, sess.pop("run_held"))
    if not held:
        return
    sess["run_held"] = held
    target = msg.get("for_delegation") or msg.get("delegation") or msg.get("about")
    if not target and not sess.get("delegation"):
        target = held[0]
    if target in held:
        _set_aside(st, sess, target)
        # A reply on the intervening turn may have pinned another task.
        sess["delegation"] = sess["last_task"] = target


def resume(st, sess, marker, msg, fresh, service):
    """Wait for a new turn (also a plain insertion for service notes). A late
    second result of the intervening turn must not answer the held tasks."""
    if sess.get("service_held") and not sess.get("delegation"):
        plain = marker and not forms.is_core(msg) and not any(msg.get(k) for k in ("for_delegation", "task", "delegation"))
        if fresh or plain:
            _resume_service(st, sess)
    if fresh and sess.get("run_held") and not service and not run_turn(msg):
        _resume_run(st, sess, msg)


def for_run(st, sess, msg):
    """An outcome keeps its own task, including a follow-up waiting for background work."""
    from core.delegations import BG_HOLDING
    from core import hubrun, notices
    did = msg.get("for_delegation")
    if rid := msg.get("hub_run"):
        run = (st.get("hub_runs") or {}).get(rid) or {}
        # An outcome created after a reply has no task label (_chain_now).
        # Keep the current task only if this very run started on it.
        if notices.dependencies(st) and (run.get("run_attempt") or msg.get("run_attempt")):
            did = hubrun.bound_task(st, sess, msg)
        elif not did and not msg.get("late_run") and run.get("session") == sess["name"] \
                and run.get("for_delegation") == sess.get("delegation"):
            did = run.get("for_delegation")
        parent = st["delegations"].get(did)
        if msg.get("late_run") or not parent or parent["session"] != sess["name"] or parent["state"] not in BG_HOLDING:
            did = None
    _set_aside(st, sess, did)
    return did


def empty_result(st, sess, did):
    """Only an empty command outcome leaves its parent open without pinning
    it over the waiting task. A reminder or an owner's answer still carries."""
    head = st["messages"].get(sess.get("turn_head")) or {}
    if sess.get("run_held") and run_turn(head) and head.get("for_delegation") == did:
        return
    if sess.get("delegation"):
        sess.setdefault("also_tasks", []).append(did)
    else:
        sess["delegation"] = did
