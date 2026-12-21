"""Narrow exception for a post-release recap. Always retain the real error, including for Watch."""
import copy

import protocol as p

ERROR = "RuntimeError('no process')"
REQUIRED = dict(prior="idle", closing="handoff", body="HANDOFF-DONE", status="asleep", origin="core",
                action="recap", reason=ERROR, message=None, first=True, done=True, executor=True, closed=True,
                request=True, reads=True, received=True, approval=True, release=True, success=True, eof=True,
                ordered=True, charges=True, closed_turn=True, sequence=True, unread=False, modeled=False, sent=False,
                spent=False, previous_error=False, different_task=False, process_alive=False)


def allowed(f):
    return (f.keys() == REQUIRED.keys() | {"sender", "role", "tools"}
            and all(type(f[k]) is type(v) and f[k] == v for k, v in REQUIRED.items())
            and f["role"] in ("edit", "qa") and f["role"] == f["sender"]
            and type(f["tools"]) is int and f["tools"] >= 2)


def handoff(t, role, data, src):
    s = t.hub.state["sessions"][role]
    marker, start = s["turn_marker"], s["turn_seq"]
    job = t.task(role)
    msg = t.hub.state["messages"][marker]
    rows = [e for e in t.events if e["entity"] == role]
    typed = [e["seq"] for e in rows if e["type"] == "host.done" and e["data"].get("do") == "type"
             and e["data"].get("message") == marker]
    facts = dict(role=role, prior=s["state"], closing=s["closing"], tools=s.get("turn_tools", 0),
                 body=(data.get("text") or "").lstrip().partition("\n")[0].strip(),
                 request=request(t, role, marker, msg),
                 reads=t.read.get(marker) == start and msg.get("state") == "delivered",
                 received=len(typed) == 1 and typed[0] < start)
    facts.update(completion(job, s, t.actions.approved.get(role)))
    facts.update(charges(data, src, [e for e in rows if e["seq"] > start]))
    return dict(result=t.hub.journal.seq + 1, task=job["id"], marker=marker, turn=start, facts=facts)


def completion(job, s, approved):
    return dict(executor=s["role"] == "executor" and s.get("raised_by") == job["by"] == "lead",
                done=job["state"] == "done" and not any(s.get(k) for k in ("delegation", "pending", "background")),
                approval=bool(approved) and approved == job.get("replied_seq"))


def request(t, role, marker, msg):
    return (msg["session"] == role and msg["text"].startswith("HANDOFF-REQUEST") and
            any(e["seq"] == int(marker[1:]) and e["type"] == "delegation.done" for e in t.events))


def charges(data, src, rows):
    def ids(kind):
        return [e["data"]["id"] for e in rows if e["type"] == kind]
    calls = ids("turn.tool")
    matched = len(set(calls)) == len(calls) >= 2 and sorted(calls) == sorted(ids("turn.tool_result"))
    billed = all(type(data.get(k)) is int for k in ("tokens_in", "tokens_out"))
    return dict(closed_turn=src == "host" and data.get("engine") == "codex" and not data.get("is_error")
                and bool(data.get("turns")) and any(e["type"] == "turn.stopped" for e in rows),
                charges=matched and billed and data["tokens_in"] + data["tokens_out"] > 0)


def released(t, role, seq):
    from hosts import codex_life
    proc = t.host.procs[role]
    pipe = proc.popen
    eof = pipe.process.stdin.closed if t.args.paid else pipe.stdin.closed
    events = [e for e in t.events if e["seq"] == seq+1 and e["entity"] == role and e["type"] == "host.done"]
    order = [("release", role, seq), ("end_tree", role, seq+1), ("recap", role, seq+1)]
    return dict(ordered=t.action_log[-3:] == order, eof=eof, process_alive=t.host.alive(role),
                closed=pipe.poll() == 0 and not proc.turn, release=proc.leaving is True,
                success=len(events) == 1 and events[0]["data"].get("do") == "release"
                and events[0]["data"].get("result") == "released", sent=bool(codex_life._life(proc)["recap"]))


def qualify(t, role, data, src):
    p.require(t.args.case == "F12" and role in t.handoffs, "unexpected host.error")
    saved = t.handoffs[role]
    seq, state = saved["result"], t.hub.state
    services = [v for v in t.services if v.get("recap_of") == seq and v.get("role") == role]
    facts = dict(saved["facts"], sender=role, status=state["sessions"][role]["state"], origin=src,
                 action=data.get("do"), reason=data.get("error"), message=data.get("message"),
                 sequence=t.hub.journal.seq == seq+1 and set(data) == {"do", "message", "error"},
                 first=role not in t.shutdown_errors, previous_error=bool(t.meter.failure),
                 modeled=bool(services), spent=any(v.get("usage") for v in services))
    facts.update(released(t, role, seq))
    facts["different_task"] = any(j["session"] == role and (j["id"] != saved["task"] or j["state"] != "done")
                                  for j in state["delegations"].values())
    facts["unread"] = any(m["session"] == role and m["state"] != "delivered" for m in state["messages"].values())
    p.require(allowed(facts), "unqualified host.error: " + str([k for k, v in REQUIRED.items() if facts[k] != v]))
    prior = copy.deepcopy(state)
    prior["seq"] += 1
    due = prior["sessions"][role].pop("recap_due", None)
    p.require(not due or due["seq"] == seq)
    t.shutdown_errors[role] = dict(saved, facts=facts, seq=seq+2, release=seq+1)
    return prior
