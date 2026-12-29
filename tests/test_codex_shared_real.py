"""The codex of this machine keeps a sign-in shared by a link (tools/codex_shared_compat.py: the sign-in, its issuer and the
model are stand-ins, both Codex folders are the test's): one process refreshes and the other goes on, both refresh at one
moment and both go on, the link stays a link."""
import tests  # noqa: F401 — ignore this machine's settings
import os
import tempfile
import unittest

import platforms
from tests.test_critic_scope import real_codex
from tools import codex_shared_compat


@unittest.skipUnless(real_codex(), "no codex here")
class Shared(unittest.TestCase):
    def test_a_refresh_goes_through_the_link(self):
        run = os.path.realpath(tempfile.mkdtemp(prefix="codex-shared-"))
        self.addCleanup(platforms.current.rmtree, run)
        got = codex_shared_compat.problems(real_codex(), run)
        if got and all(p.startswith(codex_shared_compat.codex_compat.NOTE) for p in got):
            self.skipTest(got[0])   # no right to make a link here: a code signs the hub in
        self.assertEqual(got, [])


if __name__ == "__main__":
    unittest.main()
