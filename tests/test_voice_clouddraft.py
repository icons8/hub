"""The words of a dictation while the person speaks where ChatGPT is chosen for the hub's voice (modules/voice/clouddraft.py):
the service is asked for them as the recording goes, a long one not whole each time, and the model on this machine goes on
where it refuses. The service is the made-up one of tests/test_voice_cloudears.py, the model - the stand-in engine of
tests/test_voice_draft.py."""
import tests  # noqa: F401 — keep the machine's settings out
import io
import os
import sys
import threading
import unittest
import wave
from unittest import mock

from core import cutout
from modules.voice import clouddraft, cloudears, draft, install, local, stream, transcribe
from modules.web import draftweb
from tests import test_voice_cloudears as C
from tests import test_voice_draft as V
from tests import waiting

TEMPO = clouddraft.Ears.tempo


class Service(C.Service):
    """It says a word a second of the sound, unless told otherwise; `seconds` - how much of it each request brought."""

    def __init__(self):
        super().__init__()
        self.says, self.on, self.seconds, self.answered = None, True, [], 0

    def recognize(self, state, audio, lang=None):
        with wave.open(io.BytesIO(audio)) as w:
            s = w.getnframes() / w.getframerate()
        self.seconds.append(s)
        got = super().recognize(state, audio, lang)
        self.answered += 1
        return got if got is not None else " ".join(f"c{i + 1}" for i in range(round(s)))


def in_place(test, service):
    """The service stands where the core looks for it, in the open tree too."""
    import modules.voice
    real = cutout.present
    for p in (mock.patch.dict(sys.modules, {"modules.voice.chatgpt": service}), mock.patch.object(modules.voice, "chatgpt", service, create=True),
              mock.patch.object(cutout, "present", lambda name, repo=None: name == "voice_cloud" or real(name, repo)),
              mock.patch.object(clouddraft, "_again", 0.0)):
        p.start()
        test.addCleanup(p.stop)


