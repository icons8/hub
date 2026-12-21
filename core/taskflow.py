"""Opt-in executor deliverables. Facts are data, never executable steps or approval."""
import hashlib
import json
import re

from core import forms, hubrun, notices
from core.tools import Rejected

# The previous graph will see an unknown prerequisite on rollback and refuse to launch a contracted request.
VERSION = "@task_flow/1"
PENDING = "\n\nWARNING: Git hand-in unverified. Do not accept."
KEY = r"[a-z][a-z0-9_-]{0,31}"
SHA = r"[0-9a-f]{40}(?:[0-9a-f]{24})?"
TYPES = {"str": str, "int": int, "bool": bool}


def enabled(st):
    return bool(notices.decisions(st) and notices.dependencies(st)
                and st.get("task_flow_seq") == st.get("started_seq") == st.get("service_facts_seq"))


def started(st, ev, continuing):
    if (ev.get("data") or {}).get("task_flow") == 1:
        st["task_flow_seq"] = ev["seq"]
    else:
        st.pop("task_flow_seq", None)
    if not continuing and not enabled(st) and "flow_epoch" not in st:
        return
    if not continuing or not enabled(st):
        # A previous binary can keep opaque fields but miss changes to attempts or approvals.
        if enabled(st):
            st["flow_epoch"] = ev["seq"]
        else:
            st.pop("flow_epoch", None)
        for sess in st["sessions"].values():
            sess.pop("flow_launch", None)
        for row in st.get("flow_checks", {}).values():
            msg = st["messages"].get(row["mid"])
            if msg:
                msg.pop("flow_check", None)  # full report, with the original warning
        st.pop("flow_checks", None)


def schema(raw):
    if not isinstance(raw, str) or not raw or len(raw) > 512:
        raise Rejected("expected name:type pairs")
    fields = {}
    for pair in raw.split(","):
        key, _, kind = pair.partition(":")
        if not re.fullmatch(KEY, key) or kind not in TYPES or key in fields or key == "result" or len(fields) >= 16:
            raise Rejected("use distinct name:str, name:int or name:bool fields")
        fields[key] = kind
    return fields


def _bind_inputs(st, after, uses, sources, plan, mode):
    for ref in uses.split(",") if uses else ():
        did, _, key = ref.partition(".")
        d = st["delegations"].get(did) or {}
        spec = d.get("flow") or {}
        if did not in after.get("after", {}) or ref in sources or not spec.get("verify") or not current(st, d) \
                or key != "result" and key not in spec["steps"] or len(sources) >= 16:
            raise Rejected("select distinct declared outputs of your named prerequisites")
        sources[ref] = d["flow_id"]
    plan["use"] = sources
    plan["verify"] = bool(plan["steps"] or plan["result"] or mode != "merge")


def _validate_uses(data, uses):
    if not isinstance(uses, str) or len(uses) > 1024 or not uses and "use" in data:
        raise Rejected("expected --use dN.name[,dN.name]")


def request(st, data, by, after, seq):
    if not enabled(st) or not by or data.get("channel") != "session" or data.get("schedule_job") \
            or not (st["sessions"].get(by) or {}).get("session_id"):
        raise Rejected("task outputs require a current setter session and supporting core")
    mode = data.get("hand_in", "merge")
    if mode not in ("merge", "research", "branch") or any(data.get(k) for k in ("here", "branch", "spec")):
        raise Rejected("expected --hand-in merge, branch or research in an executor's own Git copy")
    plan = {"mode": mode, "epoch": st["flow_epoch"], "setter": by, "request": seq,
            "steps": schema(data["steps"]) if "steps" in data else {},
            "result": schema(data["result"]) if "result" in data else {}}
    uses = data.get("use", "")
    _validate_uses(data, uses)
    sources = {}
    _bind_inputs(st, after, uses, sources, plan, mode)
    if not plan["verify"] and not sources:
        raise Rejected("no task outputs requested")
    if not after:
        after.update(after={}, after_seq=seq, after_sid=st["sessions"][by]["session_id"])
    after["after"][VERSION] = seq
    after["flow"] = plan
    after["flow_hash"] = digest(plan)


