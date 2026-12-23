"""macOS: a session's program in a launchd job of its own.

macOS shares the processor between resource coalitions, and a coalition is a launchd job with everything it started: all
the sessions of a hub are one job, so together they get the share of one program however many cores are idle. In a job of
its own a session has a share of its own; the utility clamp (posix.below_hub) stays on the program.

Two processes of this file stand between the hub and the program:
- `run` is the hub's child in the program's place. It loads the job, hands it the descriptors, folder, environment and
  limits over a socket (0600 in a 0700 folder: nothing of the environment is in a command line or in the plist), passes
  the signals on and ends the way the program ended, once what the program left in its group is gone too, so Popen's
  signals and return code work as before. Popen's pid is this process, not the program: program() tells the program's,
  and KILL asks for its SIGKILL (this process alone cannot pass a SIGKILL on). Whatever fails before the program has started — it becomes the program itself, in the hub's job, as without this file.
- `job` is the job's process and the program's parent. The connection is its life line: `run` is gone (SIGKILL) — the
  program is killed. The job starts through the hub's app (`via`), as the hub's service does: macOS asks and remembers
  folder and automation rights for the app, not for the program.

What the program leaves in its process group (an MCP server that ignores the end of its input) launchd stops with the job;
a background command in an OS session of its own goes on, as in the hub's job.

The program's descriptors are not kept here: hubd gone means end of input for the program, as before."""
import json
import os
import resource
import select
import signal
import socket
import struct
import subprocess
import sys
import tempfile
import time

LAUNCHCTL = "/bin/launchctl"
WAIT = 20.0          # seconds for the whole start of the job; past it the program starts in the hub's job
ANSWER = 20.0        # and then for its word that the program runs
GONE = 6.0           # and for the end of all that the program left in the job's process group
UNLOAD = 5.0         # seconds for the job's removal: a job without its `run` ends by itself anyway
FORWARD = ("SIGTERM", "SIGINT", "SIGHUP", "SIGQUIT", "SIGUSR1", "SIGUSR2")
KILL = getattr(signal, "SIGINFO", None)   # to `run`: SIGKILL the program (macOS; a process that knows nothing of it ignores it)
LIMITS = ("RLIMIT_NOFILE", "RLIMIT_NPROC", "RLIMIT_CORE", "RLIMIT_STACK", "RLIMIT_DATA", "RLIMIT_FSIZE", "RLIMIT_CPU")
EXITSTATUS = 0x04000000   # NOTE_EXITSTATUS of sys/event.h: the exit status in the event's data (select has no name for it)
SOCKET, PLIST = "s", "job.plist"
GO = b"\0"           # no signal has this number


def _note(pid, place=None):
    return os.path.join(place or tempfile.gettempdir(), f"hubjob-pid-{pid}")


def program(pid):
    """The pid of the program that `run` with this pid stands for; pid itself — it is no `run`, or nothing runs yet."""
    try:
        with open(_note(pid), encoding="ascii") as f:
            return int(f.read()) if os.fstat(f.fileno()).st_uid == os.getuid() else pid
    except (OSError, ValueError):
        return pid


def ask_kill(popen):
    """Before SIGKILL of `run`: it is asked to have the program killed, and ends after it. SIGKILL of `run` itself would
    come back before the program is gone, and the session's next start would meet it."""
    popen.send_signal(KILL)
    try:
        popen.wait(timeout=GONE + 2)
    except subprocess.TimeoutExpired:
        pass


def _noted(place, pid=None):
    """Write the program's pid down for program(); None — take it away (an earlier process of this number may have left one)."""
    path = _note(os.getpid(), place)
    try:
        os.unlink(path)
    except OSError:
        pass
    if pid:
        try:
            with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="ascii") as f:
                f.write(str(pid))
        except OSError:
            pass


def command(cmd, label, via=None):
    """The command that runs cmd in a job labelled label.<random>; via: the app's program the job starts through. The
    temporary folder goes along: a session may have one of its own, and program() looks in the hub's."""
    return [sys.executable, "-I", "-S", "-B", "-X", "utf8", os.path.abspath(__file__), "run", label, via or "",
            tempfile.gettempdir(), *cmd]


# ---- the hub's side

def _plist(label, args):
    from xml.sax.saxutils import escape
    line = "".join(f"<string>{escape(a)}</string>" for a in args)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<plist version="1.0"><dict>'
            f"<key>Label</key><string>{escape(label)}</string><key>ProgramArguments</key><array>{line}</array>"
            "<key>RunAtLoad</key><true/><key>ProcessType</key><string>Interactive</string></dict></plist>\n")


def _launchctl(*args, wait):
    return subprocess.run([LAUNCHCTL, *args], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=max(wait, 0.1)).returncode


def _unload(label):
    try:
        _launchctl("bootout", f"gui/{os.getuid()}/{label}", wait=UNLOAD)
    except (OSError, subprocess.SubprocessError):
        pass


