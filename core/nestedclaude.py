"""Which `claude` a command of the hub finds, in one place: a session's own commands get the wrapper (hosts/nested/claude)
first in PATH with the session's set; a command the hub starts for a session outside its process (`hub run`, a schedule
job's command or pre-check) gets the same claude and the same set, and one with no session behind it — the hub's claude.

- `session()` — at a session's start (hosts/streamjson): the variables of its environment. The set goes into
  `<state>/sessions/<name>/nested-flags.json`, the claude it runs and its denials into LAUNCHED beside it. No sign-in in
  either: a job's comes from core/profiles.job_env.
- `job()` — the environment of a command the hub starts itself. A session at work: the claude it runs, as it was started.
  One asleep, or a version that is gone from the disk: the one its next start would take. A session on Codex has no
  claude of the hub and no wrapper, its jobs neither. No session (the owner's, the core's or a plugin's schedule job):
  the hub's claude by its folder in PATH, without a wrapper. The person's own claude (hub.json "claude_source": "local",
  HUB_CLAUDE) stays where PATH has it.
A path or settings the command names itself are its own: only the name `claude` is looked up in PATH."""
import json
import os
import shutil

import platforms
from core import engines, machines, ownclaude, realclaude

SHIM = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hosts", "nested", "claude")
FLAGS = "nested-flags.json"
LAUNCHED = "nested-launch.json"   # {"claude": the path, "deny": [...]} of the session's last start
KEYS = ("HUB_NESTED_FLAGS", "HUB_NESTED_DENY", "HUB_REAL_CLAUDE")


def session(state_dir, name, claude, env, flags, deny=()):
    """The variables a session's process gets: the wrapper first in PATH, its set as a file. claude — what the hub runs
    (the command's first word); flags — the session's own arguments; deny — the denials the nested one keeps too
    (core/minihub.deny)."""
    own = [x for i, f in enumerate(flags[:-1]) if f in ("--plugin-dir", "--mcp-config") for x in (f, flags[i + 1])]
    d = os.path.join(state_dir, "sessions", name)
    os.makedirs(d, exist_ok=True)
    # the hub itself may live in a session (eval runs): the wrapper out of PATH, the real claude past it
    base = realclaude.past_wrappers(env.get("PATH", ""))
    real = shutil.which(claude, path=base) or claude
    real = os.path.abspath(real) if os.sep in real else real
    _write(os.path.join(d, FLAGS), own)
    _write(os.path.join(d, LAUNCHED), {"claude": real, "deny": list(deny)})
    return _wrapped(state_dir, base, os.path.join(d, FLAGS), real, deny)


def _wrapped(state_dir, path, flags, real, deny):
    folder, extra = platforms.current.nested(SHIM, state_dir)
    return {**extra, "PATH": folder + os.pathsep + path, "HUB_NESTED_FLAGS": flags, "HUB_REAL_CLAUDE": real,
            **({"HUB_NESTED_DENY": json.dumps(list(deny), ensure_ascii=False)} if deny else {})}


def _write(path, data):
    """Whole or not at all: a job of the session reads it while the session starts again."""
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    platforms.current.replace(path + ".tmp", path)


def job(env, state_dir, st, name=None):
    """The environment env of a command the hub starts itself, with the claude of the session `name` (None — nobody's
    session) -> a new one. st is the core state."""
    sess = (st.get("sessions") or {}).get(name) if name else None
    if on_codex(sess):
        return env
    env = {k: v for k, v in env.items() if k not in KEYS}   # a hub started from a session: that session's are not a job's
    env["PATH"] = realclaude.past_wrappers(env.get("PATH", ""))
    hubs = ownclaude.command(state_dir)[0]
    hubs = shutil.which(hubs, path=env["PATH"]) or hubs
    if not name:
        if ownclaude.owned(hubs, state_dir):
            env["PATH"] = os.path.dirname(hubs) + os.pathsep + env["PATH"]
        return _switches(env, hubs, state_dir)
    d = _folder(state_dir, name, sess)
    launched = _read(os.path.join(d, LAUNCHED))
    real = launched.get("claude")
    if not real or not sess or sess.get("state") in (*machines.SLEEP, "removed") or not os.path.isfile(real):
        real = hubs
    env.update(_wrapped(state_dir, env["PATH"], os.path.join(d, FLAGS), real, launched.get("deny") or ()))
    return _switches(env, real, state_dir)


def on_codex(sess):
    """The session's process is Codex: by its record, one of an older core — by its model (hosts/codex.MuxHost.half)."""
    sess = sess or {}
    return (sess.get("engine") or "") == engines.CODEX or \
        not sess.get("engine") and str(sess.get("model") or "").startswith(engines.CODEX_PREFIX)


def _folder(state_dir, name, sess):
    """The session's folder; renamed and not started since — the one under its previous name."""
    for n in (name, *reversed((sess or {}).get("was") or [])):
        d = os.path.join(state_dir, "sessions", n)
        if os.path.isfile(os.path.join(d, FLAGS)):
            return d
    return os.path.join(state_dir, "sessions", name)


def _read(path):
    try:
        with open(path, encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return {}   # not started since the update that brought the file
    return got if isinstance(got, dict) else {}


def _switches(env, real, state_dir):
    """Claude Code's own updates are off for the hub's copy only (core/ownclaude.switches): the person's claude gets
    back what the hub put into its processes, not what the person set."""
    if ownclaude.owned(real, state_dir):
        ownclaude.switches(env)
    else:
        for k in env.pop(ownclaude.MARK, "").split(","):
            if k in ownclaude.ENV:
                env.pop(k, None)
    return env
