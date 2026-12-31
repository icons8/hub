"""A task that broke off is back in work once its executor is in a turn on it again, and that turn's result is its reply,
once. Before, the turn on "go on" left the task "broke off" until it ended; on the hub's words to a mini-hub's executor it
was no task's turn at all, and whoever had set the task never got the result (a replay of a real journal)."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest
from unittest import mock

from core import brokenoff, coretext, daemon, delegations, forms, reducer
from tests import test_minihub
from tests.test_minihub import OWNER, by

DONE = "the build is verified, the report is attached"


class BrokeOff(test_minihub.Delegating):
    """notes raises maps-a; its turn breaks on an error."""

    NOW = {"task_about": 2, "broke_back": 1}   # core.started of a core with this rule

    def setUp(self, raiser="notes"):
        super().setUp()
        self.raiser = raiser
        self.minihub(3)
        self.ev("core.started", **self.NOW)
        self.d = self.executor("maps-a")
        self.breaks()

    def executor(self, name):
        self.assertIsNone(self.run_task(name, who=self.raiser))
        self.start(name)
        self.ev("turn.started", name, marker=self.last(name)["message"])
        return self.last(name)["id"]

    def last(self, name="maps-a"):
        return [d for d in self.st["delegations"].values() if d["session"] == name][-1]

    def breaks(self, name="maps-a"):
        self.ev("turn.result", name, text="API Error: Connection error", is_error=True)
        self.ev("turn.stopped", name)

    def hands(self, name="maps-a", text=DONE):
        self.ev("turn.result", name, text=text)
        self.ev("turn.stopped", name)

    def another(self, name="maps-a"):
        """One more task to the same executor, in a turn."""
        self.assertIsNone(self.ev("delegation.created", None, session=name, for_session=self.raiser, context="U",
                                  **by(self.raiser)))
        self.ev("turn.started", name, marker=self.last(name)["message"])
        return self.last(name)["id"]

    def says(self, who, text="go on", **data):
        self.assertIsNone(self.ev("message.received", to="maps-a", text=text, **data,
                                  **(who if isinstance(who, dict) else by(who))))
        self.assertEqual(self.st["messages"][f"m{self.seq}"]["session"], "maps-a")
        return f"m{self.seq}"

    def begins(self, marker):
        self.ev("turn.started", "maps-a", marker=marker)

    def inserts(self, who, **data):
        """The words enter the running turn: the raiser's by themselves, others' by the watchdog."""
        mid = self.says(who, **data)
        if self.st["messages"][mid]["state"] == "queued":
            self.assertIsNone(self.ev("message.inject", mid, channel="cli", owner=True, src="watch"))
        self.assertTrue(self.st["messages"][mid].get("injected"))
        self.begins(mid)

    def state(self, task=None):
        return self.st["delegations"][task or self.d]["state"]

    def replies(self, who=None, text=DONE):
        return [m["task"] if "task" in m else None for m in self.to(who or self.raiser) if text in m["text"]]

    def told_broke(self):
        return len([m for m in self.to("notes") if m.get("task") == self.d and "maps-a" in m["text"]
                    and DONE not in m["text"]])

    def comes_back(self, marker):
        self.assertEqual(self.state(), "stopped")
        self.begins(marker)
        self.assertEqual(self.state(), "working")      # from the turn's start, not from its result
        self.hands()
        self.assertEqual((self.state(), self.replies()), ("replied", [self.d]))


# who writes, whose executor it is: the owner's words to a mini-hub's executor go to the mini-hub, not to it
STEERS = (("notes", "notes"), ("hub", "notes"), ("hub", "hub"), (OWNER, "hub"))
WORDS = tuple((who, raiser, named) for who, raiser in STEERS for named in (True, False) if named or who == raiser)


class ComesBack(BrokeOff):
    def test_words_of_the_raiser_the_hub_and_the_owner(self):
        """The raiser's as before; the hub's and the owner's when they name the task."""
        for who, raiser, named in WORDS:
            with self.subTest(who=who, raiser=raiser, named=named):
                self.setUp(raiser)
                self.comes_back(self.says(who, **({"about": self.d} if named else {})))

    def test_the_cores_own_continue_after_a_limit(self):
        mid = self.says("hub")
        self.st["messages"][mid].update(sender=None, origin=forms.ORIGIN_CORE, for_delegation=self.d)
        self.st["messages"][mid].pop("from", None)
        self.comes_back(mid)

    def test_a_turn_without_a_label(self):
        self.comes_back(None)

    def test_a_letter_inserted_into_the_running_turn(self):
        """The raiser's `--about` lands in a turn on nothing of the task's: from there on the turn is the task's."""
        for who, raiser in STEERS:
            with self.subTest(who=who, raiser=raiser):
                self.setUp(raiser)
                self.begins(self.says("api-x", "what is the address?"))
                self.assertEqual(self.state(), "stopped")
                self.inserts(who, about=self.d)
                self.assertEqual(self.state(), "working")
                self.hands()
                self.assertEqual((self.state(), self.replies()), ("replied", [self.d]))

    def test_go_on_read_in_one_turn_with_a_strangers_letter(self):
        """An insertion the ended turn did not read stays in the session's stdin; "go on" is typed next, and Claude Code
        glues the two into one turn with the first one's mark (hooks/hub_hook.py: the rest are `also`)."""
        for who, raiser in STEERS:
            with self.subTest(who=who, raiser=raiser):
                self.setUp(raiser)
                self.begins(self.says("api-x", "hello"))
                stranger = self.says("api-x", "what is the address?")
                self.assertIsNone(self.ev("message.inject", stranger, channel="cli", owner=True, src="watch"))
                self.ev("turn.stopped", "maps-a")
                word = self.says(who, about=self.d)
                self.assertEqual((self.state(), self.st["messages"][word]["state"]), ("stopped", "typing"))
                self.ev("turn.started", "maps-a", marker=stranger, also=[word])
                self.assertEqual(self.state(), "working")
                self.hands()
                self.assertEqual((self.state(), self.replies()), ("replied", [self.d]))

    def test_a_waiting_neighbour_whose_letter_was_read_with_the_hubs_gets_the_words_too(self):
        """The turn answers both (hub waiting), though it is now the task's."""
        stranger = self.says("api-x", "what is the address?")
        self.assertIsNone(self.ev("session.waiting", "api-x", text="maps-a", **by("api-x")))
        word = self.says("hub", about=self.d)
        self.ev("turn.started", "maps-a", marker=stranger, also=[word])
        self.hands()
        self.assertEqual((self.replies(), self.replies("api-x")), ([self.d], [None]))

    def test_the_queue_gives_go_on_a_turn_of_its_own(self):
        """A letter that names a task never shares an input of the queue (core/queuebatch.py ALONE)."""
        busy = self.says("api-x", "hello")
        self.begins(busy)
        stranger, word = self.says("api-x", "what is the address?"), self.says("hub", about=self.d)
        self.hands(text="hello to you")
        self.assertEqual([self.st["messages"][m]["state"] for m in (stranger, word)], ["typing", "queued"])
        self.assertFalse(self.st["messages"][stranger].get("batch"))
        self.begins(stranger)
        self.assertEqual(self.state(), "stopped")
        self.hands(text="by the river, the second house")
        self.comes_back(word)

    def test_an_explicit_stop_of_the_resumed_task_is_told(self):
        """In work again and stopped again: whoever set it waits for the result, so it hears of the new break."""
        self.begins(self.says("hub", about=self.d))
        self.assertIsNone(self.ev("session.stop_requested", "maps-a", **OWNER))
        self.assertEqual((self.state(), self.told_broke()), ("stopped", 2))

    def test_a_second_break_is_not_told_twice_and_the_next_go_on_still_works(self):
        self.assertEqual(self.told_broke(), 1)
        self.begins(self.says("hub", about=self.d))
        self.breaks()
        self.assertEqual((self.state(), self.told_broke()), ("stopped", 1))
        self.comes_back(self.says("hub", about=self.d))

    def test_a_rework_of_the_closed_task_that_breaks_is_told(self):
        """Back in work, stopped and closed, then taken up by a new word of the raiser: the break of the rework is news."""
        self.begins(self.says("hub", about=self.d))
        self.assertIsNone(self.ev("session.stop_requested", "maps-a", **OWNER))
        self.assertEqual(self.told_broke(), 2)
        self.assertIsNone(self.ev("delegation.done", self.d, **by("notes")))
        self.st["sessions"]["maps-a"]["state"] = "asleep"
        self.begins(self.says("notes", wake=True, about=self.d))
        self.breaks()
        self.assertEqual((self.state(), self.told_broke()), ("stopped", 3))

    def test_a_background_of_the_resumed_task_ends_and_it_breaks_again(self):
        """Turns with no label in between (its background ended) make the second break no news either."""
        self.begins(self.says("notes"))
        self.ev("turn.stopped", "maps-a")
        self.begins(None)
        self.breaks()
        self.assertEqual((self.state(), self.told_broke()), ("stopped", 1))

    def test_a_break_after_a_line_held_for_its_background_is_not_told_twice(self):
        """Told to go on, it starts a job and says it waits; the turn on the job's end breaks (the journal: an account limit
        cut two such turns, and whoever had set the tasks was told of the break again)."""
        self.begins(self.says("notes"))
        self.ev("session.background", "maps-a", id="bw1", kind="bash", title="build")
        self.hands(text="waiting for the build")
        self.assertEqual(self.state(), "working")
        self.ev("session.background", "maps-a", tasks=[])
        self.begins(None)
        self.breaks()
        self.assertEqual((self.state(), self.told_broke()), ("stopped", 1))

    def test_the_hub_names_the_task_again_while_it_waits_for_its_background(self):
        """The hub took it back, it started a build and waits; the hub's next letter that names it is its turn too."""
        for ended in (True, False):
            with self.subTest(ended=ended):
                self.setUp()
                self.begins(self.says("hub", about=self.d))
                self.ev("session.background", "maps-a", id="bw1", kind="bash", title="build")
                self.hands(text="waiting for the build")
                if ended:
                    self.ev("session.background", "maps-a", tasks=[])
                self.begins(self.says("hub", "do not wait for it", about=self.d))
                self.ev("session.background", "maps-a", tasks=[])
                self.hands()
                self.assertEqual((self.state(), self.replies()), ("replied", [self.d]))

    def test_a_break_of_the_work_by_an_accepted_spec_is_told(self):
        """The spec is accepted while the executor goes on: the work by it is new, so is its break."""
        self.st["delegations"][self.d]["spec"] = {"state": "open", "path": f"specs/{self.d}/spec.md"}
        self.begins(self.says("notes"))
        d = self.st["delegations"][self.d]
        self.assertTrue(d.get("broke"))
        self.assertIsNone(self.ev("delegation.spec_accepted", self.d, sha256="ab" * 32, channel="web", owner=True,
                                  pending=f"specs/{self.d}/.accepted-abababababab-00000000.md"))
        self.breaks()
        self.assertEqual(self.state(), "stopped")
        self.assertEqual(len([m for m in self.to("notes") if m["text"].startswith(f"STOPPED {self.d}")]), 2)

    def test_a_turn_that_answers_a_neighbour_who_waits_leaves_the_task_broken(self):
        """The neighbour the task had asked asks back: the turn's text is for it (delegations.asked_back), no turn is on the
        task any more."""
        self.begins(self.says("notes"))
        self.assertIsNone(self.ev("message.received", to="api-x", text="what is the address?", **by("maps-a")))
        self.breaks()
        self.assertTrue(self.st["sessions"]["maps-a"].get("questions"))
        mid = self.says("api-x", "of which house?")
        self.assertIsNone(self.ev("session.waiting", "api-x", text="maps-a", **by("api-x")))
        self.begins(mid)
        self.hands(text="of the second house by the river, please")
        self.assertEqual((self.state(), self.replies(text="of the second house")), ("stopped", []))
        self.assertEqual(self.replies("api-x", text="of the second house"), [None])

    def test_a_neighbours_question_leaves_a_task_that_waits_for_its_background_in_work(self):
        """Told to go on, it started a build and waits; the turn that only answers a neighbour does not break the task off."""
        self.begins(self.says("notes"))
        self.assertIsNone(self.ev("message.received", to="api-x", text="what is the address?", **by("maps-a")))
        self.ev("session.background", "maps-a", id="bw1", kind="bash", title="build")
        self.hands(text="waiting for the build")
        mid = self.says("api-x", "of which house?")
        self.assertIsNone(self.ev("session.waiting", "api-x", text="maps-a", **by("api-x")))
        self.begins(mid)
        self.ev("turn.stopped", "maps-a")   # the hook's fact comes before the host's result, as a rule
        self.ev("turn.result", "maps-a", text="of the second house by the river, please")
        self.assertEqual(self.state(), "working")
        self.ev("session.background", "maps-a", tasks=[])
        self.ev("turn.started", "maps-a", notice={"status": "completed", "ended": ["bw1"]})
        self.hands()
        self.assertEqual((self.state(), self.replies()), ("replied", [self.d]))

    def test_a_neighbours_question_leaves_a_task_broken_that_holds_a_line_of_its_own_turn(self):
        """Nobody told it to go on: its own turn began a build and left the task broken off, with a line held. A turn that only
        answers a neighbour leaves it so."""
        self.begins(None)
        self.assertIsNone(self.ev("message.received", to="api-x", text="what is the address?", **by("maps-a")))
        self.ev("session.background", "maps-a", id="bw1", kind="bash", title="build")
        self.hands(text="waiting for the build")
        self.assertEqual((self.state(), bool(self.st["delegations"][self.d].get("bg_held"))), ("stopped", True))
        mid = self.says("api-x", "of which house?")
        self.assertIsNone(self.ev("session.waiting", "api-x", text="maps-a", **by("api-x")))
        self.begins(mid)
        self.assertEqual(self.state(), "working")
        self.ev("turn.stopped", "maps-a")
        self.ev("turn.result", "maps-a", text="of the second house by the river, please")
        self.assertEqual(self.state(), "stopped")

    def test_who_set_one_of_two_tasks_and_waits_gets_the_words_once(self):
        """api-x set the second task and waits (hub waiting): the result of the turn is its reply, no second copy."""
        other = self.another()
        self.st["delegations"][other]["for_session"] = "api-x"
        self.breaks()
        first = self.says("api-x", "how is it going?")
        self.assertIsNone(self.ev("session.waiting", "api-x", text="maps-a", **by("api-x")))
        one, two = self.says("hub", about=self.d), self.says("hub", about=other)
        self.st["sessions"]["maps-a"]["delegation"] = None
        self.ev("turn.started", "maps-a", marker=one, also=[first, two])
        self.hands()
        self.assertEqual((self.replies("notes"), self.replies("api-x")), ([self.d], [other]))

    def test_a_break_after_the_task_was_handed_on_is_told(self):
        """A mini-hub's task goes on after a break and is handed to its executor: whoever set it reads so and waits, and has
        to hear of the next break."""
        self.assertIsNone(self.ev("delegation.done", self.d, **by("notes")))
        self.assertIsNone(self.ev("delegation.created", None, session="notes", for_session="api-x", context="U",
                                  **by("api-x")))
        task = self.last("notes")
        told = lambda: len([m for m in self.to("api-x") if m["text"].startswith(f"STOPPED {task['id']}")])
        self.ev("turn.started", "notes", marker=task["message"])
        self.breaks("notes")
        self.assertEqual((self.state(task["id"]), told()), ("stopped", 1))

        def goes_on():   # the core's own "continue", as after a limit
            self.assertIsNone(self.ev("message.received", to="notes", text="continue", **by("hub")))
            go = self.st["messages"][f"m{self.seq}"]
            go.update(sender=None, origin=forms.ORIGIN_CORE, for_delegation=task["id"])
            self.ev("turn.started", "notes", marker=go["id"])

        goes_on()
        self.assertIsNone(self.run_task("maps-e"))
        self.start("maps-e")
        self.hands("notes", "the build is with maps-e, I wait for it")
        self.assertEqual(self.state(task["id"]), "working")
        # on nothing new: it breaks (told), goes on, says it still waits, breaks again - no word came between the two
        for _ in range(2):
            goes_on()
            self.breaks("notes")
            self.assertEqual((self.state(task["id"]), told()), ("stopped", 2))
            goes_on()
            self.hands("notes", "maps-e is still at it, I wait for it")
        self.assertEqual(self.state(task["id"]), "working")
        self.executor_done("maps-e")
        self.ev("turn.started", "notes", marker=[m["id"] for m in self.to("notes") if "done, MR !1" in m["text"]][-1])
        self.breaks("notes")
        self.assertEqual((self.state(task["id"]), told()), ("stopped", 2))

    def test_each_task_named_in_one_turn_is_back(self):
        """Two broken off, and the letters the turn read name one, behind a stranger's, or both."""
        for both in (False, True):
            with self.subTest(both=both):
                self.setUp()
                other = self.another()
                self.breaks()
                self.begins(self.says("api-x", "hello"))
                first = self.says("hub", about=self.d) if both else self.says("api-x", "what is the address?")
                self.assertIsNone(self.ev("message.inject", first, channel="cli", owner=True, src="watch"))
                self.ev("turn.stopped", "maps-a")
                word = self.says("hub", about=other)
                self.ev("turn.started", "maps-a", marker=first, also=[word])
                self.assertEqual((self.state(), self.state(other)), ("working" if both else "stopped", "working"))
                self.hands()
                self.assertEqual((self.state(), self.state(other)), ("replied" if both else "stopped", "replied"))
                self.assertEqual(sorted(self.replies()), sorted([self.d, other] if both else [other]))

    def test_nothing_to_continue_is_no_reply(self):
        self.begins(self.says("notes"))
        self.hands(text="nothing to continue")
        self.assertEqual((self.state(), self.replies(text="nothing to continue")), ("stopped", []))

    def test_the_task_takes_one_place(self):
        from core import executors
        self.begins(self.says("hub", about=self.d))
        self.assertEqual(len(executors.live_of(self.st, "notes")), 1)


