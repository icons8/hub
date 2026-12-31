"""A direction's icon picked without a person (core/diricon.py, modules/directions/icon.py): the lead names a thing, the `hub`
command finds its Forma Regular icon, the core puts it on the tile. The core asks a lead whose tile has no icon with the
message it gets anyway, three times at most; what a person picked is never replaced; off without hub.json directions.auto_icon.
Nobody is reached here: every request is a stub."""
import tests  # noqa: F401 — keep the machine's settings out
import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from core import diricon, reducer, spool
from modules.directions import icon as diricon_cli
from modules.web import iconsearch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OWNER = {"channel": "web", "owner": True}
HUB = {"channel": "session", "owner": False, "sender": "hub"}
MAPS = {"channel": "session", "owner": False, "sender": "maps"}
OTHER = {"channel": "session", "owner": False, "sender": "infra"}
ROCKET, PLUG, MAP = ({"id": c * 12, "name": n} for c, n in (("a", "rocket"), ("b", "plug"), ("c", "map")))
ASK = "--picture"
AUTO = {**ROCKET, "by": "auto"}


class Base(unittest.TestCase):
    ON = True

    def setUp(self):
        self.st, self.seq, self.typed = reducer.empty(), 0, {}
        if self.ON:
            self.ev("owner.settings", None, timezone="UTC", dir_auto_icon=True)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **OWNER)
        for n in ("maps", "infra"):
            self.ev("session.requested", n, cwd=f"/{n}", session_id=f"s-{n}", **OWNER)
        for n in ("hub", "maps", "infra"):
            self.ev("session.started", n)
        self.ev("task.backlog", None, slug="maps", session="maps", **HUB)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type, "entity": entity,
                                                      "data": data})
        for a in acts:
            if a.get("do") == "type":
                self.typed.setdefault(a["message"], []).append(a["text"])
        return why

    def remove(self, name):
        self.ev("session.ended", name, reason="prompt_input_exit")
        self.assertIsNone(self.ev("session.remove_requested", name, **OWNER))
        self.assertEqual(self.st["sessions"][name]["state"], "removed")

    def session(self, name):
        self.assertIsNone(self.ev("session.requested", name, cwd=f"/{name}", session_id=f"s-{name}", **OWNER))
        self.ev("session.started", name)

    def back(self, name="maps"):
        self.assertIsNone(self.ev("session.requested", name, cwd=f"/{name}", session_id=f"s-{name}", revive=True, **OWNER))

    def look(self, name="maps"):
        s = self.st["sessions"][name]
        return s.get("own_icon"), s.get("own_picture")

    def turn(self, name="maps", who=OWNER, **data):
        """A message and its whole turn: the text the session was typed."""
        self.assertIsNone(self.ev("message.received", None, to=name, text="go on", **who, **data))
        mid = f"m{self.seq}"
        self.ev("turn.started", name, marker=mid, prompt_head="x")
        self.ev("turn.result", name, text="done")
        self.ev("turn.stopped", name)
        return self.typed[mid][-1]


class Asked(Base):
    def test_a_lead_with_no_icon_is_asked_with_its_messages_three_times_at_most(self):
        got = [self.turn() for _ in range(5)]
        self.assertEqual([t.count(ASK) for t in got], [1, 1, 1, 0, 0])
        self.assertIn('hub session icon maps --picture "', got[0])

    def test_nobody_is_woken_or_written_to_for_it(self):
        self.ev("task.backlog", None, slug="infra", session="infra", **HUB)
        self.assertEqual(self.typed, {})
        self.assertEqual(self.st["messages"], {})
        self.assertIsNone(self.ev("session.parked", "maps", channel="core"))
        for _ in range(5):
            self.ev("release.watch", None)
        self.assertEqual((self.typed, self.st["sessions"]["maps"]["state"]), ({}, "parked"))

    def test_a_message_typed_again_carries_the_same_line_and_does_not_count(self):
        self.ev("message.received", None, to="maps", text="go on", **OWNER)
        mid = f"m{self.seq}"
        for n in range(1, 4):   # the process did not take the line: it is typed again
            self.ev("timer.fired", mid, attempt=n)
        self.assertGreater(len(self.typed[mid]), 1)
        self.assertEqual({t.count(ASK) for t in self.typed[mid]}, {1})
        self.assertEqual(self.st["sessions"]["maps"]["icon_ask"]["n"], 1)

    def test_a_message_back_in_the_queue_keeps_its_line_and_does_not_count(self):
        self.ev("message.received", None, to="maps", text="go on", **OWNER)
        mid = f"m{self.seq}"
        first = self.typed.pop(mid)
        reducer._msg_move(self.st["messages"][mid], "_requeue", 1000 + self.seq)   # typing failed
        self.ev("release.watch", None)
        self.ev("session.said", "infra", text="x")
        self.assertEqual(self.typed[mid], first)
        self.assertEqual(self.st["sessions"]["maps"]["icon_ask"]["n"], 1)

    def test_only_a_direction_without_an_icon_of_its_own_is_asked(self):
        self.assertNotIn(ASK, self.turn("infra"))              # leads nothing
        self.assertNotIn(ASK, self.turn("hub"))
        self.ev("session.iconed", "maps", icon="🎨", **OWNER)   # drawn as a palette
        self.assertNotIn(ASK, self.turn())
        self.ev("session.iconed", "maps", icon="§", **OWNER)   # a sign is drawn as it is
        self.assertNotIn(ASK, self.turn())
        self.ev("session.iconed", "maps", icon="🦊", **OWNER)   # no Forma icon: the tile is a compass
        self.assertIn(ASK, self.turn())
        self.ev("session.iconed", "maps", icon="🦊", picture=ROCKET, **OWNER)
        self.assertNotIn(ASK, self.turn())

    def test_a_specialist_keeps_its_head_and_is_not_asked(self):
        self.ev("session.role_set", "maps", role="agent", about="Maps", **OWNER)
        self.assertNotIn(ASK, self.turn())

    def test_a_command_goes_without_the_line(self):
        self.ev("message.received", None, to="maps", text="/review now", command=True, **OWNER)
        self.assertNotIn(ASK, " ".join(t for ts in self.typed.values() for t in ts))

    def test_the_line_ends_once_the_lead_named_an_icon(self):
        self.assertIn(ASK, self.turn())
        self.assertIsNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))
        self.assertNotIn(ASK, self.turn())
        self.assertNotIn("icon_ask", self.st["sessions"]["maps"])


