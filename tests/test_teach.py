"""The offers of a direction and of a specialist under a result (core/teach.py): when one is made, every reason it is not,
and what the answers leave behind. Folded from events; hubd's look at the folder is tests/test_teach_job.py."""
import tests  # noqa: F401 - keep the machine's settings out
import glob
import json
import os
import unittest

from core import delegations, executors, forms, reducer, teach, views
from tests.test_first_run import CORE, OWNER, Case

DAY = 86400
SHOP = "/home/x/shop-site"
CATALOG = {"directions": {"kind": "plugin", "risk": [], "path": "/p"}}
HUB = {"channel": "session", "sender": "hub", "owner": False}


class Base(Case):
    def setUp(self):
        super().setUp()
        self.now = 1_000_000.0
        self.start()
        self.ev("catalog.loaded", tools=CATALOG, **CORE)
        self.hub()
        self.turn("hub", "Hello")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.now += 1
        self.r.feed({"seq": self.seq, "ts": self.now, "type": type, "entity": entity, "src": "web", "data": data})
        return self.seq

    def why(self, type, entity=None, **data):
        return reducer.reduce(reducer.copy_state(self.st), {"seq": self.seq + 1, "ts": self.now + 1, "type": type, "entity": entity,
                                                            "src": "web", "data": data})[2]

    def start(self, **more):
        super().start(**{"teach_on": 1, **more})

    def due(self):
        return teach.due(self.st, self.now + 1)

    def offer(self):
        return teach.record(self.st).get("offer")

    def later(self, days=1.0):
        self.now += days * DAY

    def matter(self, name="shop-site", cwd=SHOP, answer="The catalog is ready", **more):
        """A task from the page, whose reply stands in the hub's feed -> the seq of the reply."""
        self.disk(name, cwd=cwd, **more)
        mid = next(m["id"] for m in self.st["messages"].values() if m["session"] == name and m["state"] == "queued")
        return self.turn(name, answer, mid)

    def write(self, to, text="And the filter?", answer="The filter works"):
        seq = self.ev("message.received", to=to, text=text, **OWNER)
        return self.turn(to, answer, f"m{seq}") if answer else seq

    def back(self, **more):
        """They came back to the folder on another day."""
        self.matter("catalog", **more)
        self.later()
        return self.matter("delivery", **more)

    def offered(self):
        got = self.due()
        self.assertIsNotNone(got)
        got.pop("seq")
        return self.ev("teach.offered", got["session"], **got, **CORE)


