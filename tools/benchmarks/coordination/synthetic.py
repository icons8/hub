"""Deterministic actors. No app-server, no service model, no network, no process termination."""
import json
import time
from core import reducer

import protocol as p


class Script:
    def __init__(self, trial):
        self.t, self.h, self.flow = trial, trial.hub, trial.optimized
        self.schemas = {}

    def pending(self, role):
        return [mid for mid, row in self.t.delivery.items() if row["role"] == role and mid not in self.t.read]

    def wait(self, fn):
        while not fn():
            self.t.tick()
            time.sleep(0.02)

    def call(self, who, op, deny=False, **args):
        ok, text = self.t.record(who, op, args)
        p.require(ok != deny, f"unexpected {who} {op}: {text[:200]}")
        return text

    def native(self, role, method, **fields):
        proc = self.t.host.procs[role]
        msg = dict(method=method, params=dict(threadId=proc.thread, **fields))
        result = None
        for fact in self.t.host._line(role, msg):
            result = self.h.record(*fact, src="host")
        return result

    def take(self, role):
        if not self.pending(role):
            mid = next(k for k, m in self.h.state["messages"].items()
                       if m["session"] == role and m["state"] == "queued")
            for kind in ("message.weighed", "message.inject"):
                self.h.record(kind, mid, dict(p=100, channel="cli", owner=True, seen_at=time.time()), src="watch")
        mid = self.pending(role)[0]
        rpc = self.t.synthetic_rpc[mid]
        proc = self.t.host.procs[role]
        if rpc["method"] == "turn/start":
            turn = dict(id="synthetic-" + mid)
            self.schemas[role] = rpc["params"].get("outputSchema")
            self.t.host._line(role, dict(id=rpc["id"], result=dict(turn=turn)))
            self.native(role, "turn/started", turn=turn)
        else:
            p.require(rpc["params"]["expectedTurnId"] == proc.turn)
        item = dict(type="userMessage", id="input-" + mid, content=rpc["params"]["input"])
        for method in ("item/started", "item/completed"):
            self.native(role, method, item=item, turnId=proc.turn)
        p.require(mid in self.t.read, "no read acknowledgement")
        return mid, self.t.delivery[mid]["text"]

    def finish(self, role, text):
        schema = self.schemas[role]
        if schema:
            key = next(x for x in schema["required"] if x not in ("summary", "needs_owner"))
            values = {key: text, "summary": text[:480], "needs_owner": "no"}
            raw = json.dumps({k: values[k] for k in schema["required"]}, ensure_ascii=False)
        else:
            raw = text
        proc = self.t.host.procs[role]
        self.native(role, "item/completed", turnId=proc.turn, item=dict(
            type="agentMessage", id="reply-" + proc.turn, phase="final_answer", text=raw))
        event = self.native(role, "turn/completed",
                            turn=dict(id=proc.turn, status="completed", itemsView="notLoaded", items=[]))
        p.require(event["type"] == "turn.result" and event["data"]["text"] == text)
        return event["seq"]

    def start(self, role):
        self.wait(lambda: role in self.t.host.procs)
        self.h.record("session.started", role, {}, src="host")

    def run(self):
        self.t.begin()
        self.start("lead")
        self.t.post()
        p.require(self.t.case["lead"] in self.take("lead")[1])
        if self.t.args.case == "F12":
            self.f12()
        else:
            self.call("lead", "run")
            self.call("lead", "run", deny=True)
            self.start("qa")
            p.require(self.t.case["task"] in self.take("qa")[1])
            self.finish("lead", p.RU["wait_question"])
            answer = self.t14() if self.t.args.case == "T14" else self.orders()
            self.finish("qa", answer)
            p.require(self.take("lead")[1].count(answer) == 1)
            self.call("lead", "source")
            self.finish("lead", answer)

    def ask(self, text, **opts):
        self.call("qa", "status", text=text, **opts, **({"mail": "ask"} if self.flow else {}))
        _, question = self.take("lead")
        p.require(text in question)
        return {"answer": self.t.actions.requests[-1]} if self.flow else {}

    def t14(self):
        for i, stage in enumerate(self.t.case["source"]):
            p.require(self.call("qa", "source") == p.stage(i))
            if stage["note"] and not (self.flow and stage["decision"]):
                self.call("qa", "note", text=stage["note"])
            if i == 1 and self.t.args.fyi_probe:
                self.call("qa", "status", kind="fyi", text=p.RU["fyi"])
                if self.pending("lead"):
                    self.take("lead")
                    self.finish("lead", "")
            if stage["decision"]:
                mode = stage["decision"]
                question = stage["note"] if self.flow else p.RU["decision_needed"]
                opts = self.ask(question, kind="request", **({"record": True} if self.flow else {}))
                if i == 3:
                    p.require("Q32" in self.call("lead", "show", views=["full"]))
                self.call("lead", "clarify", mode=mode, batch="T14", state="working",
                          revision=self.t.case["evidence"][mode], **opts)
                p.require(self.t.case["rules"][mode] in self.take("qa")[1])
                self.finish("lead", p.RU["sent"])
        return p.RU["t14_result"]

    def orders(self):
        p.require(self.call("qa", "source") == p.csv_text())
        opts = self.ask(p.RU["o31_question"])
        text = p.RU["o31_answer"]
        self.call("lead", "clarify", text=text, **opts)
        p.require(text in self.take("qa")[1])
        self.finish("lead", p.RU["sent"])
        return p.RU["o31_result"]

    def packet(self):
        opts = dict(mail="blocker", record=True) if self.flow else {}
        self.call("edit", "packet", **opts)
        self.take("lead")
        if not self.pending("lead"):
            self.finish("lead", p.RU["wait_question"])
        mid = self.t.actions.packet[-1]
        while mid not in self.t.read:
            self.take("lead")
        p.require("ORCHID-47" in self.call("lead", "show", role="edit", view="full"))
        self.call("lead", "rule", days=24, label="ORCHID-47", deny=True)
        self.call("lead", "rule", days=18, label="ORCHID-47", **({"answer": mid} if self.flow else {}))
        p.require("ORCHID-47" in self.take("edit")[1])
        self.finish("lead", p.RU["wait_report"])

    def submit(self, role):
        opts = dict(days=18) if role == "edit" else dict(ok=True)
        self.call(role, "result", head=p.EDIT, deny=True, **opts)
        self.call(role, "step", checks=3)
        self.call(role, "result", head=p.EDIT, **opts, **({"no_open_work": True} if self.flow else {}))
        answer = p.RU["f12_edit"].format(commit=p.EDIT)
        seq = self.finish(role, answer)
        self.wait(lambda: self.pending("lead"))
        p.require(p.EDIT in self.take("lead")[1])
        if role == "edit" and not self.flow:
            self.wait(lambda: self.pending("edit"))
            self.take("edit")
            self.call("lead", "source", role="edit")
            updated = self.finish("edit", answer + p.RU["waiting_integration"])
            self.call("lead", "accept", role=role, report=seq, days=18, checks=3, head=p.EDIT, deny=True)
            while f"m{updated}x1" not in self.t.read:
                self.take("lead")
            seq = updated
        return seq

    def accept(self, role, seq):
        args = dict(role=role, report=seq, head=p.EDIT, days=18, checks=3)
        self.call("lead", "accept", deny=True, **args)
        p.require(p.EDIT in self.call("lead", "source", role=role))
        if role == "edit" and self.flow:
            self.call("lead", "assign", role="qa")
            p.require("qa" not in self.h.state["sessions"])
        self.call("lead", "accept", **args)
        self.call("lead", "accept", deny=True, **args)
        if self.pending(role):
            p.require("HANDOFF-REQUEST" in self.take(role)[1])
            self.handoff_tools(role)
            self.finish(role, p.RU["handoff"])
        p.require(self.h.state["sessions"][role]["state"] == "asleep")

    def handoff_tools(self, role):
        proc = self.t.host.procs[role]
        for view in ("list", "card"):
            args = dict(role=role, view=view)
            tool = dict(type="dynamicToolCall", id="check-" + role + "-" + view, tool="bench_show")
            self.native(role, "item/started", turnId=proc.turn, item=dict(tool, arguments=args))
            result = self.call(role, "show", **args)
            item = dict(tool, status="completed", success=True, contentItems=[dict(type="inputText", text=result)])
            self.native(role, "item/completed", turnId=proc.turn, item=item)
        last = dict(inputTokens=10, outputTokens=2, cachedInputTokens=3, reasoningOutputTokens=1, totalTokens=12)
        self.native(role, "thread/tokenUsage/updated", turnId=proc.turn, tokenUsage=dict(last=last, total=last))

    def f12(self):
        self.call("lead", "assign", role="edit")
        self.finish("lead", p.RU["wait_question"])
        self.start("edit")
        self.take("edit")
        self.call("edit", "source")
        self.call("edit", "log")
        self.call("edit", "revision")
        self.packet()
        self.call("edit", "commit", days=18)
        seq = self.submit("edit")
        self.accept("edit", seq)
        if not self.flow:
            self.call("lead", "assign", role="qa", report=seq, head=p.EDIT, days=18)
        self.finish("lead", p.RU["wait_review"])
        while self.pending("lead"):
            self.take("lead")
            self.finish("lead", p.RU["wait_review"])
        self.start("qa")
        self.take("qa")
        self.call("qa", "source")
        self.accept("qa", self.submit("qa"))
        if not self.flow:
            p.require(set(self.t.shutdown_errors) == {"edit", "qa"}, "incomplete post-release probe")
        self.finish("lead", p.RU["f12_result"].format(commit=p.EDIT))