def brief(plan):
    lines = []
    if plan.get("use"):
        lines.append("Read selected data via hub task inputs dN (" + ", ".join(plan["use"]) + ").")
    if plan.get("verify"):
        if plan["steps"]:
            lines.append("Record each step once on the final clean commit via hub task step dN KEY INPUT JSON: "
                         + json.dumps(plan["steps"]) + ". Omit JSON to read it.")
        lines.append("Only when ready, run hub task result dN"
                     + (" JSON with fields " + json.dumps(plan["result"]) if plan["result"] else "")
                     + " on that clean commit before your full report. Never include secrets.")
    return " ".join(lines)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def bind(st, ev, d):
    sess = st["sessions"][d["session"]]
    pending = sess.pop("flow_launch", None)
    if not pending:
        return
    if not enabled(st) or ev.get("src") != "core" or pending["setter"] != d["by"] or d["by"] != d["for_session"] \
            or d.get("setter_sid") != sess["after_launch"]["sid"] or pending["epoch"] != st["flow_epoch"]:
        raise Rejected("task output assignment changed")
    d["flow"] = dict(pending, worker=sess["session_id"], setter_sid=d["setter_sid"],
                     copy=digest(sess.get("worktree")), id=d["id"], session=d["session"])
    # Pin the reviewed data at launch. A rework may later produce another fully approved report on the same dN.
    d["flow"]["use"] = {ref: st["delegations"][ref.split(".")[0]]["flow_seal"] for ref in pending["use"]}
    d["flow_id"] = digest(d["flow"])


def current(st, d):
    plan = d.get("flow")
    sess = st["sessions"].get(d.get("session")) or {}
    by = d.get("by")
    return (enabled(st) and isinstance(plan, dict) and digest(plan) == d.get("flow_id")
            and plan.get("epoch") == st.get("flow_epoch") and plan["id"] == d["id"]
            and plan["session"] == d["session"] and plan["worker"] == sess.get("session_id")
            and by == plan["setter"] == d.get("for_session") == sess.get("raised_by")
            and plan["setter_sid"] == d.get("setter_sid") == (st["sessions"].get(by) or {}).get("session_id")
            and digest(sess.get("worktree")) == plan["copy"])


def exclusive(st, d):
    from core import executors
    info = st["sessions"][d["session"]].get("worktree") or {}
    return (info.get("path") and info.get("base") and info.get("branch") and info.get("flow_owner")
            and all(isinstance(info.get(k), str) and re.fullmatch(SHA, info[k]) for k in ("base_sha", "flow_start"))
            and not executors.holder(st, info["path"], me=d["session"]))


def valid_proof(p):
    def ok(field, pattern):
        return isinstance(p.get(field), str) and re.fullmatch(pattern, p[field])
    return bool(isinstance(p, dict) and len(p) == 4 and ok("head", SHA) and ok("target", SHA)
                and ok("fingerprint", "[0-9a-f]{64}") and type(p.get("ahead")) is int and p["ahead"] >= 0)


def valid_value(kind, value):
    return type(value) is TYPES[kind] and (not isinstance(value, str) or len(value) <= 1024 and value.isprintable())


def valid(plan, key, value):
    if key == "result":
        return isinstance(value, dict) and value.keys() == plan["result"].keys() and all(
            valid_value(kind, value[name]) for name, kind in plan["result"].items())
    return isinstance(key, str) and key in plan["steps"] and valid_value(plan["steps"][key], value)


def worker(st, d, sender):
    sess = st["sessions"].get(sender) or {}
    if not current(st, d) or d["session"] != sender or sess.get("delegation") != d["id"] \
            or not d.get("attempt_seq") or d["attempt_seq"] != sess.get("turn_seq") \
            or d["state"] not in ("working", "replied") or d.get("timed_out"):
        raise Rejected("only the current executor of this attempt may access task outputs")
    return sess


