"""Run one workload against the selected checkout. No installed daemon or real session."""
import io
import json
import os
import threading
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

import protocol as p
import lifecycle
import workspace as ws
from core import daemon, executors, reducer, taskrec
from hosts import codex, codex_rules, streamjson

OWNER = dict(channel="cli", owner=True)
ABOUT = p.RU["about"]


class Local(daemon.Hub):
    def machine_hubs(self):
        return {"space": None, "owner": None, "others": []}

    def wait_codex_login(self, action):
        # The bench creates its own transport. Never look up or prepare a Hub account.
        return False

    def execute(self, action):
        op = action["do"]
        self.host.trial.action_log.append((op, action.get("session"), self.journal.seq))
        if op == "end_tree":
            p.require(self.state["sessions"][action["session"]]["state"] == "asleep")
            return
        p.require(op in ("spawn", "type", "task_note", "recap", "profile_check", "release"),
                  "unexpected Hub action: " + op)
        if op == "spawn":
            p.require(action["engine"] == "codex")
        if not self.host.trial.args.paid and op in ("profile_check", "recap") and (
                op != "recap" or self.host.alive(action["session"])):
            return
        return super().execute(action)

    def record(self, *args, **kwargs):
        trial, expected = self.host.trial, None
        role = args[1] if len(args) > 1 else kwargs.get("entity")
        data = args[2] if len(args) > 2 else kwargs.get("data") or {}
        src = kwargs.get("src", "core")
        if args[0] == "turn.result" and self.state["sessions"][role].get("closing") == "handoff":
            trial.handoffs[role] = lifecycle.handoff(trial, role, data, src)
        if args[0] == "host.error":
            expected = lifecycle.qualify(trial, role, data, src)
        ev = super().record(*args, **kwargs)
        if expected is not None:
            p.require(self.state == expected, "side effects after release")
        trial.observe(ev)
        return ev


class StandHost(codex.CodexHost):
    def __init__(self, trial):
        self.trial = trial
        # Bypass CodexHost's account setup. All dispatch, formatting and consumption use its real methods.
        streamjson.StreamHost.__init__(self, str(trial.args.out / "state"))
        self.home = str(trial.args.out / "state/codex-home")
        self.codex = [str(trial.args.codex_bin or "disabled")]
        self.all_sessions = self._fresh = True
        self.compact_limit, self.compact_for = 800000, {}
        if trial.optimized:
            self.model_recap = "pair"
        elif hasattr(getattr(daemon, "notices", None), "opt_in"):
            self.model_recap = "off"

    def spawn(self, name, session_id, cwd=None, executor_of=None, agents=(), **kw):
        t = self.trial
        p.require(name in t.tools and name not in self.procs and not kw.get("resume"))
        p.require(Path(cwd).samefile(t.folder(name)) and not kw.get("account"))
        intro = self.instructions(name, session_id, None, executor_of=executor_of, agents=agents, cwd=cwd,
                                  lang="ru", minihub=kw.get("minihub"), bus=kw.get("bus"))
        prompt = intro + "\n\n" + t.case["common"]
        params = dict(cwd=cwd, developerInstructions=prompt, model=p.MODEL, ephemeral=True, dynamicTools=t.tools[name],
                      config=dict(model_reasoning_effort="xhigh", web_search="disabled", mcp_servers={}),
                      experimentalRawEvents=True, environments=[], allowProviderModelFallback=False)
        params = codex_rules.thread(params, state_dir=self.state_dir, name=name, cwd=cwd, mode="dontAsk")
        p.require(params["sandbox"] == "read-only" and params["approvalPolicy"] == "never")
        record = dict(instructions_sha256=p.digest(prompt), tools_sha256=p.tool_hash(t.tools[name]))
        t.launches[name] = dict(record, historical=record == p.expected(t.args.side, t.args.case, name))
        pipe = (t.transport.pipe(name, cwd) if t.args.paid else
                SimpleNamespace(stdin=io.StringIO(), poll=lambda: None, pid=None))
        proc = codex.CodexProcess(pipe, session_id, False)
        proc.host, proc.state_dir, proc.home, proc.sources, proc.account = self, self.state_dir, self.home, (), None
        proc.model = proc.selected = p.MODEL
        proc.effort, proc.allowed_models, proc.start_params = "xhigh", None, params
        self.procs[name] = proc
        if t.args.paid:
            pipe.post = lambda obj: self._put_inbox(name, obj)
            threading.Thread(target=self.reader(name, pipe), daemon=True).start()
            proc.call("thread/start", params)
        else:
            proc.thread, proc.session_info = "synthetic-" + name, dict(model=p.MODEL)
        return "spawned"

    def type(self, name, text, message=None, **kw):
        t = self.trial
        p.require(message and message not in t.delivery, "duplicate input")
        proc = self.procs[name]
        buf = proc.popen.stdin
        offset = None if t.args.paid else buf.tell()
        result = super().type(name, text, message=message, **kw)
        t.delivery[message] = dict(role=name, text=text, at=t.hub.journal.seq,
                                   method="turn/steer" if proc.turn else "turn/start")
        if offset is not None:
            rpc, = map(json.loads, buf.getvalue()[offset:].splitlines())
            t.synthetic_rpc[message] = rpc
            p.require(t.delivery[message]["method"] == rpc["method"])
        return result

    def stamped(self):
        if self.trial.batch:
            return time.time(), []
        return super().stamped()

    def _line(self, name, msg):
        if msg.get("method") == "item/tool/call" and "id" in msg:
            self.trial.pending.append((name, msg["id"], msg["params"]))
            return []
        return [fact for fact in super()._line(name, msg) if fact[0] != "account.limits"]

    def release(self, name, now=False, **kw):
        proc = self.procs[name]
        p.require(not now and name in ("edit", "qa") and not proc.turn)
        proc.leaving = True
        proc.popen.stdin.close()
        if self.trial.args.paid:
            p.require(proc.popen.wait() == 0)
        else:
            proc.popen.poll = lambda: 0
        return "released"