class WhenDirection(Base):
    def test_words_about_the_folder_on_two_days_make_the_case(self):
        self.matter("catalog")
        self.assertIsNone(self.due())   # one day only
        self.later()
        at = self.matter("delivery")
        got = self.due()
        self.assertEqual((got["kind"], got["session"], got["folder"], got["at"]), ("direction", "delivery", SHOP, at))

    def test_twice_on_one_day_is_not_coming_back(self):
        self.matter("catalog")
        self.matter("delivery")
        self.assertIsNone(self.due())

    def test_a_matter_of_continue_is_a_return_at_once(self):
        self.disk("shop-site", cwd=SHOP)
        self.st["sessions"]["shop-site"]["deal"] = True   # core/resume._came_up
        mid = self.queued("shop-site")[0]
        self.turn("shop-site", "The catalog is ready", mid)
        self.assertEqual(self.due()["kind"], "direction")

    def test_the_hubs_words_on_its_executors_result_carry_it(self):
        self.executor("catalog")
        self.later()
        at = self.executor("delivery")
        got = self.due()
        self.assertEqual((got["kind"], got["session"]), ("direction", "delivery"))
        self.assertEqual((at, [i["text"] for i in self.rows() if i["seq"] == got["at"]]), (self.seq - 1, ["Done: the page is there"]))

    def executor(self, name, said="Done: the page is there", words=True):
        """The owner asks the hub, the hub raises an executor in a copy of the repo, tells what it brought."""
        first = self.ev("message.received", to="hub", text="Make a page", **OWNER) if words else None
        self.ev("turn.started", "hub", marker=f"m{first}" if words else None)
        self.ev("task.run_requested", name, task="Make a page", repo=SHOP, **HUB)
        self.ev("turn.result", "hub", text="On it")
        self.ev("turn.stopped", "hub")
        self.ev("session.requested", name, session_id=f"s-{name}", cwd=f"{SHOP}/.claude/worktrees/{name}", executor=True, raised_by="hub",
                worktree={"path": f"{SHOP}/.claude/worktrees/{name}", "repo": SHOP, "commits": True}, **CORE)
        self.ev("delegation.created", None, session=name, for_session="hub", context="Make a page", **CORE)
        self.turn(name, "The page is there", self.queued(name)[0])
        note = self.queued("hub") or [m["id"] for m in self.st["messages"].values() if m["session"] == "hub" and m["state"] == "typing"]
        self.note = self.st["messages"][note[0]]["text"]
        return self.turn("hub", said, note[0])

    def test_a_chain_nobody_of_the_people_began_is_no_case(self):
        self.executor("catalog", words=False)
        self.later()
        self.executor("delivery", words=False)
        self.assertIsNone(self.due())

    def test_the_executors_result_says_nothing_of_directions_where_the_page_does(self):
        self.executor("catalog")
        self.assertNotIn("make this a direction", self.note)
        self.start(teach_on=0)
        self.executor("delivery")
        self.assertIn("make this a direction", self.note)
        self.assertIn("make this a direction", executors.ONBOARD)


class NotNow(Base):
    """Each refusal of the rule, over a case that passes without it."""
    def setUp(self):
        super().setUp()
        self.back()
        self.assertIsNotNone(self.due())

    def test_a_failed_result(self):
        self.write("delivery", answer=None)
        self.ev("turn.started", "delivery", marker=f"m{self.seq}")
        self.ev("turn.result", "delivery", text="API Error", is_error=True)
        self.assertIsNone(self.due())

    def test_a_question_waits_for_them(self):
        self.st["sessions"]["catalog"]["asks"] = [{"request_id": "r1", "id": "q1", "since": self.now, "tool": "AskUserQuestion", "input": {}}]
        self.assertIsNone(self.due())

    def test_somebody_works(self):
        self.ev("turn.started", "catalog", marker=None)
        self.assertIsNone(self.due())

    def test_a_message_or_an_executor_is_on_its_way(self):
        self.st["runs"] = {"x": {"state": "queued"}}
        self.assertIsNone(self.due())
        self.st["runs"] = {}
        self.assertIsNotNone(self.due())
        self.st["messages"]["m9999"] = {"id": "m9999", "session": "hub", "state": "queued", "text": "", "created": 1}
        self.assertIsNone(self.due())

    def test_they_are_away(self):
        self.st["owner"]["state"] = "away"
        self.assertIsNone(self.due())

    def test_a_case_is_not_kept(self):
        self.assertIsNone(teach.due(self.st, self.now + teach.LOOK + 1))
        self.assertIsNone(teach.due(self.st, self.now - 100))   # the clock went back

    def test_the_folder_is_led_already(self):
        self.st["sessions"]["catalog"]["backlog"] = "shop"
        self.assertIsNone(self.due())

    def test_a_specialist_is_there(self):
        self.st["sessions"]["catalog"]["role"] = "agent"
        self.assertIsNone(self.due())

    def test_one_a_day_for_the_whole_hub(self):
        self.offered()
        self.ev("teach.dismissed", id=self.offer()["id"], **OWNER)
        self.back(cwd="/home/x/maps") if False else None
        self.ev("message.received", to="hub", text="Thanks", **OWNER)
        self.assertIsNone(self.offer())
        self.st["teach"]["folders"]["/home/x/maps"] = {"days": ["2026-01-01", "2026-01-02"]}
        self.turn("hub", "Welcome", f"m{self.seq}")
        self.matter("maps", cwd="/home/x/maps")
        self.assertIsNone(self.due())
        self.later(1.01)
        self.write("maps", answer=None)
        self.turn("maps", "The map is there", f"m{self.seq}")
        self.assertIsNone(self.due())   # said in its own chat: no row of the hub's feed
        self.matter("maps-2", cwd="/home/x/maps")
        self.assertEqual(self.due()["folder"], "/home/x/maps")

    def test_no_tool_no_promise(self):
        self.st["catalog"].pop("directions")
        self.assertIsNone(self.due())
        self.assertFalse(teach.speaks(self.st))

    def test_the_executors_turn_broke_off(self):
        self.st["messages"]["m7000"] = {"id": "m7000", "session": "hub", "cause": forms.RESULT, "task": "d7000"}
        self.st["sessions"]["hub"].update(turn_head="m7000", turn_also=[])
        for state, brought in (("replied", "delivery"), ("done", "delivery"), ("stopped", None), ("working", None)):
            self.st["delegations"]["d7000"] = {"id": "d7000", "session": "delivery", "root": "m1", "state": state}
            self.assertEqual((teach._brought(self.st, "hub") or {}).get("session"), brought, state)

    def test_a_hub_that_knows_the_word_is_told_nothing(self):
        for n in range(teach.KNOWN):
            self.ev("session.requested", f"d{n}", session_id=f"s-d{n}", cwd=f"/home/x/d{n}", **OWNER)
            self.st["sessions"][f"d{n}"].update(backlog=f"d{n}", state="asleep")
        self.assertFalse(teach.learning(self.st, "direction"))
        self.assertIsNone(self.due())

    def test_an_earlier_core_makes_none(self):
        self.start(teach_on=0)
        self.assertIsNone(self.due())
        self.assertIsNotNone(self.why("teach.offered", "delivery", kind="direction", session="delivery", folder=SHOP, at=1, **CORE))

    def test_what_hubd_says_must_be_the_case(self):
        got = self.due()
        got.pop("seq")
        for change in ({"kind": "specialist"}, {"session": "catalog"}, {"folder": "/x"}, {"at": 1}):
            self.assertEqual(forms.code_of(self.why("teach.offered", "delivery", **{**got, **change}, **CORE)), teach.OVER_CODE)
        self.assertIsNone(self.why("teach.offered", "delivery", **got, **CORE))


