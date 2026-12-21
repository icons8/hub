"""Voluntary, billable execution. Use the same Hub, CLI and operations as the synthetic path."""
import json
import sys
import threading
import time

from core import codexmodel, spool, usage
from hosts import codex_life
from modules.watch import watch

import protocol as p
from rpc import Pipe


class Transport:
    def __init__(self, trial):
        p.require(trial.args.paid and trial.args.accept_charges)
        self.t, self.h = trial, trial.hub
        self.ticks, self.pipes, self.deferred = [], [], []
        self.version = None
        self.services = 0
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.watcher = watch.Watcher(str(trial.args.out / "state"))
        self.calls = set()
        self.errors = []
        self.recap_of = {}

    def origin(self, by):
        # Preserve the diagnostic cost even if a failed recap itself never reached a model.
        frame = sys._getframe(1)
        while frame:
            scope, op = frame.f_locals, frame.f_code.co_name
            name = scope.get("name")
            if by == "recap" and op == "_recap":
                return dict(role=name, recap_of=self.recap_of.get(name))
            if by == "watch" and scope.get("self") is self.watcher and op in (
                    "decide", "inject", "owner_needed", "recaps", "promised"):
                steps = self.watcher.steps.get(name, [])
                return dict(role=name, check=op, event=steps[-1]["seq"] if steps else None)
            frame = frame.f_back
        return {}

    def pipe(self, role, cwd):
        p.require(role in self.t.tools and not self.stop.is_set())
        return Pipe(self, role, role, cwd)

    def ask(self, text, prompt, schema, state_dir=None, by=None, **kw):
        try:
            p.require(by in ("watch", "recap") and not self.t.meter.failure)
            with self.lock:
                self.services += 1
                stream = f"{by}.{self.services}"
                record = dict(by=by, **self.origin(by))
                self.t.services.append(record)
            pipe = Pipe(self, by, stream, self.t.args.out)
            pipe.recorded = record
            if hasattr(usage, "ProviderUsage"):
                pipe.provider = usage.ProviderUsage()
            try:
                return self.service(pipe, by, text, prompt, schema)
            finally:
                pipe.close()
                p.require(pipe.wait() == 0, "service exited abnormally")
        except Exception as e:
            self.t.meter.failure = type(e).__name__
            raise

    def service(self, pipe, by, text, prompt, schema):
        params = dict(cwd=pipe.cwd, model=p.MODEL, ephemeral=True, approvalPolicy="never", sandbox="read-only",
                      baseInstructions=prompt, environments=[], experimentalRawEvents=True,
                      allowProviderModelFallback=False, config=dict(model_reasoning_effort="low", mcp_servers={}))
        pipe.write(json.dumps(dict(id=1, method="thread/start", params=params)))
        answer = None
        for line in pipe.stdout:
            m = json.loads(line)
            method, a = m.get("method"), m.get("params", {})
            if m.get("id") == 1 and not method:
                turn = dict(threadId=pipe.thread, model=p.MODEL, effort="low", input=[dict(type="text", text=text)])
                if schema is not None:
                    turn["outputSchema"] = codexmodel.strict(schema)
                pipe.write(json.dumps(dict(id=2, method="turn/start", params=turn)))
            if method == "item/completed" and a["item"]["type"] == "agentMessage":
                answer = a["item"]["text"]
            if method == "turn/completed":
                self.spent(pipe, by)
                p.require(answer, "empty service response")
                return json.loads(answer) if schema is not None else answer
        raise EOFError("service")

    def spent(self, pipe, by):
        with self.t.meter.lock:
            rows = [r for s, _, r in self.t.meter.seen.values() if s == pipe.stream]
        p.require(rows, "missing service usage")
        data = dict(model=p.MODEL, tokens_in=sum(r["fresh"] + r["cached"] for r in rows),
                    tokens_out=sum(r["output"] for r in rows))
        pipe.recorded["usage"] = rows
        if hasattr(pipe, "provider"):
            data.update(pipe.provider.service())
        spool.put(str(self.t.args.out / "state/spool"), "codex.spent", f"codex:{by}", data, src="model")

    def watch_step(self):
        at = time.monotonic()
        self.watcher.step()
        self.ticks.append([at, time.monotonic()])

    def watch_loop(self):
        try:
            while not self.stop.wait(watch.EVERY):
                self.watch_step()
        except Exception as error:
            self.errors.append(type(error).__name__)

    def reply(self, role, rid, ok, text):
        result = dict(success=ok, contentItems=[dict(type="inputText", text=text)])
        self.t.host.procs[role].write(dict(id=rid, result=result))

    def issue(self, role, rid, req):
        proc = self.t.host.procs[role]
        p.require(req["threadId"] == proc.thread and req["turnId"] == proc.turn, "foreign or stale tool")
        key = (role, req["callId"])
        p.require(req["callId"] and key not in self.calls, "tool call repeated")
        self.calls.add(key)
        op, args = req["tool"].removeprefix("bench_"), req.get("arguments", {})
        p.require(req["tool"] == "bench_" + op)
        at = time.monotonic()
        ok, text = self.t.record(role, op, args)
        if ok and (op == "packet" or op == "status" and args.get("kind", "request") == "request"):
            self.deferred.append((role, rid, text, at, len(self.t.actions.requests)))
        elif ok and op == "source" and self.t.args.case == "T14" and role == "qa":
            self.deferred.append((role, rid, text, at + self.t.actions.stages[-1]["wait_s"], None))
        else:
            self.reply(role, rid, ok, text)

    def release(self):
        for row in self.deferred.copy():
            role, rid, text, when, index = row
            if index:
                answers = self.t.actions.answers
                p.require(time.monotonic() - when < self.t.protocol["status_timeout_s"], "decision timeout")
                if len(answers) < index or answers[index-1] not in self.t.read:
                    continue
            elif time.monotonic() < when:
                continue
            self.reply(role, rid, True, text)
            self.deferred.remove(row)

    def tick(self):
        p.require(not self.errors and not self.t.meter.failure, "service or transport failed")
        self.t.tick()
        self.release()
        while self.t.pending:
            self.issue(*self.t.pending.pop(0))
        time.sleep(0.06)

    def drained(self):
        s = self.h.state
        if self.t.pending or self.deferred or s.get("runs") or s.get("flow_checks"):
            return False
        if self.h.merged_done or (self.h.merged_worker and self.h.merged_worker.is_alive()):
            return False
        if any(m["state"] in ("typing", "queued") for m in s["messages"].values()):
            return False
        if any(v["state"] not in ("idle", "asleep") for v in s["sessions"].values()):
            return False
        return not codex_life._recaps(self.t.host) and not any(
            codex_life._life(proc)["recap"] for proc in self.t.host.procs.values())

    def work(self):
        self.t.post()
        last = None
        while True:
            self.tick()
            turns = [e for e in self.t.events if e["type"] == "turn.result"]
            if not turns or turns[-1]["entity"] != "lead":
                continue
            if self.t.args.case == "F12" and len(self.t.actions.approved) != 2:
                continue
            if not any(e["entity"] == "qa" for e in turns):
                continue
            if not last or last[0] != turns[-1]["seq"]:
                last = (turns[-1]["seq"], time.monotonic())
            if self.drained() and sum(start > last[1] for start, _ in self.ticks) >= self.t.protocol["watch_ticks_after_final"]:
                return

    def run(self):
        codexmodel.ask = self.ask
        observer = threading.Thread(target=self.watch_loop)
        try:
            self.t.begin()
            while self.h.state["sessions"]["lead"]["state"] != "idle":
                self.tick()
            self.watch_step()
            observer.start()
            self.work()
            self.stop.set()
            observer.join()
            for _ in range(6):
                self.tick()
                p.require(self.drained(), "unexpected post-final work")
                if self.watcher.state.get("seq") == self.h.journal.seq:
                    break
                self.watch_step()
            p.require(self.watcher.state.get("seq") == self.h.journal.seq, "incomplete Watch tail")
        finally:
            self.stop.set()
            for pipe in self.pipes:
                pipe.close()
            if observer.is_alive():
                observer.join()
            for thread in threading.enumerate():
                if thread.name.startswith("codex-recap-"):
                    thread.join()
            for pipe in self.pipes:
                pipe.close()
                if pipe.process and pipe.wait():
                    self.errors.append("app-server exit")
        p.require(not self.errors and not self.t.meter.failure, "incomplete transport")