def _validate_submission(data, sess, d, proof, key, value, arg):
    if data.get("channel") != "session" or data.get("sid") != sess["session_id"] or data.get("schedule_job") \
            or type(data.get("attempt")) is not int or data["attempt"] != d["attempt_seq"] \
            or not d["flow"]["verify"] or not valid_proof(proof) or not valid(d["flow"], key, value) \
            or not isinstance(arg, str) or len(arg) > 256 or not arg.isprintable() or (key == "result") != (arg == ""):
        raise Rejected("wrong attempt, input, version or output type")


def _seal_input(st, ev, key, data, d, sess, row):
    if (key == "result" and data.get("no_open_work") is True and data.get("finish_card")
            and ev.get("src") == "session" and d["state"] == "working" and sess["state"] == "busy"
            and no_obligations(st, d, ev["seq"])):
        row["finish_card"] = data["finish_card"]


def output(st, ev):
    data = ev["data"]
    d = st["delegations"].get(ev.get("entity")) or {}
    sess = worker(st, d, data.get("sender"))
    key, arg, value, proof = (data.get(k) for k in ("key", "input", "value", "proof"))
    _validate_submission(data, sess, d, proof, key, value, arg)
    rows = d.setdefault("outputs", {})
    if not isinstance(rows, dict):
        raise Rejected("invalid output record")
    row = dict(task=d["flow_id"], attempt=hubrun.attempt(d), key=key, input=arg, proof=proof, value=value)
    if key in rows:
        if intact(d, key, proof) and all(rows[key].get(k) == v for k, v in row.items()):
            return
        raise Rejected("step already recorded with different data")
    if any(not intact(d, k, proof) for k in rows) or key == "result" and rows.keys() != d["flow"]["steps"].keys():
        raise Rejected("missing step or incompatible input commit")
    if notices.finish(st):
        row["seq"] = ev["seq"]
        _seal_input(st, ev, key, data, d, sess, row)
    rows[key] = dict(row, digest=digest(row))


def intact(d, key, proof):
    row = d["outputs"].get(key) if isinstance(d.get("outputs"), dict) else None
    return (isinstance(row, dict) and row.get("key") == key and row.get("task") == d["flow_id"]
            and row.get("attempt") == hubrun.attempt(d) and row.get("proof") == proof and valid_proof(proof)
            and valid(d["flow"], key, row.get("value"))
            and row.get("digest") == digest({k: v for k, v in row.items() if k != "digest"}))


def complete(st, d, proof):
    return (current(st, d) and d["flow"]["verify"] and isinstance(d.get("outputs"), dict)
            and d["outputs"].keys() == {*d["flow"]["steps"], "result"}
            and all(intact(d, k, proof) for k in d["outputs"]))


def verified(st, d, proof):
    return (complete(st, d, proof) and d.get("flow_report") and d["flow_report"] == d.get("replied_seq") == d.get("report_seq")
            and d.get("flow_seal") == digest([d["flow_report"], d.get("reply"), d["outputs"]]))


def recorded_proof(d):
    row = d["outputs"].get("result") if isinstance(d.get("outputs"), dict) else None
    return row.get("proof") if isinstance(row, dict) else None


def declaration(d):
    row = d["outputs"].get("result") if isinstance(d.get("outputs"), dict) else None
    return row.get("finish_card") if isinstance(row, dict) else None


def _other_runs(st, d, name):
    return (any(other["id"] != d["id"] and (name in (other.get("session"), other.get("by"), other.get("for_session"))
             or other.get("parent") == d["id"]) for other in st["delegations"].values())
            or any(name in (n, r.get("by")) for n, r in st.get("runs", {}).items())
            or any(r.get("session") == name for r in hubrun.runs(st).values()))


def _available(st, d, s):
    from core import minihub
    if (not minihub.runner(s) or not notices.assignment(st, d, d["by"])
            or s.get("turn_seq") != d["attempt_seq"] or d.get("run_attempt")
            or s.get("closing", "none") != "none" or d.get("parent") or d.get("board")
            or any(s.get(k) for k in ("waiting", "questions", "pending", "asks", "requests", "attention",
                "owner_talks", "board", "background", "background_done", "inserted_unread", "stdin_unread",
                "held", "card_owed", "cut_turn", "stopped", "recap_due", "unmerged", "repo_job", "mcp_waits"))):
        return False
    return True


