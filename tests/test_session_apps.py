"""macOS: an app a session opened (`open -a Demo`) outlives the session (2026-12-25). `open` hands the caller's
environment to the app, so the app carries the session's tree marker (platforms.TREE_ENV), and the cleanup of a session
that left for good closed it like a forgotten dev server: a meeting recorder was stopped this way. Its parent is launchd, as
with every orphaned command of the session, so the parent tells nothing: launchd's own list of jobs does."""
import tests  # noqa: F401 — hide the machine's settings
import os
import plistlib
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import contextmanager, nullcontext
from unittest import mock

import platforms
from hosts.streamjson import StreamHost
from platforms import posix
from tests.fakes.procs import alive, kill
from tests.waiting import until
try:
    from platforms import macapps
except ImportError:   # the core before the rule: the tests show there what it did to an opened app
    macapps = None

TAG = platforms.TREE_ENV
DEMO = "/Applications/Demo.app/Contents/MacOS/Demo"
DEMO_HELPER = "/Applications/Demo.app/Contents/Frameworks/Helper.app/Contents/MacOS/Helper"
DEMO_CRASH = "/Applications/Demo.app/Contents/Frameworks/crash_handler"
# a helper of Chrome's kind: an .app inside a framework inside the app
DEMO_RENDERER = ("/Applications/Demo.app/Contents/Frameworks/Demo Framework.framework/Versions/9/Helpers/Demo Helper.app/"
                 "Contents/MacOS/Demo Helper")
PYTHON = "/opt/x/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python"   # macOS's python3 is an .app
XCODE = "/Applications/Xcode.app/Contents/MacOS/Xcode"
XCODE_PYTHON = ("/Applications/Xcode.app/Contents/Developer/Library/Frameworks/Python3.framework/Versions/3.9/Resources/"
                "Python.app/Contents/MacOS/Python")
LABEL = "application.org.example.demo.1.2"
NO_ANSWER = OSError("launchctl is not there")


def listing(rows):
    """What a launchctl that worked gives."""
    return mock.Mock(returncode=0, stdout="PID\tStatus\tLabel\n" + rows)


def desktop():
    """Whether this process can open an app: macOS with somebody signed in at the screen."""
    if sys.platform != "darwin":
        return False
    try:
        return subprocess.run(["/bin/launchctl", "managername"], capture_output=True, text=True,
                              timeout=10).stdout.strip() == "Aqua"
    except (OSError, subprocess.SubprocessError):
        return False