class Trial:
    def __init__(self, args):
        self.args = args
        self.case = p.case(args.case)
        self.optimized = args.side == "optimized"
        self.tools = p.schemas(args.case, args.side)
        self.protocol = self.case["protocol"]
        self.work = args.out / "work"
        self.meter = p.Meter(self.protocol["response_budget"])
        self.host = StandHost(self)
        self.hub = Local(str(args.out / "state"), self.host, registry_dir=str(self.work))
        self.launches, self.synthetic_rpc, self.delivery, self.read = {}, {}, {}, {}
        self.pending, self.events, self.operations = [], [], []
        self.action_log, self.handoffs, self.shutdown_errors, self.services = [], {}, {}, []
        self.batch = False
        self.since = time.monotonic()
        from actions import Actions
        self.actions = Actions(self)

    def folder(self, role):
        if role == "lead" or self.args.case != "F12":
            return self.work
        path = Path(self.hub.state["sessions"][role]["cwd"]).resolve(strict=True)
        p.require(path != self.work and path.is_relative_to(self.work))
        return path

    def task(self, role):
        jobs = [d for d in self.hub.state["delegations"].values() if d["session"] == role]
        ws.need(len(jobs) == 1, p.RU["no_job"])
        return jobs[0]

    def observe(self, event):
        d, kind = event["data"], event["type"]
        self.events.append(event)
        if kind == "turn.started":
            for mid in [d.get("marker"), *d.get("also", [])]:
                if mid:
                    p.require(mid not in self.read, "message read twice")
                    self.read[mid] = event["seq"]
        if kind == "turn.result":
            p.require(not d.get("is_error"), "turn failed")
        if kind in ("task.run_failed", "codex.auth_lost"):
            raise RuntimeError(kind + ": " + str(d.get("reason") or d.get("error"))[:240])

    def begin(self):
        h = self.hub
        self.flags = h.started_data()
        for key in ("coord_guard", "task_flow", "coord_finish", "pair_guard"):
            p.require((self.flags.get(key) == 1) == self.optimized, "wrong protocol: " + key)
        if self.optimized:
            p.require(self.flags.get("model_recap") == 3, "pair mode is unavailable")
        h.record("core.started", data=self.flags)
        h.codex_mark()
        h.engines_mark()
        h.record("owner.settings", data=dict(compact_min=800000, compact_main_min=400000,
                                             compact_after=120, parallel=10, budget_gate=False, until_limit=True))
        h.record("session.requested", "lead", dict(cwd=str(self.work), session_id=str(uuid.uuid4()),
                 mode="dontAsk", kind="work", role="agent", about=ABOUT[self.args.case], **OWNER))

    def post(self):
        lead = self.case["lead"]
        if self.args.case == "T14":
            lead = "\n".join(self.case["history"]) + "\n\n" + lead
        self.hub.record("message.received", None, dict(to="lead", text=lead, **OWNER), src="cli")

    def tick(self):
        h = self.hub
        p.require(time.monotonic() - self.since < self.protocol["deadline_s"], "scenario timeout")
        h.collect()
        h.fire_timers()
        h.run_delayed()
        if self.args.case == "F12":
            if h.state.get("runs") and (h.state["sessions"]["lead"]["state"] == "idle"
                                        or "edit" in h.state["sessions"]):
                h.run_tasks()
            h.check_merged()

    def record(self, role, op, args):
        row = dict(role=role, op=op, args=args, at=self.hub.journal.seq, ms=round(1000*(time.monotonic()-self.since)))
        self.operations.append(row)
        try:
            ok, text = True, self.actions.act(role, op, args)
        except ws.Denied as e:
            ok, text = False, str(e)
        row.update(ok=ok, answer=text, end=self.hub.journal.seq)
        return ok, text

    def save(self, success):
        data = dict(synthetic=not self.args.paid, side=self.args.side, case=self.args.case,
                    completed=success, reviewed=False, launches=self.launches, delivery=self.delivery,
                    post_release_errors=self.shutdown_errors, services=self.services,
                    read=self.read, operations=self.operations, flags=getattr(self, "flags", {}),
                    elapsed_ms=round(1000*(time.monotonic()-self.since)))
        if self.args.paid:
            transport = getattr(self, "transport", None)
            data.update(usage=self.meter.rows(), totals=self.meter.totals(), ticks=getattr(transport, "ticks", []),
                        cli=getattr(transport, "version", None))
        with (self.args.out / "trial.json").open("x", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)

    def run(self):
        success = False
        try:
            if self.args.paid:
                from transport import Transport
                self.transport = Transport(self)
                self.transport.run()
            else:
                from synthetic import Script
                import wirecheck
                wirecheck.run(self)
                Script(self).run()
            from quality import verify
            verify(self)
            success = True
        finally:
            self.save(success)
        matched = sum(x["historical"] for x in self.launches.values())
        print(f"{self.args.case} {self.args.side}: protocol complete, historical prompt and tools "
              f"{matched}/{len(self.tools)}. Human review still required.")