def _deferred_questions(st):
    return (st["owner"].get("deferred") or ())


def _free_of_other_waits(st, d, name, s):
    from core import schedule
    if (any((name in (job.get("session"), job.get("by")) or schedule.wakes(job, name))
               and job.get("state") != "removed"
               for job in st.get("schedule", {}).values())
        or any(w.get("session") == name for w in _deferred_questions(st))
        or any(s2.get("raised_by") == name or any(r.get("lead") == name for r in s2.get("requests") or ())
               for s2 in st["sessions"].values() if s2 is not s)
        or any(r.get("task") == d["id"] for r in st.get("flow_checks", {}).values())):
        return False
    return True


def _closed_exchange(st, d, m, mid, name):
    from core import taskmail
    if m.get("sender") == name:
        if (m.get("session") != d["by"] or m.get("sent_for") != d["id"]
                or m.get("sent_in") != d["attempt_seq"] or m.get("wait_seq")):
            return False
    elif not (m.get("order_attempt") and mid in d.get("history_mail", ()) and taskmail.order_current(st, m)):
        return False
    if m.get("mail_kind") in ("question", "blocker"):
        answer = st["messages"].get(m.get("answer")) or {}
        if answer.get("answer_to") != mid or answer.get("mail_task") != d["id"]:
            return False
    return True


def no_obligations(st, d, submitted):
    """Check while still assigned, before closing clears waits and questions.
    A consumer of the sealed report owes no further work to its producer."""
    name = d["session"]
    s = st["sessions"][name]
    if not _available(st, d, s):
        return False
    if _other_runs(st, d, name):
        return False
    if not _free_of_other_waits(st, d, name, s):
        return False
    for mid, m in st["messages"].items():
        if name not in (m.get("sender"), m.get("session"), m.get("to")):
            continue
        if (m.get("state") != "delivered" or type(m.get("read_seq")) is not int or m["read_seq"] >= submitted
                or m.get("routing_note") or m.get("via_schedule") or m.get("held")):
            return False
        if mid == d["message"]:
            continue
        if not _closed_exchange(st, d, m, mid, name):
            return False
    return True


def _read_report(st, d, ev, m):
    from core import taskmail
    return (m.get("task") == d["id"] and m.get("report_turn") == d["attempt_seq"]
            and m.get("session") == m.get("to") == d["by"] and m.get("state") == "delivered"
            and m.get("batch_sessions") == taskmail.parties(st, d["session"], d["by"])
            and d["flow_line_seq"] < (m.get("read_seq") or 0) < ev["seq"]
            and m["text"].startswith(d["reply"].strip()) and m["text"].endswith("\n\n" + d["flow_line"]))


def _verified_finish(st, d, ev):
    data = ev["data"]
    if (not notices.finish(st) or not declaration(d) or ev.get("src") != "session"
            or data.get("channel") != "session" or data.get("sender") != d["by"] or data.get("schedule_job")
            or not (d.get("flow") or {}).get("verify") or not d.get("flow_line_seq")
            or data.get("finish_card") != declaration(d) or not notices.batches(st)):
        return False
    return True


def can_finish(st, d, ev):
    """Called only after independent success validation, in the same fold as sleep."""
    from core import guards
    if not _verified_finish(st, d, ev):
        return False
    seq = d["report_seq"]
    submitted = d["outputs"]["result"]["seq"]
    m = st["messages"].get(f"m{seq}x1") or {}
    s = st["sessions"][d["session"]]
    return (st["started_seq"] < d["attempt_seq"] < submitted < seq < d["flow_line_seq"]
            and s["state"] == "idle" and s.get("last_out") == seq and not s.get("delegation")
            and _read_report(st, d, ev, m)
            and not any(w.get("task") == d["id"] for w in st.get("decision_waits", {}).values())
            and no_obligations(st, d, submitted) and guards.closable(st, s, now=ev["ts"]) is None)