class Rule(unittest.TestCase):
    """Which of a session's processes its cleanup stops, on made-up processes: runs on every OS, stops nothing."""
    def ended(self, procs, jobs, hidden=(), plain=(), lines=None, system="darwin", orphans=False):
        """procs: {pid: (parent, argv[0])}; jobs: {pid: label} of launchd, or what running launchctl gives instead (a result,
        an error); hidden: ps shows no environment of theirs; plain: it shows one without the marker; lines: {pid: the
        command line, when it is more than argv[0]}; orphans: only what a claude that is gone left behind, all of procs being
        in the hub's process group. -> (the pids stopped, {pid spared: what for})"""
        if isinstance(jobs, dict):
            jobs = listing("".join(f"{pid}\t0\t{label}\n" for pid, label in jobs.items()))
        self.launchctl = mock.Mock(side_effect=[jobs])
        lines = {p: (lines or {}).get(p, argv0) for p, (_, argv0) in procs.items()}
        stopped, kept = [], []
        with mock.patch.object(sys, "platform", system), \
                mock.patch.object(posix, "_tags", lambda: {p: "a@/hub" for p in procs if p not in (*hidden, *plain)}), \
                mock.patch.object(posix, "_parents", lambda: {1}), \
                mock.patch.object(posix, "_running", lambda pid: False), \
                mock.patch.object(posix, "_procs", lambda pids: {p: procs[p] for p in pids}), \
                mock.patch.object(posix, "_table", lambda: {p: (parent, 7) for p, (parent, _) in procs.items()}), \
                mock.patch.object(posix.os, "getpgrp", lambda: 7, create=True), \
                self.no_proc(), mock.patch.object(posix.subprocess, "run", self.ps(lines, hidden)), \
                mock.patch.object(posix.os, "kill", lambda pid, sig: stopped.append(pid)):
            count = posix.end_tagged(lambda tag: tag == "a@/hub", kept=kept, orphans=orphans)
        self.assertEqual(count, len(stopped))
        return sorted(stopped), {pid: what for pid, _, what, _ in kept}

    @contextmanager
    def no_proc(self):
        """No /proc, as on macOS: posix.command_line asks ps."""
        with mock.patch.object(posix, "open", mock.Mock(side_effect=FileNotFoundError), create=True), \
                mock.patch.object(posix.os.path, "isdir", lambda path: False):
            yield

    def ps(self, lines, hidden=()):
        """subprocess.run for the processes of lines ({pid: command line}): launchctl, and a ps that, asked without -ww,
        gives 79 characters of a line (what its source does with no terminal; macOS 26.3 to 27.3 give the whole line)."""
        def run(cmd, **_):
            if cmd[0] != "ps":
                return self.launchctl(cmd)
            flags, rows = cmd[1], []
            for pid in map(int, cmd[cmd.index("-p") + 1].split(",")):
                row = (f"{pid} " if "pid=,command=" in cmd else "") + lines[pid]
                row += " HOME=/home/x" if flags == "-wwE" and pid not in hidden else ""
                rows.append(row if flags.startswith("-ww") else row[:79])
            return mock.Mock(returncode=0, stdout="\n".join(rows) + "\n")
        return run

    def test_an_opened_app_is_spared_with_its_helpers(self):
        procs = {10: (1, DEMO), 11: (10, DEMO_HELPER), 12: (10, "/bin/sh"), 13: (12, "python3"), 14: (1, DEMO_CRASH),
                 15: (1, DEMO_RENDERER)}
        # 12: ps shows no environment of macOS's own binaries, so it is not among the marked, and 13 is reached through it
        self.assertEqual(self.ended(procs, {10: LABEL}, hidden=(12,)),
                         ([], dict.fromkeys((10, 11, 13, 14, 15), "Demo.app")))
        self.assertEqual(self.launchctl.call_count, 1)
        self.assertEqual(self.ended(procs, {10: LABEL}, hidden=(12,), system="linux"), ([10, 11, 13, 14, 15], {}))
        self.assertEqual(self.launchctl.call_count, 0)

    def test_the_sessions_own_processes_are_not(self):
        procs = {10: (1, DEMO), 20: (1, "node"), 21: (20, "node"), 22: (500, "python3"),
                 23: (1, DEMO), 24: (23, DEMO_HELPER),            # the binary of the same app, run directly
                 25: (1, "/Applications/Other.app/Contents/MacOS/Other")}
        self.assertEqual(self.ended(procs, {10: LABEL}), ([20, 21, 22, 23, 24, 25], {10: "Demo.app"}))
        self.assertEqual(self.ended({22: (500, "python3"), 23: (22, DEMO)}, {}), ([22, 23], {}))
        self.assertEqual(self.launchctl.call_count, 0, "nothing leads up to launchd: nothing to ask")

    def test_a_tool_an_app_carries_is_not_its_helper(self):
        """A forgotten `python3 -m http.server`, where python3 is the one of Xcode, which the session opened too."""
        lines = {20: XCODE_PYTHON + " -m http.server"}
        self.assertEqual(self.ended({10: (1, XCODE), 20: (1, XCODE_PYTHON)}, {10: LABEL}, lines=lines),
                         ([20], {10: "Xcode.app"}))

    def test_no_answer_from_launchd_spares_what_looks_like_an_app(self):
        procs = {10: (1, DEMO), 11: (10, DEMO_HELPER), 12: (1, DEMO_RENDERER), 20: (1, "node"), 21: (500, DEMO),
                 22: (1, PYTHON)}
        for name, answer in {"fails": mock.Mock(returncode=1, stdout=""), "is not there": NO_ANSWER,
                             "hangs": subprocess.TimeoutExpired("launchctl", 10),
                             "is asked over ssh": listing("12\t0\torg.example.service\n"),
                             "names only apps that quit": listing(f"-\t0\t{LABEL}\n")}.items():
            with self.subTest(launchctl=name):
                self.assertEqual(self.ended(procs, answer), ([20, 21, 22], dict.fromkeys((10, 11, 12), "Demo.app")))

    def test_no_answer_from_launchd_does_not_spare_a_tool_an_app_carries(self):
        lines = {20: XCODE_PYTHON + " -m http.server"}
        self.assertEqual(self.ended({20: (1, XCODE_PYTHON)}, NO_ANSWER, lines=lines), ([20], {}))

    def test_a_temporary_app_goes_with_the_session(self):
        for path in ("/private/tmp/x/Demo.app", "/private/var/folders/a/b/T/Demo.app", "/Users/x/maps/build/Demo.app",
                     "/Users/x/Library/Developer/Xcode/DerivedData/Maps-a/Build/Products/Debug/Demo.app",
                     "/Users/x/maps/node_modules/electron/dist/Electron.app"):
            procs = {10: (1, path + "/Contents/MacOS/Demo"), 11: (10, path + "/Contents/Frameworks/helper"), 30: (1, DEMO)}
            for answer in ({10: LABEL, 30: LABEL}, NO_ANSWER):
                self.assertEqual(self.ended(procs, answer), ([10, 11], {30: "Demo.app"}), path)
        for flag in (" --user-data-dir=/srv/x/profile", " --user-data-dir /srv/x/profile"):
            self.assertEqual(self.ended({10: (1, DEMO), 30: (1, DEMO)}, {10: LABEL, 30: LABEL}, lines={10: DEMO + flag}),
                             ([10], {30: "Demo.app"}))

    def test_a_profile_far_along_the_command_line_is_seen(self):
        """ps is asked for the whole line (-ww), not left to choose the width without a terminal."""
        line = DEMO + " --no-first-run --no-default-browser-check --remote-debugging-port=9333 --user-data-dir=/srv/x/profile"
        self.assertGreater(line.index("--user-data-dir"), 79)
        self.assertEqual(self.ended({10: (1, DEMO)}, {10: LABEL}, lines={10: line}), ([10], {}))

    def test_reap_finds_a_session_id_far_along_the_command_line(self):
        line = "/opt/x/versions/claude --input-format stream-json --output-format stream-json --verbose --resume 0a1b-session"
        self.assertGreater(line.index("0a1b-session"), 79)
        with self.no_proc(), mock.patch.object(posix.subprocess, "run", self.ps({10: line})), \
                mock.patch.object(posix.os, "kill", mock.Mock(side_effect=ProcessLookupError)) as killed:
            self.assertTrue(posix.reap(10, "0a1b-session"))
        self.assertEqual(killed.call_args_list, [mock.call(10, signal.SIGTERM)])

    def test_a_downloaded_app_and_a_near_name_are_not_temporary(self):
        for path in ("/private/var/folders/a/b/T/AppTranslocation/C-1/d/Demo.app", "/Users/x/Applications/Demo.app",
                     "/Users/x/Downloads/Demo.app", "/Applications/Build.app", "/Users/x/builder/Demo.app"):
            self.assertEqual(self.ended({10: (1, path + "/Contents/MacOS/Demo")}, {10: LABEL}),
                             ([], {10: path.rsplit("/", 1)[1]}))

    def test_an_app_that_is_a_script_is_its_bundle(self):
        """argv[0] is the interpreter then; the bundle is in the script's path."""
        for python in ("/opt/python/bin/python3", PYTHON):
            for flag in ("", "-E "):
                def line(folder):
                    return {10: f"{python} {flag}{folder}/Demo.app/Contents/MacOS/run"}
                for answer in ({10: LABEL}, NO_ANSWER):
                    with self.subTest(python=python, flag=flag, answer=answer):
                        self.assertEqual(self.ended({10: (1, python)}, answer, lines=line("/private/tmp/x")), ([10], {}))
                        self.assertEqual(self.ended({10: (1, python)}, answer, lines=line("/Applications")),
                                         ([], {10: "Demo.app"}))
        self.assertEqual(self.ended({10: (1, "/opt/x/run")}, {10: LABEL}), ([], {10: LABEL}))   # no bundle to name it by

    def test_an_app_among_the_arguments_of_a_script_is_not_its_bundle(self):
        """Only the script's own path counts, and that may have spaces."""
        demo = "/Applications/Demo.app/Contents/MacOS/Demo"
        for rest in (f"/srv/x/drive.js {demo}", f"/srv/x/drive.js --app={demo}", f"/srv/x/drive.js --app {demo}",
                     f"/srv/x/drive.js app={demo}", f"/srv/x/drive.js http://x{demo}", f"/srv/x/drive {demo}",
                     f"/srv/x/drive.js apps{demo}", f"--inspect /srv/x/drive.js {demo}"):
            with self.subTest(rest=rest):
                self.assertEqual(self.ended({10: (1, "node")}, NO_ANSWER, lines={10: "node " + rest}), ([10], {}))
        line = "/bin/sh /Users/x/My Apps/The Demo.app/Contents/MacOS/run " + demo
        self.assertEqual(self.ended({10: (1, "/bin/sh")}, NO_ANSWER, lines={10: line}), ([], {10: "The Demo.app"}))

    def test_what_a_claude_left_behind_is_never_an_app(self):
        """It is in the hub's process group, where `open` puts nothing: a server that lies inside an .app is stopped."""
        server = {10: (1, "/Applications/Demo.app/Contents/Helpers/mcp-server")}
        for answer in ({}, NO_ANSWER):
            self.assertEqual(self.ended(server, answer, orphans=True), ([10], {}))
            self.assertEqual(self.launchctl.call_count, 0)

    def test_a_service_outside_the_bundle_that_left_the_app_is_stopped(self):
        """A terminal's own server, a tmux started in its window: under launchd, and nothing tells whose they were."""
        procs = {10: (1, DEMO), 11: (10, "/opt/x/bin/tmux"), 20: (1, "/Users/x/Library/Demo/DemoServer"),
                 21: (1, "/opt/x/bin/tmux"), 22: (21, "python3")}
        self.assertEqual(self.ended(procs, {10: LABEL}), ([20, 21, 22], dict.fromkeys((10, 11), "Demo.app")))

    def test_an_app_that_shows_no_marker_is_told_by_what_it_started(self):
        """Its launcher is a script for /bin/sh, of which ps shows no environment: only what it started is marked."""
        procs = {10: (1, "/bin/sh"), 11: (10, DEMO), 12: (11, DEMO_HELPER), 20: (1, "/bin/sh"), 21: (20, "node")}
        lines = {10: "/bin/sh /Applications/Demo.app/Contents/MacOS/run", 20: "/bin/sh -c node"}
        for answer in ({10: LABEL}, NO_ANSWER):
            self.assertEqual(self.ended(procs, answer, hidden=(10, 20), lines=lines),
                             ([21], dict.fromkeys((11, 12), "Demo.app")))

    def test_a_helper_of_an_app_that_is_a_script_is_spared_too(self):
        """The crash handler left its parent; the app itself runs as an interpreter, so its bundle is in the script's path."""
        for shell, hidden in (("/bin/sh", (10,)), ("/opt/python/bin/python3", ())):
            procs = {10: (1, shell), 11: (10, DEMO), 14: (1, DEMO_CRASH), 20: (1, "/Applications/Near.app/Contents/MacOS/x")}
            with self.subTest(shell=shell):
                stopped, spared = self.ended(procs, {10: LABEL}, hidden=hidden,
                                             lines={10: shell + " /Applications/Demo.app/Contents/MacOS/run"})
                self.assertEqual((stopped, spared.get(14)), ([20], "Demo.app"))

    def test_an_app_the_hub_runs_in_spares_nothing(self):
        """A hub started in a terminal's window: the terminal is an app under launchd, and every session is below it."""
        procs = {10: (1, "/Applications/Terminal.app/Contents/MacOS/Terminal"), 11: (10, "/bin/zsh"), 12: (11, "python3"),
                 13: (12, "claude"), 14: (13, "node")}
        for answer in ({10: LABEL}, NO_ANSWER):
            self.assertEqual(self.ended(procs, answer, hidden=(10, 11), plain=(12,)), ([13, 14], {}))

    def test_the_rule_is_loaded_with_the_cleanup(self):
        """A hub that runs while its files are replaced (an update, a rollback) must not look for the file at a cleanup."""
        code = "import sys, platforms.posix; print('platforms.macapps' in sys.modules)"
        out = subprocess.run([sys.executable, "-c", code], cwd=os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), "True", out.stderr)