class Off(Base):
    ON = False

    def test_without_the_setting_nothing_is_asked_and_a_session_may_not_name_one(self):
        self.assertNotIn(ASK, self.turn())
        self.assertIsNotNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))
        self.assertEqual(self.look(), (None, None))

    def test_pick_automatically_takes_the_picture_off_as_before(self):
        self.ev("session.iconed", "maps", icon="🦊", picture=ROCKET, **OWNER)
        self.assertIsNone(self.ev("session.iconed", "maps", icon="🦊", picture=None, **OWNER))
        self.assertEqual(self.look(), ("🦊", None))
        self.assertNotIn(ASK, self.turn())

    def test_an_emoji_from_the_hub_takes_a_persons_picture_off_as_before(self):
        for icon in ("🔍", None):
            self.ev("session.iconed", "maps", icon="🦊", picture=MAP, **OWNER)
            self.assertEqual(self.look(), ("🦊", MAP), "the picture is kept as v1.22.0 keeps it")
            self.assertIsNone(self.ev("session.iconed", "maps", icon=icon, **HUB))
            self.assertEqual(self.look(), (icon, None))

    def test_a_picture_from_the_hub_is_taken_as_before(self):
        self.assertIsNone(self.ev("session.iconed", "maps", icon="🔍", picture=MAP, **HUB))
        self.assertEqual(self.look(), ("🔍", MAP))

    def test_the_picture_goes_to_no_other_lead(self):
        self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        self.ev("task.backlog", None, slug="maps", session="infra", **HUB)
        self.ev("session.iconed", "infra", icon=None, picture=PLUG, **OWNER)
        self.remove("maps")
        self.ev("task.backlog", None, slug="maps", session="third", **HUB)
        self.assertEqual(set(self.st["pending_backlogs"]["third"]), {"slug", "ts"})
        self.ev("session.requested", "third", cwd="/t", session_id="s-t", **HUB)
        self.ev("task.backlog", None, slug="search", session="infra", **HUB)
        self.assertEqual((self.look("third"), self.look("infra")), ((None, None), (None, PLUG)))

    def test_no_key_of_the_module_is_in_the_state(self):
        self.ev("session.iconed", "maps", icon="🎨", picture=MAP, **OWNER)
        self.turn()
        self.ev("task.backlog", None, slug="maps", slugs=["maps", "old"], session="infra", **HUB)
        self.ev("task.backlog_dropped", None, slug="maps", session="maps", **HUB)
        self.ev("task.backlog", None, slug="payments", **HUB)
        self.assertEqual(self.ev("session.iconed", "payments", picture=MAP, **OWNER), "unknown session")
        self.ev("task.backlog_dropped", None, slug="payments", session="payments", **HUB)
        self.remove("infra")
        self.ev("session.requested", "infra", cwd="/infra", session_id="s-new", **OWNER)
        text = json.dumps(self.st)
        for key in ("icon_ask", "icon_at", "dir_looks", '"by": "owner"', '"by": "auto"', "dir_auto_icon"):
            self.assertNotIn(key, text)

    def test_turned_off_the_setting_leaves_what_is_there_and_goes_on_as_before(self):
        self.ev("owner.settings", None, dir_auto_icon=True)
        self.ev("session.iconed", "maps", picture=ROCKET, **MAPS)
        self.ev("task.backlog", None, slug="payments", **HUB)
        self.ev("session.iconed", "payments", picture=PLUG, **OWNER)
        self.ev("session.iconed", "infra", icon=None, picture=MAP, **OWNER)
        self.ev("owner.settings", None, dir_auto_icon=False)
        self.ev("session.requested", "payments", cwd="/p", session_id="s-p", **HUB)
        self.assertEqual((self.look()[1], self.look("payments")[1]["id"]), (AUTO, PLUG["id"]))
        self.ev("task.backlog", None, slug="maps", session="infra", **HUB)
        self.ev("task.backlog", None, slug="payments", session="third", **HUB)
        self.assertEqual(self.look("infra")[1]["id"], MAP["id"])
        self.assertNotIn("own_picture", self.st["pending_backlogs"]["third"])
        for name in ("maps", "infra"):
            self.ev("session.iconed", name, icon="🔍", **HUB)
            self.assertEqual(self.look(name), ("🔍", None))

    def test_a_request_answered_while_it_is_off_is_not_asked_again_when_it_is_on(self):
        self.ev("owner.settings", None, dir_auto_icon=True)
        self.ev("session.iconed", "maps", icon=None, picture=None, **OWNER)
        self.ev("owner.settings", None, dir_auto_icon=False)
        self.assertNotIn(ASK, self.turn())
        self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        self.ev("owner.settings", None, dir_auto_icon=True)
        self.assertNotIn(ASK, self.turn())
        self.assertIsNotNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))

    def test_only_true_turns_it_on_and_the_journal_of_a_hub_without_it_stays_as_it_was(self):
        want = {}
        for bad in ({}, {"directions": None}, {"directions": []}, *({"directions": {"auto_icon": v}} for v in ("true", 1, None, "abc", -1))):
            self.assertFalse(diricon.setting(bad, {}, want), bad)
        self.assertEqual(want, {})
        self.assertTrue(diricon.setting({"directions": {"auto_icon": True}}, {}, want))
        self.assertEqual(want, {"dir_auto_icon": True})
        want = {}
        diricon.setting({}, {"dir_auto_icon": True}, want)
        self.assertEqual(want, {"dir_auto_icon": False})
        self.ev("owner.settings", None, dir_auto_icon=True)
        self.assertTrue(diricon.on(self.st))
        self.ev("owner.settings", None, dir_auto_icon=False)
        self.assertNotIn("dir_auto_icon", self.st["owner"])


