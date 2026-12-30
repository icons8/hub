"""An account the service does not let in, and a spent limit, on a hub born with the new first run (core/trouble.py): the
snapshot says which it is instead of the raw line of the API, and after another sign-in the refused message goes to its
session again. Before: the person read "API Error: 403 ..." and had to write the task anew. An earlier hub has neither."""
import tests  # noqa: F401 — hide the machine's settings
import unittest

from core import executors, reducer, trouble, views

OWNER = {"channel": "web", "owner": True}
CORE = {"channel": "core", "owner": False}
PLAN = "Claude Code can't use your Claude subscription, usually because your plan has ended or a payment is past due"
ORG = "Your organization has disabled Claude subscription access for Claude Code · Use an Anthropic API key instead"
ROUTE = "Failed to authenticate. API Error: 403 Request not allowed"
REVOKED = "Failed to authenticate: OAuth token revoked. Please log in again or contact your administrator."
LIMIT = "You've hit your session limit · resets 3pm"
TASK = "show what takes up space"


class Refused(unittest.TestCase):
    born = True

    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        if self.born:
            self.st["first_run"] = {"since": 1000}
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        self.ev("session.requested", "disk", cwd="/d", session_id="s-d", **OWNER)
        self.ev("session.started", "disk")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type, "entity": entity, "data": data})
        self.actions += acts
        self.assertIsNone(why, (type, entity))

    def refused(self, text, **extra):
        self.ev("message.received", None, to="disk", text=TASK, attachments=[{"path": "/d/list.txt", "name": "list.txt"}], **OWNER)
        mid = f"m{self.seq}"
        self.ev("turn.started", "disk", marker=mid)
        self.ev("turn.result", "disk", text=text, is_error=True, turns=0, **extra)
        self.ev("turn.stopped", "disk")
        return mid

    def row(self):
        r = views.Reader()
        r.state = self.st
        return next(s for s in r.snapshot(now=1000 + self.seq)["sessions"] if s["name"] == "disk")

    def again(self):
        return [m for m in self.st["messages"].values() if TASK in m["text"] and not m.get("from_owner")]


