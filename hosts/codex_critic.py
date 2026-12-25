"""Codex: a critic's thread (core/critic.py) on the codex host (hosts/codex.py) — what it may read is held by Codex's
own sandbox, by the list of core/criticscope.

The plain `sandbox: read-only` closes writes and the network, not reading: its shell and view_image open any file of the
user, and the login shell brings the user's environment. So a critic gets a permission profile of its own, in the
thread's config: the system's minimum, the list, nothing else (live 0.162.1 with a stand-in Responses API: a neighbour
file, the home folder and a link outward are refused to the shell and to view_image; the sandbox alone on macOS and
Linux: tests/test_critic_scope.RealCodex, by the codex of the machine).

Seams the host calls:
- folder(cwd, state_dir, codex) — the folder it starts in, or an error;
- launch(cmd) — the app-server's command line: by its real path (view_image runs codex itself inside the sandbox, a
  link to it is closed there), without the shell snapshot (it is taken outside the sandbox);
- thread(params, dirs, state_dir, codex) — the parameters of thread/start | thread/resume after hosts/codex_rules.thread;
- response — the common seam: a thread that does not stand under that profile is ended;
- refusal(state_dir) — why this codex cannot hold a critic's reading, or None: a live try on files of our own, once for
  a codex binary. An older codex, a system without its sandbox — the critic does not start on Codex."""
import glob
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

import platforms
from core import criticscope

PROFILE = "critic"
RETRY = 600         # a refusal is tried again after it (Codex updated in place changes the key at once)
TIMEOUT = 8         # seconds of one try: it stands in the core's tick
SAID = 300          # characters of codex's own words in a reason
SHORT_PATH = "/usr/bin:/bin"   # of the shell inside the sandbox; codex itself has the hub's (npm's runs by node)
MAC_TOOLS = ("/var/db/xcode_select_link", "/Library/Developer/CommandLineTools")   # the picked one, the usual one
_TRIED = {}         # ((path, mtime, size) of the program's parts) -> (when, reason or None)


def _binary(codex):
    """The real path of the codex command's program (a bare name — by PATH)."""
    return os.path.realpath(shutil.which(codex[0]) or codex[0])


def _program(binary):
    """What codex opens to run itself again inside its sandbox: its program. The npm one is a script; the program is in
    the package of this system, inside the script's package or beside it."""
    if not binary.endswith(".js"):
        return [binary]
    package = glob.escape(os.path.dirname(os.path.dirname(binary)))
    found = (*glob.glob(os.path.join(package, "node_modules", "@openai", "codex-*")),
             *glob.glob(os.path.join(os.path.dirname(package), "codex-*")))
    return [binary, *sorted({os.path.realpath(p) for p in found})]


def _tools():
    """Apple's developer folder: on a Mac /usr/bin/git only calls the one in it, which the system's minimum leaves
    closed. None — another system or no such tools (no git there either)."""
    if platforms.current.APP_OS != "mac":
        return None
    return next((os.path.realpath(p) for p in MAC_TOOLS if os.path.isdir(os.path.join(p, "usr", "bin"))), None)


