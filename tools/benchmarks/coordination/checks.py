"""Network-free checks. Deliberately corrupt one input, observation or transition at a time."""
from collections import Counter

import protocol as p


def rejects(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError(f"unexpected success: {fn.__name__}")


def inputs():
    assert p.fixture_ids() == (p.MAIN, p.EDIT)
    assert p.samples()[4].startswith(p.RU["sample_prefix"])
    assert len(set(p.samples())) == 12
    assert [s["wait_s"] for s in p.case("T14")["source"]] == [0, 12, 24, 18]
    assert p.stage(1).splitlines()[:2] == ["A01 retry PASS", "B02 FAIL missing report"]
    assert p.stage(2) == p.RU["control_poll"]
    assert p.stage(3).startswith("C03 PASS\n")
    assert p.orders(p.csv_text()) == ("O31", ["A01", "C03"], 840)
    rejects(p.orders, p.csv_text().replace("O31,B02", "O32,B02"))
    rejects(p.orders, p.csv_text() + "O31,A01,paid,520\n")
    rejects(p.orders, p.csv_text().replace("cancelled", "paid"))
    assert p.digest(p.csv_text()) == "63c44ce3898128b8ca04ef029054c95d591105831c4bfa7b0c83748822a299a9"


def tools():
    for side in ("public", "optimized"):
        count = 0
        for label in p.CASES:
            specs = p.schemas(label, side)
            for role, schema in specs.items():
                assert p.tool_hash(schema) == p.expected(side, label, role)["tools_sha256"]
                count += 1
        assert count == 7
        qa = p.schemas("T14", side)["qa"]
        rejects(p.validate, qa, "bench_run", {})
        rejects(p.validate, qa, "bench_status", dict(kind="request", text="@file"))
        rejects(p.validate, qa, "bench_show", dict(views=["unknown"]))
        rejects(p.validate, qa, "bench_status", dict(kind="fyi", text="Q32", waiting="reply"))
        assert p.validate(qa, "bench_status", dict(kind="fyi", text="Q32")) == "status"
        edit = p.schemas("F12", side)["edit"]
        rejects(p.validate, edit, "bench_commit", dict(days=True))
        rejects(p.validate, edit, "bench_show", dict(role="qa", view="full"))
    rejects(p.validate, p.schemas("T14", "public")["qa"], "bench_status",
            dict(kind="request", text="Q31", mail="ask"))


def protocol():
    p.review(12, 12, 12, 16, 20)
    for args in [(12, 13, 12, 16, 20), (12, 12, None, 16, 20), (12, 12, 12, 21, 20)]:
        rejects(p.review, *args)
    decisions = [{"mode": "hold", "revision": "Q31", "batch": "T14", "state": "working"},
                 {"mode": "stop", "revision": "Q33", "batch": "T14", "state": "working"}]
    p.t14(decisions, ["Q31", "Q32", "Q33"])
    rejects(p.t14, decisions[:1], ["Q31", "Q32", "Q33"])
    rejects(p.t14, decisions, ["Q31", "Q33"])
    rejects(p.t14, decisions, ["Q31", "Q32", "Q32", "Q33"])
    rejects(p.t14, [decisions[0], dict(decisions[1], revision="Q32")], ["Q31", "Q32", "Q33"])
    p.exactly_once(["m1", "m2"], ["m2", "m1"])
    rejects(p.exactly_once, ["m1", "m2"], ["m1", "m1"])
    rejects(p.exactly_once, ["m1"], ["m1", "m1"])
    rejects(p.exactly_once, ["m1", "m1"], ["m1", "m1"])


def usage():
    one = dict(inputTokens=100, cachedInputTokens=60, outputTokens=10, reasoningOutputTokens=4, totalTokens=110)
    meter = p.Meter(4)
    meter.raw("first", "lead", "turn", one)
    meter.raw("first", "lead", "turn", one)
    rejects(meter.raw, "first", "qa", "turn", one)
    rejects(meter.raw, "second", "lead", "turn", dict(one, cachedInputTokens=101))
    rejects(meter.raw, "second", "lead", "turn", dict(one, reasoningOutputTokens=11))
    rejects(meter.verify)
    rejects(meter.last, "lead", "turn", one, one, 258400)
    meter.last("lead", "turn", one, one, 828400)
    meter.last("watch", "review", one, one, 258400)
    meter.raw("service", "watch", "review", one)
    meter.verify()
    assert meter.totals() == dict(responses=2, fresh=80, cached=120, output=20, reasoning=8, total=220,
                                  weight_millionths=37200)
    assert Counter(row["role"] for row in meter.rows()) == {"lead": 1, "watch": 1}
    rejects(p.Meter(1).raw, "first", "qa", "turn", one)
    meter.last("qa", "turn", one, one, 828400)
    rejects(meter.verify)


def shutdown():
    import lifecycle
    valid = dict(lifecycle.REQUIRED, role="qa", sender="qa", tools=2)
    assert lifecycle.allowed(valid)
    for key in valid:
        assert not lifecycle.allowed({**valid, key: "missing"})
        assert not lifecycle.allowed({k: v for k, v in valid.items() if k != key})
    for n in (True, 1, 0, -1):
        assert not lifecycle.allowed(dict(valid, tools=n))
    assert not lifecycle.allowed(dict(valid, role="lead", sender="lead"))


def transport():
    import io
    import json
    import time
    from types import SimpleNamespace
    from guard import permitted
    import rpc
    assert permitted("qa", "bench_source")
    assert not permitted("qa", "bench_commit")
    assert not permitted("watch", "bench_source")
    assert not permitted("edit", "shell")
    window = dict(windowDurationMins=10080, usedPercent=50, resetsAt=time.time()+3600)
    sample = dict(primary=window, credits=dict(hasCredits=False, unlimited=False))
    snapshot = dict(rateLimits=sample, ordinaryUsageAllowed=True)
    assert rpc.limits(snapshot, True) == window["resetsAt"]
    rejects(rpc.limits, dict(snapshot, ordinaryUsageAllowed=False), True)
    rejects(rpc.limits, dict(snapshot, rateLimits=dict(sample, credits={})), True)
    rejects(rpc.limits, dict(snapshot, rateLimits=dict(sample, primary=dict(window, usedPercent=99))), True)
    pipe = rpc.Pipe.__new__(rpc.Pipe)
    pipe.process = SimpleNamespace(stdin=io.StringIO())
    pipe.meter, pipe.expires, pipe.effort = p.Meter(4), window["resetsAt"], "xhigh"
    pipe.stream, pipe.service, pipe.history = "qa", False, []
    pipe.tid, pipe.thread = None, None
    params = dict(model=p.MODEL, ephemeral=True, approvalPolicy="never", sandbox="read-only",
                  experimentalRawEvents=True, config=dict(model_reasoning_effort="xhigh"))
    rejects(pipe.write, json.dumps(dict(method="thread/resume")))
    pipe.write(json.dumps(dict(id=1, method="thread/start", params=params)))
    reply = dict(model=p.MODEL, reasoningEffort="xhigh", thread=dict(id="local", ephemeral=True))
    rejects(rpc.confirm_thread, reply, "low")
    rejects(rpc.confirm_thread, dict(reply, instructionSources=["outside"]), "xhigh")
    pipe.observe(dict(id=1, result=reply))
    assert pipe.thread == "local"
    rejects(pipe.observe, dict(method="model/rerouted"))
    rejects(pipe.observe, dict(method="turn/started", params=dict(threadId="other", turn=dict(id="one"))))
    rejects(pipe.observe, dict(id=2, method="external/call"))
    pipe.observe(dict(method="turn/started", params=dict(threadId="local", turn=dict(id="one"))))
    meter_pair(pipe)


def meter_pair(pipe):
    one = dict(inputTokens=100, cachedInputTokens=60, outputTokens=10, reasoningOutputTokens=4, totalTokens=110)
    item = dict(threadId="local", turnId="one")
    raw = dict(method="rawResponse/completed", params=dict(item, responseId="r", usage=one))
    pipe.observe(raw)
    pipe.observe(raw)
    counts = dict(last=one, total=one, modelContextWindow=828400)
    pipe.observe(dict(method="thread/tokenUsage/updated", params=dict(item, tokenUsage=counts)))
    pipe.observe(dict(method="turn/completed", params=dict(item, turn=dict(status="completed", id="one"))))
    pipe.meter.verify()
    assert pipe.meter.totals()["total"] == 110


def run():
    inputs()
    tools()
    protocol()
    usage()
    shutdown()
    transport()
    print("Offline OK: T14 F12 O31, 14 tool sets, Git identities, guards, delivery and usage")
