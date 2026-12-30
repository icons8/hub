"""One choice for the dictation and for voice control («Settings → Modules → Voice»): a press takes effect with the next
request of a talk that goes on, and where ChatGPT is chosen (modules/voice/cloudears.py) its refusal and its silence leave
the very same sound to the model on this machine. The model here is the stand-in engine of tests/test_voice_warm.py; the
service - a made-up module in the slot's place, so the open tree runs this too."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import sys
import threading
import time
import types
import unittest
from unittest import mock

from core import cutout
from modules.voice import clouddraft, cloudears, control, install, local, stream
from modules.web import divemodel, diveweb, voiceweb
from tests import test_voice_warm as tvw
from tests import waiting
from tests.fakes.exe import script
from tests.test_voiceweb import Steps


class Service(types.ModuleType):
    """modules/voice/chatgpt.py as the core calls it: `says` - the text, or what it raises; `asked` - the sounds that came."""

    def __init__(self):
        super().__init__("modules.voice.chatgpt")
        self.says, self.asked, self.act, self.on, self.noted, self.hold = "from the cloud", [], None, False, [], None

    def recognize(self, state, audio, lang=None):
        self.asked.append((audio[:4], lang))
        if self.hold:
            self.hold.wait(20)
        if isinstance(self.says, Exception):
            raise self.says
        return self.says

    def row(self, lang, state, fallback=None):
        return {"id": "chatgpt", "act": self.act, "cloud": True}

    def summary(self, state, fallback=None):
        return {}

    def chosen(self, state):
        return self.on

    def choose(self, state):
        self.on = True

    def note_failure(self, state, why, by=None):
        self.noted.append((why, by))

    def refuse(self, code):
        self.says = RuntimeError(code)
        self.says.code = code


class Choice(tvw.Warm):
    """One talk of the page's server, its sound made out the real way."""

    def setUp(self):
        super().setUp()
        self.service = Service()
        import modules.voice
        real = cutout.present
        for p in (mock.patch.dict(sys.modules, {"modules.voice.chatgpt": self.service}), mock.patch.object(modules.voice, "chatgpt", self.service, create=True),
                  mock.patch.object(cutout, "present", lambda name, repo=None: name == "voice_cloud" or real(name, repo)),
                  mock.patch.object(install, "drop_cloud", lambda state: setattr(self.service, "on", False))):
            p.start()
            self.addCleanup(p.stop)
        self.told = []

    def lay(self, **kw):
        super().lay(**{"name": "Parakeet Ultra", **kw})

    def talk(self, **cfg):
        web = self.web(**cfg)
        web.lang_now, web.t, web.steps = lambda: "en", lambda key, **kw: key, Steps()
        web.setup = lambda: web.steps
        self.ears = cloudears.Ears(self.state, web.config, "en", self.told.append)
        for p in (mock.patch.dict(diveweb._cloud, r=self.ears), mock.patch.dict(diveweb._by)):
            p.start()
            self.addCleanup(p.stop)
        return web

    def choose(self, web, model):
        code, out = voiceweb.act(web, {"on": True, "model": model})
        self.assertEqual((code, web.steps.ran), (200, []), out)   # at once: no step, nothing downloaded or checked
        self.assertEqual(out["model"], model)

    def process(self):
        return diveweb._warm["r"]._ears

    def by(self):
        return diveweb._by["r"][0]

    def test_a_press_takes_effect_with_the_next_request_of_a_talk_that_goes_on(self):
        web = self.talk()
        self.assertEqual((self.make_out(web, 1), self.by(), self.service.asked), ("w1", "Parakeet Ultra", []))
        first = self.process()
        self.choose(web, "chatgpt")
        self.assertEqual((self.make_out(web, 1), self.by(), self.service.asked), ("from the cloud", "ChatGPT", [(b"RIFF", "en")]))
        self.assertIsNone(self.process())   # the model is not kept in memory for nothing
        self.assertIsNotNone(first._p.returncode)
        self.choose(web, control.MODEL)
        self.assertIsNotNone(self.process())   # it loads at the press, not at the next words
        self.assertEqual((self.make_out(web, 1), self.by(), len(self.service.asked)), ("w1", "Parakeet Ultra", 1))
        self.assertEqual(self.told, [])

    def test_another_model_of_the_voice_hears_the_talk_too_and_is_held(self):
        web = self.talk()
        self.make_out(web, 1)
        self.lay(model="whisper-small", name="Whisper Small", file="q.gguf")   # the setup step has changed it
        self.assertEqual(self.make_out(web, 1), "w1")   # (this one by the command: the process has seen that its model is another)
        self.assertEqual((self.make_out(web, 2), self.by()), ("w1 w2", "Whisper Small"))
        self.assertIsNotNone(self.process())

    def test_a_talk_that_begins_with_chatgpt_loads_no_model_and_needs_none(self):
        self.service.on = True
        web = self.talk()
        self.assertIsNone(self.process())
        os.remove(os.path.join(local.runtime(self.state), local.RECORD))
        self.assertTrue(divemodel.hears(web))
        self.assertEqual(self.make_out(web, 1), "from the cloud")
        self.service.act = "login"   # the sign-in is gone, and there is no model: the plate offers the download, as ever
        self.assertFalse(divemodel.hears(web))

    def test_a_command_of_the_persons_own_hears_the_talk_and_holds_nothing(self):
        cmd = script(os.path.join(self.at, "own"), "print('{\"text\": \"by the command\"}')\n")
        web = self.talk(cmd=f"{cmd} {{wav}}")
        self.service.on = True
        self.assertEqual((self.make_out(web, 1), self.by(), self.service.asked, self.process()), ("by the command", "the voice command", [], None))

    def test_a_refusal_leaves_the_same_sound_to_the_model_here_and_is_told_once(self):
        self.service.on = True
        web = self.talk()
        self.service.refuse("cloud_limit")
        self.assertEqual([self.make_out(web, 2), self.make_out(web, 1)], ["w1 w2", "w1"])
        self.assertEqual((len(self.service.asked), self.by()), (1, "Parakeet Ultra in place of ChatGPT"))   # not asked again for a while
        self.assertEqual(self.told, [{"k": "ears", "why": "cloud_limit", "name": "Parakeet Ultra"}])
        self.assertEqual(self.service.noted, [("cloud_limit", "Parakeet Ultra")])   # the row of Settings says it, as of a dictation
        self.ears._again = 0.0   # a minute later: still no limit, and nothing more to tell of it
        self.assertEqual((self.make_out(web, 1), len(self.told)), ("w1", 1))
        self.service.says, self.ears._again = "back", 0.0
        self.assertEqual((self.make_out(web, 1), self.process()), ("back", None))

    def test_a_silence_is_a_refusal_and_its_late_answer_goes_nowhere(self):
        self.service.on = True
        web = self.talk()
        self.service.hold = threading.Event()
        self.addCleanup(self.service.hold.set)
        with mock.patch.object(cloudears, "PATIENCE", 0.2):
            self.assertEqual(self.make_out(web, 1), "w1")
        self.assertEqual([e["why"] for e in self.told], ["cloud_failed"])
        self.service.hold.set()
        self.assertEqual(self.make_out(web, 2), "w1 w2")

    def test_the_press_asks_again_at_once_after_a_refusal(self):
        self.service.on = True
        web = self.talk()
        self.service.refuse("cloud_failed")
        self.make_out(web, 1)
        self.service.says = "again"
        with mock.patch.object(clouddraft, "_again", float("inf")):
            self.choose(web, "chatgpt")
            self.assertEqual(clouddraft._again, 0.0)   # nor does the next dictation wait
        self.assertEqual(self.make_out(web, 1), "again")

    def test_with_no_model_here_every_request_asks_it(self):
        self.service.on = True
        os.remove(os.path.join(local.runtime(self.state), local.RECORD))
        web = self.talk()
        self.service.refuse("cloud_failed")
        with self.assertRaises(Exception):
            self.make_out(web, 1)
        self.assertEqual(self.told, [{"k": "ears", "why": "cloud_failed", "name": ""}])
        self.service.says = "heard"
        self.assertEqual(self.make_out(web, 1), "heard")

    def test_a_cancel_does_not_wait_for_the_network(self):
        self.service.on = True
        web, cancel, got = self.talk(), threading.Event(), []
        self.service.hold = threading.Event()
        self.addCleanup(self.service.hold.set)

        def ask():
            try:
                got.append(diveweb._make_out(web, "r", tvw.SECOND, cancel, time.monotonic() + 60))
            except Exception as e:  # noqa: BLE001
                got.append(e)
        threading.Thread(target=ask, daemon=True).start()
        self.assertTrue(waiting.until(lambda: self.service.asked))
        cancel.set()
        self.assertTrue(waiting.until(lambda: got))
        self.assertIsInstance(got[0], stream.Cancelled)
        self.assertEqual((self.told, self.process()), ([], None))   # no refusal, and nobody else was asked

    def test_with_no_model_here_a_limit_slows_the_requests_down(self):
        self.service.on = True
        os.remove(os.path.join(local.runtime(self.state), local.RECORD))
        web = self.talk()
        self.service.refuse("cloud_limit")
        with self.assertRaises(stream.TooMany):
            self.make_out(web, 1)

    def test_a_model_chosen_while_chatgpt_is_being_asked_goes_on_loading(self):
        self.service.on = True
        web, got = self.talk(), []
        self.service.hold = threading.Event()
        self.addCleanup(self.service.hold.set)
        threading.Thread(target=lambda: got.append(self.make_out(web, 1)), daemon=True).start()
        self.assertTrue(waiting.until(lambda: self.service.asked))
        self.choose(web, control.MODEL)
        loading = self.process()
        self.service.hold.set()
        self.assertTrue(waiting.until(lambda: got))
        self.assertEqual((got, self.process() is loading, loading.off), (["from the cloud"], True, ""))

    def test_a_lost_sign_in_loads_the_model_that_stands_in_at_the_start(self):
        self.service.on, self.service.act = True, "login"
        self.talk()
        self.assertIsNotNone(self.process())

    def test_another_one_that_hears_is_asked_anew_whether_it_writes_the_lead(self):
        web, flow = self.talk(), mock.Mock()
        with mock.patch.dict(diveweb._streams, r=flow):
            self.make_out(web, 1)
            self.make_out(web, 1)
            self.assertEqual(flow.relead.call_count, 0)
            self.choose(web, "chatgpt")
            self.make_out(web, 1)
            self.assertEqual(flow.relead.call_count, 1)

    def test_a_model_told_another_language_is_told_anew_by_the_step(self):
        self.lay(model="whisper-small", name="Whisper Small", file="q.gguf", language="de")
        self.service.on = True
        web = self.talk()
        voiceweb.act(web, {"on": True, "model": "whisper-small"})
        self.assertEqual((web.steps.ran, self.service.on), ([("voice", "whisper-small")], True))

    def test_what_the_plate_brings_is_for_the_chosen_model_where_only_ffmpeg_is_missing(self):
        web = self.talk()
        self.lay(model="whisper-small", name="Whisper Small", file="q.gguf")
        self.addCleanup(divemodel._asked.pop, self.state, None)
        with mock.patch.object(install, "has_ffmpeg", lambda cfg: False):
            divemodel.act(web, {"get": True})
        self.assertEqual(web.steps.ran, [("voice", "whisper-small")])

    def test_a_choice_that_is_not_in_place_goes_by_the_step(self):
        web = self.talk()
        self.service.act = "login"   # no sign-in: the step says why it cannot be chosen
        voiceweb.act(web, {"on": True, "model": "chatgpt"})
        self.assertEqual((web.steps.ran, self.service.on), ([("voice", "chatgpt")], False))
        self.service.act = None
        os.remove(os.path.join(local.runtime(self.state), local.RECORD))   # nothing to stand in for it: it is checked first
        voiceweb.act(web, {"on": True, "model": "chatgpt"})
        self.assertEqual((len(web.steps.ran), self.service.on), (2, False))

    def test_a_hub_with_a_model_of_voice_control_alone_goes_on_hearing(self):
        rt = local.runtime(self.state)
        os.replace(os.path.join(rt, local.RECORD), os.path.join(rt, control.RECORD))   # as the release of a day before left it
        web = self.talk()
        self.assertTrue(divemodel.hears(web))
        self.assertEqual((self.make_out(web, 1), self.by()), ("w1", "Parakeet Ultra"))
        self.lay(model="whisper-small", name="Whisper Small", file="q.gguf")   # a model of the voice is chosen: it is the one
        self.assertEqual((control.named(self.state), self.make_out(web, 1), self.make_out(web, 1), self.by()), (local.RECORD, "w1", "w1", "Whisper Small"))

    def test_the_rows_say_which_models_voice_control_was_not_tried_with(self):
        web = self.talk()
        with mock.patch.object(control, "on", lambda cfg: True), mock.patch.object(diveweb, "carried", lambda slot: True):
            out = voiceweb.act(web)[1]
        self.assertEqual((out["control"], [m["id"] for m in out["models"] if m["tried"]]), (True, ["parakeet-ultra", "chatgpt"]))
        self.assertGreater(len(out["models"]), 2)

    def test_the_model_that_answers_is_told_what_made_the_phrase_out(self):
        got = []

        class Head:
            def ask(self, no, text, ctx, **more):
                got.append(more)
                return True
        with mock.patch.dict(diveweb._talks, r=Head()):
            self.assertEqual(diveweb._ask("r", {"no": 1, "text": "who hears me"})[0], 200)
            for name in ("Alpha", "ChatGPT"):
                diveweb._by["r"] = [name, ""]
                diveweb._told("r", {"k": "said", "text": "who hears me"})
                diveweb._ask("r", {"no": 2, "text": "who hears me"})
        self.assertEqual(got, [{}, {"by": "Alpha"}, {"by": "ChatGPT"}])

    def test_the_log_says_what_a_phrase_was_made_out_by(self):
        web = self.talk()
        row = {"k": "phrase", "n": 1, "len": 4, "wait": 900, "ms": 100, "how": "done"}
        self.assertNotIn("heard by", diveweb.line(row))
        for model, name in ((control.MODEL, "Parakeet Ultra"), ("chatgpt", "ChatGPT")):
            self.choose(web, model)
            self.make_out(web, 1)
            diveweb._told("r", {"k": "said", "text": "logs"})
            self.assertTrue(diveweb.line(row).endswith(f", heard by {name}"), diveweb.line(row))


def load_tests(loader, standard, pattern):
    """The class of tests/test_voice_warm.py is here for its talk alone: its own tests run in its file."""
    return unittest.TestSuite(Choice(n) for n in loader.getTestCaseNames(Choice) if n in Choice.__dict__)


if __name__ == "__main__":
    unittest.main()
