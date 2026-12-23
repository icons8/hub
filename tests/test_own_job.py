"""A session in a launchd job of its own (hub.json -> tree.own_job, macOS, off by default): platforms/macjob.py stands in
the program's place as the hub's child, and what the core reads from that child — output, exit code, signal, pid — must be
the program's. launchd is a stand-in here: the suite loads nothing into the machine's own."""
import tests  # noqa: F401 — hide the machine's settings
import json
import os
import plistlib
import signal
import stat
import subprocess
import sys
import tempfile
import time
import types
import unittest
from unittest import mock

import platforms
from core.daemon import Hub
from hosts.streamjson import StreamHost
from platforms import posix, windows
from tests.fakes.procs import alive, kill
try:
    from platforms import macjob
except ImportError:   # a core before it: these tests say what it lacks, not that a file is missing
    macjob = None

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LABEL = "com.example.hub"
MAC = unittest.skipUnless(sys.platform == "darwin", "launchd is on macOS only")
SECRET = "s3cret-value-of-the-session"

# launchctl: `bootstrap` keeps what it was given and starts the job apart, `bootout` is written down
LAUNCHCTL = """#!{python}
import json, os, plistlib, stat, subprocess, sys
box = {box!r}
with open(os.path.join(box, "calls"), "a", encoding="utf-8") as f:
    f.write(json.dumps(sys.argv[1:]) + chr(10))
if sys.argv[1] == "bootstrap":
    if os.path.exists(os.path.join(box, "refuse")):
        sys.exit(5)
    with open(sys.argv[3], "rb") as f:
        raw = f.read()
    folder = os.path.dirname(sys.argv[3])
    with open(os.path.join(box, "job"), "w", encoding="utf-8") as f:
        json.dump({{"plist": raw.decode(), "folder": folder, "folder_mode": stat.S_IMODE(os.stat(folder).st_mode),
                   "plist_mode": stat.S_IMODE(os.stat(sys.argv[3]).st_mode),
                   "socket_mode": stat.S_IMODE(os.stat(os.path.join(folder, "s")).st_mode)}}, f)
    args = plistlib.loads(raw)["ProgramArguments"]
    if os.path.exists(os.path.join(box, "job.py")):   # a job that goes wrong in the test's own way
        args[-3:] = [os.path.join(box, "job.py"), folder]
        subprocess.Popen(args[:1] + args[-2:], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        sys.exit(0)
    p = subprocess.Popen([args[0], "-c", {client!r}, {root!r}, {path!r}, *args[-3:]], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={{"PATH": "/usr/bin:/bin"}})
    with open(os.path.join(box, "job.pid"), "w", encoding="utf-8") as f:
        f.write(str(p.pid))
if sys.argv[1] == "bootout" and os.path.exists(os.path.join(box, "job.pid")):   # launchd: the job's whole group goes
    import signal, time
    time.sleep(0.3)
    with open(os.path.join(box, "job.pid"), encoding="utf-8") as f:
        group = int(f.read())
    try:
        os.killpg(group, signal.SIGKILL)
    except OSError:
        pass
"""
CLIENT = ("import sys; sys.path.insert(0, sys.argv[1]); from platforms import macjob; macjob.LAUNCHCTL = sys.argv[2]; "
          "macjob.WAIT = float(__import__('os').environ.get('HUB_TEST_WAIT', macjob.WAIT)); "
          "macjob.ANSWER = float(__import__('os').environ.get('HUB_TEST_ANSWER', macjob.ANSWER)); "
          "getattr(macjob, sys.argv[3])(*sys.argv[4:])")
# the job's side of the socket up to a point of the start: it takes the program (and says it is ready)
TAKES = """import json, os, socket, struct, sys, time
conn = socket.socket(socket.AF_UNIX)
conn.connect(os.path.join(sys.argv[1], "s"))
head, fds, _, _ = socket.recv_fds(conn, 4, 4)
body = b""
while len(body) < struct.unpack("!I", head)[0]:
    body += conn.recv(65536)
"""
# says its pid, then answers every line until the end of its input
ECHO = "import os, sys\nprint(os.getpid(), flush=True)\nfor line in sys.stdin: print('got', line.strip(), flush=True)"


def until(what, seconds=30):
    end = time.monotonic() + seconds
    while not what():
        if time.monotonic() > end:
            return False
        time.sleep(0.02)
    return True