class WhenSpecialist(Base):
    def setUp(self):
        super().setUp()
        for name in ("reviews", "reviews-2"):
            self.matter(name, cwd="/home/x/reviews")

    def settle(self):
        teach._entry(self.st, "/home/x/reviews", self.now)["no"] = ["direction"]

    def test_the_third_helper_of_a_week_once_the_direction_is_settled(self):
        self.settle()
        self.assertIsNone(self.due())   # the second
        self.matter("reviews-3", cwd="/home/x/reviews")
        self.assertEqual((self.due()["kind"], self.due()["session"]), ("specialist", "reviews-3"))
        self.offered()
        self.assertEqual(self.offer()["n"], 3)

    def test_not_to_a_codex_session_yet(self):
        self.settle()
        self.matter("reviews-3", cwd="/home/x/reviews")
        self.assertIsNotNone(self.due())
        self.st["sessions"]["reviews-3"]["engine"] = "codex"
        self.assertIsNone(self.due())

    def test_the_direction_goes_first(self):
        self.later()
        self.matter("reviews-3", cwd="/home/x/reviews")
        self.assertEqual(self.due()["kind"], "direction")

    def test_one_brought_back_is_no_new_helper(self):
        self.settle()
        self.later(10)
        for name in ("reviews", "reviews-2"):
            self.st["sessions"][name]["state"] = "asleep"
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/home/x/reviews", revive=True, **OWNER)
        self.assertEqual(teach.helpers(self.st["teach"]["folders"]["/home/x/reviews"], self.now), [])

    def test_three_within_more_than_a_week_are_no_repeat(self):
        self.settle()
        self.later(7.1)
        self.matter("reviews-3", cwd="/home/x/reviews")
        self.assertIsNone(self.due())

    def test_a_folder_with_its_specialist_is_left_alone(self):
        self.settle()
        self.matter("reviews-3", cwd="/home/x/reviews")
        self.st["sessions"]["reviews"]["role"] = "agent"
        self.assertIsNone(self.due())

    def test_the_hubs_own_agents_teach_nobody_the_word(self):
        self.st["system"] = ["hub-dev", "agent-dev", "x"]
        for n in self.st["system"]:
            self.ev("session.requested", n, session_id=f"s-{n}", cwd="/home/x/core", **OWNER)
            self.st["sessions"][n].update(role="agent", state="asleep")
        self.assertTrue(teach.learning(self.st, "specialist"))


