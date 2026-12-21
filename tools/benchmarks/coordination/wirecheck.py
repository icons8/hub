"""Exercise the paid boundaries in memory when a checkout is supplied. No Codex process."""
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

from core import codexmodel
from driver import Trial
import protocol as p
import rpc
from transport import Transport


def constructor_failure(trial):
    # A failed Watcher constructor must survive finalization even before Trial.transport exists.
    failure = RuntimeError("synthetic initializer failure")
    buf = io.StringIO()
    fake = SimpleNamespace(args=SimpleNamespace(paid=True, accept_charges=True, case="T14", side="public"),
                           hub=trial.hub, since=trial.since, meter=p.Meter(72), launches={}, delivery={}, services=[],
                           read={}, operations=[], shutdown_errors={})
    fake.args.out = trial.args.out
    fake.save = lambda success: Trial.save(fake, success)
    with patch("transport.watch.Watcher", side_effect=failure), patch("pathlib.Path.open", return_value=buf):
        with patch.object(buf, "close", lambda: None):
            try:
                Trial.run(fake)
            except RuntimeError as err:
                p.require(err is failure)
            else:
                raise AssertionError("constructor failure lost")
    data = json.loads(buf.getvalue())
    p.require(not data["completed"] and data["cli"] is None and data["ticks"] == [])


def service(trial):
    pipe = rpc.Pipe.__new__(rpc.Pipe)
    pipe.stdin, pipe.process = pipe, SimpleNamespace(stdin=io.StringIO())
    pipe.role, pipe.stream, pipe.service = "watch", "watch.1", True
    pipe.cwd, pipe.recorded, pipe.history = str(trial.args.out), {}, []
    pipe.effort, pipe.expires, pipe.meter, pipe.thread, pipe.tid = "low", float("inf"), p.Meter(4), None, None
    wire = Transport.__new__(Transport)
    wire.t = SimpleNamespace(meter=pipe.meter, args=trial.args)
    pipe.process.stdout = frames()
    pipe.stdout = pipe.lines()
    with patch("transport.spool.put") as spool:
        result = wire.service(pipe, "watch", "fixture", "check", dict(type="object", properties={}))
        p.require(result == {"ok": True})
        charge = spool.call_args.args[3]
    pipe.meter.verify()
    p.require(charge["tokens_in"] + charge["tokens_out"] == 6214)
    p.require(pipe.recorded["usage"][0]["total"] == 6214)


def frames():
    # The observed public diagnostic had 6,187 input and 27 output tokens.
    # This synthetic frame uses only that split. No historical text or RPC identities.
    info = dict(thread=dict(id="demo", ephemeral=True), model=p.MODEL, reasoningEffort="low")
    yield json.dumps(dict(id=1, result=info))
    one = dict(inputTokens=6187, outputTokens=27, cachedInputTokens=0, reasoningOutputTokens=0, totalTokens=6214)
    def event(method, **params):
        return json.dumps(dict(method=method, params=dict(threadId="demo", turnId="one", **params)))
    yield event("turn/started", turn=dict(id="one"))
    yield event("rawResponse/completed", responseId="one", usage=one)
    yield event("thread/tokenUsage/updated", tokenUsage=dict(last=one, total=one, modelContextWindow=258400))
    yield event("item/completed", item=dict(type="agentMessage", text='{"ok":true}'))
    yield event("turn/completed", turn=dict(status="completed", id="one"))


def run(trial):
    p.require(not trial.args.paid)
    constructor_failure(trial)
    service(trial)
