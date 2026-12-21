"""Opt-in Codex app-server transport. One isolated thread per role or service invocation."""
import json
import os
import shlex
import subprocess
import sys
import time

import protocol as p
import workspace as ws


def cmd_flags(role, store):
    from hosts import codex_rules, codex_set
    words = [sys.executable, "-I", "-B", str(p.HERE / "guard.py"), role]
    if os.name == "nt":
        command, reason = codex_rules._line(words)
        p.require(command and not reason, "choose paths usable by the Codex hook")
    else:
        command = shlex.join(words)
    hook = 'hooks.PreToolUse=[{matcher=".*",hooks=[{type="command",command=' + json.dumps(command) + '}]}]'
    service = role in ("watch", "recap")
    flags = codex_set.args()
    flags += codex_set.core_model_args() if service else codex_set.compact_args(400000 if role == "lead" else 800000)
    settings = [hook, 'web_search="disabled"', "features.shell_tool=false", "features.image_generation=false",
                "mcp_servers={}", "log_dir=" + json.dumps(str(store)), "sqlite_home=" + json.dumps(str(store)),
                "model_context_window=" + ("272000" if service else "872000")]
    return command, [*flags, *(arg for cfg in settings for arg in ("-c", cfg))]


def limits(data, full):
    p.require(not data.get("rateLimitReachedType") and data.get("ordinaryUsageAllowed") is not False)
    if full:
        p.require(data.get("ordinaryUsageAllowed") is True, "ordinary subscription access not confirmed")
        data = (data.get("rateLimitsByLimitId") or {}).get("codex") or data["rateLimits"]
    p.require(data.get("limitId") in (None, "codex") and not data.get("rateLimitReachedType"))
    if full or "credits" in data:
        credits = data.get("credits") or {}
        p.require(credits.get("hasCredits") is False and credits.get("unlimited") is False, "credit status")
    return check_windows(data, full)


def check_windows(data, full):
    windows = [v for v in [data.get("primary"), data.get("secondary")] if v]
    if full:
        p.require(any(w["windowDurationMins"] == 10080 for w in windows), "missing weekly window")
    p.require(windows and all(0 <= w["usedPercent"] < 99 and w["resetsAt"] > time.time() for w in windows),
              "insufficient or unconfirmed quota")
    return min(w["resetsAt"] for w in windows)


def confirm_thread(reply, effort):
    p.require(reply.get("model") == p.MODEL and reply.get("reasoningEffort") == effort, "model or effort mismatch")
    p.require(reply.get("serviceTier") is None and not reply.get("instructionSources"))
    p.require(reply["thread"]["ephemeral"] is True)
    return reply["thread"]["id"]