class ItsOwnTurn(BrokeOff):
    """Nobody said "go on": the broken task's background or its `hub run` ended, and Claude Code began the turn. The task is
    in work while the turn runs; the turn's line held for the next background leaves it broken off, as before the turn."""

    HELD = "waiting for the build"

    def own_turn(self, text=HELD, job="bw1", marker=None):
        """A turn that starts a job and ends waiting for it."""
        self.begins(marker)
        self.assertEqual(self.state(), "working")
        self.ev("session.background", "maps-a", id=job, kind="bash", title="build")
        self.hands(text=text)

    def job_ends(self):
        self.ev("session.background", "maps-a", tasks=[])

    def fires(self, at):
        self.assertIsNone(self.ev("timer.fired", self.d, ts=at))

    def due(self):
        return [at for at, name, _ in reducer.pending_timers(self.st) if name == self.d]

    def test_a_held_line_goes_out_once_at_its_term_and_nothing_stays_in_work(self):
        self.own_turn()
        self.assertEqual((self.state(), self.replies(text=self.HELD)), ("stopped", []))
        at = self.st["delegations"][self.d]["bg_held"]["ts"] + delegations.BG_HOLD
        self.assertEqual(self.due(), [at])
        self.fires(at)
        self.fires(at + 1)
        self.assertEqual((self.state(), self.replies(text=self.HELD)), ("replied", [self.d]))

    def test_the_outcome_of_its_hub_run(self):
        mid = self.says("hub", "the run ended")
        self.st["messages"][mid].update(sender=None, origin=forms.ORIGIN_CORE, hub_run="run1", for_delegation=self.d)
        self.st["messages"][mid].pop("from", None)
        self.own_turn(marker=mid)
        self.assertEqual(self.state(), "stopped")
        self.job_ends()
        self.comes_back(None)

    def test_a_break_after_the_held_line_is_not_told_twice(self):
        self.own_turn()
        self.job_ends()
        self.begins(None)
        self.breaks()
        self.assertEqual((self.state(), self.told_broke()), ("stopped", 1))

    def test_the_held_line_and_the_report_arrive_together_once(self):
        self.own_turn()
        self.job_ends()
        self.comes_back(None)
        self.assertEqual(self.replies(text=self.HELD), [self.d])

    def test_told_to_go_on_it_stays_in_work_while_its_background_runs(self):
        """Before the turn or in the middle of a turn of its own."""
        for inserted in (False, True):
            with self.subTest(inserted=inserted):
                self.setUp()
                if inserted:
                    self.begins(None)
                    self.inserts("notes", about=self.d)
                    self.ev("session.background", "maps-a", id="bw1", kind="bash", title="build")
                    self.hands(text=self.HELD)
                else:
                    self.own_turn(marker=self.says("notes"))
                self.assertEqual((self.state(), self.replies(text=self.HELD)), ("working", []))
                self.job_ends()
                self.begins(None)
                self.hands()
                self.assertEqual((self.state(), self.replies()), ("replied", [self.d]))


