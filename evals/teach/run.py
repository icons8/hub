#!/usr/bin/env python3
"""Is "I will remember" true? The press on "Make it a direction" / "Make me a specialist" (core/teach.py) with a real claude.

  evals/teach/run.py [--story FILE] [--trials 5] [--model sonnet] [--effort medium] [--out DIR]

A run is a whole core of its own in a folder of its own (evals/run.py prepare: the claude login copied, no live hub touched). The
sessions under test are real claude, the hub's session is the fake one. The story (a JSON file, an invented matter): the
person gives words to one or more helpers in a folder, then presses the button through the page's own code
(modules/web/teachweb.py); the session writes down; then /clear - a clean context, as after days - and the question.
The answer is read by the facts of the story: each is a regular expression that must be in it (`not` - must not). What was
written (the backlog, the agent's file) is kept beside the verdict: read it, a fact may be there in other words."""
import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path[:0] = [REPO, os.path.dirname(HERE)]
WAIT = 600


def say(*words):
    print(*words, flush=True)


class Run:
    def __init__(self, story, folder, model, effort):
        import run as evals
        self.story, self.folder = story, folder
        self.work = os.path.join(folder, "work", story["folder"])
        evals.prepare({"id": story["id"], "events": [], "config": {"hub": {"enabled": True, "name": "hub"}, "model": model, "effort": effort,
                                                                   "timezone": "Europe/Paris", "language": story["language"], "admit": {"mode": "flag"}}},
                      REPO, folder)
        for path, text in story["files"].items():
            os.makedirs(os.path.dirname(os.path.join(self.work, path)), exist_ok=True)
            with open(os.path.join(self.work, path), "w", encoding="utf-8") as f:
                f.write(text)
        for cmd in (("init", "-q"), ("add", "."), ("-c", "user.name=x", "-c", "user.email=x@example.com", "commit", "-q", "-m", "first")):
            subprocess.run(["git", "-C", self.work, *cmd], check=True)
        self.hub = self._hub()

    def _hub(self):
        for name in [k for k in os.environ if k.startswith("HUB_") and k not in ("HUB_LANG", "HUB_GATEWAY_STUB", "HUB_GATEWAY_UPSTREAM")]:
            os.environ.pop(name)
        state = os.path.join(self.folder, "state")
        env = {"CLAUDE_CONFIG_DIR": os.path.join(self.folder, "claude-config"), "PATH": os.path.join(REPO, "bin") + os.pathsep + os.environ["PATH"],
               "HUB_CONFIG": os.path.join(self.folder, "hub.json"), "HUB_CONFIG_DIR": os.path.join(self.folder, "config"), "HUB_STATE_DIR": state}
        os.makedirs(env["HUB_CONFIG_DIR"], exist_ok=True)
        os.environ.update({k: v for k, v in env.items() if k != "PATH"})   # the core looks for a conversation by it too
        from common import machine_memory
        from core.daemon import Hub
        from hosts.streamjson import StreamHost
        fake, folder = [sys.executable, os.path.join(REPO, "tests", "fakes", "fake_claude_stream.py")], self.folder
        real = [os.environ.get("EVAL_CLAUDE") or shutil.which("claude")]

        class Host(StreamHost):
            def command(self, name, *a, **kw):
                cmd = super().command(name, *a, **kw)
                if name == "hub":
                    return cmd
                at = cmd.index("--settings") + 1
                with open(cmd[at], encoding="utf-8") as f:
                    settings = json.load(f)
                settings["claudeMdExcludes"] = machine_memory(os.path.expanduser("~"), folder, kw.get("cwd"))
                path = os.path.join(folder, f"settings-{name}.json")
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(settings, f)
                return [*cmd[:at], path, *cmd[at + 1:]]

            def spawn(self, name, session_id, resume=False, **kw):
                self.claude = fake if name == "hub" else real
                return super().spawn(name, session_id, resume=resume and name != "hub", **kw)

            def reap(self, pid, session_id):
                return False   # beside a live hub

        class Core(Hub):
            def ensure_dev(self):
                pass

            def switch_accounts(self):
                pass
        self.host = Host(state, claude=["claude"], env=env)
        hub = Core(state, self.host, registry_dir=os.path.join(folder, "registry"))
        hub.start()
        return hub

    # --- a small page
    lang_now = lambda self: self.story["language"]   # noqa: E731

    def decide(self, type, entity, data, wait=None):
        ev = self.hub.record(type, entity, {**data, "channel": "web", "owner": True})
        with open(self.hub.journal.path, encoding="utf-8") as f:
            no = [e["data"]["reason"] for e in map(json.loads, f) if e["type"] == "core.rejected" and e["data"].get("of") == ev["seq"]]
        return ev["seq"], no[0] if no else None, None

    def owner(self, type, entity=None, **data):
        seq, why, _ = self.decide(type, entity, data)
        if why:
            raise SystemExit(f"{type}: {why}")
        return seq

    def until(self, what, found):
        end = time.time() + WAIT
        while time.time() < end:
            self.hub.tick()
            got = found()
            if got:
                return got
            time.sleep(0.2)
        raise SystemExit(f"no {what} in {WAIT} s")

    def events(self, since=0):
        with open(self.hub.journal.path, encoding="utf-8") as f:
            return [e for e in map(json.loads, f) if e["seq"] > since]

    def answer(self, name, since):
        """The text of the last turn of the session that ended after `since`, once it is free with nothing more to read."""
        def over():
            s = self.hub.state["sessions"].get(name) or {}
            if s.get("state") in (None, "starting", "busy", "dialog", "held") or any(m["session"] == name and m["state"] in ("queued", "typing") for m in self.hub.state["messages"].values()):
                return None
            got = [e["data"] for e in self.events(since) if e["type"] == "turn.result" and e["entity"] == name]
            return got[-1] if got else None
        data = self.until(f"answer of {name}", over)
        if data.get("is_error"):
            raise SystemExit(f"{name}: {data.get('text')}")
        return data.get("text") or ""

    def write(self, name, text):
        return self.answer(name, self.owner("message.received", None, to=name, text=text))

    # --- the story
    def play(self):
        import uuid
        from core import reducer, teach
        from modules.web import teachweb
        from types import SimpleNamespace
        self.until("hub", lambda: (self.hub.state["sessions"].get("hub") or {}).get("state") == "idle")
        for name, words in self.story["matters"].items():
            seq = self.owner("session.requested", name, cwd=self.work, session_id=str(uuid.uuid4()), icon="x", task=words[0], deliver=True,
                             in_feed=True, words=True)
            self.answer(name, seq)
            for more in words[1:]:
                self.write(name, more)
        kind, st = self.story["kind"], self.hub.state
        # when the line comes is tests/test_teach.py; here it stands
        entry = teach._entry(st, self.work, time.time())
        entry["asked"] = {kind: {"n": 0, "ts": time.time()}}
        st["teach"]["offer"] = {"id": 1, "kind": kind, "session": name, "folder": self.work, "at": 1, "n": len(self.story["matters"]), "ts": time.time(),
                                "state": "open"}
        self.tail, self.said = SimpleNamespace(reader=SimpleNamespace(state=st)), str
        since = st["seq"]
        code, out = teachweb.act(self, {"id": 1, "action": "yes"})
        if code != 202:
            raise SystemExit(f"the press: {code} {out}")
        name = self.until("made", lambda: (o := teach.record(self.hub.state).get("offer") or {}).get("state") == "made" and o["session"])
        wrote = self.answer(name, since)
        kept = self.kept(name, reducer)
        since = self.owner("message.received", None, to=name, text="/clear")
        self.until("/clear", lambda: any(e["type"] == "session.started" and e["entity"] == name and e["data"].get("source") == "clear" for e in self.events(since)))
        for p in glob.glob(os.path.join(self.folder, "claude-config", "projects", "*", "memory")):
            shutil.rmtree(p)   # Claude Code's own notes: what is asked about is what the press had written down
        return {"session": name, "wrote": wrote, "kept": kept, "answer": self.write(name, self.story["ask"])}

    def put_decided(self, type, entity, data, raw=False):
        seq, why, _ = self.decide(type, entity, data)
        return (409, why) if why else (202, "ok")

    def t(self, key, **kw):
        return key

    def kept(self, name, reducer):
        """What a clean context will find: the backlog, or the agent's own file."""
        if self.story["kind"] == "specialist":
            paths = [os.path.join(self.folder, "state", "agents", reducer.profile_of(self.hub.state["sessions"][name]), "CLAUDE.md")]
        else:
            root = os.path.join(self.folder, "state", "directions")
            paths = sorted(p for p in glob.glob(os.path.join(root, "**", "*.md"), recursive=True))
        out = []
        for p in paths:
            with open(p, encoding="utf-8") as f:
                out.append(f"## {os.path.basename(p)}\n{f.read()}")
        return "\n\n".join(out)


