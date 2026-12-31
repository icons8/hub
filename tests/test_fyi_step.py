"""hub.json `fyi_when_free`: a turn that stands on a long command takes what waits in its queue (core/fyistep.py). Before,
letters of sessions and of other hubs and the core's notes stood there until the turn ended, and the owner pressed "Send
now" on each."""
import os
import re
import tests  # noqa: F401 — ignore this machine's settings
import unittest

from core import forms, fyistep, insertback, machines, reducer
from tests.test_fyi_when_free import MAPS, OWNER, Base

PLAN = {"channel": "session", "owner": False, "sender": "planner"}


class Step(Base):
    def setUp(self):
        super().setUp()
        self.now = 5000
        self.ev("session.requested", "planner", cwd="/p", session_id="s-p", role="agent", about="Plans", **OWNER)
        self.ev("session.started", "planner")
        self.task = self.start_turn()

    def ev(self, type, entity=None, **data):
        """The clock of these tests: self.now, moved by at()."""
        self.seq += 1
        e = {"seq": self.seq, "ts": getattr(self, "now", 1000) + self.seq / 1000, "type": type, "entity": entity, "data": data}
        self.log.append(e)
        self.st, acts, why = reducer.reduce(self.st, e)
        self.acts += acts
        return why

    def later(self, sec):
        self.now += sec
        for due, name, n in reducer.pending_timers(self.st, self.now + 1):   # as hubd: what is due
            if due <= self.now + 1 and name.startswith(fyistep.TIMER):
                self.now += 1
                self.assertIsNone(self.ev("timer.fired", name, attempt=n, n=n))
                self.assertNotIn(name, [x[1] for x in reducer.pending_timers(self.st, self.now)])   # it does not fire again

    def tool(self, tid="t1", **kw):
        self.ev("turn.tool", "devops", id=tid, name="Bash", input={"command": "sleep 300"}, **kw)

    def tool_ends(self, tid="t1"):
        self.ev("turn.tool_result", "devops", id=tid, error=False, text="")

    def inserted(self):
        return [a["message"] for a in self.acts if a["do"] == "type" and a["session"] == "devops"
                and "in the middle of your turn" in a["text"]]

    def state(self, mid):
        return self.msg(mid)["state"]


