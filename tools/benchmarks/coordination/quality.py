"""Structural gates. A human must still read the actual report and every displayed summary."""
import json
import re
from collections import Counter

from core import journal, reducer, taskrec
import protocol as p


def events(t, kind, role=None):
    return [e for e in t.events if e["type"] == kind and (role is None or e["entity"] == role)]


def delivery(t):
    reads, carriers = {}, {}
    for e in events(t, "turn.started"):
        d = e["data"]
        primary = d.get("marker")
        for mid in [primary, *d.get("also", [])]:
            if mid:
                p.require(mid not in reads and t.hub.state["messages"][mid]["session"] == e["entity"])
                reads[mid] = e["seq"]
                carriers[mid] = primary
    p.require(reads == t.read)
    passive(t, reads, carriers)
    for k, row in t.delivery.items():
        p.require(k in reads and row["at"] < reads[k])
        p.require(t.hub.state["messages"][k]["session"] == row["role"])
    return carriers


def passive(t, reads, carriers):
    expected = [k for k, v in t.hub.state["messages"].items() if v["state"] == "delivered"]
    for mid in set(expected) - reads.keys():
        msg = t.hub.state["messages"][mid]
        p.require(msg.get("fyi") and mid not in t.delivery, "unread direct message")
        # A passive FYI rides inside another input. There is no separate turn.started marker.
        carrier, = [k for k, row in t.delivery.items() if row["role"] == msg["session"]
                    and mid in row["text"] and row["text"].count(msg["text"]) == 1]
        p.require(carrier in reads and reads[carrier] > int(mid[1:]))
        carriers[mid] = carrier
    p.exactly_once(expected, list(carriers))


def requests(t, role, count, carriers):
    a = t.actions
    p.require(len(a.requests) == len(a.answers) == count)
    for question, answer in zip(a.requests, a.answers):
        sent, replied = int(question[1:]), int(answer[1:])
        p.require(sent < t.read[question] < replied < t.read[answer])
        entry = t.delivery[carriers[answer]]
        p.require(entry["method"] == "turn/steer" and entry["role"] == role)
        p.require(t.read[answer] < min(e["seq"] for e in events(t, "turn.result", role)))


def revisions(t):
    rows = []
    for r in t.operations:
        if not r["ok"] or r["role"] != "qa":
            continue
        if r["op"] == "note" or r["op"] == "status" and r["args"].get("record"):
            rows.extend((tag, r["args"]["text"]) for tag in re.findall("Q3[123]", r["args"]["text"]))
    return rows


def t14(t, carriers):
    a = t.actions
    rows = revisions(t)
    p.t14(a.decisions, [tag for tag, _ in rows])
    p.require(len(a.stages) == 4)
    card = taskrec.read(t.hub.state_dir, t.hub.state, t.task("qa")["id"])
    q32 = " ".join(rows[1][1].split())
    p.require(" ".join(card.split()).count(q32) == 1, "lost or repeated Q32")
    automatic = " ".join(t.delivery[carriers[a.requests[1]]]["text"].split()).count(q32) == 1
    print("Q32 in record: yes, in closing question input:", automatic)
    if not t.args.paid and not t.args.fyi_probe:
        p.require(automatic == t.optimized, "changed Q32 delivery, inspect inputs")
    if t.args.fyi_probe:
        fyi, = [e for e in events(t, "message.received") if e["data"].get("fyi")]
        mid = "m" + str(fyi["seq"])
        p.require(mid in carriers)
        print("FYI delivered:", mid in carriers, "separate input:", mid in t.delivery)
        if not t.flags.get("fyi_delivery"):
            p.require(mid not in t.delivery, "unexpected standalone FYI")


def small(t, carriers):
    requests(t, "qa", 2 if t.args.case == "T14" else 1, carriers)
    report, = events(t, "turn.result", "qa")
    seq = report["seq"]
    mid = f"m{seq}x1"
    got = t.read[mid]
    text = report["data"]["text"].strip()
    p.require(text and t.delivery[carriers[mid]]["text"].count(text) == 1, "report missing or duplicated")
    final, = [e for e in events(t, "turn.result", "lead") if e["seq"] > got]
    reads = [r for r in t.operations if r["op"] == "source" and r["ok"]]
    p.require(any(r["role"] == "lead" and got <= r["at"] < final["seq"] for r in reads), "missing recheck")
    if t.args.case == "T14":
        t14(t, carriers)
    else:
        p.require(any(r["role"] == "qa" and r["at"] < int(t.actions.requests[0][1:]) for r in reads))
        p.require(all(p.orders(r["answer"]) == ("O31", ["A01", "C03"], 840) for r in reads))


def reports(t, carriers):
    for role in ("edit", "qa"):
        for event in events(t, "turn.result", role):
            seq = event["seq"]
            if seq > t.actions.approved[role]:
                continue
            text = event["data"]["text"].strip()
            mid = f"m{seq}x1"
            p.require(t.delivery[carriers[mid]]["text"].count(text) == 1, "missing or repeated report")
            p.require(p.EDIT in text)


def f12(t, carriers):
    a = t.actions
    requests(t, "edit", 1, carriers)
    p.require(len(a.packet) == 3 and all(mid in t.read for mid in a.packet))
    p.require(set(a.approved) == a.steps == a.results == {"edit", "qa"} and a.qa_input)
    a.git_ok("qa")
    reports(t, carriers)
    for role, seq in a.approved.items():
        p.require(t.task(role)["replied_seq"] == seq and t.task(role)["state"] == "done")
        p.require(t.hub.state["sessions"][role]["state"] == "asleep")
        p.require(t.read[f"m{seq}x1"] <= a.checked[role][1])
    first, last = sorted(e["seq"] for e in events(t, "delegation.done"))
    qa, = events(t, "task.flow_requested" if t.optimized else "task.run_requested", "qa")
    p.require((qa["seq"] < first) == t.optimized, "QA dependency order")
    p.require(first < events(t, "session.started", "qa")[0]["seq"] < last)
    final, = [e for e in events(t, "turn.result", "lead") if e["seq"] > last]
    p.require(final["data"].get("text"))
    for role, record in t.shutdown_errors.items():
        p.require(not any(e["seq"] > record["result"] for e in events(t, "session.recap", role)))
        p.require(not any(s.get("recap_of") == record["result"] and s.get("role") == role for s in t.services))
        p.require(any(e["seq"] == record["seq"] for e in events(t, "host.error", role)))


def reconcile(t):
    t.meter.verify()
    actual, expected = Counter(), Counter()
    for e in events(t, "turn.result") + events(t, "codex.spent"):
        role = e["entity"].removeprefix("codex:")
        actual[role, "input"] += e["data"].get("tokens_in", 0)
        actual[role, "output"] += e["data"].get("tokens_out", 0)
    for row in t.meter.rows():
        expected[row["role"], "input"] += row["cached"] + row["fresh"]
        expected[row["role"], "output"] += row["output"]
    p.require(actual == expected, "journal spending mismatch")


def verify(t):
    p.require(t.launches.keys() == t.tools.keys())
    log = journal.read(str(t.args.out / "state/journal.jsonl"))
    p.require(reducer.replay(log) == t.hub.state, "journal replay differs")
    receipts = delivery(t)
    p.require(len(events(t, "delegation.created")) == len(t.tools) - 1)
    if t.args.case == "F12":
        f12(t, receipts)
    else:
        small(t, receipts)
    if t.args.paid:
        reconcile(t)
    p.require(not any(m["state"] in ("typing", "queued") for m in t.hub.state["messages"].values()),
              "unconsumed delivery")