def _clear(folder):
    for name in (SOCKET, PLIST):
        try:
            os.unlink(os.path.join(folder, name))
        except OSError:
            pass
    try:
        os.rmdir(folder)
    except OSError:
        pass


def _folder():
    """A 0700 folder for the socket: its path must fit into 104 bytes, and TMPDIR may be a session's long one."""
    folder = tempfile.mkdtemp(prefix="hubjob-")
    if len(os.fsencode(os.path.join(folder, SOCKET))) < 100:
        return folder
    os.rmdir(folder)
    return tempfile.mkdtemp(prefix="hubjob-", dir="/tmp")


def _start(label, via, cmd):
    """Load the job and hand it the program -> (connection, the program's pid, the job's process group, its label). Raises when nothing was
    started: the job starts the program only at the word sent last, so all before it may fail or hang without a second
    copy, and one deadline holds for all of it."""
    end = time.monotonic() + WAIT
    folder = _folder()
    label = f"{label}.{os.path.basename(folder)[len('hubjob-'):]}"
    conn, loaded = None, False
    try:
        with socket.socket(socket.AF_UNIX) as srv:
            path = os.path.join(folder, SOCKET)
            srv.bind(path)
            os.chmod(path, 0o600)
            srv.listen(1)
            me = [sys.executable, "-I", "-S", "-B", "-X", "utf8", os.path.abspath(__file__), "job", folder, label]
            plist = os.path.join(folder, PLIST)
            with open(plist, "w", encoding="utf-8") as f:
                os.fchmod(f.fileno(), 0o600)   # launchd refuses a file others may write, and the umask is the session's
                f.write(_plist(label, ([via] if via else []) + me))
            loaded = True   # also when launchctl is cut off by the deadline: launchd may have taken the job
            code = _launchctl("bootstrap", f"gui/{os.getuid()}", plist, wait=end - time.monotonic())
            if code:
                loaded = False
                raise OSError(f"launchctl bootstrap: exit {code}")
            srv.settimeout(max(end - time.monotonic(), 0.1))
            conn = srv.accept()[0]
        conn.settimeout(max(end - time.monotonic(), 0.1))
        _hand_over(conn, cmd)
        if not _line(conn, end):
            raise OSError("the job died or hung before the program")
    except BaseException:
        if conn:
            conn.close()
        if loaded:
            _unload(label)
        raise
    finally:
        _clear(folder)

    def forward(sig, _frame):
        try:
            conn.send(bytes([signal.SIGKILL if sig == KILL else sig]))
        except OSError:
            pass
    for sig in (KILL, *(getattr(signal, name) for name in FORWARD)):   # from here on a stop is the program's: it may run
        signal.signal(sig, forward)
    try:
        conn.sendall(GO)
    except OSError:
        pass   # the job is gone: the line below says so
    said = _line(conn, time.monotonic() + ANSWER)
    if said is None:   # the program perhaps started: a second copy of a session is worse than none
        conn.close()   # a job that only hangs kills the program at this
        _unload(label)
        raise SystemExit("hub: the session's launchd job died or hung while it started")
    if "pid" not in said:
        raise OSError(said.get("error") or "the job did not start the program")
    conn.settimeout(None)
    return conn, said["pid"], said["group"], label


def _hand_over(conn, cmd):
    cwd = os.open(".", os.O_RDONLY)
    umask = os.umask(0o77)
    os.umask(umask)
    asked = json.dumps({"cmd": cmd, "env": dict(os.environ), "umask": umask, "nice": os.getpriority(os.PRIO_PROCESS, 0),
                        "limits": {n: resource.getrlimit(getattr(resource, n)) for n in LIMITS}}).encode()
    try:
        socket.send_fds(conn, [struct.pack("!I", len(asked))], [0, 1, 2, cwd])
    finally:
        os.close(cwd)
    conn.sendall(asked)


def _line(conn, end=None):
    """One JSON line of the other side, None at its end or past the deadline."""
    got = b""
    while not got.endswith(b"\n"):
        try:
            if end is not None:
                conn.settimeout(max(end - time.monotonic(), 0.1))
            part = conn.recv(1)
        except OSError:
            part = b""
        if not part:
            return None
        got += part
    return json.loads(got)


def _lost(pid, watch):
    """The job died without the program's end: the program must not go on unseen -> its return code."""
    if watch is None:
        return 1
    if not (got := watch.control(None, 1, 0)):   # still that process: its number is not reused before its exit
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            return 1
        got = watch.control(None, 1, 10)
    return os.waitstatus_to_exitcode(got[0].data & 0xffff) if got else 1


def _settle(group):
    """Wait until the job is gone with all in its process group: the session's next start must not meet its old servers."""
    end = time.monotonic() + GONE
    try:
        while time.monotonic() < end:
            os.killpg(group, 0)
            time.sleep(0.02)
    except OSError:
        pass