@unittest.skipUnless(sys.platform == "darwin", "macOS: the command line is read from ps")
class NotUtf8(unittest.TestCase):
    """Real processes under launchd with an argument that is not UTF-8 (a Latin-1 file name), read from the real ps."""
    def orphans(self, tag, *tails):
        """A sleeping Python per tail (its last arguments), each left to launchd. -> their pids"""
        leave = ("import subprocess as s, sys\n"
                 "print(s.Popen(sys.argv[1:], stdin=s.DEVNULL, stdout=s.DEVNULL, stderr=s.DEVNULL).pid)")
        pids = []
        for tail in tails:
            out = subprocess.run([sys.executable, "-c", leave, sys.executable, "-c", "import time; time.sleep(120)", *tail],
                                 env={**os.environ, TAG: tag}, capture_output=True, check=True, timeout=60).stdout
            pids.append(int(out))
            self.addCleanup(kill, pids[-1], time.time())
        self.assertTrue(until(lambda: all(posix._tags().get(p) == tag for p in pids)
                              and {parent for parent, _ in posix._procs(pids).values()} == {1}))
        return pids

    def test_such_an_argument_does_not_stop_the_cleanup(self):
        tag = f"odd{os.getpid()}@/hub"
        pids = self.orphans(tag, [b"\xff\xfe-odd"], ["plain"])
        self.assertEqual(posix.end_tagged(lambda value: value == tag), 2)
        self.assertTrue(until(lambda: not any(map(alive, pids))))

    def test_reap_takes_a_session_with_such_an_argument(self):
        session = f"0a1b-{os.getpid()}"
        pid, = self.orphans(f"reap{os.getpid()}@/hub", ["stream-json", session, b"\xff\xfe-odd"])
        self.assertTrue(posix.reap(pid, session))
        self.assertTrue(until(lambda: not alive(pid)))