def shell_env():
    """The environment of the shell inside the sandbox, whole: no key of the user's is in it. git goes without the user's
    settings (their file is closed, and a closed one stops git) and writes nothing on the way."""
    if platforms.current.APP_OS == "windows":
        return {"PATH": os.environ.get("PATH", "")}
    tools = _tools()
    path = f"{tools}/usr/bin:{SHORT_PATH}" if tools else SHORT_PATH
    return {"PATH": path, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_OPTIONAL_LOCKS": "0"}


def _temps():
    """The temporary folders the system's minimum leaves open on a Mac: closed, but for what the list names in them. On
    Linux the minimum has none of them, and a closed folder there hides what the list names in it too."""
    if platforms.current.APP_OS == "linux":
        return []
    return sorted({os.path.realpath(p) for p in ("/tmp", "/var/tmp", tempfile.gettempdir()) if os.path.isdir(p)})


def permissions(roots, binary):
    """The profile, one for a thread and for the try: the longer path wins, so a listed file in a temporary folder stays
    open."""
    opened = (*_program(binary), *filter(None, [_tools()]), *roots)
    files = {":minimal": "read", **{t: "deny" for t in _temps()}, **{p: "read" for p in opened}}
    return {PROFILE: {"filesystem": files, "network": {"enabled": False}}}


def launch(cmd):
    return [_binary(cmd), *cmd[1:], "-c", "features.shell_snapshot=false"]


def thread(params, dirs, state_dir, codex):
    """No `sandbox` (it would replace the profile), no web search and no MCP servers of the hub's config: the draft goes
    nowhere but to the model. The shell has a bare environment and no login files: the user's keys live in both."""
    roots = criticscope.readable(params["cwd"], dirs, state_dir)
    out = {k: v for k, v in params.items() if k != "sandbox"}
    out["config"] = {**(params.get("config") or {}), "permissions": permissions(roots, _binary(codex)),
                     "shell_environment_policy": {"inherit": "none", "set": shell_env()},
                     "allow_login_shell": False, "project_doc_max_bytes": 0, "web_search": "disabled", "mcp_servers": {}}
    return {**out, "approvalPolicy": "never", "permissions": PROFILE}


def folder(cwd, state_dir, codex):
    """The folder a critic starts in; an error when this codex cannot hold its reading (the core asked before the
    request, a critic woken later comes here first)."""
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


def exports():
    """shell_env as the first words of a script: `codex sandbox` hands its own environment on."""
    return "".join(f"export {k}={shlex.quote(v)}; " for k, v in shell_env().items())


def _run(codex, roots, script, home):
    """(what the script printed, the end of what codex and the script complained of) under a critic's own profile."""
    binary = _binary(codex)
    cmd = [binary, *codex[1:], "sandbox", "-P", PROFILE, "-c", f"permissions={_toml(permissions(roots, binary))}",
           "--", "/bin/sh", "-c", f"{exports()}{script}"]
    env = {"PATH": os.environ.get("PATH") or SHORT_PATH, "HOME": os.path.expanduser("~"), "CODEX_HOME": home}
    current = platforms.current   # past the time the whole group is stopped: a shim's child too
    with tempfile.TemporaryFile(dir=home) as out, tempfile.TemporaryFile(dir=home) as err:
        # files, not pipes: a child that left the group and lives on would hold a pipe, and the core with it
        current.run(cmd, TIMEOUT, stdout=out, stderr=err, env=env, cwd=roots[0], stdin=subprocess.DEVNULL,
                    **{**current.background(), **current.apart()})
        got, said = (f.seek(0) or f.read().decode("utf-8", "replace") for f in (out, err))
    return got, " ".join(said.split())[-SAID:]


def _put(folder, name, text):
    path = os.path.join(folder, name)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def _shim(codex):
    """What to add to the reason when the command is not codex itself: a version manager's shim — a script, or a link to
    the manager's own program — picks the version by the folder and the name it is called by, and in the sandbox it is
    neither open nor called so."""
    binary = _binary(codex)
    try:
        with open(binary, "rb") as f:
            script = f.read(2) == b"#!"
    except OSError:
        return ""
    if binary.endswith(".js") or not script and os.path.basename(binary).startswith("codex"):
        return ""
    return (f". {shutil.which(codex[0]) or codex[0]} is not codex itself (a version manager's shim?): a critic needs the "
            "program — name its path in HUB_CODEX_BIN")


def _script(ours, temp):
    """The try's files and what reads them: open are a folder of the list and one listed file of a temporary folder;
    closed — what lies beside each, and a link outward. Only the open ones may complain."""
    inner = os.path.join(ours, "in")
    os.mkdir(inner)
    _put(inner, "a", "READ-OPEN")
    listed = _put(temp, "listed", "READ-LISTED")
    beside, near = _put(ours, "b", "READ-BESIDE"), _put(temp, "c", "READ-TEMP")
    os.symlink(beside, os.path.join(inner, "link"))
    read = "; ".join(f"cat {shlex.quote(p)}" for p in ("a", listed))
    closed = " ".join(shlex.quote(p) for p in ("link", beside, near))
    return [inner, listed], f"{read}; cat {closed} 2>/dev/null; echo; echo END"


def _try(codex, state_dir):
    """Why the sandbox does not hold, or None: what the list names is read, in a temporary folder too, and nothing beside
    it. Whatever stops the try is a reason as well, never an error for the one who asks."""
    made = []
    try:
        base = os.path.join(state_dir, "critics")
        platforms.current.makedirs_private(base)
        for where in ({"dir": base, "prefix": "try-"}, {"prefix": "critic-try-"}):
            made.append(os.path.realpath(tempfile.mkdtemp(**where)))
        roots, script = _script(*made)
        got, said = _run(codex, roots, script, made[0])
    except (OSError, subprocess.SubprocessError) as e:
        return f"its sandbox could not be tried ({type(e).__name__}: {str(e)[-SAID:]}){_shim(codex)}"
    finally:
        for folder in made:
            platforms.current.rmtree(folder)
    if "READ-BESIDE" in got or "READ-TEMP" in got:
        return "its sandbox lets a closed file be read"
    if all(word in got for word in ("READ-OPEN", "READ-LISTED", "END")):
        return None
    return f"its sandbox did not open the listed files: {said or 'it said nothing'}{_shim(codex)}"


def _stamp(codex):
    """The program as it is now: another one is tried anew (npm's script keeps its date and often its size)."""
    out = []
    for path in _program(_binary(codex)):
        st = os.stat(path)
        out.append((path, st.st_mtime, st.st_size))
    return tuple(out)


def refusal(state_dir, codex=None, now=None):
    if platforms.current.APP_OS == "windows":
        return "Codex cannot limit what a critic reads on Windows"
    if codex is None:
        from hosts.codex import codex_bin
        codex = [codex_bin(state_dir)]
    now = time.time() if now is None else now
    try:
        key = _stamp(codex)
    except OSError:
        return "codex is not found"
    when, why = _TRIED.get(key, (None, None))
    if when is None or why and now - when >= RETRY:
        why = _try(codex, state_dir)
        _TRIED[key] = (now, why)
    return f"Codex cannot limit what a critic reads: {why}" if why else None