class Cloud(V.Draft):
    def setUp(self):
        super().setUp()
        self.service = Service()
        in_place(self, self.service)
        quick = mock.patch.object(clouddraft.Ears, "tempo", {})   # the sound of a test comes a hundred times faster than speech
        quick.start()
        self.addCleanup(quick.stop)

    def no_model(self):
        os.remove(os.path.join(local.runtime(self.state), local.RECORD))

    def words(self, d, start="", n=60):
        """The recording goes on until there are words that begin so."""
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or d.text().startswith(start) and d.text()), (d.text(), d.off()))
        return d.text()

    def test_the_words_come_from_the_service_and_no_model_is_loaded(self):
        for there in (True, False):   # with a model on this machine, and without
            if not there:
                self.no_model()
            d = self.begin()
            self.words(d, "c1 c2")
            self.assertIn(", ChatGPT", d.passes())
            self.assertEqual((d.stop()[:5], d.off(), self.lines("loads")), ("c1 c2", "stopped", []))
        self.assertEqual(self.service.noted, [])

    def test_a_long_recording_is_not_sent_whole_each_time(self):
        d, said = self.begin(), 0
        while said < 60:   # each second of it is made out before the next is said
            self.say(d, 1)
            said, n = said + 1, len(self.service.seconds)
            if said > 1:
                self.assertTrue(waiting.until(lambda: len(self.service.seconds) > n or d._stream._got and d._stream._got[0] >= d._stream._loud))
        self.assertLess(max(self.service.seconds), draft.TEMPO["longest"] + 2)
        self.assertGreater(len(self.service.seconds), 40)

    def test_a_longer_part_is_asked_for_more_seldom(self):
        with mock.patch.object(clouddraft.Ears, "tempo", TEMPO), mock.patch.object(draft.stream, "Stream") as made:
            draft.opener({}, self.state)()
        self.assertEqual(made.call_args.kwargs["tempo"], {**draft.TEMPO, "pace": 0.15})   # the rest as with a model here

    def test_a_refusal_leaves_the_words_to_the_model_here_and_nobody_is_told(self):
        self.service.refuse("cloud_limit")
        d = self.begin()
        self.words(d, "w1 w2")
        self.assertEqual((len(self.service.asked), d.off(), self.service.noted), (1, "", []))
        self.assertIn("then the model here", d.passes())
        d.stop()
        d = self.begin()   # the next recording does not wait for the same refusal
        self.words(d, "w1 w2")
        self.assertEqual(len(self.service.asked), 1)
        d.stop()
        self.service.says, clouddraft._again = None, 0.0   # a minute later
        self.words(self.begin(), "c1 c2")

    def test_a_silence_is_a_refusal(self):
        self.service.hold = threading.Event()
        self.addCleanup(self.service.hold.set)
        with mock.patch.multiple(cloudears, PATIENCE=0.2, SOUND=1000):
            self.words(self.begin(), "w1 w2")

    def test_a_refusal_with_no_model_here_ends_the_words(self):
        self.no_model()
        self.service.refuse("cloud_login")
        d = self.begin()
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or d.off()))
        self.assertEqual((d.off(), d.text(), len(self.service.asked)), ("cloud_login", "", 1))

    def test_one_failure_with_no_model_here_is_not_the_end_and_three_are(self):
        self.no_model()
        ears = clouddraft.source({}, self.state)()
        self.service.refuse("cloud_failed")
        for off in ("", "", "cloud_failed"):
            with self.assertRaises(stream.TooMany):   # (another failure is asked anew at once, by the same sound)
                self.hear(ears)
            self.assertEqual(ears.off, off)
        with self.assertRaises(RuntimeError):
            self.hear(ears)
        self.assertEqual(len(self.service.asked), 3)   # it is over: nothing more goes out
        ears = clouddraft.source({}, self.state)()
        for says in (RuntimeError("x"), RuntimeError("x"), None, RuntimeError("x"), RuntimeError("x")):
            self.service.says = says
            try:
                self.assertEqual(self.hear(ears), "c1")
            except stream.TooMany:
                self.assertIsNotNone(says)
        self.assertEqual(ears.off, "")

    def test_no_more_sound_goes_to_the_service_once_another_model_is_chosen(self):
        d = self.begin()
        self.words(d, "c1")
        self.service.on, n = False, len(self.service.asked)
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or self.lines("loads")))
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or self.ran() > 1))
        self.assertLessEqual(len(self.service.asked), n + 1)   # (one that was on its way)
        d.stop()
        self.service.on = True
        self.no_model()
        ears = clouddraft.source({}, self.state)()
        self.service.on = False
        with self.assertRaises(RuntimeError):
            self.hear(ears)
        self.assertEqual(ears.off, "changed")

    def test_no_sound_goes_out_once_the_voice_is_turned_off(self):
        d = self.begin()
        self.words(d, "c1")
        install.mark_off(self.state, keep=True)
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or d.off()))
        n = len(self.service.asked)
        with self.assertRaises(RuntimeError):
            self.hear(d._ears)
        self.assertEqual((d.off(), len(self.service.asked), self.lines("loads")), ("off", n, []))

    def test_a_stop_waits_for_nothing_and_opens_nothing_after_it(self):
        self.service.hold = threading.Event()
        self.addCleanup(self.service.hold.set)
        d = self.begin()
        self.assertTrue(waiting.until(lambda: self.say(d, 1) or self.service.asked))
        self.assertEqual((d.stop(), self.service.answered), ("", 0))   # over, and its request is on its way still
        with self.assertRaises(RuntimeError):
            d._ears._stand_in()
        self.assertEqual(self.lines("loads"), [])

    def test_a_command_of_the_persons_own_gives_none(self):
        self.assertIsNone(draft.opener({"voice": {"cmd": "own {wav}"}}, self.state))
        self.assertEqual(self.service.asked, [])

    def test_the_setting_is_there_with_chatgpt_alone(self):
        self.no_model()
        web = mock.Mock(state_dir=self.state)
        self.assertEqual(draftweb.field(web, {"voice": {"live": True}}, transcribe.enabled({}, state=self.state)), {"voice_draft": True})
        install.mark_off(self.state, keep=True)
        self.assertIsNone(draft.opener({}, self.state))


def load_tests(loader, standard, pattern):
    """The class of tests/test_voice_draft.py is here for its engine alone: its own tests run in its file."""
    return unittest.TestSuite(Cloud(n) for n in loader.getTestCaseNames(Cloud) if n in Cloud.__dict__)


if __name__ == "__main__":
    unittest.main()
