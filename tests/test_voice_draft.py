"""The draft of a recording (modules/voice/draft.py) by the built-in model (localdraft.py), with a stand-in engine: the
process, the lock it gives way on, a stop in the middle of a pass, a switch of the model, a crash, a slow machine.

The stand-in model says one word a second of sound ("w1 w2 …"). FAKE_DRAFT names a folder: each pass leaves a file `ran`
in it, and while the file `hold` is there a pass goes on until it is cancelled or the file is gone; `die` ends the
process in the middle of a pass."""
import tests  # noqa: F401 — ignore the machine's settings
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

import platforms
from modules.voice import draft, local, localdraft, stream, transcribe
from tests import waiting
from tests.fakes.exe import script
from tests.test_voice_local import lay_out, wav_of

ENGINE = '''
import os, threading, time
AT = os.environ.get("FAKE_DRAFT", "")
there = lambda name: bool(AT) and os.path.exists(os.path.join(AT, name))


class _Seg:
    def __init__(self, a, b):
        self.start_sample, self.end_sample = a, b


class _Vad:
    def run(self, x):
        return type("R", (), {"segments": [_Seg(0, len(x))] if any(x) else []})()


class _Session:
    def __init__(self):
        self.off = threading.Event()

    def cancel(self):
        self.off.set()

    def run(self, x, language=None):
        self.off.clear()
        if AT:
            with open(os.path.join(AT, "ran"), "a") as f:
                f.write("ran\\n")
        if there("die"):
            os._exit(9)
        while there("hold"):
            if self.off.wait(0.01):
                raise RuntimeError("aborted")
        return type("R", (), {"text": " ".join("w%d" % (i + 1) for i in range(round(len(x) / 16000)))})()


class Model:
    def __init__(self, path, backend="cpu"):
        assert os.path.isfile(path), path

    def vad_session(self):
        return _Vad()

    def session(self, n_threads=1):
        if AT:
            with open(os.path.join(AT, "loads"), "a") as f:
                f.write("%d\\n" % os.getpid())
        return _Session()
'''
SECOND = b"\x00\x10" * 16000


