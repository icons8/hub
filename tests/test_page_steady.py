"""The page stands still while the hub works. A snapshot comes about once a second; whatever a person points at or presses must
stay the same element through it: one put in anew under a resting mouse blinks (its hover starts over), one put in anew between
the press and the release drops the click.

Every screen is walked, by the page's own table of addresses (static/js/routes.js): a new screen is here from its first day. On
each one every element with a press or a hover rule is watched through the hub's events (tests/e2e/steady.js), then the mouse
rests on one of each and its colours are read frame by frame. What moves today is written down in tools/page_steady.json, and
the record may only get shorter: a new name is red, and so is one that no longer moves (tools/page_steady.py writes it down).
Dev only (tools/test.py DEV_ONLY): a hub's own edits are no reason to roll an update back."""
import json
import os
import sys
import unittest

import tests  # noqa: F401 — hide the machine's settings
from tests.test_web_e2e import PageInChrome  # noqa: F401 — a page module: tools/test.py knows one by this import and gives it a place among the browsers
from tests.fakes.steadyhub import CLASSIC, CLEAN, EVENTS, SteadyHub

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))

import page_steady  # noqa: E402

PHONE = (390, 844)


class Walk(SteadyHub):
    def walked(self, name, look, size=(1300, 900)):
        self.stand_hub()
        tour = self.open_hub(look, size)
        self.assertEqual([k for k in page_steady.EMPTY if tour.pop(k)], [], "an old address leads to a screen of its own: name it in the walk")
        self.assertEqual([k for k, addresses in tour.items() if not addresses], [], "a screen of the table is not on this hub: stand it in steadyhub.py")
        moves, builds = {}, {}
        for address in [a for addresses in tour.values() for a in addresses]:
            seen = self.walk(address)
            self.assertEqual(seen.pop("errors"), [], address)
            for x in seen.pop("stale"):
                self.assertEqual(x["kept"], x["anew"], f"{address}: a part kept what a build from nothing does not say")
            for event, got in seen.items():
                for x in got["found"]:
                    moves.setdefault(x, f"{address} ({event})")
            for f in set(seen["nothing"]["made"]) & set(seen["again"]["made"]):
                builds.setdefault(f, address)
        page_steady.check(self, name, moves, builds)

    def test_clean(self):
        self.walked("clean", CLEAN)

    def test_classic(self):
        self.walked("classic", CLASSIC)

    def test_clean_on_a_phone(self):
        self.walked("phone", CLEAN, PHONE)


class UnderTheMouse(SteadyHub):
    """The mouse rests on one element of each name, screen by screen; those the record knows are left out."""

    def rested(self, look, part):
        self.stand_hub()
        tour = self.open_hub(look)
        known = {x.split(" ", 1)[1] for x in page_steady.load()["clean"]["moves"]}
        bad, met = [], set()
        for n, address in enumerate(a for addresses in tour.values() for a in addresses):
            if n % 2 != part:
                continue
            there = self.page(*self.at(address), {"eval": "window.__steady.names()"})[-1]["eval"]
            new = [k for k in there if k not in met and k not in known]
            met |= set(new)
            steps = []
            for k in new:
                steps += [{"rest": f"window.__steady.point({json.dumps(k)})"}, {"sleep": 220}, {"eval": f"window.__steady.under({json.dumps(EVENTS)})"},
                          {"until": "window.__got", "ms": 15000}]
            for k, got in zip(new, self.page(*steps)[3::4] if steps else []):
                r = got["until"].get("v") or got["until"]
                # two frames: the browser finds what is under a mouse that has not moved a frame after the page has moved
                if not r.get("gone") and (r.get("lost", 9) > 2 or r.get("looks") != 1 or r["swapped"]):
                    bad.append(f"{address}: {k}: {r}")
        self.assertGreater(len(met), 25, met)
        self.assertEqual(bad, [], "\n".join(bad))

    def test_the_screens_one(self):
        self.rested(CLEAN, 0)

    def test_the_screens_two(self):
        self.rested(CLEAN, 1)


class Record(unittest.TestCase):
    def test_a_new_name_and_a_stale_one_are_both_red(self):
        had = {"clean": {"moves": ["replaced head: a.x"], "builds": ["js/a.js"]}}
        self.assertEqual(page_steady.compare(had["clean"], {"replaced head: a.x": ""}, {"js/a.js": ""}), ([], []))
        new, gone = page_steady.compare(had["clean"], {"moved list: li": "#/s/a (own)"}, {"js/a.js": "", "js/b.js": "#/s/a"})
        self.assertEqual(new, ["moved list: li — #/s/a (own)", "builds with nothing new: js/b.js — #/s/a"])
        self.assertEqual(gone, ["replaced head: a.x"])


def load_tests(loader, standard, pattern):
    """Only its own tests: the classes inherit the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(c(n) for c in (Walk, UnderTheMouse, Record) for n in c.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