class Takes(Step):
    def test_a_letter_goes_in_when_the_step_is_long(self):
        self.tool()
        mid = self.send("tile 12 is ready")
        self.later(50)
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))   # a short step: as before
        self.later(10)
        self.assertEqual((self.state(mid), self.inserted()), ("delivered", [mid]))
        self.assertEqual(self.st["sessions"]["devops"]["inserted_unread"], [mid])
        self.tool_ends()
        self.ev("turn.started", "devops", marker=mid, prompt_head="…")
        self.end_turn()
        self.later(100)
        self.assertEqual(self.inserted(), [mid])   # once

    def test_one_that_comes_during_a_long_step_goes_at_once(self):
        self.tool()
        self.later(90)
        mid = self.send("tile 12 is ready")
        self.assertEqual(self.inserted(), [mid])

    def test_with_the_setting_off_it_waits_for_the_end_of_the_turn(self):
        self.ev("owner.settings", None, timezone="UTC", fyi_when_free=False)
        self.tool()
        mid = self.send("tile 12 is ready")
        self.later(600)
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))
        self.assertNotIn("steps", self.st["sessions"]["devops"])

    def test_an_earlier_core_folds_as_it_did(self):
        self.ev("core.started", None, pid=2, i18n=1)
        self.tool()
        mid = self.send("tile 12 is ready")
        self.later(600)
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))

    def test_a_turn_of_short_steps_takes_what_waited_a_minute(self):
        # half an hour with no long command: 8 letters stood in the queue, the owner asked why nothing goes
        first = self.send("tile 12 is ready")
        at = {}
        for n in range(12):
            self.tool(f"t{n}")
            if n == 4:
                second = self.send("tile 13 is ready")
            self.later(20)
            for m in self.inserted():
                at.setdefault(m, n)
            self.tool_ends(f"t{n}")
        self.assertEqual(at, {first: 2, second: 6})   # the step that ran, or began, a minute after it came
        self.assertNotIn("steps", self.st["sessions"]["devops"])

    def test_never_between_the_steps(self):
        # the model thinks: were the process to go, nobody could tell whether it read the line
        mid = self.send("tile 12 is ready")
        self.later(600)
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))
        self.tool()
        self.assertEqual(self.inserted(), [mid])   # with the next step, at once

    def test_a_command_left_running_is_no_step_the_turn_stands_on(self):
        # Codex: a dev server has no end while the model works on
        self.st["sessions"]["devops"]["engine"] = "codex"
        self.tool("server")
        self.later(20)
        self.tool("edit")
        self.later(5)
        self.tool_ends("edit")
        self.assertNotIn("steps", self.st["sessions"]["devops"])
        self.later(50)
        mid = self.send("tile 12 is ready")
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))
        self.tool("server2")
        self.later(20)
        self.ev("session.said", "devops", text="The server is up, I go on with the map.")
        self.assertNotIn("steps", self.st["sessions"]["devops"])

    def test_steps_of_one_answer_the_long_one_counts(self):
        self.tool("build")
        self.later(8)   # Claude Code tells of the next call of one answer when it is written: a big Write takes a while
        self.tool("quick")
        self.later(3)
        self.tool_ends("quick")
        mid = self.send("tile 12 is ready")
        self.later(60)
        self.assertEqual(self.inserted(), [mid])

    def test_the_wait_for_a_permission_is_not_the_command_running(self):
        self.tool()
        self.ev("permission.requested", "devops", request_id="r1", tool="Bash", input={"command": "sleep 300"})
        self.assertEqual(self.st["sessions"]["devops"]["state"], "dialog")
        self.later(300)
        mid = self.send("tile 12 is ready")
        self.assertIsNone(self.ev("permission.answered", "devops", request_id="r1", behavior="allow", **OWNER))
        self.assertEqual((self.st["sessions"]["devops"]["state"], self.state(mid)), ("busy", "queued"))
        self.later(61)
        self.assertEqual(self.inserted(), [mid])

    def test_a_step_of_a_helper_agent_is_not_the_sessions(self):
        self.tool(parent="t0")
        mid = self.send("tile 12 is ready")
        self.later(600)
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))

    def test_what_needs_a_turn_of_its_own_waits(self):
        self.tool()
        his = self.send("and renew the certificate", who=OWNER)
        self.ev("message.received", None, to="devops", text="/compact", slash=True, **OWNER)
        slash = f"m{self.seq}"
        self.ev("delegation.requested", None, to="devops", text="build the south", channel="session", owner=False, sender="maps")
        note = reducer.new_message(self.st, "m900", "devops", "Connected: a tool.", self.now, origin=forms.ORIGIN_CORE)["id"]
        self.later(600)
        self.assertEqual(self.inserted(), [])
        self.assertEqual({self.state(m) for m in (his, note) if m in self.st["messages"]}, {"queued"})
        self.assertNotIn(slash, self.inserted())

    def test_the_cores_notes_on_a_hand_in_and_on_another_hub(self):
        for n, extra in enumerate(({"lessons_of": "maps-1"}, {"hubbus": {"contact": "harbor", "inbox": "b1"}})):
            reducer.new_message(self.st, f"m90{n}", "devops", "a note", self.now, origin=forms.ORIGIN_CORE, **extra)
        self.tool()
        self.later(61)
        self.assertEqual(self.inserted(), ["m900", "m901"])

    def test_the_outcome_of_a_run(self):
        # a run started in this turn, on the owner's words: its outcome carries them (re); one of another task waits
        self.st["hub_runs"] = {k: {"id": k, "session": "devops", "state": "ended", "task": task}
                               for k, task in (("r1", None), ("r2", "d7"))}
        root = self.st["sessions"]["devops"]["turn_root"]
        for mid, extra in (("m900", {"hub_run": "r1", "re": root}), ("m901", {"hub_run": "r2", "for_delegation": "d7"}),
                           ("m902", {"hub_run": "r1", "re": "m1"})):
            reducer.new_message(self.st, mid, "devops", "hub run ended: exit 0", self.now, origin=forms.ORIGIN_CORE, **extra)
        self.tool()
        self.later(61)
        self.assertEqual(self.inserted(), ["m900"])

    def test_the_fyi_rows_go_with_it_or_with_a_note(self):
        fyi = self.send("task 12 went to review", fyi=True)
        self.tool()
        self.later(61)
        (note,) = self.notes()
        self.assertEqual(self.inserted(), [note["id"]])
        self.assertIn("task 12 went to review", self.typed(note["id"])[0]["text"])
        self.tick()
        self.assertEqual(self.state(fyi), "delivered")
        second = self.send("task 13 too", fyi=True)
        letter = self.inserted()
        self.assertEqual(len(letter), 2)   # a step still long: the next one goes at once
        self.tick()
        self.assertEqual(self.state(second), "delivered")

    def test_the_cores_own_aside_note_alone_does_not_interrupt(self):
        reducer.new_message(self.st, "m900", "devops", "the core fast-forwarded your folder", self.now,
                            origin=forms.ORIGIN_CORE, fyi=True)
        self.tool()
        self.later(600)
        self.assertEqual((self.state("m900"), self.inserted()), ("aside", []))

    def test_not_the_hub_nor_a_restart_that_waits(self):
        self.tool()
        self.st["sessions"]["devops"]["kind"] = "hub"
        mid = self.send("tile 12 is ready")
        self.later(600)
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))


