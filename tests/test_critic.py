"""The critic (core/critic.py, spec d3173829): off — no command and no rule; on — a rule in the session instructions and
`hub critic` asks the core, which raises a read-only session critic-<asker> on the model of «Settings → Accounts → Critic» and hands
its answer back to the command. The request's whole way is replayed here through the fold and the daemon's side
(core/criticroute.py) with a recording stand-in for the daemon: taken, routed, the brief, the answer bound to its turn,
the end, the critic asleep; refusals (busy, late, a critic's own command), cancel, the deadline, the owner's «Stop», the
spare model on a limit, rounds and a new conversation. No model is called."""
import tests  # noqa: F401 — ignore this machine's settings
import contextlib
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import platforms
from core import critic, criticflow, criticroute, reducer
from tests.fakes import lang  # noqa: F401 — the tests' language

OWNER = {"channel": "web", "owner": True}
CORE = {"channel": "core", "owner": False}
BOTH = ("claude", "codex")


def launch_text(cmd):
    """What claude gets: the command line and the suffix file it names (the suffix goes as a file, PR #499)."""
    text = " ".join(cmd)
    if "--append-system-prompt-file" in cmd:
        with open(cmd[cmd.index("--append-system-prompt-file") + 1], encoding="utf-8") as f:
            text += " " + f.read()
    return text


def draft(text="Move the cache to Redis, latency will halve."):
    d = tempfile.mkdtemp()
    p = os.path.join(d, "draft.md")
    with open(p, "w") as f:
        f.write(text)
    return p


class Command(unittest.TestCase):
    def run_main(self, argv, cfg, state=None):
        err, out = io.StringIO(), io.StringIO()
        code = critic.main(argv, cfg, state or tempfile.mkdtemp(), lambda t, d: {**d, "channel": "cli", "owner": True},
                           out=out, err=err)
        return code, out.getvalue(), err.getvalue()

    def test_off_by_default_and_says_how_to_turn_on(self):
        code, _, err = self.run_main([draft()], {})
        self.assertEqual(code, 2)
        self.assertIn('"critic": {"enabled": true}', err)

    def test_bad_arguments(self):
        on = {"critic": {"enabled": True}}
        code, _, err = self.run_main([], on)
        self.assertEqual(code, 2)
        self.assertIn("hub critic <draft>", err)
        code, _, err = self.run_main([draft(), "--dir", "/no/such/folder"], on)
        self.assertEqual(code, 2)
        self.assertIn(os.path.abspath("/no/such/folder"), err)   # the folder as the command took it (C:\… on Windows)
        code, _, err = self.run_main([draft(), "--dir"], on)
        self.assertEqual((code, "--dir" in err), (2, True))

    def test_the_words(self):
        self.assertEqual(critic.parse(["d.md", "--evidence", "a,b", "c", "--task", "t", "--dir", "/x"]),
                         ("d.md", ["a", "b", "c"], "t", "/x"))
        self.assertEqual(critic.parse(["~/d.md", "--dir", "~/r"])[3], os.path.expanduser("~/r"))

    def test_not_taken_in_time_is_an_error(self):
        """hubd does not answer: the command says so after its wait, nothing runs instead (spec §3)."""
        with mock.patch("core.journal.decided", return_value=(None, None)):
            code, _, err = self.run_main([draft()], {"critic": {"enabled": True}})
        self.assertEqual(code, 2)
        self.assertIn("did not take the request", err)

    def test_a_stop_before_the_core_took_the_request_cancels_it(self):
        """(review, round 3) The stop handler is there before the request goes: a Ctrl-C while the core has not taken it
        yet puts the cancel after it, not a critic working for nobody and its asker busy for 15 min."""
        import platforms
        seen = []
        with mock.patch.object(platforms.current, "on_command_stop", lambda f: seen.append("handler") or (lambda: None)), \
                mock.patch("core.spool.put", lambda _d, kind, *a, **k: seen.append(kind)), \
                mock.patch("core.journal.decided", return_value=(None, None)):
            self.run_main([draft()], {"critic": {"enabled": True}})
        self.assertEqual(seen[:2], ["handler", "critic.requested"])

    def test_the_answer_in_the_old_form(self):
        """The header, the objections, the instruction — as the sessions know it (spec §8)."""
        end = {"type": "critic.answered", "entity": "c1",
               "data": {"text": "1. point → why → check", "who": "Codex gpt-6-astra · high · critic-hub"}}
        with mock.patch("core.journal.decided", return_value=(5, None)), \
                mock.patch("core.journal.waited", return_value=end):
            code, out, _ = self.run_main([draft()], {"critic": {"enabled": True}})
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("Critic: Codex gpt-6-astra · high · critic-hub\n\n1. point → why → check"))
        self.assertIn("Next: fix what holds", out)
        failed = {"type": "critic.failed", "entity": "c1", "data": {"why": "stopped by the owner"}}
        with mock.patch("core.journal.decided", return_value=(5, None)), \
                mock.patch("core.journal.waited", return_value=failed):
            code, _, err = self.run_main([draft()], {"critic": {"enabled": True}})
        self.assertEqual((code, err.strip()), (2, "hub critic: stopped by the owner"))

    def test_the_request_it_puts(self):
        state = tempfile.mkdtemp()
        with mock.patch("core.journal.decided", return_value=(None, None)):
            self.run_main([draft(), "--task", "t", "--dir", state], {"critic": {"enabled": True}}, state=state)
        spooled = [f for f in os.listdir(os.path.join(state, "spool")) if f.endswith(".json")]
        with open(os.path.join(state, "spool", spooled[0]), encoding="utf-8") as f:
            item = json.load(f)
        self.assertEqual(item["type"], "critic.requested")
        d = item["data"]
        self.assertEqual((d["task"], d["folder"]), ("t", state))
        self.assertLess(d["accept_by"] - d["deadline"], 0)
        self.assertEqual(round(d["deadline"] - d["accept_by"]), critic.TIMEOUT - critic.ACCEPT)