class Rights(Base):
    def test_the_lead_names_the_icon_of_its_own_direction_only(self):
        self.assertIsNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))
        self.assertEqual(self.look(), (None, AUTO))
        self.assertIsNotNone(self.ev("session.iconed", "maps", picture=PLUG, **OTHER))
        self.assertIsNotNone(self.ev("session.iconed", "infra", picture=PLUG, **MAPS))
        self.assertIsNotNone(self.ev("session.iconed", "infra", picture=PLUG, **OTHER), "it leads no direction")
        self.assertEqual((self.look(), self.look("infra")), ((None, AUTO), (None, None)))

    def test_the_lead_changes_neither_the_emoji_nor_what_the_event_says_of_whose_it_is(self):
        self.ev("session.iconed", "maps", icon="🦊", **OWNER)
        for data in ({"icon": "🚀"}, {"icon": None}, {}, {"picture": None}, {"icon": "🚀", "picture": ROCKET}, {"picture": {"id": "../x"}}):
            self.assertIsNotNone(self.ev("session.iconed", "maps", **data, **MAPS), data)
        self.assertIsNone(self.ev("session.iconed", "maps", picture={**ROCKET, "by": "owner"}, by="owner", **MAPS))
        self.assertEqual(self.look(), ("🦊", AUTO))

    def test_another_word_of_the_lead_replaces_its_own_pick(self):
        self.ev("session.iconed", "maps", picture=ROCKET, **MAPS)
        self.assertIsNone(self.ev("session.iconed", "maps", picture=PLUG, **MAPS))
        self.assertEqual(self.look()[1], {**PLUG, "by": "auto"})

    def test_a_persons_pick_is_replaced_by_nobody_else(self):
        self.assertIsNone(self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER))   # while the lead was searching
        for who in (MAPS, HUB):
            why = self.ev("session.iconed", "maps", picture=ROCKET, **who)
            self.assertIn("a person", str(why))
        self.assertEqual(self.look()[1], {**MAP, "by": "owner"})
        self.ev("session.iconed", "maps", icon="🚀", **HUB)   # the hub's emoji is for Classic and Telegram: the tile stays the person's
        self.assertEqual(self.look(), ("🚀", {**MAP, "by": "owner"}))
        self.ev("session.iconed", "maps", icon=None, **HUB)
        self.assertEqual(self.look(), (None, {**MAP, "by": "owner"}))
        self.assertNotIn(ASK, self.turn())

    def test_an_emoji_the_tile_draws_is_a_choice_too(self):
        for emoji in ("🎨", "🛠️", "🔔", "§"):
            self.ev("session.iconed", "maps", icon=emoji, **OWNER)
            self.assertIsNotNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS), emoji)
            self.assertEqual(self.look(), (emoji, None))

    def test_a_person_replaces_what_was_picked_by_itself(self):
        self.ev("session.iconed", "maps", picture=ROCKET, **MAPS)
        self.ev("session.iconed", "maps", icon=None, picture=PLUG, **OWNER)
        self.assertEqual(self.look()[1], {**PLUG, "by": "owner"})
        self.assertIsNotNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))

    def test_a_pick_of_the_state_of_an_earlier_hub_is_a_persons(self):
        self.st["sessions"]["maps"]["own_picture"] = dict(MAP)   # no `by`
        self.assertIsNotNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))
        self.assertNotIn(ASK, self.turn())


class Button(Base):
    def test_pick_automatically_keeps_the_picture_until_the_lead_names_another(self):
        self.ev("session.iconed", "maps", icon="🎨", picture=MAP, **OWNER)
        self.assertIsNone(self.ev("session.iconed", "maps", icon="🎨", picture=None, **OWNER))
        self.assertEqual(self.look(), ("🎨", {**MAP, "by": "auto"}))
        self.assertIn(ASK, self.turn())
        self.assertIsNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))
        self.assertEqual(self.look(), ("🎨", AUTO))
        self.assertNotIn(ASK, self.turn())

    def test_it_asks_for_a_tile_drawn_by_an_emoji_and_counts_anew(self):
        self.ev("session.iconed", "maps", icon="🎨", **OWNER)
        self.assertIsNone(self.ev("session.iconed", "maps", icon="🎨", picture=None, **OWNER))
        self.assertEqual([self.turn().count(ASK) for _ in range(4)], [1, 1, 1, 0])
        self.ev("session.iconed", "maps", icon="🎨", picture=None, **OWNER)
        self.assertEqual([self.turn().count(ASK) for _ in range(4)], [1, 1, 1, 0])
        self.assertIsNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))
        self.assertEqual(self.look(), ("🎨", AUTO))

    def test_a_pick_by_hand_after_it_takes_the_request_back(self):
        self.ev("session.iconed", "maps", icon=None, picture=None, **OWNER)
        self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        self.assertNotIn(ASK, self.turn())
        self.assertIsNotNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))

    def test_an_emoji_from_the_hub_meanwhile_takes_neither_the_picture_nor_the_request(self):
        for picture in (MAP, None):
            if picture:
                self.ev("session.iconed", "maps", icon=None, picture=picture, **OWNER)
            else:
                self.st["sessions"]["maps"].pop("own_picture")
            self.ev("session.iconed", "maps", icon=None, picture=None, **OWNER)
            self.assertIsNone(self.ev("session.iconed", "maps", icon="🎨", **HUB))
            self.assertEqual(self.look(), ("🎨", picture and {**picture, "by": "auto"}))
            self.assertIn(ASK, self.turn())
            self.assertIsNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))
            self.assertEqual(self.look(), ("🎨", AUTO))

    def test_for_a_session_that_leads_nothing_it_takes_the_picture_off(self):
        self.ev("session.iconed", "infra", icon=None, picture=MAP, **OWNER)
        self.ev("session.iconed", "infra", icon=None, picture=None, **OWNER)
        self.assertEqual(self.look("infra"), (None, None))


class Handed(Base):
    def test_another_lead_of_the_direction_gets_its_icon_and_is_not_asked(self):
        self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        self.ev("task.backlog", None, slug="maps", session="infra", **HUB)
        self.assertEqual((self.look("infra")[1], self.look()[1]), ({**MAP, "by": "owner"},) * 2)
        self.assertNotIn(ASK, self.turn("infra"))
        self.assertIsNotNone(self.ev("session.iconed", "infra", picture=ROCKET, **OTHER))

    def test_a_pick_of_the_new_lead_stays_and_a_persons_goes_before_an_automatic_one(self):
        self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        self.ev("session.iconed", "infra", icon=None, picture=PLUG, **OWNER)
        self.ev("task.backlog", None, slug="maps", session="infra", **HUB)
        self.assertEqual(self.look("infra")[1], {**PLUG, "by": "owner"})
        self.st["sessions"]["infra"].update(own_picture={**PLUG, "by": "auto"}, backlog="search")
        self.ev("task.backlog", None, slug="maps", session="infra", **HUB)
        self.assertEqual(self.look("infra")[1], {**MAP, "by": "owner"})


    def test_the_automatic_icon_of_the_direction_it_led_before_does_not_stay(self):
        self.ev("task.backlog", None, slug="search", session="infra", **HUB)
        for _ in range(3):
            self.turn("infra")
        self.ev("session.iconed", "infra", picture=ROCKET, **OTHER)
        self.ev("task.backlog", None, slug="payments", **HUB)
        self.ev("session.iconed", "payments", picture=PLUG, **HUB)
        self.ev("task.backlog", None, slug="payments", session="infra", **HUB)
        self.assertEqual(self.look("infra")[1], {**PLUG, "by": "auto"})
        self.ev("task.backlog", None, slug="bare", session="infra", **HUB)
        self.assertIsNone(self.look("infra")[1])
        self.assertIn(ASK, self.turn("infra"))

    def test_the_requests_are_counted_for_each_direction(self):
        self.assertEqual([self.turn().count(ASK) for _ in range(4)], [1, 1, 1, 0])
        self.ev("task.backlog", None, slug="maps", session="maps", **HUB)   # said again: the same direction
        self.assertNotIn(ASK, self.turn())
        self.ev("task.backlog", None, slug="other", session="maps", **HUB)
        self.assertIn(ASK, self.turn())

    def test_the_lead_named_again_keeps_the_icon_it_named_after_the_button(self):
        self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        self.ev("task.backlog", None, slug="maps", session="infra", **HUB)
        self.ev("session.iconed", "infra", icon=None, picture=None, **OWNER)
        self.ev("session.iconed", "infra", picture=ROCKET, **OTHER)
        self.ev("task.backlog", None, slug="maps", session="infra", **HUB)
        self.assertEqual(self.look("infra")[1], AUTO)

    def test_of_two_leads_the_one_a_person_picked_for_goes_first(self):
        self.ev("session.iconed", "maps", picture=ROCKET, **MAPS)
        self.ev("task.backlog", None, slug="maps", session="infra", **HUB)
        self.ev("session.iconed", "infra", icon=None, picture=MAP, **OWNER)
        self.ev("task.backlog", None, slug="maps", session="docs", **HUB)
        self.ev("session.requested", "docs", cwd="/d", session_id="s-d", **HUB)
        self.assertEqual(self.look("docs")[1], {**MAP, "by": "owner"})

    def test_the_picture_of_a_session_that_leads_another_direction_or_none_goes_nowhere(self):
        self.ev("session.requested", "docs", cwd="/d", session_id="s-d", **OWNER)
        self.ev("session.iconed", "docs", icon=None, picture=PLUG, **OWNER)
        self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        self.ev("task.backlog", None, slug="search", session="infra", **HUB)
        self.ev("task.backlog", None, slug="later", **HUB)
        self.assertEqual((self.look("infra")[1], self.st["pending_backlogs"]["later"].get("own_picture")), (None, None))


