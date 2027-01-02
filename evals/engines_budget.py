#!/usr/bin/env python3
"""The limit-saving mode, the executor queue and the card per engine (the two-engines spec d3155086 §7, slice 5) on a
live core: daemon.Hub of a tree with both engines (main Claude, Codex allowed), two mini-hubs — one on Claude, one on
a codex/… model — and the pools of both engines stubbed: an engine "at the limit" is a pool whose one account is over
the switch threshold (budget.decide answers "owner" for it, "normal" for the other). The executors are raised the way
a session raises them — this tree's bin/hub as that session ('hub task run … --work normal'); the owner's button is
'hub task go --queue --engine codex' from the owner's terminal. Green by the journal and the state:

  A. Codex at the limit, Claude not: the Codex mini-hub's executor waits in the queue, the Claude one's comes up; a
     budget.mode fact names the engine; the card to the hub names Codex and its buttons raise only the Codex queue.
  B. The other way round: Claude at the limit, Codex not — the Claude executor waits, the Codex one comes up, and the
     Codex one held in A comes up by itself (its engine's pool is free now).
  C. Both at the limit: 'hub task go --queue --engine codex' raises the Codex queue only; the Claude queue still waits.
  Every executor gets its engine's pair (executors.<engine>.normal) and comes up on its raiser's engine.

  evals/engines_budget.py [--tree <worktree of a version>] [--run <folder>] [--json]

Every session is the core's fake claude (tests/fakes/fake_claude_stream.py): no model, no network, no tokens. Every
process runs with HOME, HUB_STATE_DIR, HUB_CONFIG_DIR inside the run folder. Exit: 0 — green, 1 — a red cell, 2 — the
stand failed. A version that does not know an engine's budget (before slice 5) is expected red in A–C.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time

CODEX_MODEL = "codex/gpt-6.2-sol"
PAIRS = {"codex": {"normal": {"model": CODEX_MODEL, "effort": "low"}},
         "claude": {"normal": {"model": "sonnet", "effort": "high"}}}


def child(tree, run):
    sys.path.insert(0, tree)
    from core import budget, journal, spool
    from core.daemon import Hub
    from hosts.streamjson import StreamHost

    state, home, cfgdir = (os.path.join(run, d) for d in ("state", "home", "config"))
    for d in (state, home, cfgdir, os.path.join(home, ".claude")):
        os.makedirs(d, exist_ok=True)
    genv = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@x.invalid", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@x.invalid"}
    folders = {}
    for name in ("mh-cl", "mh-cx"):   # a mini-hub's folder: a repo with a commit (core/minihub.born)
        work = folders[name] = os.path.join(run, "work", name)
        os.makedirs(work)
        with open(os.path.join(work, "README.md"), "w") as f:
            f.write(name + "\n")
        for args in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-q", "-m", "seed"]):
            subprocess.run(["git", "-C", work, *args], check=True, capture_output=True, env=genv)
    os.makedirs(os.path.join(run, "work", "hub"))
    cfg = {"engines": {"default": "claude", "allowed": ["claude", "codex"]}, "codex": {"model": "gpt-6.2-sol"},
           "model": "sonnet", "sets": [], "base": [], "mcp": {}, "connectors": False, "timezone": "UTC",
           "executors": {"parallel": 4, **PAIRS}}
    with open(os.path.join(cfgdir, "hub.json"), "w") as f:
        json.dump(cfg, f)
    dead = "http://127.0.0.1:9"
    os.environ.update(HOME=home, USERPROFILE=home, HUB_STATE_DIR=state, HUB_CONFIG_DIR=cfgdir,
                      HUB_CONFIG=os.path.join(cfgdir, "hub.json"), HUB_NO_MODEL="1", HUB_LANG="en",
                      HUB_CODEX="1",   # a version before the "engines" setting: Codex next to Claude
                      CLAUDE_CONFIG_DIR=os.path.join(home, ".claude"),
                      HTTPS_PROXY=dead, HTTP_PROXY=dead, https_proxy=dead, http_proxy=dead,
                      NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
    os.environ.pop("HUB_SESSION", None)

    spawns = []
    fake = [sys.executable, os.path.join(tree, "tests", "fakes", "fake_claude_stream.py")]

    class FakeMux(StreamHost):
        """Both engines on the fake claude: what counts is which engine the core asked for (the spawn's engine; a
        version before the record — a codex/… model, as its MuxHost routed)."""
        codex_models = True

        def spawn(self, name, session_id, **kw):
            engine = kw.get("engine") or ("codex" if str(kw.get("model") or "").startswith("codex/") else "claude")
            spawns.append({"t": time.time(), "name": name, "engine": engine, "model": kw.get("model"),
                           "effort": kw.get("effort")})
            self.claude = fake
            return super().spawn(name, session_id, **kw)

        def host_of(self, name):
            last = [s for s in spawns if s["name"] == name]
            return ("codex" if last[-1]["engine"] == "codex" else "stream") if last else None

        def codex_ready(self):
            return True

        def codex_start(self):
            pass

        def resumable(self, name, sess):
            return None

        def reap(self, pid, session_id):
            return False

    class BudgetHub(Hub):   # no side effects outside the run (as evals/driver.EvalHub)
        def ensure_dev(self):
            pass

        def fork(self):
            pass

        def switch_accounts(self):
            pass

    full = {"claude": False, "codex": False}
    real_decide = budget.decide

    def decide(st, names, switch_at, now, *a, **kw):
        if names and names[0].startswith("full-"):
            return {"mode": "owner", "why": budget.WHY_OVER_ACCOUNT.format(pct=97, at=95), "until": now + 3 * 3600,
                    "window": "five_hour", "account": names[0], "used": 0.97, "resets": None}
        if names and names[0].startswith("free-"):
            return {"mode": "normal", "why": None, "until": None, "window": None, "account": names[0], "used": 0.1,
                    "resets": None}
        return real_decide(st, names, switch_at, now, *a, **kw)

    budget.decide = decide
    host = FakeMux(state, claude=fake)
    hub = BudgetHub(state, host, registry_dir=os.path.join(run, "registry"))
    hub.profiles.names = lambda: ([("full-" if full["claude"] else "free-") + "claude"], 0.95, set())
    hub.profiles.starting = lambda: False
    hub.codex_pool.names = lambda: ([("full-" if full["codex"] else "free-") + "codex"], 0.95, set())
    hub.codex_pool.silent = lambda: False
    hub.start()
    rows, problems = [], []

    def events():
        return list(journal.read(hub.journal.path))

    def until(pred, within=60):
        stop = time.time() + within
        while time.time() < stop:
            hub.tick()
            if pred():
                return True
            time.sleep(0.1)
        return False

    def sess(name):
        return hub.state["sessions"].get(name) or {}

    def cli(*argv, session=None):
        env = {**os.environ, **({"HUB_SESSION": session} if session else {}), "HUB_CLI_WAIT": "0"}
        if not session:
            env.pop("HUB_SESSION", None)
        r = subprocess.run([sys.executable, os.path.join(tree, "bin", "hub"), *argv], capture_output=True, text=True,
                           env=env, timeout=60)
        return r.returncode, (r.stdout + r.stderr).strip()

    def cell(name, green, verdict):
        rows.append({"cell": name, "green": bool(green), "verdict": verdict})
        print(f"{name:48} {'GREEN' if green else 'RED':5} {verdict}", file=sys.stderr, flush=True)

    def run_of(name):
        return (hub.state.get("runs") or {}).get(name) or {}

    def raised(name):
        r = run_of(name)
        return r.get("state") not in (None, "queued") or bool(sess(name))

    def raise_(name, by):
        code, out = cli("task", "run", name, f"probe {name}: list the files of the repo", "--work", "normal", session=by)
        until(lambda: run_of(name), within=20)
        until(lambda: False, within=1.5)   # a pass of the queue
        req = [e for e in events() if e["type"] == "task.run_requested" and e.get("entity") == name]
        return {"code": code, "out": out[:200], "req": (req[-1]["data"] if req else {}), "run": dict(run_of(name))}

    def modes():
        return [e["data"] for e in events() if e["type"] == "budget.mode"]

    def cards(since):
        """The core's messages to the hub about the executors' limit (budget.card) made after event seq since: the
        message id is m<seq of the event that made it>."""
        out = []
        for m in (hub.state.get("messages") or {}).values():
            seq = int(str(m.get("id", "m0"))[1:].split("x")[0] or 0)
            text = m.get("text") if isinstance(m.get("text"), str) else json.dumps(m.get("text"))
            if seq > since and m.get("session") == "hub" and "hub task go" in (text or "") and "queue" in text:
                out.append({"id": m["id"], "text": text})
        return out

    def settle_modes(want):
        """Tick until the fold has the wanted mode for each engine (budget.mode(st, engine), or the home record on a
        version without engines)."""
        def now():
            got = {}
            for e in ("claude", "codex"):
                try:
                    got[e] = budget.mode(hub.state, e)
                except TypeError:   # a version without an engine's budget
                    got[e] = budget.mode(hub.state)
            return got
        ok = until(lambda: all(now()[e] == m for e, m in want.items()), within=20)
        return ok, now()

    try:
        sid = lambda n: "5c0d0e10-0000-4000-8000-00000000%04d" % n   # noqa: E731
        spool.put(os.path.join(state, "spool"), "session.requested", "hub",
                  {"cwd": os.path.join(run, "work", "hub"), "session_id": sid(1), "kind": "hub", "channel": "web",
                   "owner": True})
        spool.put(os.path.join(state, "spool"), "session.requested", "mh-cl",
                  {"cwd": folders["mh-cl"], "session_id": sid(2), "role": "agent", "about": "claude mini-hub",
                   "channel": "web", "owner": True})
        spool.put(os.path.join(state, "spool"), "session.requested", "mh-cx",
                  {"cwd": folders["mh-cx"], "session_id": sid(3), "role": "agent", "about": "codex mini-hub",
                   "model": CODEX_MODEL, "channel": "web", "owner": True})
        until(lambda: sess("mh-cx"), within=30)
        code, out = cli("session", "model", "mh-cx", CODEX_MODEL)   # the owner moves it onto Codex (§4.3)
        if code:
            raise RuntimeError(f"hub session model: {out}")
        until(lambda: sess("mh-cx").get("model") == CODEX_MODEL, within=30)
        if not until(lambda: all(sess(n).get("minihub_since") for n in ("mh-cl", "mh-cx")), within=60):
            raise RuntimeError("the mini-hubs did not come up: " + json.dumps({n: {k: sess(n).get(k) for k in (
                "state", "minihub_since", "model", "engine")} for n in ("mh-cl", "mh-cx")}))
        until(lambda: False, within=2)
        engines_of = {n: sess(n).get("engine") or ("codex" if str(sess(n).get("model") or "").startswith("codex/")
                                                    else "claude") for n in ("mh-cl", "mh-cx")}
        cell("stand: mini-hubs on their engines", engines_of == {"mh-cl": "claude", "mh-cx": "codex"},
             json.dumps(engines_of))

        # --- A: Codex at the limit -------------------------------------------------------------------------------
        mark = events()[-1]["seq"]
        full.update(codex=True, claude=False)
        ok, got = settle_modes({"codex": "owner", "claude": "normal"})
        tagged = [m for m in modes() if m.get("mode") == "owner"]
        cell("A budget.mode names the engine (codex)", any(m.get("engine") == "codex" for m in tagged),
             f"modes {got}; owner facts: {[m.get('engine') for m in tagged]}")
        a_cx, a_cl = raise_("cx-a", "mh-cx"), raise_("cl-a", "mh-cl")
        cell("A Codex executor waits in the queue", a_cx["run"].get("state") == "queued"
             and budget.label(a_cx["run"].get("why"), a_cx["run"].get("why_code")),
             f"cx-a: {a_cx['run'].get('state')} {a_cx['run'].get('why_code')} | {a_cx['out'][:90]}")
        cell("A Claude executor comes up", raised("cl-a") and not (run_of("cl-a").get("state") == "queued"),
             f"cl-a: {run_of('cl-a').get('state')} {run_of('cl-a').get('why_code')}")
        until(lambda: cards(mark), within=5)
        ca = cards(mark)
        text = " ".join(e["text"] for e in ca)
        cell("A card names Codex, its buttons --engine codex", bool(ca) and "Codex" in text and "--engine codex" in text
             and "cl-a" not in text, (text[:160] or "no card"))

        # --- B: Claude at the limit, Codex free ------------------------------------------------------------------
        mark = events()[-1]["seq"]
        full.update(codex=False, claude=True)
        ok, got = settle_modes({"codex": "normal", "claude": "owner"})
        until(lambda: raised("cx-a"), within=10)
        cell("B the Codex executor held in A comes up by itself", raised("cx-a"),
             f"cx-a: {run_of('cx-a').get('state')}; modes {got}")
        b_cx, b_cl = raise_("cx-b", "mh-cx"), raise_("cl-b", "mh-cl")
        cell("B Claude executor waits in the queue", b_cl["run"].get("state") == "queued",
             f"cl-b: {b_cl['run'].get('state')} {b_cl['run'].get('why_code')}")
        cell("B Codex executor comes up", raised("cx-b") and run_of("cx-b").get("state") != "queued",
             f"cx-b: {run_of('cx-b').get('state')}")
        until(lambda: cards(mark), within=5)
        cb = cards(mark)
        text = " ".join(e["text"] for e in cb)
        cell("B card names Claude Code, buttons --engine claude", bool(cb) and "Claude" in text
             and "--engine claude" in text and "cx-" not in text, (text[:160] or "no card"))

        # --- C: both at the limit, the owner raises the Codex queue only -----------------------------------------
        full.update(codex=True, claude=True)
        ok, got = settle_modes({"codex": "owner", "claude": "owner"})
        c_cx, c_cl = raise_("cx-c", "mh-cx"), raise_("cl-c", "mh-cl")
        before = {n: run_of(n).get("state") for n in ("cx-c", "cl-b", "cl-c")}
        code, out = cli("task", "go", "--queue", "--engine", "codex")
        until(lambda: raised("cx-c"), within=10)
        until(lambda: False, within=2)
        after = {n: run_of(n).get("state") for n in ("cx-c", "cl-b", "cl-c")}
        cell("C go --queue --engine codex raises the Codex queue", before["cx-c"] == "queued" and raised("cx-c"),
             f"before {before}, after {after}; exit {code}: {out[:100]}")
        cell("C ... and not the Claude queue", before["cl-c"] == "queued" and after["cl-b"] == "queued"
             and after["cl-c"] == "queued", f"after {after}")

        # --- pairs and engines of every executor ------------------------------------------------------------------
        reqs = {e["entity"]: e["data"] for e in events() if e["type"] == "task.run_requested"}
        bad = {n: (d.get("model"), d.get("effort")) for n, d in reqs.items()
               if (d.get("model"), d.get("effort")) != ((CODEX_MODEL, "low") if n.startswith("cx-") else ("sonnet", "high"))}
        cell("pairs: executors.<engine>.normal of the raiser", not bad and len(reqs) == 6,
             f"{len(reqs)} requests; wrong: {bad}")
        up = {s["name"]: s["engine"] for s in spawns if s["name"].startswith(("cx-", "cl-"))}
        wrong = {n: e for n, e in up.items() if e != ("codex" if n.startswith("cx-") else "claude")}
        cell("engines: each executor on its raiser's engine", not wrong and up, f"spawned {up}; wrong {wrong}")
    except Exception as e:  # noqa: BLE001 — the stand failed: a row, the exit code 2
        import traceback
        problems.append(f"{type(e).__name__}: {e}\n{traceback.format_exc()[-1500:]}")
    finally:
        try:
            host.kill_server()
        except Exception:  # noqa: BLE001
            pass
        with open(os.path.join(run, "events.jsonl"), "w") as f:
            for e in events():
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return rows, problems


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tree", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ap.add_argument("--run")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--child", action="store_true")
    a = ap.parse_args()
    run = a.run or tempfile.mkdtemp(prefix="engines-budget-")
    if a.child:
        rows, problems = child(os.path.abspath(a.tree), run)
        with open(os.path.join(run, "report.json"), "w") as f:
            json.dump({"rows": rows, "problems": problems}, f, indent=1)
        return
    os.makedirs(run, exist_ok=True)
    # its own process group: the fake sessions end with it
    p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--child", "--tree", a.tree, "--run", run],
                         start_new_session=True)
    try:
        p.wait(timeout=900)
    finally:
        try:
            os.killpg(p.pid, 9)
        except (ProcessLookupError, PermissionError):
            pass
    try:
        with open(os.path.join(run, "report.json")) as f:
            rep = json.load(f)
    except OSError:
        print("the stand failed: no report", file=sys.stderr)
        sys.exit(2)
    if a.json:
        print(json.dumps(rep, indent=1))
    for p_ in rep["problems"]:
        print("STAND: " + p_, file=sys.stderr)
    red = [r for r in rep["rows"] if not r["green"]]
    print(f"{len(rep['rows']) - len(red)}/{len(rep['rows'])} green; run: {run}")
    sys.exit(2 if rep["problems"] else 1 if red else 0)


if __name__ == "__main__":
    main()
