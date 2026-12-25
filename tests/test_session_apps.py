"""macOS: an app a session opened (`open -a Notes`) outlives the session (2026-12-25). `open` hands the caller's
environment to the app, so the app carries the session's tree marker (platforms.TREE_ENV), and the cleanup of a session
that left for good closed it like a forgotten dev server: a meeting recorder was stopped this way. Its parent is launchd, as
with every orphaned command of the session, so the parent tells nothing: launchd's own list of jobs does."""
import tests  # noqa: F401 — hide the machine's settings
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import nullcontext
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
NOTES = "/Applications/Notes.app/Contents/MacOS/Notes"
NOTES_HELPER = "/Applications/Notes.app/Contents/Frameworks/Helper.app/Contents/MacOS/Helper"
NOTES_CRASH = "/Applications/Notes.app/Contents/Frameworks/crash_handler"
PYTHON = "/opt/x/Python.framework/Versions/3.12/Resources/Python.app/Contents/MacOS/Python"   # macOS's python3 is an .app
LABEL = "application.org.example.notes.1.2"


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
    def ended(self, procs, jobs, unmarked=(), args=None, system="darwin"):
        """procs: {pid: (parent, argv[0])}; jobs: {pid: label} of launchd, or what running launchctl gives instead (a result,
        an error). -> (the pids stopped, {pid spared: what for})"""
        if isinstance(jobs, dict):
            jobs = listing("".join(f"{pid}\t0\t{label}\n" for pid, label in jobs.items()))
        self.launchctl = mock.Mock(side_effect=[jobs])
        stopped, kept = [], []
        with mock.patch.object(sys, "platform", system), \
                mock.patch.object(posix, "_tags", lambda: {p: "a@/hub" for p in procs if p not in unmarked}), \
                mock.patch.object(posix, "_parents", lambda: {1}), \
                mock.patch.object(posix, "_running", lambda pid: False), \
                mock.patch.object(posix, "_procs", lambda pids: {p: procs[p] for p in pids}), \
                mock.patch.object(posix, "_table", lambda: {p: (parent, p) for p, (parent, _) in procs.items()}), \
                mock.patch.object(posix, "command_line", lambda p: procs[p][1] + (args or {}).get(p, "")), \
                mock.patch.object(posix.subprocess, "run", self.launchctl), \
                mock.patch.object(posix.os, "kill", lambda pid, sig: stopped.append(pid)):
            count = posix.end_tagged(lambda tag: tag == "a@/hub", kept=kept)
        self.assertEqual(count, len(stopped))
        return sorted(stopped), {pid: what for pid, _, what, _ in kept}

    def test_an_opened_app_is_spared_with_its_helpers(self):
        procs = {10: (1, NOTES), 11: (10, NOTES_HELPER), 12: (10, "/bin/sh"), 13: (12, "python3"), 14: (1, NOTES_CRASH)}
        # 12: ps shows no environment of macOS's own binaries, so it is not among the marked, and 13 is reached through it
        self.assertEqual(self.ended(procs, {10: LABEL}, unmarked=(12,)), ([], dict.fromkeys((10, 11, 13, 14), "Notes.app")))
        self.assertEqual(self.launchctl.call_count, 1)
        self.assertEqual(self.ended(procs, {10: LABEL}, unmarked=(12,), system="linux"), ([10, 11, 13, 14], {}))
        self.assertEqual(self.launchctl.call_count, 0)

    def test_the_sessions_own_processes_are_not(self):
        procs = {10: (1, NOTES), 20: (1, "node"), 21: (20, "node"), 22: (500, "python3"),
                 23: (1, NOTES), 24: (23, NOTES_HELPER),            # the binary of the same app, run directly
                 25: (1, "/Applications/Other.app/Contents/MacOS/Other")}
        self.assertEqual(self.ended(procs, {10: LABEL}), ([20, 21, 22, 23, 24, 25], {10: "Notes.app"}))
        self.assertEqual(self.ended({22: (500, "python3"), 23: (22, NOTES)}, {}), ([22, 23], {}))
        self.assertEqual(self.launchctl.call_count, 0, "nothing under launchd: nothing to ask")

    def test_no_answer_from_launchd_spares_what_looks_like_an_app(self):
        procs = {10: (1, NOTES), 11: (10, NOTES_HELPER), 20: (1, "node"), 21: (500, NOTES), 22: (1, PYTHON)}
        for name, answer in {"fails": mock.Mock(returncode=1, stdout=""), "is not there": OSError(),
                             "hangs": subprocess.TimeoutExpired("launchctl", 10),
                             "is asked over ssh": listing("12\t0\torg.example.service\n"),
                             "names only apps that quit": listing(f"-\t0\t{LABEL}\n")}.items():
            with self.subTest(launchctl=name):
                self.assertEqual(self.ended(procs, answer), ([20, 21, 22], {10: "Notes.app", 11: "Notes.app"}))

    def test_a_temporary_app_goes_with_the_session(self):
        for path in ("/private/tmp/x/Demo.app", "/private/var/folders/a/b/T/Demo.app", "/Users/x/maps/build/Demo.app",
                     "/Users/x/Library/Developer/Xcode/DerivedData/Maps-a/Build/Products/Debug/Demo.app",
                     "/Users/x/maps/node_modules/electron/dist/Electron.app"):
            procs = {10: (1, path + "/Contents/MacOS/Demo"), 11: (10, path + "/Contents/Frameworks/helper"), 30: (1, NOTES)}
            for answer in ({10: LABEL, 30: LABEL}, OSError()):
                self.assertEqual(self.ended(procs, answer), ([10, 11], {30: "Notes.app"}), path)
        for flag in (" --user-data-dir=/srv/x/profile", " --user-data-dir /srv/x/profile"):
            self.assertEqual(self.ended({10: (1, NOTES), 30: (1, NOTES)}, {10: LABEL, 30: LABEL}, args={10: flag}),
                             ([10], {30: "Notes.app"}))

    def test_a_downloaded_app_and_a_near_name_are_not_temporary(self):
        for path in ("/private/var/folders/a/b/T/AppTranslocation/C-1/d/Demo.app", "/Users/x/Applications/Demo.app",
                     "/Users/x/Downloads/Demo.app", "/Applications/Build.app", "/Users/x/builder/Demo.app"):
            self.assertEqual(self.ended({10: (1, path + "/Contents/MacOS/Demo")}, {10: LABEL}),
                             ([], {10: path.rsplit("/", 1)[1]}))

    def test_an_app_that_is_a_script_is_named_by_its_job(self):
        self.assertEqual(self.ended({10: (1, "/opt/python/bin/python3")}, {10: LABEL}), ([], {10: LABEL}))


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