class Answers(Base):
    def setUp(self):
        super().setUp()
        self.at = self.back()
        self.id = self.offered()

    def seen(self):
        self.ev("teach.shown", id=self.id, **OWNER)

    def no(self):
        return self.st["teach"]["folders"][SHOP].get("no") or []

    def view(self):
        return self.r.snapshot().get("teach")

    def test_the_snapshot_says_what_the_line_needs(self):
        got = self.view()
        self.assertEqual({k: got[k] for k in ("id", "kind", "session", "name", "at", "state", "shown")},
                         {"id": self.id, "kind": "direction", "session": "delivery", "name": "shop-site", "at": self.at, "state": "open", "shown": False})
        self.assertIn(self.at, [i["seq"] for i in self.rows()])   # the row it stands under is in the hub's feed
        self.seen()
        self.assertTrue(self.view()["shown"])

    def test_not_needed_is_for_good_and_undo_takes_it_back(self):
        self.ev("teach.dismissed", id=self.id, **OWNER)
        self.assertEqual((self.view()["state"], self.no()), ("declined", ["direction"]))
        self.ev("teach.restored", id=self.id, **OWNER)
        self.assertEqual((self.view()["state"], self.no()), ("open", []))
        self.ev("teach.dismissed", id=self.id, **OWNER)
        self.later(30)
        self.ev("teach.expired", id=self.id, **CORE)
        self.assertIsNone(self.view())
        self.matter("third")
        self.assertIsNone(self.due())

    def test_only_the_owner_answers(self):
        for kind in ("teach.shown", "teach.dismissed"):
            self.assertIsNotNone(self.why(kind, id=self.id, **HUB))
            self.assertIsNotNone(self.why(kind, id=self.id, channel="plugin", sender="mod:x", owner=True))
        self.assertIsNotNone(self.why("task.backlog", slug="shop-site", session="delivery", teach=self.id, **HUB))

    def test_words_to_the_hub_or_to_the_helper_end_it(self):
        self.write("catalog", answer=None)
        self.assertIsNotNone(self.view())   # another chat
        self.write("delivery", answer=None)
        self.assertIsNone(self.view())

    def test_a_task_from_the_first_screen_ends_it(self):
        self.disk("downloads", cwd="/home/x/ws/downloads")
        self.assertIsNone(self.view())

    def test_two_left_with_no_answer_are_a_refusal_and_a_week_is_between(self):
        self.seen()
        self.write("hub")
        self.assertEqual((self.view(), self.no()), (None, []))
        self.later(6)
        self.matter("third")
        self.assertIsNone(self.due())
        self.later(1.1)
        self.matter("fourth")
        self.id = self.offered()
        self.seen()
        self.write("hub")
        self.assertEqual(self.no(), ["direction"])

    def test_one_nobody_saw_is_no_answer(self):
        for _ in range(3):
            self.later(8)
            self.ev("teach.expired", id=self.id, **CORE)
            self.assertEqual(self.no(), [])
            self.matter(f"more-{self.seq}")
            self.id = self.offered()

    def test_it_stands_a_day(self):
        self.assertIsNotNone(self.why("teach.expired", id=self.id, **CORE))
        self.assertIsNone(teach.expired(self.st, self.now))
        self.later()
        self.assertEqual(teach.expired(self.st, self.now)["id"], self.id)

    def test_yes_makes_the_direction_gives_its_tool_and_asks_to_write_down(self):
        self.ev("task.backlog", slug="shop-site", session="delivery", name="shop-site", teach=self.id, **OWNER)
        self.assertEqual((self.view()["state"], self.offer()["state"]), ("open", "making"))   # the name and "made" come together
        self.write("hub", answer=None)
        self.assertEqual(self.offer()["state"], "making")   # words in between do not lose what was promised
        self.ev("session.renamed", "delivery", to="shop-site", **OWNER)
        self.ev("teach.made", "shop-site", id=self.id, **CORE)
        sess = self.st["sessions"]["shop-site"]
        self.assertEqual((sess["backlog"], sess["tools"], self.view()["state"], self.view()["session"]),
                         ("shop-site", ["directions"], "made", "shop-site"))
        [told] = self.told("shop-site")
        self.assertIn("hub show catalog", told["text"])
        self.assertFalse(told.get("from_owner"))
        self.assertIsNotNone(self.why("task.backlog", slug="shop-site-2", session="shop-site", teach=self.id, **OWNER))   # once
        self.write("hub", answer=None)
        self.assertIsNone(self.view())

    def told(self, name):
        return [m for m in self.st["messages"].values() if m["session"] == name and "hub direction decide" in str(m["text"])]

    def yes(self):
        self.ev("task.backlog", slug="shop-site", session="delivery", teach=self.id, **OWNER)
        self.ev("teach.made", "delivery", id=self.id, **CORE)

    def wrote(self, **turn):
        """The turn of the write-down is over -> what hubd is to look at."""
        mid = self.told("delivery")[-1]["id"]
        self.assertIsNone(teach.to_check(self.st))
        self.turn("delivery", "Written down", mid, **turn)
        return teach.to_check(self.st)

    def test_an_earlier_matter_is_named_however_long_ago_it_was(self):
        self.ev("teach.dismissed", id=self.id, **OWNER)
        self.ev("teach.restored", id=self.id, **OWNER)
        self.st["teach"]["folders"][SHOP]["born"][0][0] -= 20 * DAY
        self.yes()
        self.assertIn("hub show catalog", self.told("delivery")[0]["text"])

    def test_nothing_written_down_is_asked_once_more_and_no_more(self):
        self.yes()
        w = self.wrote()
        self.assertEqual((w["kind"], w["slug"]), ("direction", "shop-site"))
        self.ev("teach.written", "delivery", message=w["message"], ok=False, **CORE)
        self.assertEqual(len(self.told("delivery")), 2)
        self.ev("teach.written", "delivery", message=self.wrote()["message"], ok=False, **CORE)
        self.assertEqual((len(self.told("delivery")), teach.to_check(self.st)), (2, None))

    def test_what_a_person_stopped_is_not_asked_again(self):
        self.yes()
        self.ev("turn.started", "delivery", marker=self.told("delivery")[-1]["id"])
        self.ev("session.interrupt_requested", "delivery", channel="session", sender="hub", owner=False)
        self.assertIn("write", self.st["teach"])   # the hub stopped it: the person was promised, it is looked at all the same
        self.ev("session.interrupt_requested", "delivery", **OWNER)
        self.assertNotIn("write", self.st["teach"])

    def test_a_stop_of_the_turn_before_it_is_no_answer(self):
        self.ev("turn.started", "delivery", marker="x1")
        self.yes()
        self.ev("session.interrupt_requested", "delivery", **OWNER)
        self.assertIn("write", self.st["teach"])

    def test_a_turn_a_limit_cut_is_not_over(self):
        self.yes()
        self.assertIsNotNone(self.wrote())
        self.st["sessions"]["delivery"]["limit_cut"] = {"ts": 1}
        self.assertIsNone(teach.to_check(self.st))
        self.st["sessions"]["delivery"].pop("limit_cut")
        self.ev("teach.written", "delivery", message=teach.to_check(self.st)["message"], ok=True, **CORE)
        self.assertIsNone(teach.to_check(self.st))
        self.assertEqual(len(self.told("delivery")), 1)

    def test_a_sleeping_helper_is_raised_by_the_same_event(self):
        self.ev("session.parked", "delivery", why="idle", **CORE)
        self.assertEqual(self.st["sessions"]["delivery"]["state"], "parked")
        self.ev("task.backlog", slug="shop-site", session="delivery", teach=self.id, **OWNER)
        event = {"seq": self.seq + 1, "ts": self.now + 1, "type": "teach.made", "entity": "delivery", "src": "core", "data": {"id": self.id, **CORE}}
        _, actions, why = reducer.reduce(self.st, event)
        self.assertIsNone(why)
        self.assertEqual([a["do"] for a in actions if a.get("session") == "delivery"], ["spawn"])

    def test_the_line_goes_when_it_is_no_direction_any_more(self):
        self.yes()
        self.assertEqual(self.view()["state"], "made")
        self.ev("task.backlog_dropped", slug="shop-site", session="delivery", **OWNER)
        self.assertEqual((self.view(), teach.to_check(self.st)), (None, None))

    def test_yes_to_an_offer_that_is_over_changes_nothing(self):
        self.write("hub")
        self.assertEqual(forms.code_of(self.why("task.backlog", slug="shop-site", session="delivery", teach=self.id, **OWNER)), teach.OVER_CODE)
        self.assertIsNone(self.st["sessions"]["delivery"].get("backlog"))
        self.assertIsNone(self.why("task.backlog", slug="shop-site", session="delivery", **OWNER))   # by hand - as always

    def test_yes_is_for_the_session_and_the_kind_offered(self):
        self.assertIsNotNone(self.why("task.backlog", slug="shop-site", session="catalog", teach=self.id, **OWNER))
        self.assertIsNotNone(self.why("session.role_set", "delivery", role="agent", about="x", teach=self.id, **OWNER))

    def test_a_direction_made_another_way_takes_the_offer_down(self):
        self.ev("task.backlog", slug="shop-site", session="catalog", **OWNER)
        self.assertIsNone(self.view())
        self.assertEqual(self.no(), [])

    def test_a_removed_session_takes_it_along(self):
        self.st["sessions"]["delivery"]["state"] = "removed"
        self.ev("owner.seen", "hub", **OWNER)
        self.assertIsNone(self.view())

    def test_what_a_newcomer_need_not_read_about_mini_hubs(self):
        plain = {"name": "delivery"}
        self.assertIsNone(teach.hush(self.st, plain, "after the current task"))
        self.assertEqual(teach.hush(self.st, {**plain, "folder_error": "dubious ownership"}, "the folder"), "the folder")
        self.st.pop(teach.MARK)
        self.assertEqual(teach.hush(self.st, plain, "after the current task"), "after the current task")