class Kept(Base):
    """A person's choice (a picture, an emoji, a sign) is replaced and lost on no way the direction and its sessions go."""
    def setUp(self):
        super().setUp()
        self.session("third")

    def pick(self, name, picture, icon=None):
        self.assertIsNone(self.ev("session.iconed", name, icon=icon, picture=picture, **OWNER))

    def lead(self, name, slug="maps", **data):
        self.assertIsNone(self.ev("task.backlog", None, slug=slug, session=name, **data, **HUB))

    def test_the_pick_for_the_lead_there_is_goes_before_the_one_of_a_removed_lead(self):
        self.pick("maps", MAP)
        self.remove("maps")
        self.lead("infra")
        self.assertEqual(self.look("infra")[1], {**MAP, "by": "owner"})   # it led the direction last
        self.pick("infra", PLUG)
        self.lead("third")
        self.assertEqual(self.look("third")[1], {**PLUG, "by": "owner"})

    def test_of_two_leads_the_last_pick_counts(self):
        self.pick("maps", MAP)
        self.lead("infra")
        self.pick("infra", PLUG)
        self.lead("third")
        self.assertEqual(self.look("third")[1], {**PLUG, "by": "owner"})

    def test_a_removed_leads_automatic_icon_does_not_replace_a_picture_taken_off(self):
        self.ev("session.iconed", "maps", picture=ROCKET, **MAPS)
        self.remove("maps")
        self.lead("infra")
        self.pick("infra", None, icon="🎨")
        self.ev("session.iconed", "infra", icon="🎨", **OWNER)
        self.lead("third")
        self.assertEqual(self.look("third"), ("🎨", None))

    def test_an_emoji_or_a_sign_goes_with_the_direction_too(self):
        for n, icon in enumerate(("⭐", "⌘")):
            self.ev("session.iconed", "maps", icon=icon, **OWNER)
            name = f"next-{n}"
            self.session(name)
            self.lead(name)
            self.assertEqual(self.look(name), (icon, None))
            self.assertNotIn(ASK, self.turn(name))
            self.assertIsNotNone(self.ev("session.iconed", name, picture=ROCKET, channel="session", owner=False, sender=name))

    def test_an_emoji_goes_over_neither_the_leads_own_nor_a_specialists_head(self):
        self.ev("session.iconed", "maps", icon="⭐", **OWNER)
        self.ev("session.iconed", "infra", icon="🦊", **OWNER)
        self.lead("infra")
        self.assertEqual(self.look("infra")[0], "🦊")
        self.ev("session.role_set", "third", role="agent", about="Third", **OWNER)
        self.lead("third")
        self.assertEqual(self.look("third"), (None, None))

    def test_an_executor_raised_for_the_direction_keeps_the_emoji_picked_for_it(self):
        self.ev("session.iconed", "infra", icon="🎨", **OWNER)
        self.ev("session.iconed", "maps", icon="⭐", **OWNER)
        self.lead("runner")
        self.assertIsNone(self.ev("session.requested", "runner", cwd="/r", session_id="s-r", executor=True, raised_by="infra", channel="core"))
        self.assertEqual(self.look("runner")[0], "⭐")

    def test_a_picture_goes_over_the_emoji_an_executor_was_born_with(self):
        self.st["sessions"]["infra"]["own_icon"] = "🎨"   # its raiser's
        self.pick("maps", MAP)
        self.lead("infra")
        self.assertEqual(self.look("infra"), ("🎨", {**MAP, "by": "owner"}))

    def test_an_automatic_icon_does_not_cover_the_star_of_a_session_brought_back(self):
        for archived in (False, True):
            self.ev("session.iconed", "maps", icon="⭐", **OWNER)
            self.remove("maps")
            if archived:
                self.ev("task.backlog_closed", None, slug="maps", **HUB)
            self.ev("task.backlog", None, slug="maps", **HUB)
            why = self.ev("session.iconed", "maps", picture=ROCKET, **HUB)
            self.assertEqual(why is None, archived)   # not archived: it is the same direction, and a person picked its icon
            self.back()
            self.assertEqual(self.look(), ("⭐", None), archived)
            self.ev("session.started", "maps")

    def test_a_direction_started_again_with_a_new_session_keeps_the_star(self):
        self.ev("session.iconed", "maps", icon="⭐", **OWNER)
        self.remove("maps")
        self.ev("task.backlog", None, slug="maps", **HUB)
        self.assertIsNotNone(self.ev("session.iconed", "maps", picture=ROCKET, **HUB))
        self.ev("session.requested", "maps", cwd="/maps", session_id="s-other", **OWNER)
        self.assertEqual(self.look(), ("⭐", None))

    def test_a_pick_is_not_lost_with_the_record_of_the_removed_lead(self):
        for how in ("new", "renamed"):
            self.pick("maps", MAP)
            self.remove("maps")
            if how == "new":
                self.ev("session.requested", "maps", cwd="/m", session_id="s-m2", **OWNER)
                self.ev("session.started", "maps")
                self.assertIsNone(self.look()[1])   # another session under the name: it leads nothing yet
            else:
                self.ev("session.parked", "third", channel="core")
                self.assertIsNone(self.ev("session.renamed", "third", to="maps", **OWNER))
            self.lead("maps")
            self.assertEqual(self.look()[1], {**MAP, "by": "owner"}, how)

    def test_a_pick_waits_for_the_next_lead_when_the_lead_is_taken_off(self):
        self.pick("maps", MAP)
        self.assertIsNone(self.ev("task.backlog_dropped", None, slug="maps", session="maps", **HUB))
        self.lead("nobody-yet")
        self.assertIsNone(self.ev("task.backlog_dropped", None, slug="maps", session="nobody-yet", **HUB))
        self.lead("third")
        self.assertEqual(self.look("third")[1], {**MAP, "by": "owner"})
        self.assertFalse(self.st["dir_looks"])

    def test_a_pick_stays_with_the_direction_its_lead_left_for_another(self):
        self.pick("maps", MAP)
        self.ev("task.backlog", None, slug="search", **HUB)
        self.ev("session.iconed", "search", picture=PLUG, **OWNER)
        self.lead("maps", "search")
        self.assertEqual(self.look()[1], {**PLUG, "by": "owner"})   # picked for this direction, and later
        self.lead("third")
        self.assertEqual(self.look("third")[1], {**MAP, "by": "owner"})

    def test_an_archived_direction_leaves_nothing_to_a_new_one_under_its_name(self):
        self.pick("maps", MAP)
        self.ev("task.backlog_dropped", None, slug="maps", session="maps", **HUB)
        self.ev("task.backlog_closed", None, slug="maps", **HUB)
        self.lead("third")
        self.assertEqual(self.look("third"), (None, None))

    def test_a_request_to_pick_anew_goes_to_the_new_lead(self):
        self.pick("maps", MAP)
        self.pick("maps", None)   # the button
        self.lead("infra")
        self.assertEqual(self.look("infra")[1], {**MAP, "by": "auto"})   # until another one comes
        self.assertIn(ASK, self.turn("infra"))
        self.assertIsNone(self.ev("session.iconed", "infra", picture=ROCKET, **OTHER))
        self.assertEqual(self.look("infra")[1], AUTO)
        self.assertNotIn(ASK, self.turn("infra"))

    def test_the_request_goes_on_whatever_way_the_direction_does(self):
        def ended():
            self.remove("maps")
            self.lead("third")

        def waited():
            self.lead("later")
            self.session("later")

        def dropped():
            self.ev("task.backlog_dropped", None, slug="maps", session="maps", **HUB)
            self.lead("third")

        def inherited():
            self.st["sessions"]["third"]["own_icon"] = "🎨"   # its raiser's: nobody picked it
            self.lead("third")
        for way, name in ((ended, "third"), (waited, "later"), (dropped, "third"), (inherited, "third")):
            with self.subTest(way.__name__):
                self.setUp()
                self.pick("maps", MAP)
                self.pick("maps", None)
                way()
                self.assertIn(ASK, self.turn(name))

    def test_a_request_does_not_cover_what_a_person_picked_for_the_new_lead(self):
        self.ev("session.iconed", "infra", icon="⭐", **OWNER)
        self.pick("maps", None)
        self.lead("infra")
        self.assertNotIn(ASK, self.turn("infra"))
        self.assertEqual(self.look("infra"), ("⭐", None))

    def test_a_renamed_direction_is_the_same_one(self):
        names = {"slug": "atlas", "slugs": ["atlas", "maps"]}
        self.ev("session.iconed", "maps", picture=ROCKET, **MAPS)
        self.lead("maps", **names)
        self.assertEqual((self.look()[1], self.st["sessions"]["maps"]["backlog"]), (AUTO, "atlas"))
        self.setUp()
        self.pick("maps", MAP)
        self.lead("third", **names)
        self.assertEqual(self.look("third")[1], {**MAP, "by": "owner"})


