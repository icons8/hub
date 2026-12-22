"""Codex: a critic's thread (core/critic.py) on the codex host (hosts/codex.py) — what it may read is held by Codex's
own sandbox, by the list of core/criticscope.

The plain `sandbox: read-only` closes writes and the network, not reading: its shell and view_image open any file of the
user, and the login shell brings the user's environment. So a critic gets a permission profile of its own, in the
thread's config: the system's minimum, the list, nothing else (live 0.162.1 with a stand-in Responses API: a neighbour
file, the home folder and a link outward are refused to the shell and to view_image).

Seams the host calls:
- folder(cwd, state_dir, codex) — the folder it starts in, or an error;
- launch(cmd) — the app-server's command line: by its real path (view_image runs codex itself inside the sandbox, a
  link to it is closed there), without the shell snapshot (it is taken outside the sandbox);
- thread(params, dirs, state_dir, codex) — the parameters of thread/start | thread/resume after hosts/codex_rules.thread;
- response — the common seam: a thread that does not stand under that profile is ended;
- refusal(state_dir) — why this codex cannot hold a critic's reading, or None: a live try on files of our own, once for
  a codex binary. An older codex, a system without its sandbox — the critic does not start on Codex."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

import platforms

PROFILE = "critic"
RETRY = 600         # a refusal is tried again after it (Codex updated in place changes the key at once)
TIMEOUT = 20
_TRIED = {}         # (binary, mtime, size) -> (when, reason or None)


def _binary(codex):
    """The real path of the codex command's program (a bare name — by PATH)."""
    return os.path.realpath(shutil.which(codex[0]) or codex[0])


def _temps():
    """The temporary folders the system's minimum leaves open: closed, but for what the list names in them."""
    return sorted({os.path.realpath(p) for p in ("/tmp", "/var/tmp", tempfile.gettempdir()) if os.path.isdir(p)})


def permissions(roots, binary=None):
    """The profile: the later and the longer path wins, so a listed file in a temporary folder stays open."""
    files = {":minimal": "read", **{t: "deny" for t in _temps()}, **({binary: "read"} if binary else {}),
             **{r: "read" for r in roots}}
    return {PROFILE: {"filesystem": files, "network": {"enabled": False}}}


def launch(cmd):
    return [_binary(cmd), *cmd[1:], "-c", "features.shell_snapshot=false"]


def thread(params, dirs, state_dir, codex):
    """No `sandbox` (it would replace the profile), no web search and no MCP servers of the hub's config: the draft goes
    nowhere but to the model. The shell has a bare environment and no login files: the user's keys live in both."""
    from core import criticscope
    roots = criticscope.readable(params["cwd"], dirs, state_dir)
    out = {k: v for k, v in params.items() if k != "sandbox"}
    path = os.environ.get("PATH", "") if platforms.current.APP_OS == "windows" else "/usr/bin:/bin"
    out["config"] = {**(params.get("config") or {}), "permissions": permissions(roots, _binary(codex)),
                     "shell_environment_policy": {"inherit": "none", "set": {"PATH": path}},
                     "allow_login_shell": False, "project_doc_max_bytes": 0, "web_search": "disabled", "mcp_servers": {}}
    return {**out, "approvalPolicy": "never", "permissions": PROFILE}


def folder(cwd, state_dir, codex):
    """The folder a critic starts in; an error when this codex cannot hold its reading (the core asked before the
    request, a critic woken later comes here first)."""
    from core import criticscope
    why = refusal(state_dir, codex)
    if why:
        raise RuntimeError(why)
    return criticscope.place(cwd, state_dir)


def response(proc, name, method, params, msg):
    """The answer to a critic's thread/start | thread/resume: Codex says which profile the thread stands under. Another
    one, or no word (a codex without profiles skips the field) — the process ends before the first turn."""
    if method not in ("thread/start", "thread/resume") or (params or {}).get("permissions") != PROFILE or "error" in msg:
        return None
    if ((msg.get("result") or {}).get("activePermissionProfile") or {}).get("id") == PROFILE:
        return None
    print(f"codex: {name}: its thread does not stand under the critic's profile — ended", file=sys.stderr, flush=True)
    proc.popen.terminate()
    return []


# --- the live try ----------------------------------------------------------------------------------------------------

def _toml(value):
    """A value of `-c key=value`: an inline table (a JSON string is a TOML string)."""
    if isinstance(value, dict):
        return "{" + ",".join(f"{json.dumps(k)}={_toml(v)}" for k, v in value.items()) + "}"
    return json.dumps(value)


def _run(codex, roots, script, home):
    cmd = [_binary(codex), *codex[1:], "sandbox", "-P", PROFILE, "-c", f"permissions={_toml(permissions(roots))}",
           "--", "/bin/sh", "-c", script]
    env = {"PATH": "/usr/bin:/bin", "HOME": os.path.expanduser("~"), "CODEX_HOME": home}
    done = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT, env=env, cwd=roots[0],
                          stdin=subprocess.DEVNULL, **platforms.current.background())
    return done.stdout


def _try(codex, state_dir):
    """Why the sandbox does not hold, or None: a listed file is read, one beside it, one behind a link and one in the
    system's temporary folder are not."""
    base = os.path.join(state_dir, "critics")
    platforms.current.makedirs_private(base)
    ours, temp = tempfile.mkdtemp(dir=base, prefix="try-"), tempfile.mkdtemp(prefix="critic-try-")
    try:
        ours, temp = os.path.realpath(ours), os.path.realpath(temp)
        inner = os.path.join(ours, "in")
        os.mkdir(inner)
        for path, text in ((os.path.join(inner, "a"), "READ-OPEN"), (os.path.join(ours, "b"), "READ-BESIDE"),
                           (os.path.join(temp, "c"), "READ-TEMP")):
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)
        os.symlink(os.path.join(ours, "b"), os.path.join(inner, "link"))
        got = _run(codex, [inner], f"cat a; cat link; cat '{ours}/b'; cat '{temp}/c'; echo; echo END", ours)
    except (OSError, subprocess.SubprocessError) as e:
        return f"its sandbox did not run ({type(e).__name__})"
    finally:
        for folder in (ours, temp):
            platforms.current.rmtree(folder)
    if "READ-BESIDE" in got or "READ-TEMP" in got:
        return "its sandbox lets a closed file be read"
    return None if "READ-OPEN" in got and "END" in got else "its sandbox does not take a list of readable files"


def refusal(state_dir, codex=None, now=None):
    if platforms.current.APP_OS == "windows":
        return "Codex cannot limit what a critic reads on Windows"
    if codex is None:
        from hosts.codex import codex_bin
        codex = [codex_bin(state_dir)]
    now = time.time() if now is None else now
    try:
        st = os.stat(_binary(codex))
    except OSError:
        return "codex is not found"
    key = (_binary(codex), st.st_mtime, st.st_size)
    when, why = _TRIED.get(key, (None, None))
    if when is None or why and now - when >= RETRY:
        why = _try(codex, state_dir)
        _TRIED[key] = (now, why)
    return f"Codex cannot limit what a critic reads: {why}" if why else None