class Command(unittest.TestCase):
    """When a session gets a job of its own, and that nothing changes otherwise."""

    def setUp(self):
        self.home = tempfile.mkdtemp(prefix="ownjob-home-")
        self.addCleanup(platforms.current.rmtree, self.home)
        self.app = os.path.join(self.home, "Hub.app", "Contents", "MacOS", "Hub")
        os.makedirs(os.path.dirname(self.app))
        with open(self.app, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
        os.chmod(self.app, 0o755)
        self.agents = os.path.join(self.home, "Library", "LaunchAgents")
        os.makedirs(self.agents)
        self.agent([self.app, "hub-up"])
        env = mock.patch.dict(os.environ, {"HOME": self.home, posix.INTERACTIVE: "1", "XPC_SERVICE_NAME": LABEL})
        env.start()
        self.addCleanup(env.stop)
        self.cmd = [sys.executable, "-c", "pass"]

    def agent(self, args):
        with open(os.path.join(self.agents, LABEL + ".plist"), "wb") as f:
            plistlib.dump({"Label": LABEL, "ProgramArguments": args}, f)

    @unittest.skipIf(os.name == "nt", "the home folder and the mode bits of POSIX")
    def test_the_job_goes_through_the_app_of_the_hub_service(self):
        self.assertEqual(posix.own_job(self.cmd, platform="darwin"),
                         macjob.command(self.cmd, LABEL + ".session", self.app))
        self.agent([sys.executable, "hub-up"])   # a service that runs Python itself has no app to go through
        self.assertEqual(posix.own_job(self.cmd, platform="darwin"), macjob.command(self.cmd, LABEL + ".session"))

    def test_no_job_elsewhere_or_outside_the_service(self):
        same = lambda platform="darwin", cmd=self.cmd: self.assertIsNone(   # noqa: E731
            posix.own_job(cmd, platform=platform))
        same(platform="linux")
        same(cmd=["no-such-program-here", "-p"])   # Popen says it is missing, as before
        self.assertIsNone(windows.own_job(self.cmd))
        for name, value in ((posix.INTERACTIVE, "0"), ("XPC_SERVICE_NAME", ""), ("XPC_SERVICE_NAME", "0"),
                            ("XPC_SERVICE_NAME", "application.com.example.terminal")):
            with mock.patch.dict(os.environ, {name: value}):
                same()

    def test_a_broken_service_file_changes_nothing(self):
        for raw in (b"", b"not a plist", b'<?xml version="1.0"?><plist version="1.0"><dict><key>Label', plistlib.dumps({}), plistlib.dumps([]),
                    plistlib.dumps({"ProgramArguments": []})):
            with open(os.path.join(self.agents, LABEL + ".plist"), "wb") as f:
                f.write(raw)
            self.assertIsNone(posix.own_job(self.cmd, platform="darwin"), raw[:20])

    def test_the_setting_is_on_only_for_true(self):
        for tree, want in (({"own_job": True}, True), ({"own_job": "true"}, False), ({"own_job": 1}, False),
                           ({"own_job": -1}, False), ({"own_job": None}, False), ({"own_job": []}, False), ({}, False),
                           (None, False), ("own_job", False), ([], False)):
            hub = types.SimpleNamespace(config={"tree": tree}, host=StreamHost(self.home))
            Hub.tree_keep(hub)
            self.assertIs(getattr(hub.host, "own_jobs", None), want, tree)

    def test_a_session_starts_through_it_only_with_the_setting(self):
        state = tempfile.mkdtemp(prefix="ownjob-host-")
        self.addCleanup(platforms.current.rmtree, state)
        seen = []
        real = subprocess.Popen

        def popen(cmd, *a, **kw):
            seen.append(list(cmd))
            return real([sys.executable, "-c", "pass"], *a, **kw)
        # off; on; on where there is no such job (None): the command as it was
        for on, job, want in ((False, True, False), (True, True, True), (True, False, False)):
            host = StreamHost(state, claude=(sys.executable, "-c", "pass"))
            self.addCleanup(host.kill_server)
            host.own_jobs = on
            seen.clear()
            with mock.patch.object(platforms.current, "own_job", lambda cmd: ["own", *cmd] if job else None, create=True), \
                    mock.patch("hosts.streamjson.subprocess.Popen", popen):
                host.spawn("a", "00000000-0000-0000-0000-0000000000" + f"{on:d}{job:d}")
            self.assertTrue(seen)
            self.assertEqual(any(c[0] == "own" for c in seen), want)


@MAC
class Job(unittest.TestCase):
    def setUp(self):
        self.box = tempfile.mkdtemp(prefix="ownjob-")
        self.addCleanup(platforms.current.rmtree, self.box)
        self.launchctl = os.path.join(self.box, "launchctl")
        with open(self.launchctl, "w", encoding="utf-8") as f:
            f.write(LAUNCHCTL.format(python=sys.executable, box=self.box, client=CLIENT, root=ROOT,
                                     path=self.launchctl))
        os.chmod(self.launchctl, 0o755)

    def start(self, code, *args, **kw):
        p = subprocess.Popen([sys.executable, "-c", CLIENT, ROOT, self.launchctl, "run", LABEL, "",
                              tempfile.gettempdir(),
                              sys.executable, "-c", code, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, encoding="utf-8", **kw)
        self.addCleanup(lambda: [s.close() for s in (p.stdin, p.stdout, p.stderr)])
        self.addCleanup(p.wait, 30)
        self.addCleanup(p.kill)
        return p

    def echo(self):
        p = self.start(ECHO)
        pid = int(p.stdout.readline())
        self.addCleanup(kill, pid)
        self.assertNotEqual(pid, p.pid)
        return p, pid

    def read(self, name):
        with open(os.path.join(self.box, name), encoding="utf-8") as f:
            return f.read()

    def unloaded(self):
        label = plistlib.loads(json.loads(self.read("job"))["plist"].encode())["Label"]
        return until(lambda: any(json.loads(c)[0] == "bootout" and c.rstrip('"]\n').endswith("/" + label)
                                 for c in self.read("calls").splitlines()))

    def test_input_output_and_exit_code_are_the_program_s(self):
        p = self.start(ECHO + "\nsys.stderr.write('bye')\nsys.exit(7)")
        p.stdout.readline()
        p.stdin.write("gr\u00fc\u00dfe\n")
        p.stdin.flush()
        self.assertEqual(p.stdout.readline(), "got gr\u00fc\u00dfe\n")
        self.assertEqual(p.communicate(timeout=30), ("", "bye"))
        self.assertEqual(p.returncode, 7)
        self.assertTrue(self.unloaded())
        self.assertFalse(os.path.exists(json.loads(self.read("job"))["folder"]))

    def test_folder_environment_umask_and_limits_come_along_and_no_secret_is_left(self):
        code = ("import json, os, resource; print(json.dumps([os.getcwd(), os.environ['HUB_TEST_SECRET'], os.umask(0), "
                "resource.getrlimit(resource.RLIMIT_CORE)[0], len(os.listdir('/dev/fd'))]))")
        cwd = os.path.realpath(self.box)
        p = self.start(code, cwd=cwd, umask=0o027, env={**os.environ, "HUB_TEST_SECRET": SECRET})
        out, err = p.communicate(timeout=30)
        self.assertEqual(json.loads(out)[:4], [cwd, SECRET, 0o027, 0], err)
        self.assertLessEqual(json.loads(out)[4], 4)   # its three and the folder it lists: no socket of ours
        job = json.loads(self.read("job"))
        self.assertEqual((job["folder_mode"], job["socket_mode"]), (0o700, 0o600))
        self.assertNotIn(SECRET, job["plist"] + self.read("calls"))
        self.assertNotIn("getcwd", job["plist"])   # the command line neither: it may hold a prompt

    def test_a_stop_reaches_the_program_and_is_read_as_its_end(self):
        p, pid = self.echo()
        p.terminate()
        self.assertEqual(p.wait(30), -signal.SIGTERM)
        self.assertFalse(alive(pid))

    def test_the_lowest_priority_comes_along(self):
        # macOS refuses nice(0) to a process at nice 20: the session went to the hub's job
        p = self.start("import os; print(os.getpriority(os.PRIO_PROCESS, 0))",
                       preexec_fn=lambda: os.setpriority(os.PRIO_PROCESS, 0, 20))
        self.assertEqual(p.communicate(timeout=30), ("20\n", ""))

    def test_a_killed_client_takes_the_program_along(self):
        p, pid = self.echo()   # the core's last resort is SIGKILL: no session goes on unseen beside its next start
        p.kill()
        self.assertTrue(until(lambda: not alive(pid)))
        self.assertTrue(self.unloaded())

    def test_the_job_file_is_the_owner_s_alone_under_any_umask(self):
        # launchd refuses a file that the group may write: with umask 002 no session ever got its job
        p = self.start("print('here')", umask=0)
        self.assertEqual(p.communicate(timeout=30), ("here\n", ""))
        self.assertEqual(json.loads(self.read("job"))["plist_mode"], 0o600)

    def test_the_end_is_told_when_what_the_program_left_in_its_group_is_gone_too(self):
        # the next start of the session comes at once: the old server must not hold its port any more
        p = self.start("import subprocess, sys; print(subprocess.Popen([sys.executable, '-c', 'import time; "
                       "time.sleep(60)'], stdin=-3, stdout=-3, stderr=-3).pid, flush=True)")
        left = int(p.stdout.readline())
        self.addCleanup(kill, left)
        self.assertEqual(p.wait(30), 0)
        self.assertFalse(alive(left))

    def test_the_core_s_last_resort_returns_when_the_program_itself_is_gone(self):
        p = self.start("import os, signal, sys; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                       "print(os.getpid(), flush=True); sys.stdin.read()")
        pid = int(p.stdout.readline())
        self.addCleanup(kill, pid)
        self.assertTrue(until(lambda: platforms.current.program(p.pid) == pid))
        p.terminate()
        platforms.current.kill_session(p)
        self.assertFalse(alive(pid))
        self.assertEqual(p.returncode, -signal.SIGKILL)
        self.assertEqual(platforms.current.program(p.pid), p.pid)   # and nothing of it is left behind

    def test_the_core_finds_what_claude_code_wrote_under_the_program_s_own_number(self):
        p, pid = self.echo()
        self.assertTrue(until(lambda: platforms.current.program(p.pid) == pid))
        with open(os.path.join(self.box, f"{pid}.json"), "w", encoding="utf-8") as f:
            f.write('{"messagingSocketPath": "/tmp/example.sock"}')
        hub = types.SimpleNamespace(registry_dir=self.box)
        self.assertEqual(Hub.registry(hub, p.pid), {"messagingSocketPath": "/tmp/example.sock"})

    def test_a_program_killed_from_outside_is_read_as_killed(self):
        p, pid = self.echo()
        os.kill(pid, signal.SIGKILL)
        self.assertEqual(p.wait(30), -signal.SIGKILL)

    def test_a_job_that_dies_takes_the_program_along_and_is_unloaded(self):
        # the end of the output is seen once the client let go of its copy: from there on it watches the program itself
        p = self.start("import os, sys; print(os.getpid(), flush=True); os.close(1); sys.stdin.read()")
        pid = int(p.stdout.read())
        self.addCleanup(kill, pid)
        os.kill(int(self.read("job.pid")), signal.SIGKILL)
        self.assertEqual(p.wait(30), -signal.SIGKILL)
        self.assertFalse(alive(pid))
        self.assertTrue(self.unloaded())

    def test_without_a_job_the_program_starts_in_the_client_s_place(self):
        with open(os.path.join(self.box, "refuse"), "w", encoding="utf-8"):
            pass
        p = self.start("import os, signal; print(os.getpid(), flush=True); raise SystemExit(3)")
        out, err = p.communicate(timeout=30)
        self.assertEqual((int(out.split()[0]), p.returncode), (p.pid, 3))
        self.assertIn("no launchd job of its own", err)

    def job(self, code):
        with open(os.path.join(self.box, "job.py"), "w", encoding="utf-8") as f:
            f.write(code)

    def test_a_job_that_hangs_or_dies_before_the_program_is_the_old_way(self):
        # nothing has started yet, so the session may start in the hub's job: at once or when the one deadline is over
        for name, code in (("never connects", ""), ("takes it and hangs", TAKES + "conn.recv(1)"),
                           ("takes it and dies", TAKES)):
            with self.subTest(name):
                self.job(code)
                with open(os.path.join(self.box, "calls"), "w", encoding="utf-8"):
                    pass
                p = self.start("print('here')", env={**os.environ, "HUB_TEST_WAIT": "3"})
                out, err = p.communicate(timeout=30)
                self.assertEqual((out, p.returncode), ("here\n", 0), err)
                self.assertIn("no launchd job of its own", err)
                self.assertIn('"bootout"', self.read("calls"))   # also when launchctl itself was cut off

    def test_a_job_that_goes_silent_once_told_to_start_never_makes_two_programs(self):
        # it may have started the program: the start fails and says so, a second copy would be worse
        self.job(TAKES + "conn.sendall(b'{\"ready\": 1}\\n')\nconn.recv(1)\nconn.recv(1)")
        p = self.start("print('here')", env={**os.environ, "HUB_TEST_ANSWER": "1"})
        out, err = p.communicate(timeout=30)
        self.assertEqual((out, p.returncode), ("", 1), err)
        self.assertIn("while it started", err)

    def test_a_missing_launchctl_or_program_is_the_old_way_too(self):
        os.unlink(self.launchctl)
        p = self.start("print('here')")
        self.assertEqual(p.communicate(timeout=30)[0], "here\n")


if __name__ == "__main__":
    unittest.main()