class CutByTheNetwork(BrokeOff):
    """The core goes on by itself after an outage and the task stays in work meanwhile (core/netcut.py)."""

    def setUp(self, raiser="notes"):
        self.kept = {}
        super().setUp(raiser)

    def outage(self, raiser="notes"):
        """The first turn of the task is cut by the network, nothing is told."""
        self.kept = {"net_kept": 1}
        BrokeOff.setUp(self, raiser)
        self.assertEqual((self.state(), self.told_broke()), ("working", 0))

    def ev(self, what, name=None, **data):
        return super().ev(what, name, **{**data, **(self.kept if what == "core.started" else {})})

    def test_the_hubs_letter_before_the_cores_continue(self):
        for who, raiser, named in WORDS:
            with self.subTest(who=who, raiser=raiser, named=named):
                self.outage(raiser)
                self.begins(self.says(who, **({"about": self.d} if named else {})))
                self.hands()
                self.assertEqual((self.state(), self.replies()), ("replied", [self.d]))

    def test_a_question_before_the_cores_continue(self):
        for who, raiser in (("hub", "notes"), (OWNER, "hub")):
            with self.subTest(who=who):
                self.outage(raiser)
                if raiser == "hub":   # the hub is told of every result: only who set the task counts here
                    self.st["delegations"][self.d]["for_session"] = "notes"
                self.begins(self.says(who, "why did it break?"))
                self.hands()
                self.assertEqual((self.state(), self.replies("notes")), ("working", []))

    def test_a_strangers_letter_before_the_cores_continue(self):
        self.outage()
        self.begins(self.says("api-x"))
        self.hands()
        self.assertEqual((self.state(), self.replies()), ("working", []))

    def test_a_task_back_in_work_stays_there_over_an_outage(self):
        """Broken by another failure and told, taken up again, then cut by the network: it waits, not "broke off"."""
        self.kept = {"net_kept": 1}
        self.breaks_with("API Error: 529 Overloaded")
        self.assertEqual((self.state(), self.told_broke()), ("stopped", 1))
        self.begins(self.says("hub", about=self.d))
        self.breaks()
        self.assertEqual((self.state(), self.told_broke()), ("working", 1))
        self.begins(self.says("hub", about=self.d))
        self.hands()
        self.assertEqual((self.state(), self.replies()), ("replied", [self.d]))

    def breaks_with(self, text):
        self.ev("core.started", **self.NOW)
        self.ev("turn.result", "maps-a", text=text, is_error=True)
        self.ev("turn.stopped", "maps-a")


