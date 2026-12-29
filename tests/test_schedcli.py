"""`hub schedule show <id>`: one job in full, the same text as `hub schedule list --full` has for it (core/schedcli.py)."""
import tests  # noqa: F401 — do not see the machine's settings
import json
import unittest

from core import i18n
from tests import test_cli_edges
from tests.test_cli_edges import OWN

LONG = "look at the tiles " + "x" * 300 + " # the end"


class ScheduleShow(test_cli_edges.Base):
    def setUp(self):
        super().setUp()
        for jid, spec in (("maps-1", {"session": "a", "prompt": LONG, "check": "test -s " + "y" * 300,
                                      "check_timeout": 30}),
                          ("maps-2", {"session": "a", "prompt": "another job"}),
                          ("maps-3", {"command": "true " + LONG}), ("maps-4", {"session": "b", "prompt": "fourth"}),
                          ("gate", {"command": "true"})):
            self.j.append("schedule.set", jid, {"every": "1h", **spec, **OWN})
        self.j.append("schedule.remove_requested", "maps-2", OWN)

    def show(self, *args):
        r = self.hub("schedule", "show", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_each_job_is_what_the_full_list_prints_for_it(self):
        # an agent that needed one job read the whole list: a hundred thousand characters on a big hub
        ids = ("gate", "maps-1", "maps-2", "maps-3", "maps-4")
        self.assertEqual("".join(self.show(i) for i in ids), self.hub("schedule", "list", "--all", "--full").stdout)
        one = self.show("maps-1")
        self.assertIn(LONG, one)
        self.assertIn("y" * 300, one)
        self.assertNotIn("maps-3", one)

    def test_a_removed_job_is_shown_with_its_state(self):
        self.assertNotIn("maps-2", self.hub("schedule", "list").stdout)
        self.assertIn("another job", self.show("maps-2"))
        self.assertEqual(json.loads(self.show("maps-2", "--json"))["state"], "removed")

    def test_json_is_the_record_of_that_job(self):
        got = json.loads(self.show("--json", "maps-1"))
        self.assertEqual((got["id"], got["session"], got["prompt"], got["check_timeout"], got["state"]),
                         ("maps-1", "a", LONG, 30, "active"))

    def test_an_unknown_id_is_refused_with_the_closest_three(self):
        r = self.hub("schedule", "show", "maps-9")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn(i18n.t("core.machines.job_absent"), r.stderr)
        near = r.stderr.strip().splitlines()[-1].split("closest:")[1].split(",")
        self.assertEqual(len(near), 3)
        self.assertTrue(all(x.strip().startswith("maps-") for x in near), near)

    def test_nothing_close_names_the_list_only(self):
        r = self.hub("schedule", "show", "zzzzqqqq", "--json")
        self.assertEqual((r.returncode, r.stdout), (1, ""))
        self.assertIn("hub schedule list", r.stderr)
        self.assertNotIn("closest", r.stderr)

    def test_without_an_id_the_command_is_refused(self):
        self.assertNotEqual(self.hub("schedule", "show").returncode, 0)


if __name__ == "__main__":
    unittest.main()