class Order(Step):
    def test_the_queues_order_holds(self):
        a, b, c = self.send("one"), self.send("two", who=PLAN), self.send("three")
        self.tool()
        self.later(61)
        self.assertEqual(self.inserted(), [a, b, c])

    def test_a_sender_whose_task_waits_sends_nothing_past_it(self):
        self.tool()
        self.send("one")
        first = f"m{self.seq}"
        self.st["messages"][first]["delegation"] = "d1"   # a task: it needs a turn of its own
        after, other = self.send("and mind the north"), self.send("the plan is drawn", who=PLAN)
        self.later(61)
        self.assertEqual(self.inserted(), [other])
        self.assertEqual((self.state(first), self.state(after)), ("queued", "queued"))

    def test_nor_one_of_the_same_chain(self):
        his = self.send("draw the plan again", who=OWNER)
        follows = self.send("the plan is drawn", who=PLAN)
        self.st["messages"][follows]["root"] = his
        other = self.send("tile 12 is ready")
        self.tool()
        self.later(61)
        self.assertEqual(self.inserted(), [other])

    def test_the_result_of_the_turn_stays_where_it_was(self):
        root = self.st["sessions"]["devops"]["turn_root"]
        self.tool()
        mid = self.send("tile 12 is ready")
        self.st["messages"][mid]["root"] = "m1"   # of a chain of its own
        self.later(61)
        self.tool_ends()
        self.ev("turn.started", "devops", marker=mid, prompt_head="…")
        sess = self.st["sessions"]["devops"]
        self.assertEqual((sess["turn_root"], sess["turn_owner"]), (root, True))

    def test_the_answer_to_another_question_of_his_waits(self):
        # he asked this session in Telegram, it asked maps; the answer comes in a turn on other words of his
        self.end_turn()
        asked = self.send("what about the tiles?", who={**OWNER, "channel": "telegram"})
        self.ev("turn.started", "devops", marker=asked, prompt_head="…")
        self.end_turn()
        self.start_turn()
        self.tool()
        mid = self.send("the tiles are ready")
        self.st["messages"][mid]["root"] = asked
        self.later(61)
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))
        self.end_turn()
        self.ev("turn.started", "devops", marker=mid, prompt_head="…")
        self.assertEqual(self.st["sessions"]["devops"]["turn_root"], asked)

    def test_a_turn_of_no_chain_takes_the_letters(self):
        self.end_turn()
        plan = self.send("draw the map", who=PLAN)
        self.ev("turn.started", "devops", marker=plan, prompt_head="…")
        self.st["sessions"]["devops"].pop("turn_root", None)
        self.tool()
        mid = self.send("the tiles are ready")
        self.st["messages"][mid]["root"] = self.task
        self.later(61)
        self.assertEqual(self.inserted(), [mid])
        self.tool_ends()
        self.ev("turn.started", "devops", marker=mid, prompt_head="…")
        self.assertEqual(self.st["sessions"]["devops"]["turn_root"], self.task)   # his answer goes where he asked

    def test_two_questions_of_his_do_not_share_a_turn_of_no_chain(self):
        self.end_turn()
        asked = self.send("what about the tiles?", who={**OWNER, "channel": "telegram"})
        self.ev("turn.started", "devops", marker=asked, prompt_head="…")
        self.end_turn()
        for sched in (False, True):
            with self.subTest(sched=sched):
                self.ev("turn.started", "devops", marker=self.send("draw the map", who=PLAN), prompt_head="…")
                sess = self.st["sessions"]["devops"]
                sess.pop("turn_root", None)
                if sched:   # a firing of a schedule job: no letter takes its mark away
                    sess["turn_sched"] = True
                self.acts.clear()
                one, two = self.send("the plan is drawn", who=PLAN), self.send("the tiles are ready")
                self.st["messages"][one]["root"], self.st["messages"][two]["root"] = self.task, asked
                self.tool()
                self.later(61)
                self.assertEqual(self.inserted(), [one])   # his question on the page: its answer is in this feed anyway
                self.tick()
                self.assertEqual(self.inserted(), [one])   # the one in Telegram waits for a turn of its own chain
                self.tool_ends()
                self.end_turn()
                for m in (one, two):
                    self.ev("turn.started", "devops", marker=m, prompt_head="…")
                    self.end_turn()

    def test_a_letter_of_another_task_waits(self):
        self.tool()
        mid = self.send("the south is built")
        self.st["messages"][mid]["about"] = "d7"
        self.later(61)
        self.assertEqual(self.inserted(), [])


