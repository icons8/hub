"""A program of the machine with an argument that is not UTF-8 (a Latin-1 file name) in what `ps` lists. A strict decoding
raised UnicodeDecodeError for the whole list: the browser part ended on it at every start, the sweep of test Chromes
raised. The process here is a real one, read from the real ps."""
import tests  # noqa: F401 — keeps the machine's settings out
import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

from modules.browser import run
from modules.cloudflare import cloudflared
from modules.testchrome import litter

FAKE = "/x/Google Chrome --remote-debugging-port=9222 --user-data-dir="


@unittest.skipIf(os.name == "nt" or not shutil.which("ps"), "the processes are listed by ps")
class NotUtf8(unittest.TestCase):
    def child(self, *tail):
        """A Python that waits, with these last arguments; stopped after the test. Returned once it runs its program."""
        p = subprocess.Popen([sys.executable, "-c", "print(flush=True); input()", *tail], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE)
        def stop():
            p.kill()
            p.communicate()
        self.addCleanup(stop)
        p.stdout.readline()
        return p.pid

    def test_the_browser_part_lists_the_processes(self):
        pid = self.child("ours", b"\xff")
        got = dict(run.listed())
        self.assertIn(" ours ", got[pid])
        self.assertIn(os.getpid(), got)

    def test_a_profile_whose_name_is_not_utf8_is_nobody_elses(self):
        """What replaces the bytes is a character of its own: the profile beside it is not found by the shorter name."""
        pid = self.child(b"--user-data-dir=/p/vm\xff", b"--remote-debugging-port=9222")
        procs = [(p, c) for p, c in run.listed() if p == pid]
        self.assertEqual(len(procs), 1)
        for profile in ("/p/vm", "/p/vm\xff", "/p/v"):   # not "/p/vm?": the ps of Linux prints such a byte as «?» itself
            with self.subTest(profile=profile):
                self.assertIsNone(run.running(profile, procs))
        self.assertEqual(run.running("/p/vm", [*procs, (7, FAKE + "/p/vm")]), 7)

    def test_the_sweep_of_test_chromes_reads_them(self):
        pid = self.child("ours", b"\xff")
        self.assertTrue(any(line.split()[0] == str(pid) for line in litter._ps_pids().splitlines()))
        self.assertIsNotNone(litter.chrome_starts())
        uid, command = litter._ps_one(pid)
        self.assertEqual(uid, os.getuid())
        self.assertIn(" ours ", command)
        # both looks at one process are the same text: _stop_chromes compares them right before the signal
        self.assertIn(command, [line.strip().partition(" ")[2].strip() for line in litter._ps_pids().splitlines()])

    def test_the_tunnel_program_is_told_by_its_line(self):
        pid = self.child("/state/cloudflared-ours", b"\xff")
        with mock.patch.object(cloudflared.os.path, "isdir", lambda path: False):   # as on macOS: no /proc
            self.assertTrue(cloudflared._runs(pid, "/state/cloudflared-ours"))
            self.assertFalse(cloudflared._runs(pid, "/state/cloudflared-other"))