class LastDecision(Base):
    """What a person decided on last stays with the direction when it had several leads, lost them, or one came back."""

    def pick(self, name, pic):
        self.assertIsNone(self.ev("session.iconed", name, icon=None, picture=pic, **OWNER))

    def lead(self, slug, name):
        self.assertIsNone(self.ev("task.backlog", None, slug=slug, session=name, **HUB))

    def drop(self, slug, name):
        self.assertIsNone(self.ev("task.backlog_dropped", None, slug=slug, session=name, **HUB))

    def shown(self, name):
        return (self.look(name)[1] or {}).get("name")

    def test_of_two_leads_taken_off_the_later_pick_is_kept_whichever_left_last(self):
        self.pick("maps", MAP)
        self.lead("maps", "infra")
        self.pick("infra", PLUG)
        self.drop("maps", "infra")
        self.drop("maps", "maps")
        self.session("third")
        self.lead("maps", "third")
        self.assertEqual(self.shown("third"), "plug")

    def test_a_direction_started_again_does_not_go_back_to_the_icon_given_up(self):
        self.pick("maps", MAP)
        self.pick("maps", None)   # "Pick automatically"
        self.remove("maps")
        self.lead("maps", "maps")
        self.session("maps")
        self.assertIsNone(self.ev("session.iconed", "maps", picture=ROCKET, **MAPS))
        self.remove("maps")
        self.session("third")
        self.lead("maps", "third")
        self.assertEqual((self.shown("third"), self.st["sessions"]["third"].get("icon_ask")), ("rocket", None))

    def test_a_lead_brought_back_shows_what_was_picked_after_it_left(self):
        self.pick("maps", MAP)
        self.remove("maps")
        self.lead("maps", "infra")
        self.pick("infra", PLUG)
        self.drop("maps", "infra")
        self.back()
        self.assertEqual((self.st["sessions"]["maps"]["backlog"], self.shown("maps")), ("maps", "plug"))
        self.assertFalse(self.st.get("dir_looks"))

    def test_a_session_brought_back_for_another_direction_leaves_the_icon_to_the_one_it_led(self):
        self.pick("maps", MAP)
        self.remove("maps")
        self.lead("search", "maps")
        self.back()
        self.assertEqual((self.st["sessions"]["maps"]["backlog"], self.shown("maps")), ("search", None))
        self.session("third")
        self.lead("maps", "third")
        self.assertEqual(self.shown("third"), "map")

    def test_a_pick_for_the_direction_goes_over_an_older_one_of_a_direction_the_session_was_taken_off(self):
        self.pick("maps", MAP)
        self.lead("search", "later")
        self.assertIsNone(self.ev("session.iconed", "later", picture=PLUG, **OWNER))   # it is not there yet
        self.drop("maps", "maps")
        self.lead("search", "maps")
        self.assertEqual(self.shown("maps"), "plug")
        self.session("third")
        self.lead("maps", "third")
        self.assertEqual(self.shown("third"), "map")

    def test_a_pick_made_while_the_setting_was_off_counts_as_the_last_one(self):
        self.pick("maps", MAP)
        self.lead("maps", "infra")
        self.pick("infra", PLUG)
        self.ev("owner.settings", None, dir_auto_icon=False)
        self.pick("maps", ROCKET)
        self.ev("owner.settings", None, dir_auto_icon=True)
        self.session("third")
        self.lead("maps", "third")
        self.assertEqual(self.shown("third"), "rocket")

    def setting(self, on):
        self.assertIsNone(self.ev("owner.settings", None, dir_auto_icon=on))

    def test_a_first_pick_made_while_the_setting_was_off_goes_before_the_one_kept(self):
        self.pick("maps", MAP)
        self.drop("maps", "maps")
        self.setting(False)
        self.lead("maps", "infra")
        self.pick("infra", PLUG)
        self.setting(True)
        self.drop("maps", "infra")
        self.session("third")
        self.lead("maps", "third")
        self.assertEqual(self.shown("third"), "plug")

    def test_a_pick_for_a_session_that_led_nothing_is_not_lost(self):
        self.pick("infra", PLUG)
        self.pick("maps", MAP)
        self.lead("maps", "infra")
        self.assertEqual(self.shown("infra"), "plug")

    def test_a_lead_brought_back_while_the_setting_is_off_takes_nothing_of_what_is_kept(self):
        self.pick("maps", MAP)
        self.remove("maps")
        self.lead("maps", "infra")
        self.pick("infra", PLUG)
        self.drop("maps", "infra")
        self.setting(False)
        self.back()
        self.assertEqual((self.shown("maps"), self.st["dir_looks"]["maps"]["own_picture"]["name"]), ("map", "plug"))

    def test_a_lead_with_no_icon_brought_back_gets_the_automatic_one_named_meanwhile(self):
        self.remove("maps")
        self.lead("maps", "infra")
        self.assertIsNone(self.ev("session.iconed", "infra", picture=ROCKET, **OTHER))
        self.drop("maps", "infra")
        self.back()
        self.assertEqual(self.look(), (None, AUTO))

    def test_a_renamed_direction_leaves_no_icon_under_its_former_name(self):
        self.pick("maps", MAP)
        self.remove("maps")
        self.assertIsNone(self.ev("task.backlog", None, slug="atlas", slugs=["atlas", "maps"], session="maps", **HUB))
        self.back()
        self.assertEqual((self.st["sessions"]["maps"]["backlog"], self.shown("maps")), ("atlas", "map"))
        self.assertFalse(self.st.get("dir_looks"))

    def test_a_direction_given_again_while_the_setting_was_off_keeps_its_icon(self):
        self.pick("maps", MAP)
        self.remove("maps")
        self.setting(False)
        self.lead("maps", "maps")
        self.setting(True)
        self.session("maps")
        self.assertEqual(self.shown("maps"), "map")