def run(label, via, place, *cmd):
    _noted(place)
    try:
        conn, pid, group, label = _start(label, via, cmd)
    except Exception as e:   # noqa: BLE001 — whatever went wrong, the session starts, as it did before
        print(f"hub: no launchd job of its own ({e!r}): the session starts in the hub's", file=sys.stderr, flush=True)
        for name in ("SIGPIPE", "SIGXFSZ"):   # Python ignores them, and a program would inherit that
            signal.signal(getattr(signal, name), signal.SIG_DFL)
        os.execvp(cmd[0], cmd)
    try:   # before the signals: the program's end is seen from here on, even when the job dies
        watch = select.kqueue()
        watch.control([select.kevent(pid, select.KQ_FILTER_PROC, select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                                     select.KQ_NOTE_EXIT | EXITSTATUS)], 0)
    except OSError:   # already gone: the job says how
        watch = None
    _noted(place, pid)
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):   # the program's alone: its end of output and hubd's end of input must be seen
        os.dup2(null, fd)
    said = _line(conn)
    if said:
        code = said["exit"]
    else:
        code = _lost(pid, watch)
        _unload(label)   # the job could not do it itself
    _settle(group)
    _noted(place)
    if code < 0:   # as the program: the core reads why a session ended from it
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if -code not in (signal.SIGKILL, signal.SIGSTOP):
            signal.signal(-code, signal.SIG_DFL)
        os.kill(os.getpid(), -code)
        signal.pause()
    os._exit(code)


# ---- the job's side

def _asked(conn):
    head, fds, _, _ = socket.recv_fds(conn, 4, 4)
    while len(head) < 4:
        head += conn.recv(4 - len(head)) or sys.exit(1)
    size, body = struct.unpack("!I", head)[0], b""
    while len(body) < size:
        body += conn.recv(size - len(body)) or sys.exit(1)
    return json.loads(body), fds


def _program(asked, fds):
    """The program as hubd's Popen would have started it: descriptors, folder, environment, umask, limits, nice."""
    for name, (soft, hard) in asked["limits"].items():
        kind = getattr(resource, name)
        top = resource.getrlimit(kind)[1]
        hard = min(hard, top) if resource.RLIM_INFINITY not in (hard, top) else top if hard == resource.RLIM_INFINITY else hard
        try:
            resource.setrlimit(kind, (soft if hard == resource.RLIM_INFINITY else min(soft, hard), hard))
        except (OSError, ValueError):
            pass
    os.umask(asked["umask"])
    if asked["nice"] > os.getpriority(os.PRIO_PROCESS, 0):   # not nice(): at 20 macOS refuses even nice(0)
        os.setpriority(os.PRIO_PROCESS, 0, asked["nice"])
    os.fchdir(fds[3])
    try:
        return subprocess.Popen(asked["cmd"], stdin=fds[0], stdout=fds[1], stderr=fds[2], env=asked["env"])
    finally:
        for fd in fds:
            os.close(fd)


def job(folder, label):
    import threading
    try:
        conn = socket.socket(socket.AF_UNIX)
        try:
            conn.connect(os.path.join(folder, SOCKET))
        except OSError:   # `run` gave up waiting and started the program itself
            return
        asked, fds = _asked(conn)
        conn.sendall(b'{"ready": 1}\n')
        if conn.recv(1) != GO:   # `run` gave up, or was stopped before the program
            return
        try:
            proc = _program(asked, fds)
        except Exception as e:   # noqa: BLE001 — said to `run`: it starts the program itself
            conn.sendall(json.dumps({"error": repr(e)[:300]}).encode() + b"\n")
            return
        for name in FORWARD:   # launchd's own stop (sign-out): the program ends first
            signal.signal(getattr(signal, name), lambda sig, _frame: proc.send_signal(sig))

        def listen():
            while got := _some(conn):
                for sig in got:
                    proc.send_signal(sig)
            proc.kill()   # `run` is gone: nobody holds this program any more
        try:
            conn.sendall(json.dumps({"pid": proc.pid, "group": os.getpgrp()}).encode() + b"\n")
        except OSError:
            proc.kill()
        threading.Thread(target=listen, daemon=True).start()
        code = proc.wait()
        for name in FORWARD:   # nothing to pass on any more: launchd's stop below ends this process at once
            signal.signal(getattr(signal, name), signal.SIG_DFL)
        try:
            conn.sendall(json.dumps({"exit": code}).encode() + b"\n")
        except OSError:
            pass
    finally:
        _clear(folder)
        _unload(label)   # the last act: launchd ends this process with the job


def _some(conn):
    try:
        return conn.recv(64)
    except OSError:
        return b""


if __name__ == "__main__":
    {"run": run, "job": job}[sys.argv[1]](*sys.argv[2:])
