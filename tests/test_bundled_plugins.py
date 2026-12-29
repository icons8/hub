"""Bundled plugins (owner decision 2026-10-03: ship Flow as a bundled plugin, plugin API 1.1): they live in the hub repo
(modules/web/bundled/<name>/), are on by default and update together with the hub; they can be turned off in
Settings -> Plugins (that is all the settings store), not removed. The first one is Flow."""
import tests  # noqa: F401 — keep the machine's settings out
import array
import base64
import json
import math
import os
import re
import tempfile
import time
import unittest
from unittest import mock

from core import spoken, version
from modules.market import market
from modules.web import server, spokenweb
from tests import test_web
from tests.fakes import cut, mains


class Bundled(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="hub-bundled-")
        self.cfg = os.path.join(self.tmp, "hub.json")
        with open(self.cfg, "w") as f:
            json.dump({"dev": {"enabled": False}, "update": {"enabled": False}}, f)
        self.env = mock.patch.dict(os.environ, {"HUB_CONFIG": self.cfg})
        self.env.start()
        self.h = test_web.WebTest("test_page_and_snapshot")
        self.h.setUp()
        # the model voice control hears with is on this machine, whatever machine the tests run on (modules/voice/control.py)
        from modules.voice import control, install
        for there in (mock.patch.object(control, "ready", return_value=True), mock.patch.object(control, "here", return_value=True),
                      mock.patch.object(install, "has_ffmpeg", return_value=True)):
            there.start()
            self.addCleanup(there.stop)

    def tearDown(self):
        self.h.tearDown()
        self.env.stop()

    def snap(self):
        snap = json.loads(self.h.req("GET", "/api/snapshot")[1])
        return {**snap, "extensions": mains.plain(snap["extensions"])}

    def test_flow_ships_as_a_valid_plugin_of_api_1_1(self):
        with open(os.path.join(server.BUNDLED, "flow", "hub-plugin.json")) as f:
            man = market.valid(json.load(f))
        self.assertEqual((man["name"], man["web"], man["missing"]), ("flow", "main.js", []))
        self.assertEqual(version.compat(man["hub"])[0], "ok")
        self.assertEqual(version.compat("^1.1")[0], "ok")
        self.assertFalse(os.path.exists(os.path.join(server.STATIC, "js", "flow.js")))   # no longer in the page

    def test_usage_ships_as_a_valid_plugin(self):
        with open(os.path.join(server.BUNDLED, "usage", "hub-plugin.json")) as f:
            man = market.valid(json.load(f))
        self.assertEqual((man["name"], man["web"], man["missing"]), ("usage", "main.js", []))
        self.assertEqual(version.compat(man["hub"])[0], "ok")

    def test_on_by_default_served_and_listed_as_bundled(self):
        self.h.seed()
        snap = self.snap()
        self.assertIn({"name": "flow", "main": "main.js", "css": ["flow.css"]}, snap["extensions"])   # its sheet in the page's <head>
        (p,) = [p for p in snap["plugins"] if p["name"] == "flow"]
        self.assertEqual((p["bundled"], p["source"], p["disabled"], p["missing"]), (True, None, False, False))
        self.assertTrue(p["description"] and p["icon"])
        self.assertEqual(self.h.req("GET", "/ext/flow/main.js")[0], 200)
        self.assertEqual(self.h.req("GET", "/ext/flow/flow.css")[0], 200)
        self.assertEqual(self.h.req("GET", p["icon"])[0], 200)

    def test_owner_turns_it_off_and_on_but_cannot_remove(self):
        self.h.seed()
        code, out = self.h.req("POST", "/api/plugins/toggle", {"name": "flow", "enabled": False})
        self.assertEqual(code, 200, out)
        with open(self.cfg) as f:
            self.assertEqual(json.load(f)["extensions"]["flow"], {"disabled": True})   # only this — no path, no code
        self.assertNotIn("flow", [e["name"] for e in self.snap()["extensions"]])
        self.assertTrue([p for p in self.snap()["plugins"] if p["name"] == "flow"][0]["disabled"])
        self.assertEqual(self.h.req("GET", "/ext/flow/main.js")[0], 404)
        self.h.req("POST", "/api/plugins/toggle", {"name": "flow", "enabled": True})
        self.assertIn("flow", [e["name"] for e in self.snap()["extensions"]])
        code, _ = self.h.req("POST", "/api/plugins/remove", {"name": "flow"})
        self.assertNotEqual(code, 200)

    def test_a_plugin_whose_code_the_build_does_not_carry_is_nowhere(self):
        self.h.seed()
        with mock.patch.dict(os.environ, {"HUB_TEST_CUT": "listen"}):   # as the open flavor
            snap = self.snap()
            self.assertNotIn("dive", [e["name"] for e in snap["extensions"]] + [p["name"] for p in snap["plugins"]])
            self.assertEqual(self.h.req("GET", "/ext/dive/main.js")[0], 404)
            self.assertEqual(json.loads(self.h.req("GET", "/api/dive")[1]), {"ok": False, "why": "no_ears"})

    @cut.needs("listen")
    def test_voice_control_is_off_until_turned_on_and_starts_nothing(self):
        # raw yet: a hub that has not turned it on has no trace of it on the page, and the server starts no conversation for it
        from modules.voice import talk
        from modules.voice import transcribe as voice
        self.h.seed()
        row = lambda: next(p for p in self.snap()["plugins"] if p["name"] == "dive")  # noqa: E731
        start = lambda **kw: self.h.req("POST", "/api/dive/start", {"v": 6, **kw})  # noqa: E731
        with mock.patch.object(talk, "Talk") as decides, mock.patch.object(voice, "enabled", return_value=True):
            def off():
                self.assertTrue(row()["disabled"])
                self.assertNotIn("dive", [e["name"] for e in self.snap()["extensions"]])
                self.assertEqual(self.h.req("GET", "/ext/dive/main.js")[0], 404)
                self.assertNotIn(b"/ext/dive/", self.h.req("GET", "/")[1])
                self.assertEqual(json.loads(self.h.req("GET", "/api/dive")[1]), {"ok": False, "why": "disabled"})
                code, out = start()
                self.assertEqual((code, json.loads(out)["why"]), (409, "disabled"))
            off()
            self.assertEqual(decides.call_count, 0)
            self.assertEqual(self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": True})[0], 200)
            with open(self.cfg) as f:
                self.assertEqual(json.load(f)["extensions"]["dive"], {"enabled": True})
            self.assertFalse(row()["disabled"])
            self.assertIn("dive", [e["name"] for e in self.snap()["extensions"]])
            self.assertEqual(self.h.req("GET", "/ext/dive/main.js")[0], 200)
            self.assertEqual(json.loads(self.h.req("GET", "/api/dive")[1]), {"ok": True, "v": 6, "head": "sonnet"})
            self.assertEqual((start()[0], decides.call_count), (200, 1))
            self.assertEqual((start(v=5)[0], decides.call_count), (409, 1))   # a page of the release before: it says another thing
            with mock.patch.object(spokenweb, "features", return_value=[spoken.FEATURE, spoken.FULL]):   # there his words by voice are his
                self.assertEqual((start()[0], start(said=True)[0], decides.call_count), (409, 200, 2))
            decides.reset_mock()
            self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": False})
            off()   # also for a page left open from before
            self.assertEqual(decides.call_count, 0)

    @cut.needs("listen")
    def test_voice_control_hears_with_a_model_of_its_own_whatever_the_dictation_has(self):
        # the owner's word, 2026-12-29: one model on every hub, nothing to set up. Neither a recognition command, nor the
        # cloud row, nor the dictation's model has a say in what voice control hears with - nor does a hub with no dictation
        from core import catalog
        from modules.setup import job
        from modules.voice import control, install, talk
        from modules.voice import transcribe as voice
        from modules.web import diveweb
        self.h.seed()
        self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": True})
        self.addCleanup(diveweb._quiet)
        from modules.setup.setup import Setup
        state, asked = self.h.web.state_dir, []
        # the real «Setup», its steps' processes written down instead of started
        self.h.web._setup = Setup(state, self.h.web.config, spawn=lambda argv, env: asked.append((argv[-1], env.get("HUB_LANG"))), app=False)
        start = lambda: (lambda code, out: (code, json.loads(out)))(*self.h.req("POST", "/api/dive/start", {"v": 6}))  # noqa: E731
        model = lambda: json.loads(self.h.req("GET", "/api/dive/model")[1])  # noqa: E731
        act = lambda **body: json.loads(self.h.req("POST", "/api/dive/model", body)[1])  # noqa: E731
        install.mark_off(state)   # the person has turned the dictation off themselves: it stays off, whatever the voice downloads
        with mock.patch.object(voice, "enabled", return_value=False), mock.patch.object(talk, "Talk", return_value=mock.Mock(over=False)) as decides, \
                mock.patch.dict(os.environ, {"VOICE_CMD": "no-such-recognizer {wav}"}), mock.patch.object(voice, "transcribe", return_value="open maps") as made:
            self.assertEqual(json.loads(self.h.req("GET", "/api/dive")[1]), {"ok": True, "v": 6, "head": "sonnet"})   # no dictation: it starts all the same
            # the model is not on this machine: the plate offers it with what would come, and nothing is downloaded until
            # the person says so - not at the hub's start, not by a look at the page, not by a press on the microphone
            offer = mock.patch.object(install, "offer", return_value={"get": 764_000_000})
            with mock.patch.object(control, "ready", return_value=False), offer as offered:
                self.assertEqual(model(), {"state": "offer", "size": 764_000_000})
                self.assertEqual(json.loads(self.h.req("GET", "/api/dive")[1]), {"ok": False, "why": "model", "model": {"state": "offer", "size": 764_000_000}})
                self.assertEqual((start(), asked, decides.call_count), ((409, {"error": "model", "why": "model"}), [], 0))
                self.assertEqual((act(get=True), asked), ({"state": "running"}, [("voice_control", "en")]))   # its process has not written a word yet
                os.makedirs(job.folder(state), exist_ok=True)   # the step's process writes how it goes there
                says = lambda step="voice_control", **st: catalog.write_private(job.status_path(state, step), {"step": step, "started": time.time(), **st})  # noqa: E731
                says(state="running", pid=os.getpid(), progress=[100, 740])
                self.assertEqual(model(), {"state": "running", "done": 100, "total": 740})
                self.assertEqual((act(get=True)["state"], len(asked)), ("running", 1))   # a second press while it comes: the same download
                says(state="running", pid=os.getpid(), progress=[740, 740], phase="check")
                self.assertEqual(model(), {"state": "running", "done": 740, "total": 740, "phase": "check"})
                self.assertEqual(act(cancel=True), {"state": "running", "done": 740, "total": 740, "phase": "check", "stopping": True})
                says(state="cancelled")   # the step has heard it: the plate is back at its offer
                os.remove(os.path.join(job.folder(state), "voice_control.cancel"))
                self.assertEqual(model(), {"state": "offer", "size": 764_000_000})
                self.assertEqual((act(get=True), len(asked)), ({"state": "running"}, 2))
                for why, said in (("space", "space"), ("network", "network"), ("broken", "broken"), ("http", "http"), ("checksum", "checksum"), ("check", "check"),
                                  ("check_later", "check_later"), ("ffmpeg", "ffmpeg"), ("unpack", "other"), ("gone", "other")):
                    says(state="failed", why=why, need=900_000_000 if why == "space" else None)
                    self.assertEqual(model(), {"state": "failed", "why": said, **({"need": 900_000_000} if why == "space" else {})}, why)
                self.assertEqual((act(get=True), len(asked)), ({"state": "running"}, 3))   # "again" asks for it anew, and what the earlier one left is not its word
                # the dictation's own download: of the same model it is this one, with its numbers; of another model - somebody else's
                says(state="cancelled")
                says("voice", state="running", pid=os.getpid(), model="parakeet-ultra", progress=[5, 740])
                self.assertEqual(model(), {"state": "running", "done": 5, "total": 740})
                says("voice", state="running", pid=os.getpid(), model="whisper-small", progress=[5, 270])
                self.assertEqual(model(), {"state": "running", "other": True})
                self.assertEqual(act(cancel=True), {"state": "running", "other": True})   # nothing of it is cancelled from here
                self.assertFalse(os.path.exists(os.path.join(job.folder(state), "voice.cancel")))
                says("voice", state="done")
                # a machine the engine has no build for, a hub with no ffmpeg and none to download: nothing to offer, said in words
                for why in ("platform", "ffmpeg"):
                    offered.return_value = {"why": why}
                    self.assertEqual(model(), {"state": "cannot", "why": why})
            self.assertEqual((model(), act(get=True), len(asked)), ({"state": "ready"}, {"state": "ready"}, 3))   # it is here: nothing to download
            with mock.patch.object(install, "has_ffmpeg", return_value=False), offer:   # ... and without ffmpeg it hears nothing: that is what comes
                self.assertEqual(model(), {"state": "offer", "size": 764_000_000})
            run = start()[1]["run"]
            piece = lambda loud: base64.b64encode((b"\x00\x20" if loud else bytes(2)) * 4000).decode()  # noqa: E731
            for n, loud in enumerate((True, True, True, False)):
                self.assertEqual(self.h.req("POST", "/api/dive/sound", {"run": run, "n": n, "pcm": piece(loud), "speaking": loud, "still": 0 if loud else 250})[0], 200)
            for _ in range(250):
                got = [e for e in json.loads(self.h.req("GET", f"/api/dive/events?run={run}&after=0")[1])["events"] if e["k"] in ("said", "missed")]
                if got:
                    break
                time.sleep(0.02)
            self.assertEqual([(e["k"], e["text"]) for e in got], [("said", "open maps")])
            # by its own record, as one talk; who else could recognize is not asked
            self.assertEqual(made.call_args.kwargs["by"], [("local", control.argv(state))])
            self.assertEqual(control.argv(state)[-3:], ["--record", "voice-control.json", "--whole"])
            # its files are gone in the middle of a talk: nothing hears any more, and the talk is over with that reason
            air = diveweb._airs[run]
            with mock.patch.object(control, "ready", return_value=False):
                for n, loud in ((4, True), (5, False)):
                    self.h.req("POST", "/api/dive/sound", {"run": run, "n": n, "pcm": piece(loud), "speaking": loud, "still": 0 if loud else 250})
                for _ in range(150):
                    if air.over:
                        break
                    time.sleep(0.02)
            self.assertEqual((air.over, run in diveweb._talks), ("model", False))

    @cut.needs("listen")
    def test_the_plates_download_turns_the_dictation_on_only_where_it_was_never_set_up(self):
        # one download, and the microphone of the fields works too; a dictation the person has their way is not touched
        from modules.setup.setup import Setup
        from modules.voice import control, install
        from modules.voice import transcribe as voice
        self.h.seed()
        self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": True})
        state, asked = self.h.web.state_dir, []
        self.h.web._setup = Setup(state, self.h.web.config, spawn=lambda argv, env: asked.append(argv[3]), app=False)
        get = lambda: json.loads(self.h.req("POST", "/api/dive/model", {"get": True})[1])["state"]  # noqa: E731
        with mock.patch.object(control, "ready", return_value=False), mock.patch.object(install, "offer", return_value={"get": 1}):
            self.assertEqual((get(), asked), ("running", ["voice"]))   # the dictation's own step: its recommended model is the voice's
            install.mark_off(state)   # "Turn off" was pressed here once
            self.assertEqual((get(), asked), ("running", ["voice", "voice_control"]))
            install.clear_off(state)
            with mock.patch.object(voice, "enabled", return_value=True):   # a command, the cloud row, another model
                self.assertEqual((get(), asked[2:]), ("running", ["voice_control"]))
        # voice control is turned off: the files only its record named go - with a dictation that has no model nothing else would take them
        with mock.patch.object(install, "clear") as cleared:
            self.assertEqual(self.h.req("POST", "/api/plugins/toggle", {"name": "flow", "enabled": False})[0], 200)
            self.assertEqual(self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": True})[0], 200)
            time.sleep(0.2)
            self.assertEqual(cleared.call_count, 0)   # another plugin, or turned on: nothing goes
            self.assertEqual(self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": False})[0], 200)
            for _ in range(100):
                if cleared.call_count:
                    break
                time.sleep(0.02)
            self.assertEqual(cleared.call_args.args, (state,))

    @cut.needs("listen")
    def test_in_a_language_its_model_does_not_know_voice_control_hears_with_the_hubs_dictation(self):
        from modules.voice import talk
        from modules.voice import transcribe as voice
        from modules.web import divemodel, diveweb
        self.h.seed()
        self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": True})
        self.addCleanup(diveweb._quiet)
        other = mock.patch.object(divemodel, "own", return_value=False)
        other.start()
        self.addCleanup(other.stop)
        from modules.setup.setup import Setup
        asked = []
        self.h.web._setup = Setup(self.h.web.state_dir, self.h.web.config, spawn=lambda argv, env: asked.append(argv[-1]), app=False)
        with mock.patch.object(voice, "enabled", return_value=False), mock.patch.object(voice, "set_up", return_value=False), \
                mock.patch.object(talk, "Talk") as decides:
            # no dictation: nothing hears. The plate offers the model the dictation would get, and that turns the dictation on
            can = json.loads(self.h.req("GET", "/api/dive")[1])
            self.assertEqual((can["ok"], can["why"], can["model"]["state"], can["model"]["size"] > 100_000_000), (False, "model", "offer", True))
            code, out = self.h.req("POST", "/api/dive/start", {"v": 6})
            self.assertEqual((code, json.loads(out)["why"], decides.call_count, asked), (409, "model", 0, []))
            self.assertEqual((json.loads(self.h.req("POST", "/api/dive/model", {"get": True})[1]), asked), ({"state": "running"}, ["voice"]))
        # the sound comes all the time, a piece at a time; what is said comes back as events, by the recognition the dictation has
        piece = lambda loud: base64.b64encode((b"\x00\x20" if loud else bytes(2)) * 4000).decode()  # noqa: E731
        sound = lambda run, n, loud, **more: (lambda code, out: (code, json.loads(out)))(  # noqa: E731
            *self.h.req("POST", "/api/dive/sound", {"run": run, "n": n, "pcm": piece(loud), "speaking": loud, "still": 0 if loud else 250, **more}))
        def said(run, n):
            """The first n things heard. They come in time of their own (the recognition runs apart from the sound that brought
            it): the answer to `after=0` is whatever has come so far, so the n-th is waited for."""
            for _ in range(250):
                got = [e for e in json.loads(self.h.req("GET", f"/api/dive/events?run={run}&after=0")[1])["events"] if e["k"] in ("said", "missed")]
                if len(got) >= n:
                    break
                time.sleep(0.02)
            return got
        # (what the dictation has, turned off or not: tests/test_voiceweb.py)
        with mock.patch.object(voice, "set_up", return_value=True) as dictation, mock.patch.object(talk, "Talk", return_value=mock.Mock(over=False)), \
                mock.patch.object(voice, "transcribe", return_value="open maps") as made:
            run = json.loads(self.h.req("POST", "/api/dive/start", {"v": 6})[1])["run"]
            self.assertEqual([sound(run, n, True) for n in (0, 2, 1)], [(200, {"ok": True})] * 3)   # the pieces are put in their order
            self.assertEqual(sound(run, 3, False), (200, {"ok": True}))
            self.assertEqual([(e["k"], e["text"]) for e in said(run, 1)], [("said", "open maps")])
            raw, cfg = made.call_args.args
            self.assertEqual((raw[:4], len(raw) > 3 * 8000, made.call_args.kwargs["suffix"], made.call_args.kwargs["state"]), (b"RIFF", True, ".wav", self.h.web.state_dir))
            self.assertEqual(cfg, self.h.web.config())   # the recognition is the one the dictation has: nothing of its own is chosen
            self.assertIs(made.call_args.kwargs["whole"], True)   # heard as one talk: a built-in model does not cut it at the pauses
            made.side_effect = voice.VoiceError("recognition rc=1")
            self.assertEqual([sound(run, 4, True)[0], sound(run, 5, False)[0]], [200, 200])
            self.assertEqual([e["k"] for e in said(run, 2)], ["said", "missed"])   # it could not be made out: the page is told so
            self.assertEqual((sound("r0", 0, True)[0], sound("r0", 0, True)[1]["why"]), (409, "over"))   # a conversation that is not on the air
            self.assertEqual((sound(run, 6, True, pcm="no base64!")[0], sound(run, "six", True)[0], sound(run, -1, True)[0]), (400, 400, 400))
            # what the dictation hears with is removed in the middle of the talk: the voice stayed on and said "not made out" to everything.
            # Nothing hears any more, and the talk is over with that reason
            # pieces 6 and 8 never came, and 9 says the sound has stopped: no later piece will step over the gaps, so this one
            # does, over both
            self.assertEqual((sound(run, 7, False)[0], diveweb._streams[run].awaited), (200, 6))
            self.assertEqual((sound(run, 9, False, last=True)[0], diveweb._streams[run].awaited, diveweb._streams[run].late), (200, 10, {}))
            self.assertEqual((sound(run, 8, False)[0], diveweb._streams[run].late), (200, {}))   # late for its place: dropped
            air, calls = diveweb._airs[run], made.call_count
            dictation.return_value = False
            self.assertEqual([sound(run, 10, True)[0], sound(run, 11, False)[0]], [200, 200])
            for _ in range(150):
                if air.over:
                    break
                time.sleep(0.02)
            self.assertEqual((air.over, run in diveweb._talks, made.call_count, sound(run, 12, True)[1].get("why")), ("model", False, calls, "over"))

    @cut.needs("listen")
    def test_the_page_tells_of_the_talk_only_where_the_owner_keeps_its_trace(self):
        from modules.voice import talk, trace
        from modules.voice import transcribe as voice
        from modules.web import diveweb
        self.h.seed()
        self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": True})
        self.addCleanup(diveweb._quiet)
        kept = os.path.join(self.h.web.state_dir, "logs", trace.NAME)
        start = lambda: json.loads(self.h.req("POST", "/api/dive/start", {"v": 6})[1])  # noqa: E731
        tell = lambda run, **row: json.loads(self.h.req("POST", "/api/dive/trace", {"run": run, **row})[1])  # noqa: E731
        with mock.patch.object(voice, "enabled", return_value=True), mock.patch.object(talk, "Talk"):
            off = start()
            self.assertNotIn("trace", off)   # by default: the page is not asked for a word of the talk
            self.assertEqual((tell(off["run"], k="plate", text="maps has finished"), os.path.exists(kept)), ({"ok": False}, False))
            with open(self.cfg) as f:
                cfg = json.load(f)
            with open(self.cfg, "w") as f:
                json.dump({**cfg, "voice_control": {"trace": True}}, f)
            on = start()   # read when the talk begins: no restart
            self.assertIs(on.get("trace"), True)
            self.assertEqual([tell(on["run"], k="plate", text="maps has finished"), tell(on["run"], k="sent", to="maps", text="build the south"),
                              tell(off["run"], k="plate", text="of a talk that is over"), tell(on["run"], k="feed", text="no such line")],
                             [{"ok": True}, {"ok": True}, {"ok": False}, {"ok": False}])
            with open(kept) as f:
                rows = [json.loads(x) for x in f]
            self.assertEqual([(r["run"], r["k"], r["text"], r.get("to")) for r in rows], [(on["run"], "plate", "maps has finished", None), (on["run"], "sent", "build the south", "maps")])
            self.h.req("POST", "/api/dive/stop", {"run": on["run"]})
            self.assertEqual(tell(on["run"], k="plate", text="after it was turned off"), {"ok": False})

    @cut.needs("listen")
    def test_a_piece_that_never_came_is_silence_in_its_place_and_the_owners_trace_keeps_the_sound_that_was_asked_about(self):
        # the owner heard "nothing works": what went to the recognition was not what they had said, and nothing kept it to look
        # into. A piece says the sample it begins at; where one before it was lost, silence of its length stands there
        import wave
        from modules.voice import talk, trace
        from modules.voice import transcribe as voice
        from modules.web import diveweb
        self.h.seed()
        self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": True})
        self.addCleanup(diveweb._quiet)
        with open(self.cfg) as f:
            cfg = json.load(f)
        with open(self.cfg, "w") as f:
            json.dump({**cfg, "voice_control": {"trace": True}}, f)
        loud, quiet = base64.b64encode(b"\x00\x20" * 4000).decode(), base64.b64encode(bytes(8000)).decode()
        send = lambda run, n, pcm, **more: self.h.req("POST", "/api/dive/sound", {"run": run, "n": n, "pcm": pcm, **more})[0]  # noqa: E731
        with mock.patch.object(voice, "enabled", return_value=True), mock.patch.object(talk, "Talk", return_value=mock.Mock(over=False)), \
                mock.patch.object(voice, "transcribe", return_value="open maps and wait"):
            run = json.loads(self.h.req("POST", "/api/dive/start", {"v": 6})[1])["run"]
            flow, kept = diveweb._streams[run], diveweb._traces[run]
            self.assertEqual(send(run, 0, loud, speaking=True, still=0, at=0), 200)
            # piece 1 (a quarter of a second) is lost; the sound stops after piece 3, which lets the hub step over the gap
            self.assertEqual([send(run, 2, loud, speaking=True, still=0, at=8000), send(run, 3, quiet, speaking=False, still=250, at=12000)], [200, 200])
            self.assertEqual(send(run, 4, "", last=True), 200)
            self.assertEqual((flow._n, flow.heard), (16000, None))   # a second of sound for three pieces of a quarter: silence stands in the hole
            for _ in range(150):
                if any(e["k"] == "said" for e in diveweb._airs[run].events):
                    break
                time.sleep(0.02)
            # the page sends its pieces a request at a time, those that waited together, and squeezed four times
            # (modules/voice/sound.py): they are fed as if each had come by itself
            from modules.voice import sound as heard
            tones, state = array.array("h", [int(8000 * math.sin(i / 5)) for i in range(3200)]).tobytes(), [0, 0]
            batch = [{"n": 5 + k, "adpcm": base64.b64encode(heard.squeeze(tones[k * 3200:(k + 1) * 3200], state)).decode(), "size": 1600, "speaking": False, "still": 9000} for k in range(2)]
            self.assertEqual((self.h.req("POST", "/api/dive/sound", {"run": run, "pieces": batch})[0], flow._n, flow.awaited), (200, 16000 + 3200, 7))
            self.assertEqual(self.h.req("POST", "/api/dive/sound", {"run": run, "pieces": [{**batch[0], "n": 7, "size": 99999}]})[0], 400)   # not the samples it has
            # ... and after the sound had stopped, a piece that begins much later is no hole
            self.assertEqual((send(run, 7, quiet, speaking=False, still=9000, at=400_000), flow._n), (200, 20000 + 3200))
            tone = base64.b64encode(array.array("h", [int(16384 * math.sin(2 * math.pi * 3000 * i / 16000)) for i in range(4000)]).tobytes()).decode()
            self.assertEqual({send(run, n, quiet, speaking=False, still=9000, at=404_000 + (n - 8) * 4000, bare=tone) for n in range(8, 24)}, {200})
        for _ in range(250):   # the sounds are written out beside the talk
            if kept.settled():
                break
            time.sleep(0.02)
        with open(os.path.join(self.h.web.state_dir, "logs", trace.NAME)) as f:
            rows = [json.loads(x) for x in f]
        hole, asked = [r for r in rows if r["k"] == "hole"], [r for r in rows if r["k"] == "request"]
        self.assertEqual([(r["n"], r["ms"]) for r in hole], [(2, 250)])
        self.assertEqual((asked[-1]["text"], asked[-1]["peak"]), ("open maps and wait", 0.5))   # the whole answer; the sound as it went - at the loudness every speech of a request has
        path = os.path.join(self.h.web.state_dir, "logs", trace.SOUNDS, asked[-1]["wav"])
        with wave.open(path) as w:
            self.assertEqual((w.getframerate(), w.getsampwidth(), w.getnchannels(), round(w.getnframes() / w.getframerate(), 2)), (16000, 2, 1, asked[-1]["s"]))
        if os.name != "nt":
            self.assertEqual((os.stat(path).st_mode & 0o777, os.stat(os.path.dirname(path)).st_mode & 0o777), (0o600, 0o700))
        # the sound of the talk itself, every four seconds of it: what was sent to the recognition, and the same moments of the
        # microphone with nothing done to them by the browser - with how loud each is in the bands of a voice
        sound = [r for r in rows if r["k"] == "sound"]
        self.assertEqual([(r["n"], r["sent"]["s"], r["bare"]["s"], r["sent"]["peak"], r["bare"]["peak"]) for r in sound], [(1, 4.0, 4.0, 0.0, 0.5)])   # (silence was sent in those seconds)
        self.assertEqual((len(sound[0]["sent"]["bands"]), sound[0]["bare"]["bands"][3] > -20 > sound[0]["bare"]["bands"][0]), (5, True))   # a tone of 3 kHz
        self.assertTrue(all(os.path.exists(os.path.join(os.path.dirname(path), sound[0][k]["wav"])) for k in ("sent", "bare")))
        # the trace is turned off: what it left still goes when its week is over, at the next talk - it lay there for good
        os.utime(path, (time.time() - 8 * 86400,) * 2)
        with open(self.cfg, "w") as f:
            json.dump(cfg, f)
        with mock.patch.object(voice, "enabled", return_value=True), mock.patch.object(talk, "Talk", return_value=mock.Mock(over=False)):
            self.assertNotIn("trace", json.loads(self.h.req("POST", "/api/dive/start", {"v": 6})[1]))
        self.assertFalse(os.path.exists(path))

    @cut.needs("listen")
    def test_a_hole_in_the_sound_of_a_thought_is_a_thought_not_made_out(self):
        # the page drops what waited too long for a way that is slow or gone, and the hub put silence in the hole, or nothing:
        # the end of one phrase and the middle of another stood together and were a phrase that was never said, and where it
        # was quiet after the hole, the beginning was told as the whole - "send it to maps" of "send it to maps... no, do not"
        from modules.voice import talk
        from modules.voice import transcribe as voice
        from modules.web import diveweb
        self.h.seed()
        self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": True})
        self.addCleanup(diveweb._quiet)
        loud, quiet = base64.b64encode(b"\x00\x20" * 1600).decode(), base64.b64encode(bytes(3200)).decode()
        send = lambda run, n, pcm, **more: self.h.req("POST", "/api/dive/sound", {"run": run, "pieces": [{"n": n, "pcm": pcm, **more}]})[0]  # noqa: E731
        ends = lambda run: [(e["k"], e.get("text")) for e in diveweb._airs[run].events if e["k"] in ("said", "missed")]  # noqa: E731
        # (pieces of a voice before the hole, s of the hole, pieces of a voice after it, sounds the page has found before and after) -> its end
        ways = {"five seconds never come, and they still speak": ((6, 5, 6, 1, 1), "missed"),
                "three seconds, and they still speak": ((6, 3, 6, 1, 1), "missed"),
                "six seconds, and it is quiet after them": ((6, 6, 0, 1, 1), "missed"),
                "three seconds, and it is quiet after them": ((6, 3, 0, 1, 1), "missed"),
                "all they said is in the hole": ((0, 3, 0, 0, 1), "missed"),
                "a piece or two are silence, as they were": ((6, 0.25, 6, 1, 1), "said")}
        with mock.patch.object(voice, "enabled", return_value=True), mock.patch.object(talk, "Talk", return_value=mock.Mock(over=False)), \
                mock.patch.object(voice, "transcribe", return_value="send it to maps"):
            for way, ((before, hole, after, had, has), end) in ways.items():
                with self.subTest(way=way):
                    run = json.loads(self.h.req("POST", "/api/dive/start", {"v": 6})[1])["run"]
                    self.assertEqual(send(run, 0, quiet, speaking=False, still=9000, begun=0, at=0), 200)
                    n, at = 1, 1600
                    for _ in range(before):
                        self.assertEqual(send(run, n, loud, speaking=True, still=0, begun=had, at=at), 200)
                        n, at = n + 1, at + 1600
                    at += int(hole * 16000)
                    for _ in range(after):
                        self.assertEqual(send(run, n, loud, speaking=True, still=0, begun=has, at=at), 200)
                        n, at = n + 1, at + 1600
                    for k in range(10):
                        send(run, n, quiet, speaking=False, still=(k + 1) * 100, begun=has, at=at)
                        n, at = n + 1, at + 1600
                    for _ in range(200):
                        if ends(run):
                            break
                        time.sleep(0.02)
                    self.assertEqual([k for k, _ in ends(run)], [end])
                    self.h.req("POST", "/api/dive/stop", {"run": run})

    @cut.needs("listen")
    def test_a_conversation_ends_when_voice_control_is_turned_off(self):
        # a page with unsent words does not reload by itself: its microphone would go on after the switch in another tab
        from modules.web import diveweb
        self.h.seed()
        turn = lambda on: self.h.req("POST", "/api/plugins/toggle", {"name": "dive", "enabled": on})  # noqa: E731
        events = lambda: json.loads(self.h.req("GET", "/api/dive/events?run=r1&after=3")[1])  # noqa: E731
        over = {"events": [], "next": 3, "over": "disabled"}
        turn(True)
        head, air = mock.Mock(over=None), diveweb._Air()
        for n in range(4):
            air.tell({"k": "part", "no": 1, "text": str(n)})
        with mock.patch.dict(diveweb._talks, {"r1": head}), mock.patch.dict(diveweb._airs, {"r1": air}):
            self.assertEqual(events(), {"events": [{"k": "part", "no": 1, "text": "3"}], "next": 4})
            with mock.patch.object(air, "after", side_effect=lambda after: (turn(False), {"events": [{"k": "line", "no": 1, "text": "x"}], "next": 4})[1]) as waited:
                self.assertEqual(events(), over)   # turned off while the request waited
            head.end.assert_called_once_with()
            self.assertEqual((events(), waited.call_count, air.over), (over, 1, "disabled"))
            code, out = self.h.req("POST", "/api/dive/ask", {"run": "r1", "no": 1, "text": "open maps"})
            self.assertEqual((code, json.loads(out)["why"], head.ask.call_count), (409, "disabled", 0))

    def test_default_off_stays_off_until_the_owner_turns_it_on(self):
        # owner decision 2026-10-05: a bundled plugin with default_off in its manifest is off by default; turned on —
        # "enabled" in the settings, turned off again — no entry; one that was disabled earlier stays disabled
        bundled = os.path.join(self.tmp, "bundled")
        os.makedirs(os.path.join(bundled, "demo"))
        with open(os.path.join(bundled, "demo", "hub-plugin.json"), "w") as f:
            json.dump({"name": "demo", "version": "1.0.0", "default_off": True, "hub": "^1.6", "web": "main.js"}, f)
        with open(os.path.join(bundled, "demo", "main.js"), "w") as f:
            f.write("export default function register() {}\n")
        patch = mock.patch.object(server, "BUNDLED", bundled)
        patch.start()
        self.addCleanup(patch.stop)
        self.h.seed()
        (p,) = [p for p in self.snap()["plugins"] if p["name"] == "demo"]
        self.assertTrue(p["disabled"])
        self.assertNotIn("demo", [e["name"] for e in self.snap()["extensions"]])
        self.assertEqual(self.h.req("GET", "/ext/demo/main.js")[0], 404)
        self.assertEqual(self.h.req("POST", "/api/plugins/toggle", {"name": "demo", "enabled": True})[0], 200)
        with open(self.cfg) as f:
            self.assertEqual(json.load(f)["extensions"]["demo"], {"enabled": True})
        self.assertIn({"name": "demo", "main": "main.js"}, self.snap()["extensions"])
        self.h.req("POST", "/api/plugins/toggle", {"name": "demo", "enabled": False})
        with open(self.cfg) as f:
            self.assertNotIn("demo", json.load(f).get("extensions") or {})
        self.assertNotIn("demo", [e["name"] for e in self.snap()["extensions"]])
        with open(self.cfg, "w") as f:
            json.dump({"extensions": {"demo": {"disabled": True}}}, f)
        self.assertNotIn("demo", [e["name"] for e in self.snap()["extensions"]])

    def test_settings_of_a_removed_bundled_plugin_are_ignored(self):
        # 2026-10-18: a bundled plugin was removed from the hub, but hub.json kept its "enabled" or "disabled" mark —
        # without a folder and code it is not a plugin: no row in Plugins, no count in Modules, no address
        with open(self.cfg, "w") as f:
            json.dump({"extensions": {"projects": {"enabled": True}, "gone": {"disabled": True}}}, f)
        self.h.seed()
        snap = self.snap()
        for name in ("projects", "gone"):
            self.assertNotIn(name, [p["name"] for p in snap["plugins"]])
            self.assertNotIn(name, [e["name"] for e in snap["extensions"]])
        self.assertIn("flow", [p["name"] for p in snap["plugins"]])
        self.assertEqual(self.h.req("GET", "/ext/projects/main.js")[0], 404)
        self.assertFalse(os.path.exists(os.path.join(server.BUNDLED, "projects")))
        from modules.web import modinfo
        with open(self.cfg) as f:
            cfg = json.load(f)
        (m,) = [m for m in modinfo.modules(self.tmp, cfg, {"sessions": []}) if m["id"] == "plugins"]
        self.assertEqual(m["state"], "off", m)
        # it cannot be turned off — it does not exist; the settings are left alone
        self.assertEqual(self.h.req("POST", "/api/plugins/toggle", {"name": "projects", "enabled": False})[0], 404)
        with open(self.cfg) as f:
            self.assertEqual(json.load(f), cfg)
        # the mark of a live bundled plugin counts as before
        cfg["extensions"]["usage"] = {"disabled": True}
        (m,) = [m for m in modinfo.modules(self.tmp, cfg, {"sessions": []}) if m["id"] == "plugins"]
        self.assertEqual(m["state"], "on", m)
        # an own entry without a folder is not a mark: it shows in Plugins as broken and can be fixed
        with open(self.cfg, "w") as f:
            json.dump({"extensions": {"broken": {"web": "x.js", "disabled": True}}}, f)
        (p,) = [p for p in self.snap()["plugins"] if p["name"] == "broken"]
        self.assertTrue(p["missing"])

    def test_a_config_entry_cannot_point_a_bundled_name_elsewhere(self):
        with open(self.cfg, "w") as f:
            json.dump({"extensions": {"flow": {"path": self.tmp, "web": "evil.js"}}}, f)
        self.h.seed()
        self.assertIn({"name": "flow", "main": "main.js", "css": ["flow.css"]}, self.snap()["extensions"])

    def test_no_text_sends_the_reader_to_a_usage_tab_of_settings(self):
        """"Usage" is a page of the ☰ menu, not a tab of Settings: the texts that say where the spending is (the module's
        model right, in every language) and the plugin docs name no "Settings → …" path to it."""
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        keys = ("web.modules.third_model", "web.modules.third_model_on", "core.modsrc.model_on")
        bad = []
        for name in sorted(os.listdir(os.path.join(root, "i18n"))):
            if not name.endswith(".json") or name.startswith(("sync", "stage", "pending", "glossary")):
                continue
            with open(os.path.join(root, "i18n", name), encoding="utf-8") as f:
                cat = json.load(f)
            path = re.compile(r"☰ [→←] [“«「]?" + re.escape(cat["web.usage.title"]))   # the menu, then the page's own name
            bad += [(name, k) for k in keys if k in cat and not path.search(cat[k])]
        with open(os.path.join(root, "EXTENDING.md"), encoding="utf-8") as f:
            if "Settings → Usage" in f.read():
                bad.append(("EXTENDING.md", "Settings → Usage"))
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
