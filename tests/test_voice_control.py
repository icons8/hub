"""The model voice control hears with (modules/voice/control.py; the owner's word, 2026-12-29: one model on every hub,
whatever the dictation hears with): a record of its own next to the dictation's, the files in the same folders. The
download is the one of «Settings → Modules → Voice» (tests/test_voice_local.Install: the same made-up pins and the fake
engine); here - how the two models live side by side."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import tempfile
import unittest
from unittest import mock

import platforms
from modules.setup import job
from modules.voice import control, install, local
from modules.voice import transcribe as voice
from tests import test_voice_local as tvl
from tests.fakes.exe import script

GIGAAM, PARAKEET = "gigaam-v3-e2e-rnnt", control.MODEL


class Rule(unittest.TestCase):
    def test_it_is_on_when_its_plugin_is(self):
        self.assertEqual([control.on(cfg) for cfg in ({}, {"extensions": {"dive": {}}}, {"extensions": {"dive": {"enabled": True}}},
                                                       {"extensions": {"dive": {"enabled": True, "disabled": True}}}, {"extensions": {"dive": "yes"}}, None)],
                         [False, False, True, False, False, False])

    def test_it_knows_seven_of_the_hubs_languages(self):
        self.assertEqual([lang for lang in ("ru", "en", "uk", "de", "fr", "es", "pt-BR", "tr", "ar", "hi", "ja", "ko", "zh-CN") if control.knows(lang)],
                         ["ru", "en", "uk", "de", "fr", "es", "pt-BR"])


class Control(unittest.TestCase):
    def setUp(self):
        tvl.Install.setUp(self)   # the pins of two models, an engine and a detector; what was downloaded - self.fetched
        self.on = True   # voice control is turned on in the hub's settings
        p = mock.patch.object(control, "on", lambda cfg: self.on)
        p.start()
        self.addCleanup(p.stop)

    def models(self):
        return sorted(os.listdir(os.path.join(local.runtime(self.state), "voice-models")))

    def own(self, **kw):
        return install.install(self.state, "ru", model=PARAKEET, record=control.RECORD, **kw)

    def test_its_model_comes_by_a_record_of_its_own_and_the_dictation_hears_as_it_did(self):
        install.install(self.state, "ru")   # the dictation: the model the person chose there
        with open(os.path.join(local.runtime(self.state), install.CLOUD_FILES[0]), "w") as f:
            f.write("{}")   # ... or the cloud row
        del self.fetched[:]
        rec = self.own()
        self.assertEqual((rec["model"], control.ready(self.state)), (PARAKEET, True))
        self.assertEqual(self.fetched, ["https://x.test/p.gguf"])   # the engine and the detector are the dictation's own
        self.assertEqual(local.installed(self.state)["model"], GIGAAM)   # what the dictation hears with is as it was
        self.assertTrue(os.path.exists(os.path.join(local.runtime(self.state), install.CLOUD_FILES[0])))
        self.assertEqual(self.models(), ["m.gguf", "p.gguf", "v.gguf"])
        self.assertEqual(install.prune(self.state), [])   # each record keeps its own

    def test_with_no_dictation_at_all_it_brings_the_engine_too(self):
        self.own()
        self.assertEqual((len(self.fetched), control.ready(self.state), local.read_record(self.state)), (4, True, None))
        self.assertFalse(voice.enabled({}, self.state))   # the dictation is still off: nothing of it was turned on

    def test_the_dictations_switch_and_turn_off_leave_its_model(self):
        install.install(self.state, "ru")
        self.own()
        with open(os.path.join(local.runtime(self.state), "voice-models", "old.gguf"), "wb") as f:
            f.write(b"a model of before")
        self.assertEqual(install.prune(self.state), ["old.gguf"])
        self.assertTrue(install.remove(self.state))   # «Turn off and delete the model» of the dictation
        self.assertEqual((local.read_record(self.state), control.ready(self.state)), (None, True))
        self.assertEqual(self.models(), ["p.gguf", "v.gguf"])
        self.assertTrue(install.engine_ready(self.state, "0.4.1", "linux-x64"))
        del self.fetched[:]
        install.install(self.state, "ru")   # the dictation is turned on again: its model alone comes
        self.assertEqual((self.fetched, self.models()), (["https://x.test/m.gguf"], ["m.gguf", "p.gguf", "v.gguf"]))

    def test_its_own_coming_leaves_the_dictations_model(self):
        install.install(self.state, "ru")
        self.own()
        self.assertEqual((local.installed(self.state)["model"], self.models()), (GIGAAM, ["m.gguf", "p.gguf", "v.gguf"]))

    def test_with_voice_control_off_nothing_keeps_its_model(self):
        install.install(self.state, "ru")
        self.own()
        self.on = False
        self.assertEqual((install.prune(self.state), self.models()), (["p.gguf"], ["m.gguf", "v.gguf"]))
        self.assertFalse(control.ready(self.state))   # its record names a file that is gone: the next talk brings it again
        self.own()
        self.on = False
        self.assertTrue(install.remove(self.state))
        self.assertFalse(os.path.isdir(os.path.join(local.runtime(self.state), "voice-models")))

    def test_the_same_model_for_both_is_one_file(self):
        install.install(self.state, "ru", model=PARAKEET)   # the dictation hears with the same model
        del self.fetched[:]
        self.assertFalse(control.ready(self.state))
        self.assertTrue(control.adopt(self.state))   # taken as it is: nothing is downloaded, nothing is checked again
        self.assertEqual((self.fetched, control.ready(self.state), self.models()), ([], True, ["p.gguf", "v.gguf"]))
        install.install(self.state, "ru", model=GIGAAM)   # the dictation switches away: the file stays for voice control
        self.assertEqual((control.ready(self.state), self.models()), (True, ["m.gguf", "p.gguf", "v.gguf"]))
        self.own()   # and its own download of the model the dictation has: nothing to fetch
        self.assertEqual(self.fetched, ["https://x.test/m.gguf"])

    def test_another_model_of_the_dictation_is_not_taken_for_its_own(self):
        install.install(self.state, "ru")
        self.assertFalse(control.adopt(self.state))
        self.assertFalse(os.path.exists(os.path.join(local.runtime(self.state), control.RECORD)))

    def test_one_download_at_a_time_and_a_turn_off_leaves_the_other_ones_files(self):
        install.install(self.state, "ru")
        alone = os.path.join(local.runtime(self.state), install.ALONE)
        with platforms.current.exclusive(alone):   # voice control's download goes on
            with self.assertRaises(install.Refused) as e:   # the dictation's switch waits for it, and hears its «Cancel»
                install.install(self.state, "ru", model=PARAKEET, cancelled=lambda: True)
            self.assertEqual(e.exception.why, "cancelled")
            with open(os.path.join(local.runtime(self.state), "voice-models", "p.gguf.part"), "wb") as f:
                f.write(b"half")
            # a prune of the dictation's (its cancelled switch) does not take the half that is still coming
            self.assertEqual((install.prune(self.state), self.models()), ([], ["m.gguf", "p.gguf.part", "v.gguf"]))
            self.assertTrue(install.remove(self.state))   # the dictation is turned off meanwhile: its record goes ...
            self.assertEqual((local.read_record(self.state), self.models()), (None, ["m.gguf", "p.gguf.part", "v.gguf"]))   # ... the files wait
        self.own()   # the download ends: what no record names goes with it
        self.assertEqual(self.models(), ["p.gguf", "v.gguf"])

    def step(self, ffmpeg=True):
        """The setup step, as its process runs it -> what it left for the page."""
        j = job.Job(self.state, control.STEP)
        with mock.patch.object(install, "has_ffmpeg", lambda cfg: ffmpeg), mock.patch("core.i18n.current", lambda: "ru"):
            job.RUN[control.STEP](j)
        return j.st

    def test_the_setup_step_downloads_it(self):
        st = self.step()
        self.assertEqual((st["state"], st["kind"], control.ready(self.state)), ("done", PARAKEET, True))
        self.assertIsNone(local.read_record(self.state))   # the dictation is as it was: off
        from modules.setup import setup
        self.assertIn(control.STEP, job.STEPS)
        self.assertIn(control.STEP, setup.APP_STEPS)   # a hub from a package has it too

    def test_the_setup_step_says_why_it_did_not(self):
        from core import fetch

        def no_network(*a, **kw):
            raise fetch.Failed("network", "no connection")
        with mock.patch("shutil.disk_usage", lambda path: mock.Mock(free=1)):
            st = self.step()
        self.assertEqual((st["state"], st["why"]), ("failed", "space"))
        with mock.patch.object(install, "engine_pin", lambda plat=None: None):
            self.assertEqual(self.step()["why"], "platform")
        with mock.patch("core.fetch.download", no_network):
            self.assertEqual(self.step()["why"], "network")
        with mock.patch("modules.setup.ffmpeg.pinned", lambda *a, **k: None):   # no ffmpeg here, and none to download
            self.assertEqual(self.step(ffmpeg=False)["why"], "ffmpeg")
        self.assertFalse(control.ready(self.state))
        self.assertEqual(self.step()["state"], "done")   # the next try is whole


class Heard(unittest.TestCase):
    """A talk goes to voice control's model by its own record, as one piece - whatever else could recognize."""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="voice-state-")
        self.addCleanup(platforms.current.rmtree, self.state)
        # a fake ffmpeg: the recording as it came
        ffmpeg = script(os.path.join(self.state, "ffmpeg"), "import shutil, sys\nshutil.copyfile(sys.argv[sys.argv.index('-i') + 1], sys.argv[-1])\n")
        asr = script(os.path.join(self.state, "asr"), "import json\nprint(json.dumps({'text': 'by command'}))\n")
        self.cfg = {"voice": {"ffmpeg": ffmpeg, "cmd": f"{asr} {{wav}}"}}   # the dictation here goes to a command of the owner's

    def test_a_talk_is_made_out_by_its_model_alone(self):
        tvl.lay_out(self.state, model=PARAKEET, name="Parakeet Ultra", file="p.gguf")
        rt = local.runtime(self.state)
        os.replace(os.path.join(rt, local.RECORD), os.path.join(rt, control.RECORD))   # and has no model of its own
        self.assertTrue(control.ready(self.state))
        with open(tvl.wav_of(os.path.join(self.state, "a.wav"), [0] * 16000 + [1000] * 16000 + [0] * 32000 + [1000] * 8000), "rb") as f:
            raw = f.read()
        self.assertEqual(control.hear(raw, self.cfg, self.state), "w59200")   # one piece, from the first speech to the last
        self.assertEqual(voice.transcribe(raw, self.cfg, suffix=".wav", state=self.state), "by command")   # the dictation - as ever
        os.remove(os.path.join(rt, "voice-models", "p.gguf"))
        with self.assertRaises(voice.VoiceError) as e:
            control.hear(raw, self.cfg, self.state)
        self.assertEqual(e.exception.kind, "model_missing")


if __name__ == "__main__":
    unittest.main()