class BeforeTheSession(Base):
    def test_the_icon_waits_with_the_direction_for_its_session(self):
        self.ev("task.backlog", None, slug="payments", **HUB)
        self.assertIsNone(self.ev("session.iconed", "payments", picture=ROCKET, **HUB))
        self.assertIsNotNone(self.ev("session.iconed", "payments", picture=PLUG, **OTHER))
        self.assertIsNotNone(self.ev("session.iconed", "nobody", picture=PLUG, **HUB))
        self.ev("session.requested", "payments", cwd="/p", session_id="s-p", **HUB)
        self.assertEqual(self.look("payments"), (None, AUTO))

    def test_a_persons_pick_for_a_waiting_direction_is_replaced_by_a_person_only(self):
        self.ev("task.backlog", None, slug="payments", **HUB)
        self.ev("session.iconed", "payments", picture=MAP, **OWNER)
        self.assertIn("a person", str(self.ev("session.iconed", "payments", picture=PLUG, **HUB)))
        self.assertIsNone(self.ev("session.iconed", "payments", picture=ROCKET, **OWNER))
        self.ev("session.requested", "payments", cwd="/p", session_id="s-p", **HUB)
        self.assertEqual(self.look("payments"), (None, {**ROCKET, "by": "owner"}))

    def test_the_icon_goes_with_the_waiting_direction_to_the_lead_it_is_given(self):
        for slug, to, who, by in (("payments", "infra", OWNER, "owner"), ("search", "fixer", HUB, "auto")):
            self.ev("task.backlog", None, slug=slug, **HUB)
            self.ev("session.iconed", slug, picture=ROCKET, **who)
            self.assertIsNone(self.ev("task.backlog", None, slug=slug, session=to, **HUB))   # there already; not there yet
            if to not in self.st["sessions"]:
                self.ev("session.requested", to, cwd="/f", session_id="s-f", **HUB)
            self.assertEqual(self.look(to), (None, {**ROCKET, "by": by}))

    def test_what_a_person_picked_while_the_session_was_removed_stays_when_it_comes_back(self):
        self.ev("session.iconed", "maps", picture=ROCKET, **MAPS)
        self.ev("session.ended", "maps", reason="prompt_input_exit")
        self.assertIsNone(self.ev("session.remove_requested", "maps", **OWNER))
        self.ev("task.backlog", None, slug="maps", **HUB)
        self.assertIsNone(self.ev("session.iconed", "maps", picture=MAP, **OWNER))
        self.assertIsNone(self.ev("session.requested", "maps", cwd="/maps", session_id="s-maps", revive=True, **OWNER))
        self.assertEqual(self.look()[1], {**MAP, "by": "owner"})

    def test_a_direction_of_an_old_journal_waits_without_a_picture(self):
        self.st["pending_backlogs"] = {"old": True}
        self.assertIsNotNone(self.ev("session.iconed", "old", picture=ROCKET, **HUB))
        self.ev("session.requested", "old", cwd="/o", session_id="s-o", **HUB)
        self.assertEqual(self.look("old"), (None, None))


class Theme(unittest.TestCase):
    def test_the_emoji_with_a_forma_icon_are_the_ones_of_the_theme(self):
        with open(os.path.join(ROOT, "modules/web/static/clean/faces.js"), encoding="utf-8") as f:
            js = f.read()
        keys = set()
        for table in ("TILES", "GLYPHS"):
            keys |= set(re.findall(r'"([^"]+)": "[^"]+"', re.search(rf"export const {table} = \{{(.*?)\}};", js, re.S).group(1)))
        self.assertGreater(len(keys), 20)
        self.assertEqual(set(diricon.PAIRED), keys)

    def test_a_sign_is_an_emoji_here_when_it_is_one_for_the_theme(self):
        # the other half is tests/clean/dir-icons.test.mjs: isEmoji and tileOf of faces.js on the same file
        with open(os.path.join(ROOT, "tests/clean/emoji-signs.json"), encoding="utf-8") as f:
            signs = json.load(f)
        self.assertGreater(min(len(signs["drawn"]), len(signs["compass"])), 10)
        self.assertEqual([s for s in signs["drawn"] if not diricon.drawn(s)], [])
        self.assertEqual([s for s in signs["compass"] if diricon.drawn(s)], [])


PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40


@contextlib.contextmanager
def out(request):
    """Both ways to Icons8 answered by request(method, url, …): the search (core/nethttp) and the pictures (kept connections)."""
    def get(pool, target, *rest):
        status, _, data = request("GET", f"https://{pool.host}{target}", *rest)
        return status, data
    with mock.patch("core.nethttp.request", side_effect=request), mock.patch("modules.web.iconpool.Pool.get", get):
        yield


def net(answers, asked):
    """A stub of nethttp.request: word -> names of icons found, an exception; any picture is a PNG."""
    def request(method, url, *rest):
        asked.append(url)
        if "search" not in url.split("/")[2]:
            return 200, {}, PNG
        got = answers.get(re.search("term=([^&]*)", url).group(1).replace("%20", " "), [])
        if isinstance(got, Exception):
            raise got
        icons = [{"id": (n * 12)[:12], "commonName": n, "platform": "forma-regular"} for n in got]
        return 200, {}, json.dumps({"icons": icons}).encode()
    return out(request)


class Find(unittest.TestCase):
    def setUp(self):
        iconsearch._found.clear()
        iconsearch._seen.clear()
        self.asked, self.state = [], tempfile.mkdtemp(prefix="autoicon-")

    def find(self, words, answers, **kw):
        with net(answers, self.asked):
            return diricon_cli.find(words, self.state, **kw)

    def test_the_first_word_that_finds_something_gives_its_first_icon_and_the_file_is_kept(self):
        got = self.find("stop watch, cart ,bag", {"cart": ["trolley", "basket"], "bag": ["bag"]})
        self.assertEqual(got, ({"id": "trolleytroll", "name": "trolley"}, None))
        self.assertTrue(os.path.isfile(os.path.join(self.state, "icons8", "trolleytroll.png")))
        self.assertEqual(len(self.asked), 4, "three words and one picture")

    def test_only_the_words_go_out(self):
        self.find("rocket", {"rocket": ["rocket"]})
        self.assertEqual([u.split("?")[1] for u in self.asked],
                         ["term=rocket&platform=forma-regular&amount=48", "id=rocketrocket&format=png&size=96"])

    def test_nothing_found_or_no_words(self):
        self.assertEqual(self.find("a, b, c, d", {}), (None, "none"))
        self.assertEqual(len(self.asked), 3, "three words at most")
        self.assertEqual(self.find(" , ", {}), (None, "none"))
        self.assertEqual(len(self.asked), 3)

    def test_a_word_that_failed_does_not_stop_the_others_and_is_not_called_nothing_found(self):
        down = OSError("down")
        self.assertEqual(self.find("cart, bag", {"cart": down, "bag": ["bag"]})[0]["name"], "bag")
        self.assertEqual(self.find("tram, taxi", {"tram": down}), (None, "offline"))

    def test_the_words_are_asked_together(self):
        # one after another, three slow words and the picture would not fit into the wait
        met = threading.Barrier(3)

        def request(method, url, *rest):
            if "term=" in url:
                met.wait(20)   # broken, the search fails, unless all three are on their way
            return 200, {}, (json.dumps({"icons": [{"id": "a" * 12, "commonName": "bag", "platform": "forma-regular"}]}).encode()
                             if "term=bag" in url else b'{"icons": []}' if "term=" in url else PNG)
        with out(request):
            self.assertEqual(diricon_cli.find("cart, tram, bag", self.state, wait=30), ({"id": "a" * 12, "name": "bag"}, None))

    def test_a_word_that_hangs_does_not_take_the_one_found(self):
        hang = threading.Event()
        self.addCleanup(hang.set)

        def request(method, url, *rest):
            if "term=cart" in url:
                hang.wait(20)
            return 200, {}, (json.dumps({"icons": [{"id": "a" * 12, "commonName": "bag", "platform": "forma-regular"}]}).encode()
                             if "term=" in url else PNG)
        with out(request):
            self.assertEqual(diricon_cli.find("cart, bag", self.state, wait=5)[0], {"id": "a" * 12, "name": "bag"})

    def test_the_wait_is_bounded_whatever_the_network_does(self):
        hang, ended = threading.Event(), []
        self.addCleanup(hang.set)

        def request(method, url, *rest):
            if "term=bus" in url:   # found at once: its picture is what hangs
                return 200, {}, b'{"icons": [{"id": "aaaaaaaaaaaa", "commonName": "bus", "platform": "forma-regular"}]}'
            hang.wait(20)
            ended.append(1)
            return 500, {}, b""
        with out(request):
            for word in ("cart", "bus"):
                self.assertEqual(diricon_cli.find(word, self.state, wait=0.5), (None, "offline"))
        self.assertEqual(ended, [], "the command went on while the request still hung")
        self.assertLessEqual(diricon_cli.WAIT, 10)


class Command(Base):
    """modules/directions/icon.py on the state of a hub, with the core's decision made in-process."""
    def setUp(self):
        super().setUp()
        iconsearch._found.clear()
        iconsearch._seen.clear()
        self.asked, self.state = [], tempfile.mkdtemp(prefix="autoicon-")

    def run_(self, name, words, who=MAPS, answers=None, during=lambda: None):
        def put(type, entity, data, say=True):
            during()
            why = self.ev(type, entity, **data, **who)
            refused.extend([self.seq] if why else [])
            return self.seq
        out, refused = io.StringIO(), []
        with net({"rocket": ["rocket"]} if answers is None else answers, self.asked), contextlib.redirect_stdout(out):
            code = diricon_cli.name(name, words, put, refused, lambda: self.st, self.state, who)
        return code, out.getvalue()

    def test_the_lead_names_a_word(self):
        code, out = self.run_("maps", "rocket")
        self.assertEqual((code, self.look()[1]), (0, {"id": "rocketrocket", "name": "rocket", "by": "auto"}))
        self.assertIn("rocket", out)

    def test_what_the_core_would_refuse_asks_nobody_outside(self):
        self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        for name, who in (("maps", MAPS), ("maps", HUB), ("infra", MAPS), ("nobody", HUB)):
            code, out = self.run_(name, "rocket", who)
            self.assertEqual((code, self.asked), (2, []), (name, who))
            self.assertTrue(out.strip())
        self.ev("owner.settings", None, dir_auto_icon=False)
        self.ev("session.iconed", "maps", icon=None, picture=None, **OWNER)
        self.assertEqual((self.run_("maps", "rocket")[0], self.asked), (2, []))

    def test_a_person_who_picks_while_the_search_runs_wins(self):
        pick = lambda: self.ev("session.iconed", "maps", icon=None, picture=MAP, **OWNER)
        self.assertEqual(self.run_("maps", "rocket", during=pick)[0], 2)
        self.assertEqual(self.look()[1], {**MAP, "by": "owner"})

    def test_the_owner_names_a_word_in_the_terminal_with_the_setting_off_too(self):
        self.ev("owner.settings", None, dir_auto_icon=False)
        self.ev("session.iconed", "maps", icon="🦊", **OWNER)
        code, _ = self.run_("maps", "rocket", {"channel": "cli", "owner": True})
        self.assertEqual((code, self.look()), (0, ("🦊", {"id": "rocketrocket", "name": "rocket"})))

    def test_an_emoji_the_owner_set_while_the_search_ran_stays(self):
        real = diricon_cli.find

        def slow(*a):
            self.ev("session.iconed", "maps", icon="🦊", **OWNER)
            return real(*a)
        with mock.patch.object(diricon_cli, "find", side_effect=slow):
            self.run_("maps", "rocket", {"channel": "cli", "owner": True})
        self.assertEqual(self.look()[0], "🦊")

    def test_no_network_or_nothing_found_leaves_the_tile_and_says_so(self):
        for answers in ({"rocket": OSError("down")}, {}):
            code, out = self.run_("maps", "rocket", answers=answers)
            self.assertEqual((code, self.look()), (2, (None, None)))
            self.assertTrue(out.strip())


