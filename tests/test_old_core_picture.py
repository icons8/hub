"""A hub taken back to the last release without pictures of directions reads what the newer core wrote: the events with a
`picture` in the journal and the state with own_picture. Nothing is refused and the emoji of a direction is the same."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import subprocess
import sys
import tempfile
import unittest

import platforms
from core import reducer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BEFORE = "v1.20.3"
PARTS = ("core", "platforms", "modules", "i18n", "hosts")
OWNER = {"channel": "web", "owner": True}
PICTURE = {"id": "aaaaaaaaaaaa", "name": "rocket"}
READ = """
import json, sys
sys.path.insert(0, "")
from core import reducer
told = json.load(sys.stdin)
st, refused = told["state"] or reducer.empty(), []
for ev in told["events"]:
    st, _, why = reducer.reduce(st, ev)
    refused += [str(why)] if why else []
s = st["sessions"]["maps"]
print(json.dumps({"refused": refused, "emoji": s.get("own_icon"), "file": reducer.__file__}))
"""


def released():
    try:
        return subprocess.run(["git", "cat-file", "-e", f"{BEFORE}:core/reducer.py"], cwd=ROOT, capture_output=True).returncode == 0
    except OSError:
        return False


def events(*looks, start=1):
    said = [("session.requested", {"cwd": "/w", "session_id": "s-m"}), ("session.started", {})] if start == 1 else []
    return [{"seq": n, "ts": 1000 + n, "type": t, "entity": "maps", "data": {**d, **OWNER}}
            for n, (t, d) in enumerate([*said, *(("session.iconed", x) for x in looks)], start)]


@unittest.skipUnless(released(), f"no {BEFORE} in this clone")
class EarlierCore(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tree = tempfile.mkdtemp(prefix="hub-oldcore-")
        cls.addClassCleanup(platforms.current.rmtree, cls.tree)
        have = [p for p in PARTS if subprocess.run(["git", "cat-file", "-e", f"{BEFORE}:{p}"], cwd=ROOT, capture_output=True).returncode == 0]
        packed = subprocess.run(["git", "archive", BEFORE, "--", *have], cwd=ROOT, check=True, capture_output=True).stdout
        subprocess.run(["tar", "-x", "-C", cls.tree], input=packed, check=True)

    def read(self, evs, state=None):
        r = subprocess.run([sys.executable, "-B", "-c", READ], cwd=self.tree, input=json.dumps({"state": state, "events": evs}),
                           capture_output=True, text=True, encoding="utf-8", env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout)
        self.assertEqual(os.path.realpath(os.path.join(self.tree, got.pop("file"))),
                         os.path.realpath(os.path.join(self.tree, "core", "reducer.py")), "the earlier core, not this tree's")
        return got

    # what the page server writes: a pick names the emoji as it is (iconsearch.choose)
    PICK, BACK = {"icon": "🦊", "picture": PICTURE}, {"icon": "🦊", "picture": None}

    def test_the_journal(self):
        for looks in ((self.PICK,), (self.PICK, self.BACK)):
            self.assertEqual(self.read(events({"icon": "🦊"}, *looks)), {"refused": [], "emoji": "🦊"})
        self.assertEqual(self.read(events({"icon": None, "picture": PICTURE})), {"refused": [], "emoji": None})

    def test_the_state(self):
        st = reducer.empty()
        for ev in events(self.PICK):
            st, _, why = reducer.reduce(st, ev)
            self.assertIsNone(why)
        self.assertEqual(st["sessions"]["maps"]["own_picture"]["id"], PICTURE["id"])
        self.assertEqual(self.read([], st), {"refused": [], "emoji": "🦊"})
        self.assertEqual(self.read(events({"icon": "🚀"}, start=10), st), {"refused": [], "emoji": "🚀"})


if __name__ == "__main__":
    unittest.main()