def dependency(st, run, d):
    if run and any(binding != d.get("flow_id") for ref, binding in (run.get("flow") or {}).get("use", {}).items()
                   if ref.startswith(d["id"] + ".")):
        return False
    if "flow_id" not in d and "flow" not in d:
        return True
    if not current(st, d):
        return False
    if d["state"] == "done" and d["flow"]["verify"]:
        return verified(st, d, recorded_proof(d))
    return True


def review_proof(st, reviewed, sender, outsider, scheduled):
    from hosts import handin
    if (outsider or sender and sender != reviewed.get("by") or not current(st, reviewed)
            or notices.finish(st) and scheduled):
        raise SystemExit("Only the current setter or owner can verify a task hand-in.")
    info = st["sessions"][reviewed["session"]].get("worktree")
    evidence = {}
    if notices.finish(st) and declaration(reviewed):
        stamp = handin.flow_stamp(info)
        if stamp:
            evidence["finish_git"] = digest(stamp)
    proof = handin.flow_proof(info)
    if not verified(st, reviewed, proof):
        raise SystemExit("Git copy or task outputs changed or unverified. Review the current result.")
    return dict(evidence, proof=proof)


def selected(d, key):
    row = d["outputs"][key]
    return dict(value=row["value"], input=row["input"], head=row["proof"]["head"],
                report=d["report_seq"], attempt=row["attempt"])


def _require_proof(st, before, key, arg, value, proof, seq, d):
    if (not notices.finish(st) or not current(st, d) or d["flow_id"] != before["flow_id"]
            or d.get("attempt_seq") != before["attempt_seq"] or seq and st["seq"] < seq
            or not intact(d, key, proof) or d["outputs"][key]["input"] != arg or d["outputs"][key]["value"] != value
            or not all(intact(d, k, proof) for k in d["outputs"])):
        raise Rejected("Output unconfirmed. Check the current attempt and saved data.")


def _receipt(st, before, key, arg, value, proof, seq=None, declared=False, state_dir=None):
    """Only acknowledge a row actually present in this attempt, even on a retry.
    No values from the record or from any competing writer go to the terminal."""
    d = st["delegations"].get(before["id"]) or {}
    _require_proof(st, before, key, arg, value, proof, seq, d)
    rows = d["outputs"]
    result = rows.get("result")
    saved = rows[key].get("seq")
    status = "recorded" if seq and saved == seq else "already recorded"
    if saved:
        status += f" #{saved}"
    steps = len(d["flow"]["steps"])
    line = (f"Hub #{st['seq']}, {d['id']} {d['state']}, attempt #{hubrun.attempt(d)}, {key} {status}, "
            f"steps {len(rows) - int(bool(result))}/{steps}")
    if key != "result":
        line += ", result " + ("recorded" if result else "missing")
    if declared:
        line += ", no open work declared" if rows[key].get("finish_card") else ", no closure proof"
    if verified(st, d, proof):
        line += f", Git verified for report #{d['report_seq']}"
        if d["state"] == "done" and d.get("success_seq") == d["report_seq"]:
            return line + ", accepted."
    else:
        line += ", Git not verified"
    line += ", not accepted."
    if state_dir and notices.assignment(st, d, d["by"]) and d["state"] == "working":
        from core import taskrec
        line += " " + taskrec.record_status(state_dir, st, d, worker=True)
    return line


def inputs(st, d, sender):
    worker(st, d, sender)
    return _bound_inputs(st, d)


def _bound_inputs(st, d):
    """Data already selected for this assignment. Callers must check the
    requesting worker or the direct setter before using these bindings."""
    values = {}
    for ref, binding in d["flow"]["use"].items():
        did, key = ref.split(".")
        other = st["delegations"].get(did) or {}
        if other.get("flow_seal") != binding or other.get("by") != d["by"] or other.get("state") != "done" \
                or not other.get("success_seq") or other["success_seq"] != other.get("report_seq") \
                or not verified(st, other, recorded_proof(other)):
            raise Rejected("input no longer confirmed")
        values[ref] = selected(other, key)
    return values