class StaysBroken(BrokeOff):
    def test_a_question_that_names_no_task(self):
        """The hub asks why it broke, the owner comments on a file of the executor's: the answer is no result of the task."""
        for who, raiser, more in (("hub", "notes", {}), (OWNER, "hub", {}), (OWNER, "hub", {"comment": "c1"})):
            with self.subTest(who=who, more=more):
                self.setUp(raiser)
                self.begins(self.says(who, "why did it break off?", **more))
                self.assertEqual(self.state(), "stopped")
                self.hands(text="the disk was full, nothing is lost")
                self.assertEqual(self.state(), "stopped")
                self.assertFalse(self.st["delegations"][self.d].get("reply"))
                self.assertEqual(self.replies("notes", text="the disk was full"), [])
                self.comes_back(self.says(who, about=self.d))   # and it is still there to go on with

    def test_a_strangers_letter(self):
        for about in ({}, {"about": self.d}):
            with self.subTest(about=about):
                self.setUp()
                self.begins(self.says("api-x", **about))
                self.assertEqual(self.state(), "stopped")
                self.hands()
                self.assertEqual((self.state(), self.replies()), ("stopped", []))

    def test_while_nobody_wakes_it(self):
        self.st["sessions"]["maps-a"]["state"] = "asleep"
        self.ev("core.started", **self.NOW)
        self.assertEqual(self.state(), "stopped")

    def test_several_broken_and_no_name(self):
        """Which one the letter continues is not known: none is marked. With `--about` it is the named one."""
        for who, raiser in STEERS:
            with self.subTest(who=who, raiser=raiser):
                self.setUp(raiser)
                other = self.another()
                self.breaks()
                self.begins(self.says(who))
                self.assertEqual((self.state(), self.state(other)), ("stopped", "stopped"))
                self.breaks()
                self.begins(self.says(who, about=self.d))
                self.assertEqual((self.state(), self.state(other)), ("working", "stopped"))

    def test_the_hubs_letter_after_a_later_task_is_about_that_one(self):
        other = self.another()
        self.hands(text="the second one is ready, merged")
        self.begins(self.says("hub"))
        self.assertEqual((self.state(), self.state(other)), ("stopped", "replied"))

    def test_a_closed_and_an_archived_one(self):
        for state in ("done", "archived"):
            for who, raiser in STEERS[1:]:
                with self.subTest(state=state, who=who, raiser=raiser):
                    self.setUp(raiser)
                    self.st["delegations"][self.d]["state"] = state
                    self.begins(self.says(who))
                    self.assertEqual(self.state(), state)

    def test_an_insertion_that_names_no_task(self):
        """The turn is on other work: the hub's or the owner's words may be about it."""
        for who, raiser in (("hub", "notes"), (OWNER, "hub")):
            with self.subTest(who=who):
                self.setUp(raiser)
                self.begins(self.says("api-x", "what is the address?"))
                self.inserts(who)
                self.assertEqual(self.state(), "stopped")

    def test_a_turn_that_owes_an_answer_on_a_closed_task(self):
        other = self.another()
        self.hands(text="the second one is ready, merged")
        mid = self.says("notes", about=other)
        self.assertIsNone(self.ev("delegation.done", other, **by("notes")))
        self.begins(mid)
        self.inserts("hub", about=self.d)
        self.assertEqual(self.state(), "stopped")
        self.hands()
        self.assertEqual(self.replies(), [None])

    def test_a_turn_on_another_task_is_not_taken_over(self):
        other = self.another()
        self.inserts("hub")
        self.assertEqual((self.state(), self.state(other)), ("stopped", "working"))
        self.hands()
        self.assertEqual((self.state(), self.replies()), ("stopped", [other]))


