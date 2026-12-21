"""Only an explicit boolean may change the delivery protocol on a new start."""
import unittest
from types import SimpleNamespace

import tests  # noqa: F401
from core.daemon import Hub
from core import reducer


class Startup(unittest.TestCase):
    def flags(self, **cfg):
        return Hub.started_data(SimpleNamespace(host=SimpleNamespace(kind="stream"),
                                                config=cfg, app_release=lambda: None))

    def test_only_opt_in_tracks_direct_orders(self):
        for value in (False, None, "abc", 0, -1, 1, 10**80, [], {}):
            with self.subTest(value=value):
                self.assertEqual(self.flags(coordination_efficiency=value), self.flags())
        self.assertNotIn("coord_delivery", self.flags())
        enabled = self.flags(coordination_efficiency=True)
        self.assertEqual(enabled.get("coord_delivery"), 3)
        self.assertNotIn("fyi_delivery", enabled)
        self.assertNotIn("model_recap", enabled)
        self.assertEqual(enabled["tool_suggest"], self.flags()["tool_suggest"])

    def test_restart_does_not_inherit_the_previous_protocol(self):
        events = [dict(type="core.started", data=data, seq=i, ts=i, src="core", entity=None)
                  for i, data in enumerate([self.flags(coordination_efficiency=True), self.flags()], 1)]
        state = reducer.replay(events[:1])
        self.assertEqual(state.get("notice_delivery"), 2)
        self.assertFalse(reducer.replay(events).get("notice_delivery"))