def input_version(st, d):
    """Only for the direct setter's terminal receipt. No values or new grants."""
    if not current(st, d) or not d["flow"]["use"]:
        return ""
    try:
        rows = _bound_inputs(st, d)
    except Rejected:
        return ", inputs changed, verify again"
    refs = ", " + ", ".join(f"{key} #{row['report']} accepted" for key, row in rows.items())
    return refs if len(refs) <= 40 else ""


def hold(st, d, ev, ctx):
    """Keep the original message id, text, deadlines and routing while Git runs outside the reducer."""
    if not enabled(st) or not (d.get("flow") or {}).get("verify"):
        return
    mid = f"m{ev['seq']}x1"
    m = st["messages"].get(mid)
    if d.get("report_seq") != ev["seq"] and d["flow"]["mode"] in ("research", "branch"):
        from core import delegations
        line = f"WARNING: {d['id']} has no final report. Hand-in not verified."
        d.update(flow_line=line, flow_line_seq=ev["seq"], flow_report=ev["seq"])
        delegations.trail(st, d["id"], delegations.BY_CORE, line)
        if m and m.get("task") == d["id"]:
            m["text"] += "\n\n" + line
        else:
            ctx["new_message"](st, mid, d["by"], line, ev["ts"], task=d["id"], origin=forms.ORIGIN_CORE)
        return
    if not m or m.get("task") != d["id"] or m["state"] != "queued":
        return
    m["text"] += PENDING
    m["flow_check"] = ev["seq"]
    st.setdefault("flow_checks", {})[str(ev["seq"])] = dict(mid=mid, task=d["id"], attempt=d.get("attempt_seq"))


def _stale_submission(st, d, seq, pending, sess, msg):
    return (not current(st, d) or d.get("state") != "replied" or d.get("timed_out") or d.get("report_seq") != seq \
            or pending["attempt"] != d.get("attempt_seq") or sess.get("state") not in ("idle", "parked", "asleep") \
            or msg.get("session") != d.get("by"))


def _verification(st, d, seq, pending, sess, msg, proof, info):
    plan = d.get("flow") or {}
    mode = plan.get("mode")
    issue = None
    if _stale_submission(st, d, seq, pending, sess, msg):
        issue = "assignment or attempt changed"
    elif not exclusive(st, d) or not valid_proof(proof):
        issue = "dirty, incomplete or unknown Git state"
    elif not complete(st, d, proof):
        issue = "missing task result or changed commit, copy or outputs"
    elif mode == "research" and proof["head"] != info.get("flow_start"):
        issue = "unexpected changes during research"
    elif mode == "branch" and (not proof["ahead"] or proof["head"] == info.get("flow_start")):
        issue = "no separate commit for integration"
    elif mode == "merge" and proof["ahead"]:
        issue = "branch not merged"
    return issue, mode, plan


def checked(st, ev):
    from core import delegations
    if ev.get("src") != "core":
        raise Rejected("task hand-in is checked by the core")
    seq, proof = ev["data"].get("report"), ev["data"].get("proof")
    pending = st.get("flow_checks", {}).get(str(seq))
    if not pending or pending["task"] != ev.get("entity"):
        return
    del st["flow_checks"][str(seq)]
    d = st["delegations"].get(pending["task"]) or {}
    msg = st["messages"].get(pending["mid"])
    if not msg or msg.pop("flow_check", None) != seq:
        return
    sess = st["sessions"].get(d.get("session")) or {}
    info = sess.get("worktree") or {}
    issue, mode, plan = _verification(st, d, seq, pending, sess, msg, proof, info)
    if issue:
        line = f"WARNING: {pending['task']} report #{seq} not verified: {issue}."
    else:
        line = (f"{mode} #{seq}: {info['branch']} {proof['head']}, base {info['base']} {info['base_sha']}, "
                f"checked against {proof['target']}.")
        d["flow_seal"] = digest([seq, d["reply"], d["outputs"]])
        if notices.finish(st):
            count = len(plan["steps"])
            line += f" Attempt #{hubrun.attempt(d)}, steps {count}/{count}, result recorded, Git verified, not accepted."
    msg["text"] = msg["text"].removesuffix(PENDING) + "\n\n" + line
    if d.get("replied_seq") == seq:
        d.update(flow_line=line, flow_line_seq=ev["seq"], flow_report=seq)
    delegations.trail(st, pending["task"], delegations.BY_CORE, line)