class Draft(unittest.TestCase):
    def setUp(self):
        self.state, self.at = tempfile.mkdtemp(prefix="voice-state-"), tempfile.mkdtemp(prefix="voice-draft-")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.addCleanup(platforms.current.rmtree, self.at)
        self.lay()
        env = mock.patch.dict(os.environ, FAKE_DRAFT=self.at)
        env.start()
        self.addCleanup(env.stop)

    def lay(self, **kw):
        lay_out(self.state, **kw)
        py = os.path.join(local.runtime(self.state), "voice", "0.4.1", "py", "transcribe_cpp", "__init__.py")
        with open(py, "w", encoding="utf-8") as f:
            f.write(ENGINE)

    def mark(self, name, there=True):
        path = os.path.join(self.at, name)
        if there:
            open(path, "w").close()
        else:
            os.remove(path)

    def lines(self, name):
        try:
            with open(os.path.join(self.at, name), encoding="utf-8") as f:
                return f.read().split()
        except OSError:
            return []

    def ran(self):
        return len(self.lines("ran"))

    def ears(self):
        ears = localdraft.Ears(self.state)
        self.addCleanup(ears.stop)
        return ears

    def hear(self, ears, seconds=1, cancel=None, within=60):
        return ears.hear(SECOND * seconds, cancel or threading.Event(), time.monotonic() + within)

    def lock(self, timeout=None):
        return platforms.current.exclusive(os.path.join(local.runtime(self.state), local.LOCK), timeout=timeout)

    def asleep(self, ears, seconds=1):
        """A request in a thread of its own; → what came of it, once it has."""
        got = []

        def ask():
            try:
                got.append(self.hear(ears, seconds))
            except Exception as e:  # noqa: BLE001
                got.append(e)
        threading.Thread(target=ask, daemon=True).start()
        return got

    # --- the ears
    def test_the_sound_becomes_text_and_the_model_stays_loaded(self):
        ears = self.ears()
        self.assertEqual(self.hear(ears, 2), "w1 w2")
        self.assertEqual(self.hear(ears, 3), "w1 w2 w3")
        self.assertEqual(ears.hear(bytes(32000), threading.Event(), time.monotonic() + 60), "")   # silence: no pass
        self.assertEqual((self.ran(), ears.off), (2, ""))

    def test_its_process_goes_before_the_other_work_and_so_does_the_exact_recognition(self):
        with mock.patch.object(platforms.current, "go_first", side_effect=RuntimeError("no such call")) as first:   # a refusal is nothing to them
            ears = self.ears()
            self.assertEqual(self.hear(ears), "w1")
            first.assert_called_once_with(ears._p.pid)
            ears.stop()
            self.assertEqual(self.exact(first=True), "w1 w2")
            self.assertTrue(waiting.until(lambda: first.call_count == 2))
            self.assertEqual(self.exact(), "w1 w2")   # a plugin's recordings: nobody waits for them
            transcribe._run([sys.executable, "-c", "1"], 60, None, None)   # ffmpeg, a command of the owner's: as they were
            self.assertEqual(first.call_count, 2)

    def test_a_held_lock_skips_the_pass_and_is_not_waited_for(self):
        ears = self.ears()
        self.hear(ears)
        with self.lock():
            with self.assertRaises(stream.TooMany):   # it came back while the lock is still held
                self.hear(ears)
        self.assertEqual((self.hear(ears), self.ran()), ("w1", 2))
        asked = []
        with mock.patch.object(platforms.current, "exclusive", lambda path, timeout=None: asked.append(timeout) or self.fail()):
            localdraft.Process(self.state, None, None).one(None, b"")
        self.assertEqual(asked, [0])

    def test_a_lock_held_from_the_start_only_delays_the_model(self):
        with self.lock():
            ears = self.ears()
            with self.assertRaises(stream.TooMany):
                self.hear(ears)
        self.assertEqual(self.hear(ears), "w1")

    def test_another_recognizer_gets_the_lock_between_slow_passes(self):
        ears = self.ears()
        self.hear(ears)
        real, ears._took = ears._took, lambda got: real({**got, "took": 1.0 if "text" in got else 0.0})
        over, seen, tries = threading.Event(), [], []

        def talk():   # the draft asks again and again, as it does while a person speaks
            while not over.is_set():
                try:
                    self.hear(ears)
                except stream.TooMany:
                    pass
        self.mark("hold")
        talker = threading.Thread(target=talk, daemon=True)
        talker.start()
        self.assertTrue(waiting.until(lambda: self.ran() >= 2), "the pass did not begin")

        def other():   # as the exact recognition waits: a look at the lock every 50 ms
            while not seen:
                try:
                    with self.lock(timeout=0):
                        seen.append(self.ran())
                except TimeoutError:
                    tries.append(1)
                    time.sleep(0.05)
        waits = threading.Thread(target=other, daemon=True)
        waits.start()
        self.assertTrue(waiting.until(lambda: tries))   # it has found the lock held
        self.mark("hold", False)
        waits.join(waiting.seconds(60))
        over.set()
        talker.join(waiting.seconds(60))
        self.assertEqual(seen, [2])   # the pass it came in the middle of, and no other

    def test_a_cancelled_pass_ends_and_the_next_one_is_heard(self):
        ears, cancel = self.ears(), threading.Event()
        self.mark("hold")
        threading.Thread(target=lambda: waiting.until(self.ran) and cancel.set(), daemon=True).start()
        with self.assertRaises(stream.Cancelled):
            self.hear(ears, cancel=cancel)
        self.mark("hold", False)
        self.assertEqual(self.hear(ears), "w1")

    def test_a_pass_past_its_time_ends(self):
        ears = self.ears()
        self.hear(ears)
        self.mark("hold")
        with self.assertRaises(stream.Cancelled):
            self.hear(ears, within=0.2)
        self.assertEqual(ears.off, "")

    def test_a_stop_in_the_middle_of_a_pass_frees_the_lock_and_the_exact_text_comes(self):
        ears = self.ears()
        self.mark("hold")
        got = self.asleep(ears)
        self.assertTrue(waiting.until(self.ran), "the pass did not begin")
        ears.stop()
        self.assertTrue(waiting.until(lambda: ears._p.stdin.closed and ears._p.stdout.closed), "a pipe a recording is left open")
        self.assertIsNotNone(ears._p.returncode)   # it is over when the stop returns, not some time later
        with self.lock(timeout=waiting.seconds(20)):   # (Windows frees a dead process's lock a moment later)
            pass
        self.assertTrue(waiting.until(lambda: got))
        self.assertIsInstance(got[0], Exception)
        self.mark("hold", False)
        self.assertEqual(self.exact(), "w1 w2")

    def test_the_exact_recognition_ends_with_whoever_asked_for_it(self):
        self.mark("hold")
        wav = wav_of(os.path.join(self.at, "a.wav"), [1000] * 32000)
        code = "import subprocess, sys, time\nprint(subprocess.Popen(sys.argv[1:], stdout=subprocess.DEVNULL).pid, flush=True)\ntime.sleep(600)\n"
        p = subprocess.Popen([sys.executable, "-c", code, *(a.replace("{wav}", wav) for a in transcribe.local_argv(self.state))], stdout=subprocess.PIPE)
        self.addCleanup(p.stdout.close)
        pid = int(p.stdout.readline())
        self.assertTrue(waiting.until(self.ran))
        p.kill()
        p.wait()
        if os.name == "nt":   # there the hub's end takes its processes with it by their job
            self.mark("hold", False)
        self.assertTrue(waiting.until(lambda: not platforms.current.alive(pid)))

    def exact(self, **kw):
        wav = wav_of(os.path.join(self.at, "a.wav"), [1000] * 32000)
        return transcribe._recognize(transcribe.local_argv(self.state), wav, "local", None, None, **kw)

    def test_a_switch_of_the_model_ends_the_draft(self):
        ears = self.ears()
        self.hear(ears)
        self.lay(model="parakeet-ultra", file="p.gguf")
        with self.assertRaises(RuntimeError):
            self.hear(ears)
        self.assertEqual((ears.off, self.ran()), ("changed", 1))
        self.assertEqual(self.exact(), "w1 w2")

    def test_a_crash_of_the_process_is_the_end_of_the_draft_alone(self):
        ears = self.ears()
        self.mark("die")
        with self.assertRaises(RuntimeError):
            self.hear(ears)
        self.assertEqual(ears.off, "died")
        with self.assertRaises(RuntimeError):
            self.hear(ears)
        self.mark("die", False)
        self.assertEqual(self.exact(), "w1 w2")

    def test_a_model_that_does_not_load_ends_it(self):
        os.remove(os.path.join(local.runtime(self.state), "voice", "0.4.1", "py", "transcribe_cpp", "__init__.py"))
        ears = self.ears()
        self.assertTrue(waiting.until(lambda: ears.off))
        self.assertEqual(ears.off, "changed")

    def test_a_slow_machine_ends_it_after_three_passes(self):
        ears = self.ears()
        for took, off in ((9.0, ""), (0.1, ""), (0.1, ""), (3.0, ""), (3.0, "slow")):   # one slow pass is not a slow machine
            ears._took({"text": "", "took": took})
            self.assertEqual(ears.off, off)
        self.assertIsNotNone(ears._p.returncode)

    def test_a_cancelled_pass_counts_as_slow_only_when_it_was(self):
        ears = self.ears()
        for took in (0.1, 0.2, 0.3, 3.0, 3.0, 3.0):
            self.assertEqual(ears.off, "")
            ears._took({"none": "cancelled", "took": took})
        self.assertEqual((ears.off, ears.passes), ("slow", [3.0] * 3))

    # --- the recording
    def begin(self):
        d = draft.opener({}, self.state)()
        self.addCleanup(d.stop)
        return d

    def say(self, d, seconds):
        for _ in range(seconds):
            d.feed(SECOND, 0)

    def test_the_words_come_while_the_voice_goes_on_and_stay_after_the_stop(self):
        d = self.begin()
        self.say(d, 2)
        # a word is shown when two passes have given it (draft.Steady): the last one waits for the sound after it
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or d.text().startswith("w1 w2")), d.text())
        seen = d.text()
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or len(d.text()) > len(seen)), d.text())
        self.assertTrue(d.text().startswith(seen))
        self.assertTrue(d.stop().startswith(seen))
        self.assertEqual(d.off(), "stopped")

    def test_a_draft_that_died_keeps_its_words_and_takes_the_sound_quietly(self):
        d = self.begin()
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or d.text()))
        seen = d.text()
        self.mark("die")
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or d.off()))
        self.say(d, 2)
        self.assertEqual(d.off(), "died")
        self.assertTrue(d.stop().startswith(seen))

    def test_a_thought_that_was_not_made_out_keeps_the_words_seen(self):
        d = self.begin()
        for event in ({"k": "words", "text": "one two"}, {"k": "said", "text": "", "joined": True}, {"k": "said", "text": "One two."},
                      {"k": "words", "text": "three four"}, {"k": "words", "text": "three four five"}, {"k": "missed", "text": "three"}, {"k": "said", "text": "", "unsure": True}):
            d._told(event)
        self.assertEqual(d.text(), "One two. three four")

    def test_a_script_written_without_spaces_grows_by_its_characters(self):
        # one sentence was one word: nothing was seen until two passes gave the same, and nothing was put to it after that
        said = "".join(map(chr, (0x4eca, 0x65e5, 0x306f, 0x6674, 0x308c, 0x3066, 0x3044, 0x307e, 0x3059)))
        seen = draft.Steady()
        shown = []
        for n in (4, 6, 8):
            seen.words(said[:n])
            shown.append(seen.text())
        self.assertEqual(shown, ["", said[:5], said[:7]])
        seen.end(said + chr(0x3002))
        self.assertEqual(seen.text(), said + chr(0x3002))
        seen.words("Maps are ready")
        seen.words("Maps are ready now")
        self.assertEqual(seen.text(), said + chr(0x3002) + "Maps are ready")
        # a name or a number after a comma has no space there that the recognition did not give; words of two passes have theirs
        for text in (said[:3] + chr(0x3001) + "API" + said[3:], said[:3] + chr(0x3001) + "100" + said[3], "One, two and 3."):
            seen = draft.Steady()
            seen.end(text)
            self.assertEqual(seen.text(), text)
        seen.end("Four.")
        self.assertEqual(seen.text(), "One, two and 3. Four.")

    def test_a_page_that_went_without_a_word_ends_the_process(self):
        d = self.begin()
        d._fed -= draft.SILENT + 1
        self.assertTrue(waiting.until(d.off))
        self.assertTrue(waiting.until(lambda: d._ears._p.returncode is not None))   # (off is said a moment before the process is over)

    # --- who gives a draft
    def test_only_the_recognizer_of_the_exact_text_gives_a_draft(self):
        self.assertTrue(draft.opener({}, self.state))
        asr = script(os.path.join(self.at, "asr"), "print()\n")
        self.assertIsNone(draft.opener({"voice": {"cmd": f"{asr} {{wav}}"}}, self.state))
        with mock.patch.object(transcribe, "cloud_argv", lambda state=None: ["cloud"]):
            self.assertIsNone(draft.opener({}, self.state))
        self.lay(model="whisper-small")
        self.assertIsNone(draft.opener({}, self.state))
        os.remove(os.path.join(local.runtime(self.state), local.RECORD))
        self.assertIsNone(draft.opener({}, self.state))

    def test_another_recognizer_is_one_row(self):
        class Ears:
            off = ""

            def hear(self, pcm, cancel, until):
                return "from afar"

            def stop(self):
                self.off = "stopped"
        with mock.patch.object(transcribe, "cloud_argv", lambda state=None: ["cloud"]), \
                mock.patch.dict(draft.SOURCES, cloud=lambda cfg, state: Ears):
            d = draft.opener({}, self.state)()
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or d.text().startswith("from afar")))
        d.stop()


if __name__ == "__main__":
    unittest.main()