class Terminal(unittest.TestCase):
    def hub(self, *args, session="maps"):
        env = {k: v for k, v in os.environ.items() if not k.startswith("HUB_") and "proxy" not in k.lower()}
        # the proxy is a closed port: whatever goes out is refused at once, and nobody is reached
        env.update(HUB_STATE_DIR=self.state, HUB_CLI_WAIT="0", HTTPS_PROXY="http://127.0.0.1:9", HUB_SESSION=session,
                   HUB_DIRECTIONS=os.path.join(self.state, "directions"), HUB_CONFIG=os.path.join(self.state, "hub.json"))
        return subprocess.run([sys.executable, os.path.join(ROOT, "bin", "hub"), *args], env=env, capture_output=True, text=True)

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="autoicon-")
        who = {"channel": "cli", "owner": True}
        with open(os.path.join(self.state, "journal.jsonl"), "w") as f:
            for i, (t, e, d) in enumerate([("owner.settings", None, {"dir_auto_icon": True}),
                                           ("session.requested", "maps", {"cwd": self.state, "session_id": "s-m", **who}),
                                           ("session.started", "maps", {}),
                                           ("task.backlog", None, {"slug": "maps", "session": "maps", **who})], 1):
                f.write(json.dumps({"seq": i, "ts": i, "type": t, "entity": e, "data": d}) + "\n")

    def facts(self):
        return [e["type"] for e in self.events()]

    def events(self):
        return [e for _, e in spool.take(os.path.join(self.state, "spool"))]

    def test_a_direction_is_created_without_the_network(self):
        r = self.hub("direction", "new", "maps", "--icon", "map, compass")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertTrue(os.path.isdir(os.path.join(self.state, "directions", "maps", "backlog")))
        self.assertIn("Icons8 did not answer", r.stdout)
        self.assertEqual(self.facts().count("session.iconed"), 0)

    def test_the_owners_terminal_makes_no_lead_by_an_icon(self):
        # a session called as the direction, one that leads it already, and none: the same facts as without --icon
        with open(os.path.join(self.state, "journal.jsonl"), "a") as f:
            who = {"channel": "cli", "owner": True}
            for i, (t, e, d) in enumerate([("session.requested", "roads", {"cwd": self.state, "session_id": "s-r", **who}),
                                           ("session.started", "roads", {}),
                                           ("task.backlog", None, {"slug": "tiles", "session": "roads", **who})], 5):
                f.write(json.dumps({"seq": i, "ts": i, "type": t, "entity": e, "data": d}) + "\n")
        for slug, said in (("roads", "hub direction lead roads <session>"), ("parks", "hub direction lead parks <session>"),
                           ("maps", "Icons8 did not answer")):
            with self.subTest(slug):
                r = self.hub("direction", "new", slug, "--icon", "tree", session="")
                self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
                self.assertEqual(self.facts(), [])
                self.assertIn(said, r.stdout)
                self.assertTrue(os.path.isdir(os.path.join(self.state, "directions", slug, "backlog")))

    def test_the_owners_terminal_names_the_lead_and_its_icon_waits_for_it(self):
        r = self.hub("direction", "new", "parks", "--session", "keeper", "--icon", "tree", session="")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertEqual([(e["type"], e["data"].get("session")) for e in self.events()], [("task.backlog", "keeper")])

    def test_a_lead_is_named_with_the_former_names_of_the_direction(self):
        self.assertEqual(self.hub("direction", "new", "maps").returncode, 0)
        self.assertEqual(self.hub("direction", "rename", "maps", "atlas", session="").returncode, 0)
        r = self.hub("direction", "lead", "atlas", "maps", session="")
        self.assertEqual(r.returncode, 0, r.stderr)
        fact = [e["data"] for e in self.events() if e["type"] == "task.backlog"][-1]
        self.assertEqual((fact["slug"], fact["slugs"]), ("atlas", ["atlas", "maps"]))

    def test_a_former_name_another_direction_took_is_not_sent(self):
        self.assertEqual(self.hub("direction", "new", "maps").returncode, 0)
        self.assertEqual(self.hub("direction", "rename", "maps", "atlas", session="").returncode, 0)
        self.assertEqual(self.hub("direction", "new", "maps").returncode, 0)
        r = self.hub("direction", "lead", "atlas", "infra", session="")
        self.assertEqual(r.returncode, 0, r.stderr)
        fact = [e["data"] for e in self.events() if e["type"] == "task.backlog"][-1]
        self.assertEqual((fact["slug"], fact.get("slugs")), ("atlas", None))
        self.assertEqual(self.hub("direction", "rename", "maps", "zoo", session="").returncode, 0)
        self.assertEqual(self.hub("direction", "lead", "zoo", "infra", session="").returncode, 0)
        fact = [e["data"] for e in self.events() if e["type"] == "task.backlog"][-1]
        self.assertEqual((fact["slug"], fact.get("slugs")), ("zoo", ["zoo", "maps"]))   # nobody's own name by now

    def test_without_a_word_the_command_says_how_to_name_one(self):
        r = self.hub("direction", "new", "maps")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('hub session icon maps --picture "', r.stdout)

    def test_the_command_of_the_icon(self):
        r = self.hub("session", "icon", "maps", "--picture", "map")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("Icons8 did not answer", r.stdout)
        self.assertNotIn("session.iconed", self.facts())
        r = self.hub("session", "icon", "maps", "--picture", "map", session="infra")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("it leads", r.stdout)


if __name__ == "__main__":
    unittest.main()
