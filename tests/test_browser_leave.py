"""`hub uninstall` closes the agents' Chrome of its hub (modules/browser/leave.py): Chrome is started apart from hub-up and
outlives it, and a hub taken off with its data left it running for good — on its port, making the profile's folder again
in the deleted state. Another hub's Chrome and a person's own stay."""
import tests  # noqa: F401 - keeps the machine's settings out
import http.client
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from core import i18n, uninstall
from modules.browser import leave
from platforms import listing
from tests import waiting

# a Chrome that answers nothing and writes into its profile all the time, as a live one does
CHROME = ("import os, sys, time\n"
          "d = sys.argv[1].split('=', 1)[1]\n"
          "while True:\n"
          "    os.makedirs(d, exist_ok=True)\n"
          "    open(os.path.join(d, 'Local State'), 'w').close()\n"
          "    time.sleep(0.05)\n")


class Goes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hub-leave-")
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state = os.path.join(self.tmp, "my hub")
        os.makedirs(os.path.join(self.state, "hub-home"))
        with open(os.path.join(self.state, "hub-home", "CLAUDE.md"), "w") as f:
            f.write("x\n")
        self.fake = os.path.join(self.tmp, "chrome.py")
        with open(self.fake, "w") as f:
            f.write(CHROME)
        cfg = mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": os.path.join(self.tmp, "config")})
        cfg.start()
        self.addCleanup(cfg.stop)

    def chrome(self, profile, *more):
        p = platforms.current.popen_detached([sys.executable, self.fake, f"--user-data-dir={profile}", *more],
                                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(p.wait, 30)
        self.addCleanup(lambda: p.poll() is None and platforms.current.kill_detached(p, hard=True))
        self.assertTrue(waiting.until(lambda: os.path.exists(os.path.join(profile, "Local State")), 30))
        return p

    def test_the_hubs_chrome_goes_with_its_folder_and_no_other(self):
        ours = self.chrome(os.path.join(self.state, "browsers", "mac"))
        other = self.chrome(os.path.join(self.tmp, "my hub2", "browsers", "mac"))   # a path that begins the same way
        person = self.chrome(os.path.join(self.tmp, "Chrome"))
        said = []
        bad = uninstall.execute([{"do": "halt", "path": self.state, "what": "stop"},
                                 {"do": "tree", "path": self.state, "what": "state"}], say=said.append)
        self.assertEqual(bad, 0, said)
        self.assertIsNotNone(ours.wait(10))
        self.assertEqual((other.poll(), person.poll()), (None, None))
        self.assertFalse(os.path.exists(self.state))


class Whose(unittest.TestCase):
    def test_a_profile_in_the_state_folder_or_the_settings_profile_on_its_port(self):
        cfg = {"browsers": {"own": {"kind": "local", "port": 9240, "profile": "/home/x/profile"},
                            "far": {"kind": "remote", "url": "http://127.0.0.1:9250"}}}
        with mock.patch.object(leave.os.path, "realpath", lambda p: "/private" + p):
            got = leave.chromes("/st/maps", cfg, [
                (11, "/opt/chrome --user-data-dir=/st/maps/browsers/mac --remote-debugging-port=9231"),
                (12, "/opt/chrome --type=renderer --user-data-dir=/st/maps/browsers/mac"),
                (13, "/opt/chrome --user-data-dir=/st/maps2/browsers/mac --remote-debugging-port=9232"),
                (14, "/opt/chrome --user-data-dir=/private/st/maps/browsers/old"),   # no longer in the settings
                (15, "/opt/chrome --user-data-dir=/home/x/profile --remote-debugging-port=9240"),
                (16, "/opt/chrome --user-data-dir=/home/x/profile"),                 # a person opened that profile
                (17, "/opt/chrome --remote-debugging-port=9250"),                    # a tunnel's end, another machine's
                (19, "sh -c /opt/chrome --user-data-dir=/st/maps/browsers/mac --version; hub uninstall --purge --yes"),
                (18, '"C:\\x\\chrome.exe" "--user-data-dir=/st/maps/my browsers/mac"'),
                (20, "/usr/lib/chromium/chromium --no-default-browser-check --user-data-dir=/st/maps/b"),   # a wrapper's flags
        ])
        self.assertEqual(sorted(got), [11, 14, 15, 18, 20])

    def test_a_port_another_program_was_started_on_is_not_asked(self):
        asked = []
        ours = {11: "/opt/chrome --user-data-dir=/st/a --remote-debugging-port=9231",
                12: "/opt/chrome --user-data-dir=/st/b --remote-debugging-port=9232"}
        procs = [*ours.items(), (14, "bash -c /opt/chrome --remote-debugging-port=9231 & hub uninstall"),
                 (13, "/opt/chrome --user-data-dir=/home/x/own --remote-debugging-port=9232")]
        leave.ask(ours, procs, close=asked.append)
        self.assertEqual(asked, ["http://127.0.0.1:9231"])

    def test_one_that_closes_itself_is_not_stopped_and_one_that_stays_is(self):
        for stays in (False, True):
            alive, stopped = [True], []
            plat = mock.Mock(process_start=lambda pid: 5, alive=lambda pid: alive[0],
                             stop_processes=lambda pids: stopped.extend(pids) or [])
            with mock.patch.object(leave.platforms, "current", plat), \
                    mock.patch.object(listing, "processes",
                                      lambda: [(11, "/opt/chrome --user-data-dir=/st/maps/b --remote-debugging-port=9231")]), \
                    mock.patch.object(leave, "ask", lambda ours, procs, s=stays: alive.__setitem__(0, s) or ["9231"]):
                self.assertEqual(leave.stop("/st/maps", {}, wait=0.3), [])
            self.assertEqual(stopped, [11] if stays else [])

    def test_a_wrong_browser_in_the_settings_does_not_hide_the_profiles_of_the_state_folder(self):
        cfg = {"browsers": {"mac": {"kind": "local"}, "x": {"kind": "local", "port": "abc"}, "y": 5,
                            "z": {"kind": "local", "profile": 5}, "own": {"kind": "local", "port": 9240, "profile": "/home/x/p"}}}
        self.assertEqual(sorted(leave.chromes("/st/maps", cfg, [
            (11, "/opt/chrome --user-data-dir=/st/maps/browsers/mac"),
            (12, "/opt/chrome --user-data-dir=/home/x/p --remote-debugging-port=9240")])), [11, 12])

    def test_a_port_that_answers_no_http_is_not_asked_and_breaks_nothing(self):
        with mock.patch.object(leave.browsers, "close_browser", side_effect=http.client.BadStatusLine("x")):
            self.assertEqual(leave.ask({11: "/opt/chrome --user-data-dir=/st/a --remote-debugging-port=9231"}, []), [])

    def test_processes_that_cannot_be_listed_stop_nothing_and_it_is_said(self):
        state = tempfile.mkdtemp(prefix="hub-leave-")
        self.addCleanup(platforms.current.rmtree, state)
        with mock.patch.object(listing, "processes", lambda: None):
            self.assertIsNone(leave.stop(state, {}))
            self.assertEqual(uninstall.stop_browsers(state), [])   # this hub never had a browser
            os.makedirs(os.path.join(state, "browsers"))
            self.assertEqual(uninstall.stop_browsers(state), [i18n.t("cli.uninstall.chrome_left")])

    def test_a_second_hub_does_not_take_the_default_hubs_settings_for_its_own(self):
        got = []
        with mock.patch.object(leave, "stop", lambda state, cfg: got.append(cfg) or []), \
                mock.patch.object(uninstall, "standard_settings", lambda folder, home: True), \
                mock.patch.object(uninstall, "marked", lambda state: there), \
                mock.patch("core.catalog.load_config", lambda state: {"browsers": {"mac": {}}}):
            for default, there in ((False, True), (True, True), (False, False)):   # the last: the only hub, its state elsewhere
                with mock.patch.object(uninstall, "_is_default", lambda state, home, d=default: d):
                    uninstall.stop_browsers("/st/maps")
        self.assertEqual(got, [{}, {"browsers": {"mac": {}}}, {"browsers": {"mac": {}}}])


class Listing(unittest.TestCase):
    def test_this_process_is_there_with_its_command_line(self):
        self.assertIn("python", dict(listing.processes())[os.getpid()].lower())

    def test_windows_lines_are_read_as_utf8(self):
        name = "".join(map(chr, (0x3b1, 0x3b2)))
        out = f"\r\n  12 \"C:\\{name}\\chrome.exe\" --x\r\nnoise\r\n".encode("utf-8-sig")
        with mock.patch.object(listing.os.path, "isdir", lambda p: False), \
                mock.patch.object(listing.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, out, b"")):
            self.assertEqual(listing.processes(), [(12, f"\"C:\\{name}\\chrome.exe\" --x")])


if __name__ == "__main__":
    unittest.main()