class EarlierCore(BrokeOff):
    """The rule holds from the core.started that says so (brokenoff.MARK): what an earlier core wrote folds as it was."""

    THEN = {"task_about": 2}

    def test_its_journal_folds_as_it_was_and_a_read_note_is_not_told_again(self):
        """No snapshot after the crash: the new core folds the tail of the earlier one, then starts."""
        self.ev("core.started", **self.THEN)
        self.begins(self.says("notes"))
        self.assertEqual(self.state(), "stopped")
        told = {m["id"] for m in self.to("notes")}
        self.assertIsNone(self.ev("session.stop_requested", "maps-a", **OWNER))
        (note,) = [m for m in self.to("notes") if m["id"] not in told]
        self.assertEqual(note["id"], f"m{self.seq}x9")   # the number the earlier core gave it, and it was read by it
        self.ev("turn.started", "notes", marker=note["id"])
        self.ev("turn.result", "notes", text="understood")
        self.ev("turn.stopped", "notes")
        self.ev("core.started", **self.NOW)
        self.assertEqual([m["id"] for m in self.to("notes") if m["state"] != "delivered"
                          and m["id"] not in told], [])

    def test_the_hubs_words_are_as_before_too(self):
        self.ev("core.started", **self.THEN)
        self.begins(self.says("hub", about=self.d))
        self.hands()
        self.assertEqual((self.state(), self.replies()), ("stopped", []))

    def test_a_rollback_and_the_way_back(self):
        self.begins(None)                               # a turn of its own: in work while it runs
        self.assertEqual(self.state(), "working")
        self.ev("core.started", **self.THEN)            # an earlier core on this state
        self.breaks()                                   # by its rule a break of a task in work is told
        told = self.told_broke()
        self.ev("core.started", **self.NOW)
        self.assertEqual(self.state(), "stopped")
        self.comes_back(self.says("hub", about=self.d))
        self.assertEqual(self.told_broke(), told)

    def test_a_mark_an_earlier_core_left_behind_hides_no_break(self):
        """The earlier core keeps the task's mark in its snapshots: after the way back the next break is news."""
        self.begins(None)
        self.st["started_seq"] = self.seq               # its start moves only this: it knows no mark
        self.st["delegations"][self.d]["state"] = "working"
        told = self.told_broke()
        self.ev("core.started", **self.NOW)
        self.breaks()
        self.assertEqual((self.state(), self.told_broke()), ("stopped", told + 1))

    def test_a_restart_of_the_same_core_keeps_the_turn(self):
        self.begins(self.says("hub", about=self.d))
        self.ev("core.started", **self.NOW)
        self.breaks()
        self.assertEqual((self.state(), self.told_broke()), ("stopped", 1))

    def test_the_core_says_so_at_its_start(self):
        said = daemon.Hub.started_data(mock.Mock(host=None, config={}, app_release=lambda: None))
        self.assertTrue(said.get(brokenoff.MARK))


