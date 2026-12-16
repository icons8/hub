"""The page tests need Node 22+ (global WebSocket and navigator): `testchrome.node()` picks a new enough node from PATH or
the usual places (nvm, Homebrew; on Windows nvm-windows and Program Files), or says why there is none, instead of a dozen
red tests with "WebSocket is not defined"."""
import tests  # noqa: F401 — so the machine's own settings are not picked up
import ntpath
import os
import stat
import tempfile
import unittest
from unittest import mock

import platforms
from modules.testchrome import chrome

WINDOWS = os.name == "nt"
KEPT = ("SYSTEMROOT", "PATHEXT", "COMSPEC")   # Windows finds and starts a .cmd with these


def fake_node(folder, version, banner=""):
    """A program `node` in folder that prints version (after banner, if any); the path to launch: a shell script, on
    Windows a node.cmd (shebangs mean nothing there, and `which` finds a program by its extension)."""
    os.makedirs(folder, exist_ok=True)
    if WINDOWS:
        path = os.path.join(folder, "node.cmd")
        with open(path, "w") as f:
            f.write("@echo off\n" + (f"echo {banner}\n" if banner else "") + f"echo {version}\n")
        return path
    path = os.path.join(folder, "node")
    with open(path, "w") as f:
        f.write("#!/bin/sh\n" + (f"echo '{banner}'\n" if banner else "") + f"echo {version}\n")
    os.chmod(path, os.stat(path).st_mode | stat.S_IXUSR)
    return path


def same_path(a, b, normcase=os.path.normcase):
    """The same file by the platform's own rule: Windows `which` builds the name from PATHEXT (upper case by default)
    and answers node.CMD for a node.cmd on disk."""
    return bool(a) and bool(b) and normcase(a) == normcase(b)


class NodePick(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.bin = os.path.join(self.tmp, "bin")
        self.nvm = os.path.join(self.tmp, "home", ".nvm", "versions", "node")
        self.env = {"PATH": self.bin, "HOME": os.path.join(self.tmp, "home"),
                    **{k: os.environ[k] for k in KEPT if k in os.environ}}
        self.assertTrue(hasattr(chrome, "find_node"), "testchrome has no find_node(): the page tests take whatever node is first in PATH")

    def nvm_node(self, version):
        return fake_node(os.path.join(self.nvm, version, "bin"), version)

    def pick(self, look=None):
        places = [os.path.join(self.nvm, "*", "bin", "node.cmd" if WINDOWS else "node")]
        with mock.patch.dict(os.environ, self.env, clear=True), \
                mock.patch.object(chrome, "node_places", lambda: places):
            return (look or chrome.find_node)()

    def assertPicked(self, got, path, normcase=os.path.normcase):
        self.assertIsNone(got[1])
        self.assertTrue(same_path(got[0], path, normcase), f"picked {got[0]!r}, expected {path!r}")

    def test_a_new_enough_node_on_the_path_is_taken(self):
        path = fake_node(self.bin, "v22.1.0")
        self.assertPicked(self.pick(), path)

    def test_an_old_node_on_the_path_gives_way_to_a_newer_one_from_nvm(self):
        fake_node(self.bin, "v20.19.2")
        newer = self.nvm_node("v24.5.0")
        self.nvm_node("v22.3.0")
        self.assertPicked(self.pick(), newer)

    def test_a_path_that_differs_only_by_the_case_of_its_suffix_is_the_same_node_on_windows(self):
        # what Windows does, replayed anywhere: `which` answers ...\node.CMD (PATHEXT=.COM;.EXE;.BAT;.CMD) for node.cmd
        written = ntpath.join("C:\\tmp", "bin", "node.cmd")
        answered = ntpath.join("C:\\tmp", "bin", "node.CMD")
        with mock.patch.object(chrome.shutil, "which", lambda name: answered), \
                mock.patch.object(chrome.os, "access", lambda path, mode: True), \
                mock.patch.object(chrome, "_node_version", lambda path: ((22, 1, 0), "v22.1.0")):
            got = self.pick()
        self.assertEqual(got, (answered, None))
        self.assertNotEqual(got[0], written)   # a plain == is what was red on Windows
        self.assertPicked(got, written, normcase=ntpath.normcase)
        self.assertFalse(same_path(ntpath.join("C:\\tmp", "other", "node.CMD"), written, ntpath.normcase))

    def test_only_an_old_node_is_a_named_reason(self):
        fake_node(self.bin, "v20.19.2")
        self.assertEqual(self.pick(), (None, "Node 22 or newer is needed for the page tests; found v20.19.2"))

    def test_no_node_is_a_named_reason(self):
        self.assertEqual(self.pick(), (None, "Node 22 or newer is needed for the page tests; no node found"))

    def test_the_version_is_read_after_a_wrappers_own_line(self):
        path = fake_node(self.bin, "v22.1.0", banner="Now using node 22")
        self.assertPicked(self.pick(), path)

    def test_the_answer_is_looked_up_once_for_all_the_modules_that_ask(self):
        path = fake_node(self.bin, "v22.1.0")
        chrome.node.cache_clear()
        self.addCleanup(chrome.node.cache_clear)
        with mock.patch.object(chrome, "find_node", wraps=chrome.find_node) as looked:
            got = [self.pick(chrome.node) for _ in range(10)]
        self.assertEqual(looked.call_count, 1)
        self.assertEqual(len(set(got)), 1)
        self.assertPicked(got[0], path)


class NodePlaces(unittest.TestCase):
    def test_windows_places_come_from_its_folders_and_an_unset_one_is_left_out(self):
        got = chrome.node_places(windows=True, environ={"APPDATA": "A", "ProgramFiles": "P"})
        self.assertIn(os.path.join("A", "nvm", "v*", "node.exe"), got)
        self.assertIn(os.path.join("P", "nodejs", "node.exe"), got)
        self.assertEqual([p for p in got if not p.startswith(("A", "P"))], [])   # no LOCALAPPDATA, no NVM_HOME: no pattern

    def test_macos_and_linux_places_are_under_the_home_and_the_system_folders(self):
        got = chrome.node_places(windows=False)
        self.assertIn(os.path.expanduser("~/.nvm/versions/node/*/bin/node"), got)
        self.assertIn("/usr/local/bin/node", got)


class SkipReason(unittest.TestCase):
    WHY = "Node 22 or newer is needed for the page tests; found v20.19.2"

    def test_only_node_missing_has_no_chrome_install_hint(self):
        self.assertEqual(chrome.missing("/x/chrome", self.WHY), self.WHY)

    def test_only_chrome_missing_is_its_install_hint(self):
        self.assertEqual(chrome.missing(None, None), chrome.INSTALL)

    def test_both_missing_names_both(self):
        self.assertEqual(chrome.missing(None, self.WHY), f"{self.WHY}; {chrome.INSTALL}")


if __name__ == "__main__":
    unittest.main()
