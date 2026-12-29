"""The dictation's row of «Settings → Modules → Voice», the server's side (modules/web/voiceweb.py; the row's design of
2026-12-29): the switch turns the voice off and keeps what was downloaded, «Remove» frees it, and turning it on again
downloads nothing. What a page of before asks ({on: false}) does what it did."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import tempfile
import unittest
from unittest import mock

import platforms
from modules.voice import control, install, local
from modules.voice import transcribe as voice
from modules.web import modinfo, voiceweb
from tests import test_voice_local as tvl


class Steps:
    """«Setup» with no processes: what was asked to run and to cancel."""

    def __init__(self):
        self.ran, self.cancelled, self.jobs = [], [], {}

    def run(self, step, lang=None, arg=None):
        self.ran.append((step, arg))
        return 202, {"ok": True, "step": step}

    def cancel(self, step):
        self.cancelled.append(step)
        return 200, {"ok": True}

    def job(self, step):
        return self.jobs.get(step)


class Web:
    def __init__(self, state, cfg=None):
        self.state_dir, self.cfg, self.steps = state, cfg or {}, Steps()

    def config(self):
        return self.cfg

    def lang_now(self):
        return "ru"

    def t(self, key, **kw):
        return key

    def setup(self):
        return self.steps


class Row(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="voice-row-")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.web = Web(self.state)
        for p in (mock.patch.object(install, "has_ffmpeg", lambda cfg: True), mock.patch.object(control, "on", lambda cfg: False)):
            p.start()
            self.addCleanup(p.stop)

    def ask(self, **body):
        code, out = voiceweb.act(self.web, body or None)
        self.assertEqual(code, 200, out)
        return out

    def test_off_keeps_the_files_and_on_again_downloads_nothing(self):
        tvl.lay_out(self.state, model="parakeet-ultra", file="parakeet-ultra-Q8_0.gguf", name="Parakeet Ultra")
        on = self.ask()
        self.assertEqual((on["on"], on.get("off"), on["model"], on["disk"]["count"]), (True, None, "parakeet-ultra", 1))
        self.assertTrue(next(m for m in on["models"] if m["id"] == "parakeet-ultra")["here"])   # its file is on the hub: "Select", not "Install"
        self.assertFalse(next(m for m in on["models"] if m["id"] == "gigaam-v3-e2e-rnnt")["here"])
        off = self.ask(on=False, keep=True)
        # off for everything that asks: the page's microphone, Telegram, the list of modules - and nothing was removed
        self.assertEqual((off["on"], off["off"], off["model"], off["name"]), (False, True, "parakeet-ultra", "Parakeet Ultra"))
        self.assertEqual((voice.enabled({}, self.state), modinfo.voice_state({}, self.state)[0], local.installed(self.state)["model"]), (False, False, "parakeet-ultra"))
        with self.assertRaises(voice.VoiceError):   # a recording finds nothing set up
            voice.transcribe(b"ogg", {}, ".ogg", state=self.state)
        back = self.ask(on=True)
        self.assertEqual((back["on"], back.get("off"), self.web.steps.ran, voice.enabled({}, self.state)), (True, None, [], True))   # no step: nothing to download or check

    def test_remove_frees_the_files_of_a_voice_that_is_off_and_only_then(self):
        tvl.lay_out(self.state, model="parakeet-ultra", file="parakeet-ultra-Q8_0.gguf", name="Parakeet Ultra")
        self.assertTrue(self.ask(remove=True)["on"])   # on: nothing to remove (the switch comes first)
        self.ask(on=False, keep=True)
        gone = self.ask(remove=True)
        self.assertEqual((gone["on"], gone.get("off"), gone["disk"], local.read_record(self.state)), (False, None, {"count": 0, "size": 0}, None))
        self.assertGreater(gone["get"], 700_000_000)   # turning it on downloads again, and the row says how much
        self.ask(on=True)
        self.assertEqual(self.web.steps.ran, [("voice", None)])

    def test_remove_leaves_what_voice_control_hears_with(self):
        tvl.lay_out(self.state, model="parakeet-ultra", file="parakeet-ultra-Q8_0.gguf", name="Parakeet Ultra")
        with mock.patch.object(control, "on", lambda cfg: True):
            self.assertTrue(control.adopt(self.state))
            self.assertEqual(self.ask(on=False, keep=True)["disk"], {"count": 0, "size": 0})   # nothing of its own to free: no row for it
            self.ask(remove=True)
            self.assertTrue(control.ready(self.state))

    def test_a_page_of_before_turns_it_off_with_its_files_removed(self):
        tvl.lay_out(self.state)
        off = self.ask(on=False)
        self.assertEqual((off["on"], off.get("off"), local.read_record(self.state), self.web.steps.cancelled), (False, None, None, ["voice"]))

    def test_a_model_named_is_installed_and_a_running_step_is_not_started_twice(self):
        self.assertEqual(voiceweb.act(self.web, {"on": True, "model": "no-such-model"})[0], 400)
        self.ask(on=True, model="gigaam-v3-e2e-rnnt")
        self.assertEqual(self.web.steps.ran, [("voice", "gigaam-v3-e2e-rnnt")])
        self.web.steps.jobs["voice"] = {"step": "voice", "state": "running", "model": "gigaam-v3-e2e-rnnt"}
        code, out = voiceweb.act(self.web, {"on": True})
        self.assertEqual((code, out["model"]), (409, "gigaam-v3-e2e-rnnt"))
        self.assertEqual(voiceweb.act(self.web, {"what": 1})[0], 400)

    def test_another_model_installed_from_off_turns_the_voice_on_only_when_it_has_come(self):
        # review: the mark of off went with the press, so a cancelled or failed install left the voice on with the old model
        tvl.lay_out(self.state, model="parakeet-ultra", file="parakeet-ultra-Q8_0.gguf", name="Parakeet Ultra")
        self.ask(on=False, keep=True)
        self.ask(on=True, model="gigaam-v3-e2e-rnnt")
        self.assertEqual(self.web.steps.ran, [("voice", "gigaam-v3-e2e-rnnt")])
        install.settle(self.state, False)   # the step ended cancelled or failed (modules/setup/job.step_voice)
        self.assertEqual((voice.enabled({}, self.state), self.ask()["off"], local.installed(self.state)["model"]), (False, True, "parakeet-ultra"))
        self.ask(on=True, model="gigaam-v3-e2e-rnnt")
        install.settle(self.state, True)   # it came whole
        self.assertTrue(voice.enabled({}, self.state))
        install.settle(self.state, False)   # (a step that was not begun from off settles nothing)
        self.assertTrue(voice.enabled({}, self.state))

    def test_turned_off_while_a_switch_runs_stops_the_switch_and_keeps_the_model_in_use(self):
        # review: the mark of off tells a running step to remove everything - the model in use went with a press that
        # promised to keep it
        tvl.lay_out(self.state, model="parakeet-ultra", file="parakeet-ultra-Q8_0.gguf", name="Parakeet Ultra")
        self.web.steps.jobs["voice"] = {"step": "voice", "state": "running", "model": "gigaam-v3-e2e-rnnt"}
        self.ask(on=False, keep=True)
        self.assertEqual((install.off_marked(self.state), install.stop_marked(self.state), self.web.steps.cancelled), (False, True, ["voice"]))
        install.settle(self.state, True)   # the step ends, even one that ended whole: the voice is off, as asked
        self.assertEqual((voice.enabled({}, self.state), local.installed(self.state)["model"]), (False, "parakeet-ultra"))

    def test_remove_frees_what_a_download_that_never_turned_the_voice_on_left(self):
        # review: a first download whose check did not pass leaves its files for a retry; the row offered «Remove» and the press did nothing
        models = os.path.join(local.runtime(self.state), "voice-models")
        os.makedirs(models)
        with open(os.path.join(models, "parakeet-ultra-Q8_0.gguf"), "wb") as f:
            f.write(b"model")
        self.assertEqual(self.ask()["disk"]["count"], 1)
        self.assertEqual((self.ask(remove=True)["disk"]["count"], os.path.isdir(models)), (0, False))

    def test_the_command_turns_a_voice_switched_off_on_the_page_back_on_with_what_it_had(self):
        # review: `hub setup voice on` read "off" as "not installed" and downloaded the recommended model over the kept one
        from modules.setup import setup
        tvl.lay_out(self.state)
        install.mark_off(self.state)
        with mock.patch("subprocess.run") as ran, mock.patch("builtins.print"), mock.patch("core.i18n.current", lambda: "ru"):
            self.assertEqual(setup.voice_cli(self.state, ["on"]), 0)
        self.assertEqual((ran.call_count, voice.enabled({}, self.state), local.installed(self.state)["model"]), (0, True, "gigaam-v3-e2e-rnnt"))

    def test_a_refusal_of_the_cloud_is_what_the_row_says_only_until_it_answers_again(self):
        rt = local.runtime(self.state)
        os.makedirs(rt)
        last = os.path.join(rt, install.CLOUD_FILES[1])
        with open(last, "w") as f:
            f.write("{}")
        self.assertEqual(voice._answered(self.state, "local", "text"), "text")
        self.assertTrue(os.path.exists(last))
        self.assertEqual(voice._answered(self.state, "cloud", "text"), "text")
        self.assertFalse(os.path.exists(last))

    def test_a_recognition_command_has_no_switch_to_turn_it_off_by(self):
        tvl.lay_out(self.state)
        install.mark_off(self.state)
        cfg = {"voice": {"cmd": "asr {wav}"}}
        self.assertEqual((voice.enabled(cfg, self.state), modinfo.voice_state(cfg, self.state)[0], voice.enabled({}, self.state)), (True, True, False))
        self.assertTrue(os.path.exists(os.path.join(self.state, "setup", "voice.off")))


if __name__ == "__main__":
    unittest.main()