class Pipe:
    """File interface for CodexProcess. Intercept the in-memory history request for ephemeral threads."""
    def __init__(self, transport, role, stream, cwd):
        args = transport.t.args
        p.require(args.paid and args.accept_charges)
        self.transport, self.meter, self.role, self.stream = transport, transport.t.meter, role, stream
        self.service = role in ("watch", "recap")
        self.cwd, self.history = str(cwd), []
        self.effort = "low" if self.service else "xhigh"
        self.tid, self.thread, self.post = None, None, None
        self.stdin = self
        self.process = None
        self.expires = float("inf")
        self.guard, flags = cmd_flags(role, args.out / "store")
        env = dict(os.environ, CODEX_HOME=str(args.codex_home), HUB_SESSION=role, HUB_ON_CODEX="1")
        if self.service:
            env["HUB_CORE_MODEL"] = "1"
        transport.pipes.append(self)
        self.launch(args.codex_bin, env, flags)
        self.pid = self.process.pid
        self.stdout = self.lines()

    def launch(self, binary, env, flags):
        for attempt in range(2):
            self.process = subprocess.Popen([str(binary), "app-server", *flags], env=env, cwd=self.cwd,
                                            creationflags=ws.HIDDEN, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                            stderr=subprocess.DEVNULL, text=True, encoding="utf-8", bufsize=1)
            hello = self.rpc(-1, "initialize", clientInfo={"name": "agents-hub", "version": "exp"},
                             capabilities={"experimentalApi": True})
            self.transport.version = hello["userAgent"].split(" ")[0].split("/")[-1]
            self.write(json.dumps(dict(method="initialized")))
            reply = self.rpc(-2, "hooks/list", cwds=[self.cwd])
            hook, = [h for data in reply["data"] for h in data["hooks"]]
            p.require(hook.get("source") == "sessionFlags" and hook["command"] == self.guard, "foreign hook")
            if hook["trustStatus"] == "trusted":
                account = self.rpc(-3, "account/read", refreshToken=False)
                p.require((account.get("account") or {}).get("type") == "chatgpt")
                self.expires = limits(self.rpc(-4, "account/rateLimits/read"), True)
                return
            self.close()
            p.require(self.wait() == 0 and not attempt, "guard was not trusted")
            flags += ["-c", "hooks.state={" + json.dumps(hook["key"]) + "={trusted_hash="
                      + json.dumps(hook["currentHash"]) + "}}"]
        raise ValueError("untrusted guard")

    def rpc(self, rid, method, **params):
        self.write(json.dumps(dict(id=rid, method=method, params=params)))
        for line in self.process.stdout:
            message = json.loads(line)
            if message.get("id") == rid and not message.get("method"):
                p.require("result" in message, method + " refused")
                return message["result"]
        raise EOFError(method)

    def write(self, line):
        m = json.loads(line)
        method, a = m.get("method"), m.get("params", {})
        p.require(not self.meter.failure and time.time() < self.expires, "transport stopped")
        p.require(method in (None, "initialize", "initialized", "hooks/list", "account/read",
                             "account/rateLimits/read", "thread/start", "turn/start", "turn/steer", "thread/turns/list"))
        if method == "thread/start":
            p.require(self.tid is None and a["ephemeral"] and a["experimentalRawEvents"])
            p.require(a["sandbox"] == "read-only" and a["approvalPolicy"] == "never")
            self.tid = m["id"]
        if method in ("turn/start", "thread/start"):
            p.require(a["model"] == p.MODEL and (a.get("effort") or a["config"]["model_reasoning_effort"]) == self.effort)
        if method in ("turn/start", "turn/steer", "thread/turns/list"):
            p.require(a["threadId"] and a["threadId"] == self.thread)
        if method == "thread/turns/list":
            p.require(self.history and self.post)
            self.transport.recap_of[self.role] = self.transport.h.journal.seq
            self.post(dict(id=m["id"], result=dict(data=list(reversed(self.history))[:a["limit"]], nextCursor=None)))
        else:
            self.process.stdin.write(line.rstrip("\n") + "\n")
            self.flush()

    def record(self, method, a):
        if method == "turn/started":
            self.history.append(dict(id=a["turn"]["id"], items=[]))
        if method == "item/completed":
            p.require(a["turnId"] == self.history[-1]["id"])
            self.history[-1]["items"].append(a["item"])
        if method == "turn/completed":
            p.require(a["turn"]["status"] == "completed")
        if method == "rawResponse/completed":
            self.meter.raw(a["responseId"], self.stream, a["turnId"], a["usage"])
        if method == "thread/tokenUsage/updated":
            u = a["tokenUsage"]
            self.meter.last(self.stream, a["turnId"], u["last"], u["total"], u["modelContextWindow"])
            if self.service and hasattr(self, "provider"):
                self.provider.add(a, self.thread, a["turnId"])

    def observe(self, m):
        method, a = m.get("method"), m.get("params") or {}
        p.require(not m.get("error") and method not in ("model/rerouted", "error"), "RPC error")
        if self.tid is not None and m.get("id") == self.tid and not method:
            self.thread = confirm_thread(m["result"], self.effort)
        if method == "thread/settings/updated":
            p.require(a["threadSettings"]["model"] == p.MODEL)
        if method == "account/rateLimits/updated":
            self.expires = min(self.expires, limits(a["rateLimits"], False))
        if method and "id" in m:
            p.require(method == "item/tool/call" and not self.service, "unsupported server request")
        if method in ("turn/started", "turn/completed", "item/completed",
                      "rawResponse/completed", "thread/tokenUsage/updated"):
            p.require(self.thread and a["threadId"] == self.thread)
            self.record(method, a)

    def lines(self):
        try:
            for line in self.process.stdout:
                message = json.loads(line)
                self.observe(message)
                if not str(message.get("method")).startswith("rawResponseItem"):
                    yield line
        except Exception as e:
            self.meter.failure = type(e).__name__
            self.close()
            raise

    def poll(self):
        return self.process.poll()

    def flush(self):
        self.process.stdin.flush()

    def close(self):
        if self.process and not self.process.stdin.closed:
            self.process.stdin.close()

    def wait(self):
        return self.process.wait()
