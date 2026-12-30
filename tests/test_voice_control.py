"""The model on this machine that hears voice control (modules/voice/control.py): the one the person chose for the hub's voice,
and on a hub that has none - the one voice control had of its own for a day (2026-12-29), by the record left next to the
dictation's. The files of both are in the same folders; the download is the one of «Settings → Modules → Voice»
(tests/test_voice_local.Install: the same made-up pins and the fake engine)."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import tempfile
import unittest
from unittest import mock

import platforms
from modules.voice import control, install, local
from modules.voice import transcribe as voice
from tests import test_voice_local as tvl
from tests.fakes.exe import script

GIGAAM, PARAKEET = "gigaam-v3-e2e-rnnt", control.MODEL


def ready(state):
    """Voice control's own model of before is on disk, whole."""
    return (local.installed(state, control.RECORD) or {}).get("model") == PARAKEET


class Rule(unittest.TestCase):
    def test_it_is_on_when_its_plugin_is(self):
        self.assertEqual([control.on(cfg) for cfg in ({}, {"extensions": {"dive": {}}}, {"extensions": {"dive": {"enabled": True}}},
                                                       {"extensions": {"dive": {"enabled": True, "disabled": True}}}, {"extensions": {"dive": "yes"}}, None)],
                         [False, False, True, False, False, False])

class Control(unittest.TestCase):
    def setUp(self):
        tvl.Install.setUp(self)   # the pins of two models, an engine and a detector; what was downloaded - self.fetched
        self.on = True   # voice control is turned on in the hub's settings
        p = mock.patch.object(control, "on", lambda cfg: self.on)
        p.start()
        self.addCleanup(p.stop)

    def test_the_voices_model_hears_and_the_one_left_of_before_only_where_there_is_none(self):
        self.assertEqual((control.named(self.state), control.name(self.state)), (None, ""))
        self.own()
        self.assertEqual((control.named(self.state), control.argv(self.state)[-3:]), (control.RECORD, ["--record", control.RECORD, "--whole"]))
        install.install(self.state, "ru", model=GIGAAM)   # the person has chosen one
        self.assertEqual((control.named(self.state), control.argv(self.state)[-3:]), (local.RECORD, ["--record", local.RECORD, "--whole"]))
        self.assertTrue(ready(self.state))   # the other one's file stays for as long as its record names it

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
        self.assertEqual((rec["model"], ready(self.state)), (PARAKEET, True))
        self.assertEqual(self.fetched, ["https://x.test/p.gguf"])   # the engine and the detector are the dictation's own
        self.assertEqual(local.installed(self.state)["model"], GIGAAM)   # what the dictation hears with is as it was
        self.assertTrue(os.path.exists(os.path.join(local.runtime(self.state), install.CLOUD_FILES[0])))
        self.assertEqual(self.models(), ["m.gguf", "p.gguf", "v.gguf"])
        self.assertEqual(install.prune(self.state), [])   # each record keeps its own

    def test_with_no_dictation_at_all_it_brings_the_engine_too(self):
        self.own()
        self.assertEqual((len(self.fetched), ready(self.state), local.read_record(self.state)), (4, True, None))
        self.assertFalse(voice.enabled({}, self.state))   # the dictation is still off: nothing of it was turned on

    def test_the_dictations_switch_and_turn_off_leave_its_model(self):
        install.install(self.state, "ru")
        self.own()
        with open(os.path.join(local.runtime(self.state), "voice-models", "old.gguf"), "wb") as f:
            f.write(b"a model of before")
        self.assertEqual(install.prune(self.state), ["old.gguf"])
        self.assertTrue(install.remove(self.state))   # «Turn off and delete the model» of the dictation
        self.assertEqual((local.read_record(self.state), ready(self.state)), (None, True))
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
        self.assertFalse(ready(self.state))   # its record names a file that is gone: the next talk brings it again
        self.own()
        self.on = False
        self.assertTrue(install.remove(self.state))
        self.assertFalse(os.path.isdir(os.path.join(local.runtime(self.state), "voice-models")))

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

    def test_settings_that_cannot_be_read_do_not_turn_voice_control_off(self):
        # review: a hub.json with a syntax error read as the defaults - "voice control is off" - and the model it had
        # just downloaded went with the next prune
        install.install(self.state, "ru")
        self.own()
        self.on = False
        with mock.patch("core.catalog.load_config", side_effect=ValueError("hub.json: line 3")):
            self.assertEqual((install.prune(self.state), control.record(self.state)["model"]), ([], PARAKEET))
        self.assertIsNone(control.record(self.state))   # read again, they say it is off

    def test_a_time_out_inside_a_download_is_its_own_error(self):
        # review: the lock's own wait is a TimeoutError too - one raised by the download under it was taken for that wait
        def slow(*a, **kw):
            raise TimeoutError("the disk did not answer")
        with mock.patch("core.fetch.download", slow), self.assertRaises(TimeoutError):
            self.own()

    def test_what_would_come_is_counted_without_what_is_here(self):
        mock.patch.stopall()   # the real pins
        whole = install.offer("ru", "linux-x64", state=self.state)
        self.assertEqual((whole["name"], whole["get"]), ("Parakeet Ultra", whole["size"]))
        models = os.path.join(local.runtime(self.state), "voice-models")
        os.makedirs(models)
        with open(os.path.join(models, "parakeet-ultra-Q8_0.gguf"), "wb") as f:
            f.truncate(740363168)   # the model's file, by its size
        here = install.offer("ru", "linux-x64", state=self.state)
        self.assertEqual((here["size"], here["get"]), (whole["size"], whole["size"] - 740363168))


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
        self.assertTrue(ready(self.state))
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