@unittest.skipUnless(desktop(), "macOS with somebody signed in at the screen: `open` starts an app")
class RealApp(unittest.TestCase):
    """An app made by the test (this Python in a bundle, no window, not in the Dock), opened by the real `open`."""
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="opened-app-"))
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.host = StreamHost(self.dir)
        self.tag = self.host.tree_tag("a")
        self.app = os.path.join(self.dir, "Probe.app")
        contents = os.path.join(self.app, "Contents")
        self.binary = os.path.join(contents, "MacOS", "probe")
        os.makedirs(os.path.dirname(self.binary))
        framework = os.path.join(sys.base_prefix, "Resources", "Python.app", "Contents", "MacOS", "Python")
        shutil.copy2(framework if os.path.exists(framework) else os.path.realpath(sys.executable), self.binary)
        # where that Python looks for its own library
        os.symlink(os.path.join(sys.base_prefix, "lib"), os.path.join(contents, "lib"))   # portable: a macOS-only test
        with open(os.path.join(contents, "Info.plist"), "wb") as f:
            plistlib.dump({"CFBundleExecutable": "probe", "CFBundleIdentifier": f"org.example.probe{os.getpid()}",
                           "CFBundlePackageType": "APPL", "LSUIElement": True}, f)

    def start(self, *cmd):
        """Run cmd + a Python that starts a child and sleeps, under the session's marker. -> (its pid, the child's)"""
        note = tempfile.mktemp(dir=self.dir)
        code = ("import os, subprocess, sys, time\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])\n"
                f"open({note + '.new'!r}, 'w').write(f'{{os.getpid()}} {{p.pid}}'); os.rename({note + '.new'!r}, {note!r})\n"
                "time.sleep(120)")
        subprocess.run([*cmd, "-c", code], env={**os.environ, TAG: self.tag}, check=True, timeout=60)
        self.assertTrue(until(lambda: os.path.exists(note)), "the process did not start")
        with open(note) as f:
            pids = [int(x) for x in f.read().split()]
        for pid in pids:
            self.addCleanup(kill, pid, time.time())
        return pids

    def opened(self):
        return self.start("/usr/bin/open", "-g", "-n", self.app, "--args")

    def orphan(self, program):
        """A background command whose shell is gone: its parent is launchd."""
        leave = ("import subprocess as s, sys\n"
                 "s.Popen(sys.argv[1:], stdin=s.DEVNULL, stdout=s.DEVNULL, stderr=s.DEVNULL)")
        pids = self.start(sys.executable, "-c", leave, program)
        self.assertTrue(until(lambda: posix._procs(pids[:1])[pids[0]][0] == 1))
        return pids

    def test_an_opened_app_outlives_the_session_and_orphans_do_not(self):
        app, server, direct = self.opened(), self.orphan(sys.executable), self.orphan(self.binary)
        with mock.patch.object(macapps, "TEMP_FOLDERS", ()) if macapps else nullcontext():   # the test's own folder is a temporary one
            self.assertEqual(self.host.end_tree("a"), "ended 4, kept 2")
            self.assertTrue(until(lambda: not any(map(alive, server + direct))))
            self.assertTrue(all(map(alive, app)))
            self.assertEqual(sorted((pid, entry) for _, pid, _, entry in self.host.tree_kept),
                             sorted((pid, "Probe.app") for pid in app))
            self.host.shutdown(2.0, final=True)   # `hub stop`
            self.assertTrue(all(map(alive, app)))
            with mock.patch.object(macapps, "LAUNCHCTL", os.path.join(self.dir, "none")):   # launchd cannot be asked
                self.assertEqual(self.host.end_tree("a"), "ended 0, kept 2")
            self.assertTrue(all(map(alive, app)))
        self.assertEqual(self.host.end_tree("a"), "ended 2")   # where it really is, a temporary folder: a trial app
        self.assertTrue(until(lambda: not any(map(alive, app))))

    def test_an_app_whose_launcher_is_a_shell_script_outlives_the_session(self):
        launcher = os.path.join(os.path.dirname(self.binary), "run")
        with open(launcher, "w") as f:
            f.write('#!/bin/sh\n"$(dirname "$0")/probe" "$@"\n')
        os.chmod(launcher, 0o755)   # portable: a macOS-only test
        with open(os.path.join(self.app, "Contents", "Info.plist"), "rb+") as f:
            info = plistlib.load(f)
            f.seek(0)
            f.truncate()
            plistlib.dump({**info, "CFBundleExecutable": "run"}, f)
        app, server = self.opened(), self.orphan(sys.executable)
        with mock.patch.object(macapps, "TEMP_FOLDERS", ()) if macapps else nullcontext():
            self.assertEqual(self.host.end_tree("a"), "ended 2, kept 2")
        self.assertTrue(until(lambda: not any(map(alive, server))))
        self.assertTrue(all(map(alive, app)))
        self.assertEqual(self.host.end_tree("a"), "ended 2")   # the script's bundle is in a temporary folder