def judge(story, got):
    """[(fact, was it written down, is it in the answer)]"""
    has = lambda text, rx: bool(re.search(rx, text, re.I | re.S))   # noqa: E731
    return [(f["id"], has(got["kept"], f["re"]) if "re" in f else None,
             has(got["answer"], f.get("answer") or f["re"]) if "not" not in f else not has(got["answer"], f["not"])) for f in story["facts"]]


def child(path, folder, model, effort):
    with open(path, encoding="utf-8") as f:
        story = json.load(f)
    r = Run(story, folder, model, effort)
    try:
        got = r.play()
    finally:
        r.host.kill_server()
        shutil.rmtree(os.path.join(folder, "claude-config"), ignore_errors=True)   # the login
    got["facts"] = judge(story, got)
    with open(os.path.join(folder, "result.json"), "w", encoding="utf-8") as f:
        json.dump(got, f, ensure_ascii=False, indent=1)


def trial(a, path, folder):
    """One run in a process of its own -> (the line about it, is it whole)."""
    name = os.path.basename(folder)
    with open(os.path.join(folder, "run.log"), "w", encoding="utf-8") as log:
        code = subprocess.run([sys.executable, os.path.abspath(__file__), "--one", folder, "--story", os.path.abspath(path), "--model", a.model,
                               "--effort", a.effort], stdout=log, stderr=subprocess.STDOUT).returncode
    if code:
        with open(os.path.join(folder, "run.log"), encoding="utf-8") as log:
            return f"{name}: no run: {log.read().strip().splitlines()[-1:]}", False
    with open(os.path.join(folder, "result.json"), encoding="utf-8") as f:
        got = json.load(f)
    lost = [f"{i} ({'not written' if kept is False else 'not said'})" for i, kept, said in got["facts"] if kept is False or not said]
    return f"{name}: {'all ' + str(len(got['facts'])) if not lost else 'LOST ' + ', '.join(lost)} | {got['wrote'][:160]!r}", not lost


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    p.add_argument("--story", action="append", help="by default every story of this folder")
    p.add_argument("--trials", type=int, default=5)
    p.add_argument("--model", default="sonnet")
    p.add_argument("--effort", default="medium")
    p.add_argument("--jobs", type=int, default=3, help="runs at once")
    p.add_argument("--out")
    p.add_argument("--one", help=argparse.SUPPRESS)
    a = p.parse_args()
    if a.one:
        return child(a.story[0], a.one, a.model, a.effort)
    out, jobs = os.path.abspath(a.out or tempfile.mkdtemp(prefix="eval-teach-")), []
    for path in a.story or sorted(glob.glob(os.path.join(HERE, "*.json"))):
        with open(path, encoding="utf-8") as f:
            name = json.load(f)["id"]
        for n in range(1, a.trials + 1):
            folder = os.path.join(out, f"{name}-{n}")
            os.makedirs(folder, mode=0o700)
            jobs.append((path, folder))
    whole = []
    with ThreadPoolExecutor(max(1, a.jobs)) as pool:
        for line, ok in pool.map(lambda j: trial(a, *j), jobs):
            say(line)
            whole.append(ok)
    say(f"{out}: {sum(whole)} of {len(whole)} runs whole")
    return 0 if all(whole) else 1


if __name__ == "__main__":
    sys.exit(main())
