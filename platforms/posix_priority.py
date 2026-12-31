"""The place of heavy work beside the hub on Linux and macOS (Windows: windows_priority.py): what sessions, plugins and
parses start gives way to the hub's own parts. platforms/posix.py names it as its own."""
import os
import shutil
import sys

TASKPOLICY = "/usr/sbin/taskpolicy"
INTERACTIVE = "HUB_SERVICE_INTERACTIVE"   # set by the launchd agent of deploy/mac/app.py (ProcessType Interactive)
BELOW = 5   # a third of the share of the hub's parts, and all of a processor they leave


def _nice_now():
    """The nice of this process; its children start with it."""
    return os.nice(0)


def _starts(path):
    """Whether the program at path can start: the interpreter a script names is there. Started through `nice`, one that
    cannot is a process that ended with 127, not the OSError of Popen its caller tells of ("did not start: …")."""
    try:
        with open(path, "rb") as f:
            head = f.read(512)
    except OSError:   # it may be run and not read
        return True
    return head[:2] != b"#!" or os.access((head[2:].split(b"\n")[0].split() or [b""])[0], os.X_OK)


def below_hub(cmd, cwd=None, platform=sys.platform):
    """The command of heavy work beside the hub (sessions, plugin processes, archive parses), as it must start so that it
    does not take the processor from the hub's parts: at nice BELOW, with all it starts (a session's build took 8 cores of
    16 at the hub's own level), unless this process is there already. `nice` execs the command, as taskpolicy does. It
    works between processes of one cgroup, as the hub's service and its sessions are; a run of `hub run` under systemd
    has a cgroup of its own. macOS besides: the hub service runs as Interactive (deploy/mac/app.py) — a Standard job
    gets light resource limits, and under load the core's loop got a fraction of a core and read the sessions' facts
    minutes late; a child would inherit Interactive, so the utility QoS clamp puts it back at the level every job of a
    Standard service has. Only under that service (its mark INTERACTIVE): a service installed before it, or a hub
    started from a terminal, has no such clamp. The pid and the argv stay the program's. cwd: the folder the command
    starts in (a program path relative to it). Windows: background()."""
    prog = cmd[0] if not cwd or cmd[0].startswith("/") or "/" not in cmd[0] else cwd.rstrip("/") + "/" + cmd[0]
    path = shutil.which(prog)
    if not path or not _starts(path):   # it still raises at Popen, as it does without them
        return list(cmd)
    nice = shutil.which("nice") if _nice_now() < BELOW else None
    out = [nice, "-n", str(BELOW - _nice_now())] if nice else []
    if platform == "darwin" and os.environ.get(INTERACTIVE) == "1" and os.path.exists(TASKPOLICY):
        out += [TASKPOLICY, "-c", "utility"]
    return [*out, *cmd]


GIVE_WAY = 10   # the nice of a background job that must not slow the hub


def give_way():
    """This process yields the CPU to the hub: a long background job of the hub itself (the feed's archive parses after
    a parse version bump — hours of CPU on a big hub). On Windows the priority is given at the start (background())."""
    try:
        os.nice(GIVE_WAY - BELOW if _nice_now() >= BELOW else GIVE_WAY)   # started by below_hub it is part of the way there
    except OSError:   # not allowed here: the job runs as it is
        pass