class Prompt(unittest.TestCase):
    def command(self, cfg):
        from hosts import streamjson
        state = tempfile.mkdtemp()
        path = os.path.join(state, "hub.json")
        with open(path, "w") as f:
            json.dump(cfg, f)
        with mock.patch.dict(os.environ, {"HUB_CONFIG": path}):
            return launch_text(streamjson.StreamHost(state).command("s1", "id-1"))

    def test_rule_reaches_sessions_only_when_on(self):
        self.assertNotIn("hub critic", self.command({}))
        text = self.command({"critic": {"enabled": True}})
        self.assertIn("hub critic <draft>", text)
        self.assertIn("[--dir <folder>]", text)

    def test_the_old_path_keeps_its_names(self):
        """A running core of the previous release reads the rule and the switch from modules/critic until its restart."""
        from modules.critic import critic as old
        self.assertEqual(old.NOTE, critic.NOTE)
        self.assertTrue(old.enabled({"critic": {"enabled": True}}))


class Flow(unittest.TestCase):
    """The fold and the daemon's side, the daemon played by a recorder: its facts go back into the fold."""

    def setUp(self):
        self.st, self.seq, self.actions, self.ts = reducer.empty(), 0, [], 1000.0
        self.cfg = {"critic": {"enabled": True}, "engines": {"default": "claude", "allowed": list(BOTH)}}
        self.unready = {}
        self.state_dir = tempfile.mkdtemp(prefix="critic-flow-")
        self.addCleanup(platforms.current.rmtree, self.state_dir)
        # the folders here are names only; what is given in place of one that is gone — tests/test_critic_scope
        self.enterContext(mock.patch("hosts.common.existing_cwd", side_effect=lambda cwd: cwd))
        self.ev("engines.set", None, main="claude", allowed=list(BOTH), **CORE)
        self.ev("session.requested", "hub", cwd="/home/x/hub", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-maps", **OWNER)
        for n in ("hub", "maps"):
            self.ev("session.started", n, session_id=f"s-{n}")
        self.draft = draft()

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.ts += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": self.ts, "type": type, "entity": entity,
                                                      "data": data})
        self.actions += acts
        if why is None:
            self.daemon(acts)
        return why

    def daemon(self, acts):
        """What hubd does with the critic actions: route and done, their facts recorded (folded) at once."""
        for a in acts:
            if a.get("do") == "critic_route":
                criticroute.route(self.st, self.cfg, BOTH, None, lambda e: self.unready.get(e),
                                  lambda t, e, d: self.ev(t, e, **d), a["id"], a.get("spare"), a.get("why"),
                                  state_dir=self.state_dir)
            elif a.get("do") == "critic_done":
                criticroute.done(lambda t, e, d: self.ev(t, e, **d), a)

    def ask(self, rid="c1", by="maps", path=None, **extra):
        data = {"draft": path or self.draft, "evidence": [], "task": "t", "accept_by": self.ts + 30,
                "deadline": self.ts + critic.TIMEOUT, "channel": "session", "owner": False, "sender": by, **extra}
        if by is None:
            data.update(channel="cli", owner=True, sender=None, folder="/home/x/term")
        return self.ev("critic.requested", rid, **data)

    def answer(self, name="critic-maps", text="1. objection", **data):
        brief = criticflow.running_of(self.st, name)["brief"]
        self.ev("session.started", name, session_id=self.st["sessions"][name]["session_id"])
        self.ev("turn.started", name, marker=brief)
        self.ev("turn.result", name, text=text, is_error=False, **data)
        self.ev("turn.stopped", name)

    def req(self, rid="c1"):
        return criticflow.requests(self.st)[rid]

    def test_a_request_is_answered_by_a_critic_session_that_then_sleeps(self):
        self.assertIsNone(self.ask())
        sess = self.st["sessions"]["critic-maps"]
        self.assertTrue(sess["critic"])
        self.assertEqual((sess["raised_by"], sess["model"], sess["cwd"]), ("maps", "codex/gpt-6-astra", "/home/x/maps"))
        req = self.req()
        self.assertEqual(req["state"], "running")
        brief = self.st["messages"][req["brief"]]
        self.assertEqual(brief["session"], "critic-maps")
        self.assertIn(self.draft, brief["text"])
        self.assertIn("Your folder: /home/x/maps", brief["text"])
        self.answer(text="1. latency is not measured → check: load.txt")
        req = self.req()
        self.assertEqual(req["state"], "answered")
        self.assertEqual(req["text"], "1. latency is not measured → check: load.txt")
        self.assertEqual(req["who"], "Codex gpt-6-astra · high · critic-maps")
        self.assertIn(self.st["sessions"]["critic-maps"]["state"], ("asleep", "parked"))

    def test_a_second_request_of_the_same_asker_waits_for_the_first(self):
        self.ask()
        self.assertIn("busy", self.ask("c2"))
        self.answer()
        self.assertIsNone(self.ask("c3"))

    def test_a_request_the_hub_took_too_late_is_refused(self):
        self.assertIn("did not take", self.ask(accept_by=self.ts - 1))
        self.assertNotIn("critic-maps", self.st["sessions"])

    def test_the_same_draft_again_is_a_round_another_a_new_conversation(self):
        self.ask()
        first = self.st["sessions"]["critic-maps"]["session_id"]
        self.answer()
        self.ask("c2")
        self.assertEqual(self.st["sessions"]["critic-maps"]["session_id"], first)
        self.assertEqual(self.req("c2")["round"], 2)
        self.assertIn("earlier objections", self.st["messages"][self.req("c2")["brief"]]["text"])
        self.answer()
        self.ask("c3", path=draft("another"))
        self.assertNotEqual(self.st["sessions"]["critic-maps"]["session_id"], first)
        self.assertEqual(self.req("c3")["round"], 1)
        self.assertFalse(self.st["sessions"]["critic-maps"].get("has_history"))

    def test_the_owners_pick_and_a_new_pick_is_a_new_conversation(self):
        self.cfg["critic"]["use"] = {"model": "opus", "effort": "max"}
        self.ask()
        sess = self.st["sessions"]["critic-maps"]
        self.assertEqual((sess["model"], sess["effort"], sess["engine"]), ("opus", "max", "claude"))
        spawn = [a for a in self.actions if a.get("do") == "spawn" and a["session"] == "critic-maps"][-1]
        self.assertEqual((spawn["model"], spawn["effort"], spawn["critic"]), ("opus", "max", True))
        first = sess["session_id"]
        self.answer()
        self.cfg["critic"]["use"] = {"model": "codex/gpt-6", "effort": "low"}
        self.ask("c2")
        self.assertNotEqual(self.st["sessions"]["critic-maps"]["session_id"], first)

    def test_a_limit_takes_the_spare_model_once(self):
        self.ask()
        brief = self.req()["brief"]
        self.ev("session.started", "critic-maps", session_id=self.st["sessions"]["critic-maps"]["session_id"])
        self.ev("turn.started", "critic-maps", marker=brief)
        self.ev("turn.result", "critic-maps", text="You've hit your usage limit", is_error=True)
        self.ev("turn.stopped", "critic-maps")
        req = self.req()
        self.assertEqual((req["state"], req["model"], req["spare"]), ("running", "opus", True))
        self.assertIn("instead of", criticflow.who(req))
        self.answer(text="ok")
        self.assertEqual(self.req()["state"], "answered")
        self.assertIn("(instead of Codex gpt-6-astra", self.req()["who"])

    def test_the_spare_model_when_the_engine_is_not_ready_and_none_when_neither(self):
        self.unready["codex"] = "Codex has no sign-in"
        self.ask()
        self.assertEqual((self.req()["model"], self.req()["engine"]), ("opus", "claude"))
        self.answer()
        self.unready["claude"] = "Claude Code has no sign-in"
        self.ask("c2")
        self.assertEqual(self.req("c2")["state"], "failed")
        self.assertIn("no sign-in", self.req("c2")["why"])

    def test_the_deadline_the_owners_stop_and_a_cancel(self):
        self.ask()
        self.ev("timer.fired", criticflow.TIMER + "c1")
        self.assertEqual(self.req()["state"], "failed")
        self.assertIn("did not answer", self.req()["why"])
        self.assertEqual(self.st["messages"][self.req()["brief"]]["state"], "failed")   # never typed: dropped
        self.ask("c2")
        self.ev("session.started", "critic-maps", session_id=self.st["sessions"]["critic-maps"]["session_id"])
        self.ev("turn.started", "critic-maps", marker=self.req("c2")["brief"])
        self.ev("session.interrupt_requested", "critic-maps", **OWNER)
        self.assertEqual((self.req("c2")["state"], self.req("c2")["why"]), ("failed", "stopped by the owner"))
        self.ev("turn.result", "critic-maps", text="", is_error=True)
        self.ev("turn.stopped", "critic-maps")
        self.ask("c3")
        self.assertIsNotNone(self.ev("critic.cancelled", "c3", channel="session", owner=False, sender="hub"))
        self.assertIsNone(self.ev("critic.cancelled", "c3", channel="session", owner=False, sender="maps"))
        self.assertEqual(self.req("c3")["state"], "cancelled")

    def test_a_turn_on_other_words_is_not_the_answer(self):
        self.ask()
        self.ev("session.started", "critic-maps", session_id=self.st["sessions"]["critic-maps"]["session_id"])
        self.ev("turn.started", "critic-maps", marker="m999")
        self.ev("turn.result", "critic-maps", text="hello", is_error=False)
        self.assertEqual(self.req()["state"], "running")

    def test_from_the_terminal_the_hub_asks_in_its_folder(self):
        self.ask(by=None)
        self.assertEqual(self.req()["by"], "hub")
        self.assertEqual(self.st["sessions"]["critic-hub"]["cwd"], "/home/x/term")

    def test_a_critic_runs_no_hub_command(self):
        self.ask()
        why = self.ev("message.received", "maps", text="hi", channel="session", owner=False, sender="critic-maps")
        self.assertIn("no hub command", why)
        why = self.ev("critic.requested", "c9", draft="/x", accept_by=self.ts + 30, deadline=self.ts + 900,
                      channel="session", owner=False, sender="critic-maps")
        self.assertIn("no hub command", why)

    def test_only_the_core_routes_and_ends(self):
        self.ask()
        self.assertIsNotNone(self.ev("critic.answered", "c1", text="forged", channel="session", owner=False,
                                     sender="maps"))
        self.assertEqual(self.req()["state"], "running")

    def asleep(self, name="critic-maps"):
        return self.st["sessions"][name]["state"] in ("asleep", "parked")

    def test_a_critic_stopped_mid_turn_falls_asleep_once_its_turn_stops(self):
        """(review) The command killed while the critic works: interrupted, and asleep when the turn stops — not left up."""
        self.ask()
        self.ev("session.started", "critic-maps", session_id=self.st["sessions"]["critic-maps"]["session_id"])
        self.ev("turn.started", "critic-maps", marker=self.req()["brief"])
        self.actions.clear()
        self.ev("critic.cancelled", "c1", channel="session", owner=False, sender="maps")
        self.assertIn({"do": "interrupt", "session": "critic-maps"}, self.actions)
        self.assertFalse(self.asleep())
        self.ev("turn.result", "critic-maps", text="", is_error=True)
        self.ev("turn.stopped", "critic-maps")
        self.assertTrue(self.asleep())

    def test_a_critic_that_cannot_start_fails_its_request_at_once(self):
        """(review) A spawn the host refuses (the tmux host, no program): the reason now, not a 15-minute wait."""
        self.ask()
        self.ev("host.error", "critic-maps", do="spawn", error="RuntimeError: a critic works only in the stream-json host")
        self.assertEqual(self.req()["state"], "failed")
        self.assertIn("stream-json host", self.req()["why"])

    def test_the_critics_names_are_theirs(self):
        """(review) No session is made or renamed into critic-…; one from before the names were taken fails a request now."""
        self.assertIn("critics'", self.ev("session.requested", "critic-x", cwd="/w", session_id="s-x", **OWNER))
        self.assertIn("critics'", self.ev("session.renamed", "maps", to="critic-x", **OWNER))
        self.st["sessions"]["critic-hub"] = {**self.st["sessions"]["maps"], "name": "critic-hub"}   # from before
        self.ask(by=None)
        self.assertEqual(self.req()["state"], "failed")
        self.assertIn("rename it", self.req()["why"])
        # (review, round 3) the rename the refusal tells to is taken: the owner's session leaves the name, the critic works
        self.assertIsNone(self.ev("session.renamed", "critic-hub", to="old-hub", **OWNER))
        self.ask("c2", by=None)
        self.assertEqual(self.req("c2")["state"], "running")
        self.assertTrue(self.st["sessions"]["critic-hub"]["critic"])

    def test_a_brief_read_together_with_the_owners_words_is_answered(self):
        """(review, round 3) The owner wrote to the critic, the brief came before its turn began: the turn took both (the
        owner's message its head, the brief in turn_also) — its result is the answer, not a 15-minute timeout."""
        self.ask()
        self.answer()
        self.ev("message.received", "critic-maps", text="look at the cache too", **OWNER)
        own = next(m for m, msg in self.st["messages"].items() if msg.get("text") == "look at the cache too")
        self.ask("c2")
        brief = self.req("c2")["brief"]
        self.ev("session.started", "critic-maps", session_id=self.st["sessions"]["critic-maps"]["session_id"])
        self.ev("turn.started", "critic-maps", marker=own, also=[brief])
        self.ev("turn.result", "critic-maps", text="1. objection", is_error=False)
        self.assertEqual(self.req("c2")["state"], "answered")

    def test_a_brief_put_into_a_running_turn_is_answered_by_it(self):
        """(review, round 4) The owner's words began the turn, the brief was put into it (injected): the turn's head
        stays the owner's, its marker is the brief — the result is the answer."""
        self.ask()
        self.answer()
        self.ev("message.received", "critic-maps", text="look at the cache too", **OWNER)
        own = next(m for m, msg in self.st["messages"].items() if msg.get("text") == "look at the cache too")
        self.ev("session.requested", "critic-maps", **OWNER)   # the owner woke it to talk to it
        self.ev("session.started", "critic-maps", session_id=self.st["sessions"]["critic-maps"]["session_id"])
        self.ev("turn.started", "critic-maps", marker=own)
        self.assertEqual(self.st["sessions"]["critic-maps"]["state"], "busy")
        self.ask("c2")
        brief = self.req("c2")["brief"]
        self.st["messages"][brief]["injected"] = True
        self.ev("turn.started", "critic-maps", marker=brief)
        self.assertNotIn(brief, reducer._took(self.st["sessions"]["critic-maps"]))   # the case: the head stays the owner's
        self.ev("turn.result", "critic-maps", text="1. objection", is_error=False)
        self.assertEqual(self.req("c2")["state"], "answered")

    def test_a_later_round_with_less_evidence_keeps_the_conversation_and_opens_only_its_own(self):
        """Round 2 with less evidence is the same conversation, but what is open is this round's own list: the file left
        out is closed again; round 3 with them all is still the same conversation."""
        d = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(platforms.current.rmtree, d)
        ea, eb = os.path.join(d, "a.txt"), os.path.join(d, "b.txt")
        for p in (ea, eb):
            open(p, "w").close()

        def dirs():
            return self.st["sessions"]["critic-maps"]["critic_dirs"]
        self.ask(evidence=[ea, eb])
        first = self.st["sessions"]["critic-maps"]["session_id"]
        self.assertEqual(sorted(dirs()), sorted([os.path.realpath(self.draft), ea, eb]))
        self.answer()
        self.ask("c2", evidence=[ea])
        self.assertEqual(sorted(dirs()), sorted([os.path.realpath(self.draft), ea]))
        self.answer()
        self.ask("c3", evidence=[ea, eb])
        self.assertEqual((self.st["sessions"]["critic-maps"]["session_id"], self.req("c3")["round"]), (first, 3))
        self.assertIn(eb, dirs())

    def test_a_deadline_past_the_cores_is_the_cores(self):
        """(review, round 3) A fact put past the command with a far deadline does not keep its asker busy for ever."""
        self.ask(deadline=self.ts + 10 ** 9)
        self.assertLessEqual(self.req()["deadline"], self.ts + critic.TIMEOUT + critic.ACCEPT)

    def test_an_answer_as_long_as_old_hosts_cut_is_whole(self):
        """(review, round 3) Only the host's mark says an answer was cut: critics run on hosts that mark it."""
        from core import journal
        self.ask()
        self.answer(text="x" * journal.OLD_CUT)
        self.assertEqual(self.req()["text"], "x" * journal.OLD_CUT)

    def test_a_critics_name_stays_its_own_after_it_ended_and_it_is_not_renamed(self):
        """(review, round 2) A critic gone keeps its record: its name is still not anyone's; a critic is not renamed."""
        self.ask()
        self.answer()
        self.st["sessions"]["critic-maps"]["state"] = "removed"
        self.assertIn("critics'", self.ev("session.requested", "critic-maps", cwd="/w", session_id="s-y", **OWNER))
        self.st["sessions"]["critic-maps"]["state"] = "asleep"
        self.assertIn("critics'", self.ev("session.renamed", "critic-maps", to="foo", **OWNER))

    def test_the_owner_waking_a_critic_is_not_put_back_to_sleep(self):
        self.ask()
        self.answer()
        self.assertTrue(self.asleep())
        self.assertIsNone(self.ev("session.requested", "critic-maps", **OWNER))   # hub session wake critic-maps
        self.ev("session.started", "critic-maps", session_id=self.st["sessions"]["critic-maps"]["session_id"])
        self.assertFalse(self.asleep())

    def test_only_hosts_with_a_reading_only_line_run_critics(self):
        from hosts import codex, streamjson, tmux
        self.assertTrue(streamjson.StreamHost.critics)
        self.assertTrue(codex.CodexHost.critics)
        self.assertFalse(getattr(tmux.TmuxHost, "critics", False))

    def test_the_critic_turned_off_meanwhile_takes_no_request(self):
        self.cfg["critic"]["enabled"] = False
        self.ask()
        self.assertEqual(self.req()["state"], "failed")
        self.assertNotIn("critic-maps", self.st["sessions"])

    def test_a_long_answer_is_given_as_far_as_kept(self):
        self.ask()
        self.answer(text="x" * 10, cut=150000)
        self.assertEqual(self.req()["state"], "answered")
        self.assertIn("10 of its 150000", self.req()["text"])

    def test_the_old_path_gives_the_earlier_settings_to_a_running_page(self):
        from modules.critic import critic as old
        self.assertEqual(old.settings({"critic": {"engine": "claude"}})["claude_model"], "sonnet")
        self.assertEqual(old.settings({})["engine"], "codex")

    def test_the_deadline_is_a_timer(self):
        self.ask()
        self.assertIn((self.req()["deadline"], criticflow.TIMER + "c1", 0), reducer.pending_timers(self.st))


if __name__ == "__main__":
    unittest.main()