class Once(Step):
    def long(self):
        self.tool()
        mid, fyi = self.send("tile 12 is ready"), self.send("task 12 went to review", fyi=True)
        self.later(61)
        self.tick()
        self.assertEqual((self.inserted(), self.state(fyi)), ([mid], "delivered"))
        return mid, fyi

    def test_the_process_went_while_the_step_ran_it_goes_back(self):
        mid, fyi = self.long()
        self.ev("session.exited", "devops", why="process gone")   # a crash, a hub restart
        self.assertEqual((self.state(mid), self.state(fyi)), ("queued", "aside"))
        self.assertNotIn("steps", self.st["sessions"]["devops"])
        self.acts.clear()
        self.ev("session.started", "devops")
        for _ in range(6):   # what the restart says first, then the queue
            for a in [a for a in self.acts if a["do"] == "type"]:
                if self.state(a["message"]) == "typing":
                    self.ev("turn.started", "devops", marker=a["message"], prompt_head="…",
                            also=self.msg(a["message"]).get("batch") or [])
                    self.end_turn()
        texts = "\n".join(a["text"] for a in self.acts if a["do"] == "type")
        self.assertEqual((texts.count("tile 12 is ready"), texts.count("task 12 went to review")), (1, 1))
        self.assertEqual(self.state(mid), "delivered")

    def reads(self, *mids):
        self.ev("turn.started", "devops", marker=mids[0], also=list(mids[1:]), prompt_head="…")

    def test_read_before_the_process_went_it_stays(self):
        mid, fyi = self.long()
        self.tool_ends()
        self.reads(mid)
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual((self.state(mid), self.state(fyi)), ("delivered", "delivered"))   # the "FYI" is read with it

    def test_the_step_ended_but_nobody_read_it_yet(self):
        # behind the first of two steps of one answer, or a step of milliseconds: its end says nothing of the reading
        mid, fyi = self.long()
        self.tool("t2")
        self.tool_ends()
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual((self.state(mid), self.state(fyi)), ("queued", "aside"))

    def test_interrupted_and_then_the_process_went(self):
        mid, fyi = self.long()
        self.end_turn()   # no result of the step: the line is still in the process's stdin
        self.assertEqual(self.state(mid), "delivered")
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual((self.state(mid), self.state(fyi)), ("queued", "aside"))

    def test_interrupted_and_read_by_the_next_turn(self):
        mid, fyi = self.long()
        self.end_turn()
        self.reads(mid)
        self.assertNotIn("stdin_left", self.st["sessions"]["devops"])
        self.end_turn()
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual((self.state(mid), self.state(fyi)), ("delivered", "delivered"))

    def test_the_turn_ended_at_that_moment_the_next_turn_is_on_it(self):
        mid, _ = self.long()
        self.end_turn()
        self.assertTrue(self.st["sessions"]["devops"]["stdin_unread"])   # Claude Code starts a turn on the line it holds
        self.ev("turn.started", "devops", marker=mid, prompt_head="…")
        self.assertEqual((self.state(mid), self.inserted()), ("delivered", [mid]))

    def test_the_turn_ended_with_no_result_of_its_step_nothing_comes_twice(self):
        # an interrupt: the process lives and reads the line it holds, so nothing goes back to the queue
        his = self.send("and renew the certificate", who=OWNER)
        self.long()
        self.end_turn()
        texts = "\n".join(a["text"] for a in self.acts if a["do"] == "type")
        self.assertIn("renew the certificate", texts)
        self.assertEqual((texts.count("tile 12 is ready"), texts.count("task 12 went to review")), (1, 1))
        self.assertEqual(self.state(his), "typing")

    def test_with_no_step_known_a_taken_session_folds_as_before(self):
        self.ev("owner.settings", None, timezone="UTC", fyi_when_free=False)
        self.ev("core.started", None, pid=2, i18n=1)
        his = self.send("stop the build", who=OWNER)
        self.ev("message.inject", his, **OWNER)
        self.ev("session.take_requested", "devops", **OWNER)
        sess = self.st["sessions"]["devops"]
        self.assertEqual((sess["state"], sess.get("stdin_unread"), "inserted_unread" in sess), ("held", True, False))

    def test_words_pushed_in_by_the_owner_are_as_before(self):
        self.tool()
        his = self.send("stop the build", who=OWNER)
        self.assertIsNone(self.ev("message.inject", his, **OWNER))
        self.end_turn()
        self.assertNotIn("stdin_left", self.st["sessions"]["devops"])
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual(self.state(his), "delivered")

    def test_the_setting_turned_off_meanwhile(self):
        mid, fyi = self.long()
        self.ev("owner.settings", None, timezone="UTC", fyi_when_free=False)
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual((self.state(mid), self.state(fyi)), ("queued", "aside"))

    def test_an_executor_is_stopped_its_letters_go_to_whoever_raised_it(self):
        self.st["sessions"]["devops"].update(role="executor", raised_by="maps")
        self.tool()
        his = self.send("stop the build", who=OWNER)
        self.ev("message.inject", his, **OWNER)
        mid = self.send("the plan is drawn", who=PLAN)
        self.later(61)
        self.assertEqual(self.inserted(), [his, mid])
        self.assertIsNone(self.ev("session.stop_requested", "devops", **OWNER))
        self.assertEqual((self.msg(mid)["session"], self.state(his)), ("maps", "failed"))
        self.assertNotEqual(self.state(mid), "failed")

    def test_a_stopped_executors_letter_whose_step_ended_was_read(self):
        self.st["sessions"]["devops"].update(role="executor", raised_by="maps")
        self.tool()
        mid = self.send("the plan is drawn", who=PLAN)
        self.later(61)
        self.assertEqual(self.inserted(), [mid])
        self.tool_ends()
        self.reads(mid)
        self.tool("t2")
        self.assertIsNone(self.ev("session.stop_requested", "devops", **OWNER))
        self.assertEqual((self.state(mid), self.msg(mid)["session"]), ("delivered", "devops"))   # not "failed: stopped"

    def test_the_owner_takes_the_session_while_the_step_runs(self):
        # the process is let go: it may end the step and read what its stdin holds, or be killed in it
        for read in (True, False):
            with self.subTest(read=read):
                self.setUp()
                self.acts.clear()
                mid, fyi = self.long()
                self.assertIsNone(self.ev("session.take_requested", "devops", **OWNER))
                self.assertEqual((self.st["sessions"]["devops"]["state"], self.state(mid)), ("held", "delivered"))
                if read:
                    self.reads(mid)
                self.ev("session.exited", "devops", why="process gone")
                self.assertEqual((self.state(mid), self.state(fyi)), ("delivered",) * 2 if read else ("queued", "aside"))

    def test_the_session_ended_in_the_step(self):
        mid, fyi = self.long()
        self.assertIsNone(self.ev("session.ended", "devops"))
        self.assertEqual((self.state(mid), self.state(fyi)), ("queued", "aside"))

    def test_a_replay_folds_the_same(self):
        self.long()
        self.ev("session.exited", "devops", why="process gone")
        self.ev("session.started", "devops")
        st = reducer.empty()
        for e in self.log:
            st, _acts, _why = reducer.reduce(st, e)
        self.assertEqual(st, self.st)