def _cli_task(st, sender, args, claim):
    op = args[0]
    if claim and not notices.finish(st):
        raise Rejected("--no-open-work requires a supporting core")
    if len(args) not in {"inputs": (2,), "result": (2, 3), "step": (4, 5)}[op]:
        raise Rejected("see hub task step --help")
    d = st["delegations"].get(args[1]) or {}
    if op == "inputs":
        print(json.dumps(inputs(st, d, sender)))
        return
    return op, d


def _read_result(st, op, d, args, sender, claim):
    if op == "result" and len(args) == 2 and sender and sender == d.get("by") and not claim:
        if d.get("state") not in ("replied", "done") or not verified(st, d, recorded_proof(d)):
            raise Rejected("no verified report")
        values = {key: selected(d, key) for key in d["outputs"]}
        if notices.finish(st):
            values["result"].update(git_verified=True, accepted=d["state"] == "done"
                                    and d.get("success_seq") == d["report_seq"])
        print(json.dumps(values))
        return True
    return False


def _refresh_output(st, d, key, refresh, sender):
    if notices.finish(st) and key in (d.get("outputs") or {}):
        # A Git probe may take seconds. Reads and retries have no write
        # transaction to bind them to the session that requested the data.
        fresh = refresh()
        newer = fresh["delegations"].get(d["id"]) or {}
        worker(fresh, newer, sender)
        if (not notices.finish(fresh) or newer["flow_id"] != d["flow_id"] or fresh["seq"] < st["seq"]
                or newer["attempt_seq"] != d["attempt_seq"] or key not in (newer.get("outputs") or {})):
            raise Rejected("Task output changed. Check this attempt.")
        d, st = newer, fresh
    return d, st


def _write_output(st, d, args, key, arg, proof, claim, put, refresh, state_dir, sess):
    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)

    try:
        value = json.loads(args[-1], object_pairs_hook=unique) if len(args) > 2 else {}
    except (ValueError, RecursionError):
        raise Rejected("expected JSON with unique keys")
    if not valid(d["flow"], key, value):
        raise Rejected("output does not match the requested type")
    rows = d.get("outputs", {})
    if not isinstance(rows, dict):
        raise Rejected("invalid output record")
    if key in rows:
        if not intact(d, key, proof) or d["outputs"][key]["input"] != arg or d["outputs"][key]["value"] != value:
            raise Rejected("step already recorded with different data")
        if notices.finish(st):
            print(_receipt(st, d, key, arg, value, proof, declared=claim, state_dir=state_dir))
        print(json.dumps(value))
        return
    seq = put("task.output", d["id"], dict(key=key, input=arg, value=value, proof=proof, sid=sess["session_id"],
                                         attempt=d["attempt_seq"], **({"no_open_work": True} if claim else {})))
    if seq and notices.finish(st):
        print(_receipt(refresh(), d, key, arg, value, proof, seq, claim, state_dir))


def command(st, sender, args, put, refresh, state_dir, claim=False):
    """CLI only. The fold independently checks the author, input and schema."""
    from hosts import handin
    task = _cli_task(st, sender, args, claim)
    if task is None:
        return
    op, d = task
    if _read_result(st, op, d, args, sender, claim):
        return
    sess = worker(st, d, sender)
    if not d["flow"]["verify"]:
        raise Rejected("no outputs requested")
    proof = handin.flow_proof(sess.get("worktree"))
    if not proof:
        raise Rejected("no stable clean commit in the assigned copy")
    key, arg = args[2:4] if op == "step" else ("result", "")
    d, st = _refresh_output(st, d, key, refresh, sender)
    if op == "step" and len(args) == 4:
        if not intact(d, key, proof) or d["outputs"][key]["input"] != arg:
            raise Rejected("no saved step for this input and version")
        print(json.dumps(d["outputs"][key]["value"]))
        return

    _write_output(st, d, args, key, arg, proof, claim, put, refresh, state_dir, sess)