class SaysHow(BrokeOff):
    """Whoever may continue the task reads the command that names it."""

    hub_cli = test_minihub.Review2Cli.hub_cli

    def stopped(self, who):
        return [m["text"] for m in self.to(who) if m["text"].startswith(f"STOPPED {self.d}")][-1:]

    def test_the_note_of_the_break(self):
        self.assertIn(f'hub send maps-a --about {self.d} "…"', self.stopped("notes")[0])
        self.setUp("hub")
        (text,) = self.stopped("hub")
        self.assertIn(f'hub send maps-a --about {self.d} "…"', text)

    def test_no_command_that_would_not_work(self):
        """Of a standing agent: a letter that names its broken task does not take it back to work."""
        self.assertIsNone(self.ev("delegation.created", None, session="api-x", for_session="hub", context="U", **by("hub")))
        task = self.last("api-x")
        self.ev("turn.started", "api-x", marker=task["message"])
        self.breaks("api-x")
        (text,) = [m["text"] for m in self.to("hub") if m["text"].startswith(f"STOPPED {task['id']}")]
        self.assertNotIn("--about", text)

    def test_no_word_of_a_break_while_the_executor_is_on_the_task(self):
        """The network cut its turn, it goes on already: the hub that asks how it goes needs no "go on"."""
        self.ev("core.started", **self.NOW, net_kept=1)
        self.begins(self.says("notes"))
        self.breaks()   # "Connection error": the task stays in work (core/netcut.py)
        self.assertEqual(self.state(), "working")
        self.begins(self.says("notes"))
        self.assertNotIn("broke off", self.hub_cli("send", "maps-a", "how is it going?", me="hub")[0].stdout)

    def test_the_owner_reads_no_command(self):
        self.setUp("hub")
        (note,) = [m for m in self.to("hub") if m["text"].startswith(f"STOPPED {self.d}")]
        self.assertEqual(coretext.shown(note, "en"), "maps-a — the turn broke off with an error, no reply to the owner")

    def test_the_note_of_a_stop(self):
        self.begins(self.says("notes"))
        self.assertIsNone(self.ev("session.stop_requested", "maps-a", **OWNER))
        self.assertIn(f'hub session wake maps-a --about {self.d} "…"', self.stopped("notes")[0])

    def test_the_hub_that_names_no_task_is_told_at_once(self):
        """`hub send` and `hub session wake` of the hub to another's executor; the words go out all the same."""
        for args in (("send", "maps-a", "go on"), ("session", "wake", "maps-a", "go on"), ("session", "wake", "maps-a")):
            r, got = self.hub_cli(*args, me="hub")
            self.assertEqual((r.returncode, len(got)), (0, 1), r.stderr)
            (line,) = [x for x in r.stdout.splitlines() if self.d in x]
            self.assertIn(f'hub send maps-a --about {self.d} "', line)
        other = self.another()
        self.breaks()
        self.assertIn(f"--about <{self.d}|{other}>", self.hub_cli("send", "maps-a", "go on", me="hub")[0].stdout)

    def test_an_executor_put_to_sleep_is_woken_by_the_command(self):
        self.begins(self.says("notes"))
        self.assertIsNone(self.ev("session.stop_requested", "maps-a", **OWNER))
        r, _ = self.hub_cli("send", "maps-a", "go on", me="hub")
        self.assertIn(f"hub session wake maps-a --about {self.d}", r.stdout)
        self.comes_back(self.says("hub", about=self.d, wake=True))

    def test_nobody_is_told_what_does_not_concern_them(self):
        for args, me in ((("send", "maps-a", "--about", self.d, "go on"), "hub"), (("send", "maps-a", "go on"), "notes"),
                         (("send", "maps-a", "go on"), "api-x"), (("send", "maps-a", "--fyi", "go on"), "hub"),
                         (("send", "notes", "go on"), "hub")):
            r, _ = self.hub_cli(*args, me=me)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertNotIn("broke off", r.stdout, args)
        self.begins(self.says("notes"))
        self.hands()
        self.assertNotIn("broke off", self.hub_cli("send", "maps-a", "go on", me="hub")[0].stdout)
        self.setUp("hub")   # its own executor: its words continue the task as they are
        self.assertNotIn("broke off", self.hub_cli("send", "maps-a", "go on", me="hub")[0].stdout)


if __name__ == "__main__":
    unittest.main()