class YesSpecialist(Base):
    def test_the_same_session_becomes_it_and_reads_the_earlier_matters(self):
        for name in ("reviews", "reviews-2", "reviews-3"):
            self.st["teach"]["folders"]["/home/x/reviews"]["no"] = ["direction"] if name != "reviews" else None
            self.matter(name, cwd="/home/x/reviews")
        self.id = self.offered()
        self.ev("session.role_set", "reviews-3", role="agent", about="Answers to customers", teach=self.id, **OWNER)
        sess = self.st["sessions"]["reviews-3"]
        self.assertEqual((sess["role"], self.offer()["state"]), ("agent", "made"))
        self.assertEqual(sess["state"], "starting")   # a new launch: its own CLAUDE.md is in the instructions before it reads this
        [told] = [m for m in self.st["messages"].values() if m["session"] == "reviews-3" and "hub show reviews, hub show reviews-2" in str(m["text"])]
        self.assertIn("hub session role reviews-3 agent --about", told["text"])
        mine = {"channel": "session", "sender": "reviews-3", "owner": False}
        self.assertIsNotNone(self.why("session.role_set", "reviews-3", role="worker", about="x", **mine))
        self.assertIsNotNone(self.why("session.role_set", "reviews-3", role="agent", about="x", **{**mine, "sender": "reviews"}))
        self.ev("session.role_set", "reviews-3", role="agent", about="Replies to reviews", **mine)   # its own line, once
        self.assertEqual(self.st["sessions"]["reviews-3"]["about"], "Replies to reviews")
        self.assertIsNotNone(self.why("session.role_set", "reviews-3", role="agent", about="Anything else", **mine))
        self.ev("session.role_set", "reviews-3", role="worker", **OWNER)
        self.assertEqual((self.offer(), teach.record(self.st).get("write")), (None, None))   # it is no specialist any more

    def test_the_owners_line_is_not_written_over(self):
        self.st["sessions"]["hub"]["kind"] = "hub"
        self.matter("reviews", cwd="/home/x/reviews")
        self.st["sessions"]["reviews"].update(role="agent", names_work=True)
        self.ev("session.role_set", "reviews", role="agent", about="My words", **OWNER)
        self.assertIsNotNone(self.why("session.role_set", "reviews", role="agent", about="Its words", channel="session", sender="reviews", owner=False))

    def setUp(self):
        super().setUp()
        teach._entry(self.st, "/home/x/reviews", self.now)