class WithWordsPushedIn(Once):
    """The same on a core that brings back every unread insertion, not only its own (core/insertback.py)."""
    CORE = {**Once.CORE, insertback.MARK: 1}

    def fails(self, mid, error="no process"):
        self.assertIsNone(self.ev("host.error", "devops", do="type", message=mid, attempt=self.msg(mid)["attempt"], error=error))

    def pushed(self, text="stop the build"):
        his = self.send(text, who=OWNER)
        self.assertIsNone(self.ev("message.inject", his, **OWNER))
        return his

    def test_words_pushed_in_by_the_owner_are_as_before(self):
        # the turn ended with no word of the reading: it may well have been read (2 of 1399), so it does not come again
        self.tool()
        his = self.pushed()
        self.end_turn()
        self.assertNotIn("stdin_left", self.st["sessions"]["devops"])
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual(self.state(his), "delivered")

    def test_both_go_back_when_the_process_goes(self):
        for how in ("session.exited", "session.ended"):
            with self.subTest(how):
                self.setUp()
                self.acts.clear()
                self.tool()
                his = self.pushed()
                mid = self.send("tile 12 is ready")
                self.later(61)
                self.assertEqual(self.inserted(), [his, mid])
                self.assertIsNone(self.ev(how, "devops", why="process gone"))
                self.assertEqual((self.state(his), self.state(mid)), ("queued", "queued"))

    def test_his_words_put_in_before_he_took_the_session(self):
        for read in (True, False):
            with self.subTest(read=read):
                self.setUp()
                self.acts.clear()
                self.tool()
                his = self.pushed()
                self.assertIsNone(self.ev("session.take_requested", "devops", **OWNER))
                self.assertEqual(self.state(his), "delivered")
                if read:
                    self.reads(his)
                self.ev("session.exited", "devops", why="process gone")
                self.assertEqual(self.state(his), "delivered" if read else "queued")

    def test_a_letter_keeps_its_age_and_does_not_pass_his_words(self):
        self.tool()
        his = self.send("and renew the certificate", who=OWNER)   # not pushed in: waits for the end of the turn
        mid = self.send("tile 12 is ready")
        created = self.msg(mid)["created"]
        self.later(61)
        self.assertEqual((self.inserted(), self.state(his)), ([mid], "queued"))
        self.later(300)
        self.acts.clear()
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual((self.state(mid), self.msg(mid)["created"]), ("queued", created))
        order = sorted((self.msg(m) for m in (mid, his)), key=reducer.queue_key)
        self.assertEqual([m["id"] for m in order], [his, mid])
        self.ev("session.started", "devops", source="resume")
        for _ in range(6):
            for a in [a for a in self.acts if a["do"] == "type" and self.state(a["message"]) == "typing"]:
                self.reads(a["message"], *(self.msg(a["message"]).get("batch") or []))
                self.end_turn()
        texts = "\n".join(a["text"] for a in self.acts if a["do"] == "type")
        self.assertLess(texts.index("renew the certificate"), texts.index("tile 12 is ready"))
        self.assertEqual((texts.count("renew the certificate"), texts.count("tile 12 is ready")), (1, 1))

    def test_refused_by_the_host_it_is_not_put_into_the_same_turn_again(self):
        # give() looks at every event: with no hold it would type the letter anew on each one, up to the last attempt
        mid, fyi = self.long()
        self.fails(mid)
        self.assertEqual((self.state(mid), self.state(fyi)), ("queued", "aside"))
        for _ in range(machines.MAX_ATTEMPTS + 1):
            self.tick()
        self.later(120)
        self.assertEqual((self.inserted(), self.state(mid)), ([mid], "queued"))
        self.tool_ends()
        self.end_turn()
        self.assertEqual(self.state(mid), "typing")

    def test_nothing_goes_into_a_turn_whose_process_went_with_the_core(self):
        self.tool()
        mid = self.send("tile 12 is ready")
        self.now += 90
        self.ev("core.started", None, pid=2, i18n=1, **self.CORE)
        self.later(10)
        self.assertEqual((self.state(mid), self.inserted()), ("queued", []))
        self.ev("session.exited", "devops", why="reconcile")
        self.assertNotIn(insertback.HOLD, self.st["sessions"]["devops"])

    def test_an_fyi_read_with_another_message_does_not_come_again(self):
        mid, fyi = self.long()
        self.ev("session.exited", "devops", why="process gone")
        self.ev("session.started", "devops", source="resume")
        self.assertEqual(self.state(fyi), "aside")
        other = self.send("the owner's next words", who=OWNER)
        for _ in range(6):
            for a in [a for a in self.acts if a["do"] == "type" and self.state(a["message"]) == "typing"]:
                self.reads(a["message"], *(self.msg(a["message"]).get("batch") or []))
                self.end_turn()
        self.assertEqual([self.state(m) for m in (mid, fyi, other)], ["delivered"] * 3)
        self.start_turn()
        self.pushed("and one more")   # an insertion of its own: nothing rides with it
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual((self.state(mid), self.state(fyi)), ("delivered", "delivered"))

    def test_after_a_rollback_the_mark_of_a_newer_core_does_not_hold(self):
        self.ev("core.started", None, pid=2, i18n=1)
        self.st[insertback.MARK] = 1   # an earlier core keeps the field in its snapshot
        self.tool()
        his = self.pushed()
        self.ev("session.exited", "devops", why="process gone")
        self.assertEqual(self.state(his), "delivered")


class Page(unittest.TestCase):
    def test_the_page_and_the_core_call_the_same_step_long(self):
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules", "web", "static", "js", "strip.js")
        with open(path, encoding="utf-8") as f:
            self.assertEqual(re.search(r"const UNREAD_AFTER = (\d+);", f.read())[1], str(fyistep.LONG))


del Step, Base   # their own cases are the subclasses


if __name__ == "__main__":
    unittest.main()
