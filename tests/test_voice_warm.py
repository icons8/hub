"""Voice control's model stays loaded while a talk goes on (modules/voice/warm.py), with the stand-in engine of
tests/test_voice_draft.py: one process and one load for all the requests, the lock as the command takes it, a process that
died or went silent, a cancel, the end of the talk, a switch of the model, a server that was killed."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import subprocess
import sys
import threading
import time
import unittest
from unittest import mock

import platforms
from modules.voice import control, local, stream, warm
from modules.web import divemodel, diveweb
from tests import test_voice_draft as tvd
from tests import waiting
from tests.fakes.exe import script

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECOND = tvd.SECOND


class Web:
    """The page's server, as much of it as a talk's sound needs."""

    def __init__(self, state, cfg):
        self.state_dir, self._cfg, self.off = state, cfg, False

    def config(self):
        return self._cfg

    def ext_config(self):
        return {"dive": {"disabled": self.off}}


class Warm(unittest.TestCase):
    mark, lines, ran, lock = tvd.Draft.mark, tvd.Draft.lines, tvd.Draft.ran, tvd.Draft.lock

    def setUp(self):
        tvd.Draft.setUp(self)
        os.replace(os.path.join(local.runtime(self.state), local.RECORD), os.path.join(local.runtime(self.state), control.RECORD))

    def lay(self, **kw):
        tvd.Draft.lay(self, **{"model": control.MODEL, "file": "p.gguf", **kw})

    def warm(self):
        held = warm.Warm(self.state, control.RECORD)
        self.addCleanup(held.stop)
        return held

    def hear(self, held, seconds=1, cancel=None, within=60):
        return held.hear(SECOND * seconds, cancel or threading.Event(), time.monotonic() + within)

    def asleep(self, *a, **kw):
        got = []

        def ask():
            try:
                got.append(self.hear(*a, **kw))
            except Exception as e:  # noqa: BLE001
                got.append(e)
        threading.Thread(target=ask, daemon=True).start()
        return got

    def web(self):
        """A talk of the page's server with the real way of its sound; the model of the talk is all it has."""
        ffmpeg = script(os.path.join(self.at, "ffmpeg"), "import shutil, sys\nshutil.copyfile(sys.argv[sys.argv.index('-i') + 1], sys.argv[-1])\n")
        web = Web(self.state, {"voice": {"ffmpeg": ffmpeg}})
        for p in (mock.patch.object(control, "here", lambda lang: True), mock.patch.dict(diveweb._langs, r="en"),
                  mock.patch.dict(diveweb._talks, r=mock.Mock(over=False)), mock.patch.dict(getattr(diveweb, "_warm", {}))):
            p.start()
            self.addCleanup(p.stop)
        if hasattr(divemodel, "hold"):
            diveweb._warm["r"] = divemodel.hold(web, "en")
        self.addCleanup(diveweb._quiet, "r")
        return web

    def make_out(self, web, seconds):
        return diveweb._make_out(web, "r", SECOND * seconds, threading.Event(), time.monotonic() + 60)

    # --- one talk, one load
    def test_the_requests_of_a_talk_go_to_one_process_that_loads_the_model_once(self):
        web = self.web()
        self.assertEqual([self.make_out(web, n) for n in (1, 2, 3)], ["w1", "w1 w2", "w1 w2 w3"])
        self.assertEqual((len(self.lines("loads")), self.ran()), (1, 3))
        ears = diveweb._warm["r"]._ears
        diveweb._quiet("r", "off")   # the cross, the end of the talk
        self.assertIsNotNone(ears._p.returncode)
        self.assertNotIn("r", diveweb._warm)

    def test_the_model_is_loaded_before_the_first_words(self):
        self.warm()
        self.assertTrue(waiting.until(lambda: self.lines("loads")))
        self.assertEqual(self.ran(), 0)

    def test_silence_is_no_words_and_not_a_failure(self):
        held = self.warm()
        self.assertEqual(held.hear(bytes(32000), threading.Event(), time.monotonic() + 60), "")
        self.assertEqual(self.ran(), 0)

    def test_what_the_dictation_has_is_not_held(self):
        with mock.patch.object(control, "here", lambda lang: False):
            self.assertIsNone(divemodel.hold(Web(self.state, {}), "ja"))

    def test_it_goes_before_the_other_work_of_the_machine_and_hears_without_that_too(self):
        for says in ({"return_value": True}, {"return_value": False}, {"side_effect": RuntimeError("no such call")}):
            with mock.patch.object(platforms.current, "go_first", **says) as first:
                held = self.warm()
                self.assertTrue(waiting.until(lambda: first.called))
                first.assert_called_once_with(held._ears._p.pid)
                self.assertEqual(self.hear(held), "w1")

    # --- the process is no more
    def test_a_process_that_died_leaves_the_phrase_to_the_command_and_the_next_one_starts_it_anew(self):
        web = self.web()
        self.assertEqual(self.make_out(web, 1), "w1")
        held = diveweb._warm["r"]
        self.mark("die")
        self.assertIsNone(self.hear(held))
        self.mark("die", False)
        with mock.patch.object(held, "hear", lambda *a: None):
            self.assertEqual(self.make_out(web, 2), "w1 w2")   # the same way with nothing held: the command
        before = self.lines("loads")
        self.assertEqual((self.make_out(web, 3), self.make_out(web, 1)), ("w1 w2 w3", "w1"))
        self.assertEqual(len(self.lines("loads")), len(before) + 1)

    def test_a_phrase_the_process_died_on_is_made_out_all_the_same(self):
        web = self.web()
        self.make_out(web, 1)
        held, real = diveweb._warm["r"], divemodel.make_out

        def command(*a, **kw):
            self.mark("die", False)   # it was only that process
            return real(*a, **kw)
        self.mark("die")
        with mock.patch.object(divemodel, "make_out", command):
            self.assertEqual(self.make_out(web, 2), "w1 w2")
        self.assertEqual(held._failed, 1)

    def test_a_model_that_never_holds_is_not_started_for_ever(self):
        held = self.warm()
        self.mark("die")
        self.assertEqual([self.hear(held) for _ in range(warm.FAILS + 3)], [None] * (warm.FAILS + 3))
        self.assertEqual(self.ran(), warm.FAILS)
        self.mark("die", False)
        held._again = 0.0   # the pause is over: it is tried again
        self.assertEqual(self.hear(held), "w1")

    def test_a_process_that_does_not_start_is_the_commands_work(self):
        with mock.patch.object(warm, "_Ears", side_effect=OSError("no memory")) as tried:
            held = self.warm()
            self.assertEqual([self.hear(held) for _ in range(5)], [None] * 5)
        self.assertEqual(tried.call_count, 1 + warm.FAILS)

    def test_a_long_wait_for_the_lock_neither_stops_the_process_nor_counts_as_its_failure(self):
        held = self.warm()
        self.hear(held)
        ears = held._ears
        with self.lock():
            for _ in range(warm.FAILS):
                self.assertIsNone(self.hear(held, within=0.6))   # (the command would not have had it either)
        self.assertEqual((ears.off, held._failed), ("", 0))
        self.assertEqual((self.hear(held), len(self.lines("loads"))), ("w1", 1))

    def test_a_silent_process_leaves_the_command_a_part_of_the_time(self):
        held = self.warm()
        self.hear(held)
        ears = held._ears
        self.mark("hold")
        end = time.monotonic() + 3
        self.assertIsNone(held.hear(SECOND, threading.Event(), end))
        self.assertLess(time.monotonic(), end)
        self.assertEqual(ears.off, "late")
        self.mark("hold", False)
        self.assertEqual(self.hear(held), "w1")

    def test_a_process_that_goes_silent_once_it_has_the_lock_is_stopped_too(self):
        held = self.warm()
        self.hear(held)
        ears = held._ears
        self.mark("hold")
        least = mock.patch.object(warm, "LEAST", 0.5)
        least.start()
        self.addCleanup(least.stop)
        end = time.monotonic() + 6
        with self.lock():
            got = []
            threading.Thread(target=lambda: got.append(held.hear(SECOND, threading.Event(), end)), daemon=True).start()
            self.assertTrue(waiting.until(lambda: ears.waited == 2))
        self.assertTrue(waiting.until(lambda: got))
        self.assertLess(time.monotonic(), end)
        self.assertEqual((got, ears.off), ([None], "late"))

    def test_a_turn_that_came_late_is_not_the_processes_fault(self):
        held = self.warm()
        self.hear(held)
        ears = held._ears
        self.mark("hold")
        with self.lock():
            got = self.asleep(held, 1, None, 1.5)
            time.sleep(0.2)
            self.assertTrue(waiting.until(lambda: ears.waited == 2))
        self.assertTrue(waiting.until(lambda: got))   # the time is over in the middle of the pass
        self.assertEqual((got, ears.off, held._failed), ([None], "", 0))
        self.mark("hold", False)
        self.assertEqual((self.hear(held), len(self.lines("loads"))), ("w1", 1))

    def test_a_switch_of_the_model_ends_the_process_and_the_next_one_has_the_new_one(self):
        held = self.warm()
        self.hear(held)
        first = held._ears
        self.lay(file="q.gguf")
        os.replace(os.path.join(local.runtime(self.state), local.RECORD), os.path.join(local.runtime(self.state), control.RECORD))
        self.assertIsNone(self.hear(held))
        self.assertEqual((first.off, self.ran()), ("changed", 1))
        self.assertEqual(self.hear(held), "w1")

    def test_a_model_that_is_gone_ends_the_talk_with_that_reason(self):
        web, air = self.web(), diveweb._Air()
        self.make_out(web, 1)
        ears = diveweb._warm["r"]._ears
        with mock.patch.dict(diveweb._airs, r=air):
            os.remove(os.path.join(local.runtime(self.state), "voice-models", "p.gguf"))
            with self.assertRaises(stream.Cancelled):
                self.make_out(web, 1)
        self.assertEqual(air.over, "model")
        self.assertIsNotNone(ears._p.returncode)

    # --- a cancel, and the end
    def test_a_cancel_is_answered_at_once_and_the_next_request_is_heard(self):
        held, cancel = self.warm(), threading.Event()
        self.hear(held)
        self.mark("hold")   # the pass goes on until it is told to stop
        got = self.asleep(held, 2, cancel)
        self.assertTrue(waiting.until(lambda: self.ran() == 2))
        cancel.set()
        self.assertTrue(waiting.until(lambda: got))
        self.assertIsInstance(got[0], stream.Cancelled)
        with self.lock(timeout=waiting.seconds(20)):   # the pass itself was given up, not only its answer
            pass
        self.mark("hold", False)
        self.assertEqual((self.hear(held, 3), len(self.lines("loads"))), ("w1 w2 w3", 1))

    def test_the_end_of_the_talk_in_the_middle_of_a_pass_asks_nobody_else(self):
        held = self.warm()
        self.mark("hold")
        got = self.asleep(held)
        self.assertTrue(waiting.until(self.ran))
        ears = held._ears
        held.stop()
        self.assertIsNotNone(ears._p.returncode)
        self.assertTrue(waiting.until(lambda: got))
        self.assertIsInstance(got[0], stream.Cancelled)
        with self.assertRaises(stream.Cancelled):   # and nothing of it starts again
            self.hear(held)
        self.assertEqual(len(self.lines("loads")), 1)

    def test_a_page_that_went_without_a_word_leaves_no_process(self):
        held, head = self.warm(), mock.Mock(over=False)
        ears = held._ears
        flow = stream.Stream(lambda *a: "", lambda e: None, gone=lambda: diveweb._left(head, held))
        self.addCleanup(flow.end)
        time.sleep(0.2)
        self.assertEqual(ears.off, "")
        head.over = True
        self.assertTrue(waiting.until(lambda: ears._p.returncode is not None))

    def test_voice_control_turned_off_lets_go_of_the_models_files_first(self):
        held, cleared = self.warm(), threading.Event()
        ears, web, over = held._ears, mock.Mock(state_dir=self.state), []
        web.plugin_toggle.return_value = (200, {})
        with mock.patch.object(divemodel.install, "clear", lambda state: (over.append(ears._p.returncode is not None), cleared.set())):
            divemodel.toggled(web, control.PLUGIN, False)
            self.assertTrue(cleared.wait(waiting.seconds(20)))
        self.assertEqual(over, [True])
        self.assertEqual(self.hear(held), "w1")   # turned on again before the page asked: the talk goes on, and it hears

    def test_voice_control_turned_off_in_the_middle_of_a_pass_starts_nothing_of_the_model_again(self):
        web = self.web()
        self.make_out(web, 1)
        held, got = diveweb._warm["r"], []
        self.mark("hold")

        def ask():
            try:
                got.append(self.make_out(web, 1))
            except stream.Cancelled as e:
                got.append(e)
        with mock.patch.object(divemodel, "make_out", side_effect=AssertionError("the command was asked")):
            threading.Thread(target=ask, daemon=True).start()
            self.assertTrue(waiting.until(lambda: self.ran() == 2))
            web.off = True
            warm.stop_all()
            self.assertTrue(waiting.until(lambda: got))
            self.assertIsInstance(got[0], stream.Cancelled)
            with self.assertRaises(stream.Cancelled):   # the stream asks once more before the page has heard of it
                self.make_out(web, 1)
        self.assertEqual((len(self.lines("loads")), held._ears), (1, None))

    def test_a_server_that_was_killed_leaves_no_process(self):
        code = ("import sys, threading, time\nsys.path.insert(0, sys.argv[1])\nfrom modules.voice import warm\n"
                "w = warm.Warm(sys.argv[2], 'voice-control.json')\nw.hear(b'\\0\\x10' * 16000, threading.Event(), time.monotonic() + 60)\n"
                "print(w._ears._p.pid, flush=True)\ntime.sleep(600)\n")
        p = subprocess.Popen([sys.executable, "-c", code, REPO, self.state], stdout=subprocess.PIPE)
        self.addCleanup(p.stdout.close)
        pid = int(p.stdout.readline())
        self.assertTrue(platforms.current.alive(pid))
        p.kill()
        p.wait()
        self.assertTrue(waiting.until(lambda: not platforms.current.alive(pid)))

    # --- the lock
    def test_a_held_lock_is_waited_for(self):
        held = self.warm()
        self.hear(held)
        with self.lock():
            got = self.asleep(held)
            time.sleep(0.2)
            self.assertEqual((got, self.ran()), ([], 1))
        self.assertTrue(waiting.until(lambda: got))
        self.assertEqual(got, ["w1"])

    def test_a_cancel_while_the_lock_is_waited_for(self):
        held, cancel = self.warm(), threading.Event()
        self.hear(held)
        with self.lock():
            got = self.asleep(held, 2, cancel)
            time.sleep(0.2)
            cancel.set()
            self.assertTrue(waiting.until(lambda: got))
        self.assertEqual((self.hear(held), self.ran()), ("w1", 2))   # the one given up was never made out

    def test_a_dictation_gets_its_turn_between_the_passes_of_a_talk(self):
        held, over = self.warm(), threading.Event()
        self.hear(held)

        def talk():
            while not over.is_set():
                self.hear(held)
        self.mark("hold")
        talker = threading.Thread(target=talk, daemon=True)
        talker.start()
        self.assertTrue(waiting.until(lambda: self.ran() == 2))
        threading.Timer(0.3, self.mark, ("hold", False)).start()
        with self.lock(timeout=waiting.seconds(60)):   # as the command of a dictation waits
            seen = self.ran()
        over.set()
        talker.join(waiting.seconds(60))
        self.assertLess(seen, 12)   # a few passes at most, not the whole of the talk


if __name__ == "__main__":
    unittest.main()