class Records(Base):
    def test_folders_do_not_grow_for_ever_and_a_refusal_stays(self):
        teach._entry(self.st, "/f/kept", 1)["no"] = ["direction"]
        for n in range(teach.FOLDERS + 20):
            teach._entry(self.st, f"/f/{n}", 10 + n)
        folders = self.st["teach"]["folders"]
        self.assertLessEqual(len(folders), teach.FOLDERS + 1)
        self.assertIn("/f/kept", folders)
        self.assertNotIn("/f/0", folders)

    def test_a_windows_folder_is_called_by_its_last_part(self):
        self.assertEqual(teach.short("C:\\work\\shop-site"), "shop-site")
        self.assertEqual(teach.folder_of({"cwd": "/home/x/maps/"}), "/home/x/maps")

    def test_a_hub_that_needs_no_offer_keeps_no_records(self):
        for n in range(teach.KNOWN):
            for kind in ({"backlog": f"d{n}"}, {"role": "agent"}):
                name = f"{next(iter(kind))}{n}"
                self.ev("session.requested", name, session_id=f"s-{name}", cwd=f"/home/x/{name}", **OWNER)
                self.st["sessions"][name].update(state="asleep", **kind)
        self.st.pop("teach", None)
        self.matter("catalog")
        self.assertEqual(teach.record(self.st), {})


class Names(unittest.TestCase):
    """What a text names is what the person sees on the page, in every language: the button, the group of the list."""

    def test_the_names_inside_the_texts_are_the_ones_on_the_page(self):
        quoted = {"core.msg.teach_direction": "web.teach.yes_direction", "core.msg.teach_specialist": "web.teach.yes_specialist"}
        groups = {"web.teach.made_direction": "web.sidebar.group_directions", "web.teach.made_direction_named": "web.sidebar.group_directions",
                  "web.teach.made_specialist": "web.sidebar.group_agents"}
        for path in sorted(glob.glob(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "i18n", "*.json"))):
            with open(path, encoding="utf-8") as f:
                texts = json.load(f)
            for key, name in {**quoted, **groups}.items():
                if key not in texts or name not in texts:
                    continue   # not a catalog, or a language not translated yet
                shown = texts[name] if key in quoted or len(texts[name]) < 7 else texts[name][:-2]   # its ending changes with the case
                with self.subTest(language=os.path.basename(path), key=key):
                    self.assertIn(shown, texts[key])


if __name__ == "__main__":
    unittest.main()