class ANewHub(Refused):
    def test_a_plan_with_no_access_is_named(self):
        for text in (PLAN, ORG, "Claude Max, Ultra, or Pro is required to connect to Claude Code"):
            self.refused(text)
            self.assertEqual(self.row()["trouble"], {"kind": "plan", "engine": "claude"}, text)

    def test_a_403_is_a_plan_only_maybe_and_a_revoked_sign_in_is_not_one(self):
        self.refused(ROUTE)
        self.assertEqual(self.row()["trouble"], {"kind": "plan", "engine": "claude", "maybe": True})
        self.refused(REVOKED)
        self.assertEqual(self.row()["trouble"], {"kind": "auth", "engine": "claude"})
        self.st["sessions"]["disk"]["limit_cut"] = {"ts": 1, "account": "one"}   # with a pool the refused sign-in is a cut too
        self.assertEqual(self.row()["trouble"]["kind"], "auth")

    def test_other_errors_are_not_the_accounts(self):
        for text in ("API Error: 500 Internal server error", "API Error: Repeated 529 Overloaded errors",
                     "Prompt is too long", "Claude Opus is not available with the Claude Pro plan."):
            self.refused(text)
            self.assertNotIn("trouble", self.row(), text)

    def test_a_limit_says_until_when(self):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": "account.limits", "entity": None, "data": {
            "status": "rejected", "type": "five_hour", "windows": {"five_hour": {"used": 1, "resets": 9000}}}})
        self.assertIsNone(why)
        self.refused(LIMIT)
        self.assertEqual(self.row()["trouble"], {"kind": "limit", "engine": "claude", "until": 9000})

    def test_a_limit_nobody_named_the_end_of(self):
        self.refused(LIMIT)
        self.assertEqual(self.row()["trouble"], {"kind": "limit", "engine": "claude", "until": None})

    def test_another_account_gets_the_same_message_once(self):
        mid = self.refused(PLAN)
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertNotIn("trouble", self.row())
        (go,) = self.again()
        self.assertEqual((go["session"], go.get("re"), go["attachments"][0]["path"]), ("disk", mid, "/d/list.txt"))
        self.assertTrue(self.st["sessions"]["disk"]["dirty"] or any(a["do"] in ("spawn", "release") for a in self.actions))
        self.ev(trouble.SIGNED_IN, None, **OWNER)   # and nothing more on the next sign-in
        self.assertEqual(len(self.again()), 1)

    def test_a_403_taken_for_the_networks_continues_once(self):
        self.refused(ROUTE)
        self.assertTrue(self.st["sessions"]["disk"].get("net_cut"))
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertFalse(self.st["sessions"]["disk"].get("net_cut"))
        self.assertEqual(len(self.again()), 1)

    def test_the_person_wrote_meanwhile(self):
        self.refused(PLAN)
        self.st["sessions"]["disk"]["dirty"] = True   # the message waits: nothing is typed yet
        self.ev("message.received", None, to="disk", text="never mind", **OWNER)
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertEqual(self.again(), [])

    def turn(self, text, name="disk", **extra):
        """The core's own message or the last one typed gets its turn."""
        mid = [m["id"] for m in self.st["messages"].values() if m["session"] == name and m["state"] in ("queued", "typing")][-1]
        self.ev("turn.started", name, marker=mid)
        self.ev("turn.result", name, text=text, **extra)
        self.ev("turn.stopped", name)

    def test_refused_again_on_the_cores_own_go_on_keeps_the_persons_words(self):
        self.refused(ROUTE)
        (due, key, n), = [t for t in reducer.pending_timers(self.st) if t[1].startswith(reducer.NET_TIMER)]
        self.ev("timer.fired", key, attempt=n)
        self.turn(ROUTE, is_error=True, turns=0)
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        (go,) = [m for m in self.st["messages"].values() if m["state"] in ("queued", "typing") and m["session"] == "disk"]
        self.assertIn(TASK, go["text"])
        self.assertEqual([f["path"] for f in go["attachments"]], ["/d/list.txt"])

    def test_refused_after_another_sign_in_the_words_are_not_wrapped_twice(self):
        self.refused(PLAN)
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.turn(PLAN, is_error=True, turns=0)
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        go = self.again()[-1]
        self.assertEqual((go["text"].count("do it now"), go["text"].count(TASK), len(go["attachments"])), (1, 1, 1))

    def test_a_newer_task_the_network_cut_is_the_one_given_again(self):
        self.refused(PLAN)
        self.ev("message.received", None, to="disk", text="another matter", **OWNER)
        self.turn("API Error: Can't reach the API server (ENOTFOUND)", is_error=True, turns=0)
        (due, key, n), = [t for t in reducer.pending_timers(self.st) if t[1].startswith(reducer.NET_TIMER)]
        self.ev("timer.fired", key, attempt=n)
        self.turn(ROUTE, is_error=True, turns=0)
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertEqual(self.again(), [])
        self.assertTrue([m for m in self.st["messages"].values() if m["text"].endswith("do it now:\n\nanother matter")])

    def test_the_hub_is_not_told_of_a_helper_in_its_feed_that_only_waits(self):
        self.ev("session.requested", "hub", kind="hub", cwd="/h", session_id="s-h", **OWNER)
        self.ev("session.started", "hub")
        for name, text, told in (("a", PLAN, 0), ("b", LIMIT, 0), ("c", "API Error: Can't reach the API server (ENOTFOUND)", 0), ("e", "the tool broke", 1)):
            self.ev("session.requested", name, cwd="/d", session_id=f"s-{name}", task=TASK, deliver=True, in_feed=True, words=True, **OWNER)
            mid = f"m{self.seq}"
            self.ev("session.started", name)
            self.ev("turn.started", name, marker=mid)
            self.ev("turn.result", name, text=text, is_error=True, turns=0)
            self.ev("turn.stopped", name)
            notes = [m["text"] for m in self.st["messages"].values() if m["session"] == "hub" and m["text"].startswith("STOPPED") and f": {name} " in m["text"]]
            self.assertEqual(len(notes), told, (text, notes))

    def test_the_hub_hears_of_it_once_the_core_goes_on_no_more(self, **mark):
        self.ev("core.started", None, pid=2, i18n=1, first_run=1, hub_batch=1, **mark)
        self.ev("session.requested", "hub", kind="hub", cwd="/h", session_id="s-h", **OWNER)
        self.ev("session.started", "hub")
        self.ev("session.requested", "maps", cwd="/d", session_id="s-maps", task=TASK, deliver=True, in_feed=True, words=True, **OWNER)
        mid = f"m{self.seq}"
        self.ev("session.started", "maps")
        told = lambda: [m["text"] for m in self.st["messages"].values() if m["session"] == "hub" and m["text"].startswith("STOPPED")]   # noqa: E731
        for n in range(reducer.NET_TRIES + 2):
            self.ev("turn.started", "maps", marker=mid if not n else None, prompt_head="x")
            self.ev("turn.result", "maps", text="API Error: Can't reach the API server (ENOTFOUND)", is_error=True, turns=0)
            self.ev("turn.stopped", "maps")
            self.assertEqual(len(told()), int(n >= reducer.NET_TRIES), n)

    def test_the_hub_hears_of_it_with_the_task_kept_in_work_too(self):
        self.test_the_hub_hears_of_it_once_the_core_goes_on_no_more(net_kept=1)

    def test_a_turn_refused_in_the_middle_goes_on_and_repeats_nothing(self):
        self.ev("message.received", None, to="disk", text=TASK, **OWNER)
        self.ev("turn.started", "disk", marker=f"m{self.seq}")
        self.ev("turn.tool", "disk", tool="Bash", id="t1", input={"command": "git push"})
        self.ev("turn.result", "disk", text=REVOKED, is_error=True, turns=3)
        self.ev("turn.stopped", "disk")
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertEqual(self.again(), [])
        self.assertTrue([m for m in self.st["messages"].values() if m["text"].startswith("The account refused your last turn in the middle")])

    def test_a_refusal_of_the_sessions_own_is_tried_once_by_the_others_turns(self):
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **OWNER)
        self.ev("session.started", "maps")
        self.refused("Invalid API key")
        for i in range(3):
            self.ev("message.received", None, to="maps", text=f"hello {i}", **OWNER)
            self.turn("hi", "maps", turns=1)
            if self.st["sessions"]["disk"].get("dirty") or any(m["state"] in ("queued", "typing") for m in self.again()):
                self.st["sessions"]["disk"]["dirty"] = False
                self.turn("Invalid API key", is_error=True, turns=0)
        self.assertEqual(len(self.again()), 1)
        row, paid = self.row(), lambda: {"authMethod": "claude.ai", "subscriptionType": "max"}
        self.assertEqual(row["trouble"], {"kind": "auth", "engine": "claude", "own": True})
        self.assertFalse(trouble.refused([row], "claude", paid))   # the others work: the hub is not asked to sign in
        self.assertTrue(trouble.refused([row, {"trouble": {"kind": "auth", "engine": "claude"}}], "claude", paid))
        self.refused("Invalid API key")   # the person writes to it again: still its own
        self.assertEqual(self.row()["trouble"], {"kind": "auth", "engine": "claude", "own": True})
        n = len(self.again())
        self.ev(trouble.SIGNED_IN, None, **OWNER)   # a sign-in of the person's tries it anew
        self.assertEqual(len(self.again()), n + 1)
        self.st["sessions"]["disk"]["dirty"] = False
        self.turn("Invalid API key", is_error=True, turns=0)   # nobody has worked on the new account yet: the hub asks
        self.assertEqual(self.row()["trouble"], {"kind": "auth", "engine": "claude"})

    def alone(self):
        """disk refused, maps works on the same sign-in: the core gives disk its message again."""
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **OWNER)
        self.ev("session.started", "maps")
        self.refused("Invalid API key")
        self.ev("message.received", None, to="maps", text="hello", **OWNER)
        self.turn("hi", "maps", turns=1)
        self.assertEqual(len(self.again()), 1)
        self.st["sessions"]["disk"]["dirty"] = False

    def test_cut_by_a_limit_at_another_sign_in_its_next_refusal_is_the_hubs(self):
        self.alone()
        self.turn("Invalid API key", is_error=True, turns=0)
        self.assertTrue(self.row()["trouble"]["own"])
        self.st["sessions"]["disk"]["limit_cut"] = {"ts": 1, "account": None}
        self.ev(trouble.SIGNED_IN, None, **OWNER)   # the cut is not this sign-in's to go on with
        self.ev("session.resume_requested", "disk", **OWNER)   # it goes on in the core's words
        self.turn("Invalid API key", is_error=True, turns=0)
        self.assertEqual(self.row()["trouble"], {"kind": "auth", "engine": "claude"})

    def test_cut_by_a_limit_when_its_engine_went_off_its_next_refusal_is_the_hubs(self):
        self.alone()
        self.turn("Invalid API key", is_error=True, turns=0)
        self.st["sessions"]["disk"]["limit_cut"] = {"ts": 1, "account": None}
        self.ev("engines.set", None, main="codex", allowed=["codex"], **CORE)
        self.st["sessions"]["disk"]["dirty"] = False
        self.ev("session.resume_requested", "disk", **OWNER)
        self.st["sessions"]["disk"].pop("engine_switch", None)   # its new process is up
        self.turn("401 Unauthorized", is_error=True, turns=0, engine="codex", auth_lost=True)
        self.assertEqual(self.row()["trouble"], {"kind": "auth", "engine": "codex"})

    def test_another_sign_in_before_the_message_given_again_had_its_turn(self):
        self.alone()
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.turn("Invalid API key", is_error=True, turns=0)
        self.assertEqual(self.row()["trouble"], {"kind": "auth", "engine": "claude"})

    def test_a_pools_cut_is_the_pools_to_go_on_with(self):
        self.refused(REVOKED)
        self.st["sessions"]["disk"]["limit_cut"] = {"ts": 1, "account": "one"}
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertEqual(self.again(), [])

    def test_a_turn_on_the_engine_it_leaves_says_nothing_of_the_new_one(self):
        self.refused(PLAN)
        self.st["sessions"]["disk"]["trouble"]["engine"] = "codex"
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **OWNER)
        self.ev("session.started", "maps")
        self.st["sessions"]["maps"].update(engine="codex", engine_switch={"from": "claude", "to": "codex"})
        self.ev("message.received", None, to="maps", text="hello", **OWNER)
        self.ev("turn.started", "maps", marker=f"m{self.seq}")
        self.ev("turn.result", "maps", text="hi", turns=1)
        self.assertIn("trouble", self.row())

    def test_every_message_of_the_turn_is_given_again(self):
        self.ev("message.received", None, to="disk", text="first", **OWNER)
        one = f"m{self.seq}"
        self.ev("message.received", None, to="disk", text="second", **OWNER)
        self.ev("turn.started", "disk", marker=one, also=[f"m{self.seq}"])
        self.ev("turn.result", "disk", text=PLAN, is_error=True, turns=0)
        self.ev("turn.stopped", "disk")
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        (go,) = [m for m in self.st["messages"].values() if m["state"] in ("queued", "typing")]
        self.assertTrue(go["text"].endswith("first\n\nsecond"), go["text"])

    def test_a_command_answered_on_this_machine_opens_nothing(self):
        self.refused(PLAN)
        self.ev("turn.result", "disk", text="$0.10", turns=0)
        self.assertEqual(self.row()["trouble"]["kind"], "plan")

    def test_a_turn_of_another_session_that_went_through_opens_the_way(self):
        # the plan was paid for, or signed in from a terminal: no sign-in step tells of it
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **OWNER)
        self.ev("session.started", "maps")
        self.refused(PLAN)
        self.ev("message.received", None, to="maps", text="hello", **OWNER)
        self.turn("hi", "maps", turns=1)
        self.assertNotIn("trouble", self.row())
        self.assertEqual(len(self.again()), 1)

    def test_a_turn_begun_before_the_refusal_says_nothing_of_it(self):
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **OWNER)
        self.ev("session.started", "maps")
        self.ev("message.received", None, to="maps", text="hello", **OWNER)
        self.ev("turn.started", "maps", marker=f"m{self.seq}")
        self.refused(PLAN)
        self.ev("turn.result", "maps", text="hi", turns=1)
        self.assertEqual(self.row()["trouble"]["kind"], "plan")

    def test_a_session_asleep_is_not_woken_and_asks_for_no_sign_in_any_more(self):
        self.refused(PLAN)
        self.st["sessions"]["disk"]["state"] = "asleep"
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertEqual((self.again(), "trouble" in self.row()), ([], False))

    def test_an_executor_that_was_refused_does_not_fall_asleep(self):
        self.refused(PLAN)
        self.assertTrue(executors._asks(self.st, self.st["sessions"]["disk"], 1e9))

    def test_a_model_suspended_for_a_while_is_no_lost_sign_in(self):
        self.refused("Failed to authenticate. API Error: 403 permission_error: the model is suspended for this organization until 2026-12-29T18:00:00Z")
        self.assertNotIn("trouble", self.row())

    def test_chatgpt_as_the_main_engine_beside_claude_takes_the_hub_and_its_message(self):
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.started", "hub")
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.ev("message.received", None, to="hub", text=TASK, **OWNER)
        self.turn(PLAN, "hub", is_error=True, turns=0)
        self.ev("engines.set", None, main="codex", allowed=["claude", "codex"], **CORE)
        self.assertNotIn("trouble", self.st["sessions"]["hub"])
        self.assertEqual([m["session"] for m in self.again()], ["hub"])

    def test_chatgpt_signed_in_again(self):
        self.ev("engines.set", None, main="codex", allowed=["codex"], **CORE)
        self.st["sessions"]["disk"]["engine"] = "codex"
        self.refused("401 Unauthorized", engine="codex", auth_lost=True)
        self.assertEqual(self.row()["trouble"], {"kind": "auth", "engine": "codex"})
        self.ev("codex.login", None, email="a@example.invalid", plan="plus", channel="cli", owner=True)
        self.assertEqual(len(self.again()), 1)

    def test_chatgpt_instead_takes_the_session_and_its_message(self):
        self.refused(PLAN)
        self.ev("engines.set", None, main="codex", allowed=["codex"], **CORE)
        self.assertEqual(self.st["sessions"]["disk"]["engine"], "codex")
        self.assertEqual(len(self.again()), 1)

    def test_the_same_engines_again_after_a_restart_move_nothing(self):
        self.refused(PLAN)
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        self.assertEqual((self.again(), self.row()["trouble"]["kind"]), ([], "plan"))

    def test_the_network_down_goes_on_by_itself(self):
        self.refused("API Error: Can't reach the API server (ENOTFOUND)")
        self.assertEqual(self.row()["trouble"], {"kind": "net", "engine": "claude"})

    def test_the_feed_names_it_once(self):
        # the host writes the failure as a reply too: one row, and not the raw line
        def feed(text):
            r = views.Reader()
            r.state = self.st
            r._place({"type": "session.said", "data": {}}, [("disk", {"seq": 8, "ts": 9, "kind": "out", "text": text})])
            event = {"seq": 9, "ts": 9, "type": "turn.result", "entity": "disk", "data": {"text": text, "is_error": True}}
            r._place(event, views._items(self.st, event))
            return [(x["text"], x.get("error"), "raw" in x) for x in r.timelines["disk"]]
        self.assertEqual(feed(PLAN), [("Claude did not let this account in", True, False)])
        self.assertEqual(feed("something odd"), [("something odd", True, False)])
        big = "API Error: 400 image exceeds the maximum size"   # its own words tell more than "Claude API error"
        self.assertEqual(feed(big), [(big, True, False)])
        self.st.pop("first_run")
        self.assertEqual(feed(PLAN), [(PLAN, True, False)])

    def test_the_page_asks_to_sign_in_again_only_when_the_account_is_at_fault(self):
        rows = lambda **x: [{"trouble": {"engine": "claude", **x}}, {}]   # noqa: E731
        paid, free = (lambda: {"authMethod": "claude.ai", "subscriptionType": "max"}), (lambda: {"authMethod": "claude.ai"})
        key = lambda: {"authMethod": "api_key"}   # noqa: E731 - no plan to name: a 403 is the network's
        self.assertFalse(trouble.refused(rows(kind="plan", maybe=True), "claude", key))
        self.assertFalse(trouble.refused(rows(kind="plan"), "codex", free))
        self.assertTrue(trouble.refused(rows(kind="plan"), "claude", paid))
        self.assertTrue(trouble.refused(rows(kind="auth"), "claude", paid))
        self.assertTrue(trouble.refused(rows(kind="plan", maybe=True), "claude", free))
        self.assertFalse(trouble.refused(rows(kind="plan", maybe=True), "claude", paid))
        self.assertFalse(trouble.refused(rows(kind="limit"), "claude", free))

    def test_an_answer_clears_it(self):
        self.refused(PLAN)
        self.ev("message.received", None, to="disk", text="again", **OWNER)
        self.ev("turn.started", "disk", marker=f"m{self.seq}")
        self.assertNotIn("trouble", self.row())


class AnEarlierHub(Refused):
    born = False

    def test_nothing_new(self):
        self.refused(PLAN)
        self.assertNotIn("trouble", self.row())
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertEqual(self.again(), [])
        self.assertNotIn("trouble", self.st["sessions"]["disk"])


if __name__ == "__main__":
    unittest.main()
