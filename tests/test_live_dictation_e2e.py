"""The words of a dictation in the field while the person speaks, in Chrome, from the microphone to the exact text: the page
(voicedraft.js, voicemirror.js), the route (modules/web/draftweb.py), the draft's own process (modules/voice/localdraft.py)
and the exact recognition (local.py), with a stand-in engine under them. The engine says one
word a second of it."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest

from modules.voice import local
from modules.web import draftweb
from tests import test_dive_ears_e2e as D
from tests import test_voice_clouddraft as C
from tests import test_voice_draft as V
from tests import test_web_e2e as E
from tests.fakes import cut
from tests.fakes.exe import script

SEEN = "(document.querySelector('.vd-mirror .vd-draft')?.textContent || '')"
VALUE = "document.querySelector('form.composer textarea').value"
FIELD = "document.querySelector('form.composer textarea')"
HEARD = {"until": f"/w1 w2/.test({SEEN})", "ms": 30000}
# the requests of the page: [path, body]; __slow — the exact text waits until __go(); __lost — the draft's requests do not get there
WATCH = {"eval": """(() => { window.R = []; const f = window.fetch; window.fetch = (u, o) => { u = String(u);
  if (o?.method === 'POST') { const b = typeof o.body === 'string' ? JSON.parse(o.body) : {}; R.push([u, b]); }
  if (window.__lost && u === '/api/voice/draft') return Promise.reject(new TypeError('no network'));
  if (window.__fail && u === '/api/voice') return Promise.resolve(new Response(JSON.stringify({ error: 'broken' }), { status: 502 }));
  if (window.__slow && u === '/api/voice') return new Promise((ok) => { window.__go = () => ok(f(u, o)); });
  return f(u, o); }; navigator.permissions.query = () => Promise.resolve({ state: 'granted' });
  // a voice: sounds with short quiet between them (a tone without them is a noise of the room to the gate, voicegate.js)
  navigator.mediaDevices.getUserMedia = async () => { const c = window.C = new AudioContext({ sinkId: { type: 'none' } }), o = c.createOscillator(), g = c.createGain(), d = c.createMediaStreamDestination();
    g.gain.value = 0; for (let i = 0; i < 400; i += 1) { g.gain.setValueAtTime(0.5, c.currentTime + i * 0.4); g.gain.setValueAtTime(0, c.currentTime + i * 0.4 + 0.25); }
    o.connect(g); g.connect(d); o.start(); c.resume(); return d.stream; }; return 1; })()"""}


def js(text):
    return {"eval": f"({text}, 1)"}


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class LiveDictation(E.PageInChrome):
    CHROME_FLAGS = ("--autoplay-policy=no-user-gesture-required",)
    live = True   # the setting

    def setUp(self):
        super().setUp()
        self.addCleanup(lambda: draftweb._now and draftweb.over(draftweb._now.id))
        V.lay_out(self.state, model="parakeet-ultra", file="p.gguf", name="Parakeet Ultra")
        with open(os.path.join(local.runtime(self.state), "voice", "0.4.1", "py", "transcribe_cpp", "__init__.py"), "w", encoding="utf-8") as f:
            f.write(V.ENGINE)
        # the recording is read as a second of sound for every kilobyte or so of it: what the engine says of it is "exact"
        ffmpeg = script(os.path.join(self.state, "ffmpeg"), "import sys, wave\nw = wave.open(sys.argv[-1], 'wb'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(16000)\n"
                                                          "w.writeframes(b'\\x00\\x10' * 16000 * 5); w.close()\n")
        self.web.config = lambda: {"voice": {"live": self.live, "ffmpeg": ffmpeg}}
        self.ev("session.requested", "a", session_id="s-a", cwd="/w")
        self.ev("session.started", "a", session_id="s-a")

    def open(self, *steps, text="", at=None, look="", size=(1100, 700)):
        """The page with this text in the field and the caret at `at`; -> what the steps told (a step that only does something gives 1)."""
        got = self.page({"size": list(size)}, {"go": f"http://127.0.0.1:{self.port}/#/s/a"}, {"until": self.VT_SHOWN(self.VT_MIC), "ms": 15000}, WATCH, self.TOUCH,
                        *([{"eval": self.VT_TYPE(text, len(text) if at is None else at)}, {"until": self.VT_SHOWN(self.VT_DICT), "ms": 5000}] if text else []), *steps)
        self.assertNotIn(False, [g["until"] for g in got if "until" in g], got)
        return [g["eval"] for g in got if "eval" in g and not (type(g["eval"]) is int and g["eval"] == 1)]

    def dictate(self):
        return {"eval": self.dz_click(self.VT_DICT)}

    def done(self, text):
        return {"until": f"{VALUE} === {json.dumps(text)}", "ms": 20000}

    EXACT = "w1 w2 w3 w4 w5"

    def test_the_words_come_grey_after_the_text_and_the_exact_ones_take_their_place(self):
        got = self.open(self.dictate(), HEARD, {"eval": f"[{VALUE}, {SEEN}.startsWith(' w1 w2'), getComputedStyle({FIELD}).color, getComputedStyle(document.querySelector('.vd-draft')).color !== "
                        "getComputedStyle(document.querySelector('.vd-typed')).color, document.querySelector('.vd-mirror').getAttribute('aria-hidden')]"},
                        {"eval": "Object.values(localStorage).some((x) => /w1/.test(x))"},
                        self.dictate(), self.done("Look here. " + self.EXACT), {"eval": f"[!!document.querySelector('.vd-mirror'), getComputedStyle({FIELD}).color !== 'rgba(0, 0, 0, 0)', {FIELD}.style.minHeight]"},
                        {"eval": "[R.filter((r) => r[0] === '/api/voice').length, R.find((r) => r[0] === '/api/voice')[1].draft === R.find((r) => r[0] === '/api/voice/draft')[1].id, R.some((r) => r[0] === '/api/send')]"}, text="Look here.")
        self.assertEqual(got[0], ["Look here.", True, "rgba(0, 0, 0, 0)", True, "true"])   # nothing of the draft is in the field
        self.assertFalse(got[1])   # ... nor is it kept as a draft of the message
        self.assertEqual(got[2:], [[False, True, ""], [1, True, False]])

    def test_the_text_before_and_after_the_caret_can_be_edited_while_the_words_come(self):
        keys = lambda text: f"document.execCommand('insertText', false, {json.dumps(text)})"   # as typed: at the caret
        place = f"[{FIELD}.selectionStart, {FIELD}.selectionEnd]"
        got = self.open(self.dictate(), HEARD,
                        js(f"{FIELD}.setSelectionRange(0, 0), {keys('So. ')}"), js(f"{FIELD}.setSelectionRange(99, 99), {keys(' Thanks.')}"), {"sleep": 100},
                        # the words stand where they were begun, whatever is typed before and after; the caret past them is the mirror's
                        {"eval": "[...document.querySelectorAll('.vd-mirror span')].map((n) => n.className === 'vd-draft' ? '~' : n.className === 'vd-caret' ? '|' : n.textContent).join('')"},
                        {"eval": f"[{VALUE}, {place}, getComputedStyle({FIELD}).caretColor]"},
                        self.dictate(), self.done(f"So. Look here {self.EXACT} at the page Thanks."), {"eval": f"[{place}, {VALUE}.length]"}, text="Look here at the page", at=9)
        self.assertEqual(got[0], "So. Look here~ at the page Thanks.|")
        self.assertEqual(got[1], ["So. Look here at the page Thanks.", [33, 33], "rgba(0, 0, 0, 0)"])
        self.assertEqual(got[-1], [[48, 48], 48])   # the caret is where it was: at the end

    def test_a_selection_and_a_press_past_the_words_are_where_the_person_sees_them(self):
        spot = """(() => { const t = document.querySelector('.vd-mirror').lastElementChild.firstChild, r = document.createRange(); r.setStart(t, 5); r.setEnd(t, 5);
          const b = r.getBoundingClientRect(); return [b.x, b.y + b.height / 2, document.elementFromPoint(b.x, b.y + b.height / 2).tagName]; })()"""
        press = """(() => { const [x, y] = %s; for (const type of ['pointerdown', 'pointerup']) document.querySelector('form.composer textarea').dispatchEvent(new PointerEvent(type, { clientX: x, clientY: y, bubbles: true })); return 1; })()""" % spot
        got = self.open(self.dictate(), HEARD, {"eval": spot}, {"eval": press}, {"sleep": 100}, {"eval": f"[{FIELD}.selectionStart, {FIELD}.selectionEnd, !!document.querySelector('.vd-caret')]"},
                        js(f"{FIELD}.setSelectionRange(13, 16)"), {"sleep": 100}, {"eval": "document.querySelector('.vd-sel')?.textContent"}, self.dictate(), text="Look here at the page", at=9)
        self.assertEqual(got[0][2], "TEXTAREA")   # the mirror takes no press of its own
        self.assertEqual(got[1], [14, 14, True])
        self.assertEqual(got[2], "the")

    def test_a_cancelled_recording_leaves_the_field_as_it_was(self):
        got = self.open(self.dictate(), HEARD, {"key": "Escape"}, {"until": "!document.querySelector('.vd-mirror')", "ms": 5000}, {"sleep": 300},
                        {"eval": f"[{VALUE}, {FIELD}.className, {FIELD}.style.minHeight, R.some((r) => r[0] === '/api/voice'), R.at(-1)[1].stop]"}, text="Look here.")
        self.assertEqual(got[-1], ["Look here.", "", "", False, True])
        self.assertIsNone(draftweb._now)

    def test_a_voice_message_shows_its_words_and_send_waits_for_nothing_but_the_exact_text(self):
        got = self.open({"eval": self.CLICK_MIC}, HEARD, {"eval": f"[{VALUE}, {FIELD}.getBoundingClientRect().height > 20, !!document.querySelector('form.composer .recstrip')]"},
                        js("window.__slow = true"), js("document.querySelector('form.composer .btn.round.stop').click()"), {"until": "!!window.__go", "ms": 8000},
                        {"eval": f"[{SEEN} !== '', {VALUE}]"}, js("__go()"), {"until": "R.some((r) => r[0] === '/api/send')", "ms": 15000},
                        {"eval": "[R.find((r) => r[0] === '/api/send')[1].text.split(': ')[1], !!document.querySelector('.vd-mirror')]"})
        self.assertEqual(got[0], ["", True, True])
        self.assertEqual(got[1], [True, ""])   # after the stop the words stay until the exact ones
        self.assertEqual(got[-1], [self.EXACT, False])

    def test_typed_text_is_sent_without_the_words_and_the_recording_goes_on(self):
        got = self.open(self.dictate(), HEARD, js("document.querySelector('form.composer .btn.round.send').click()"), {"until": "R.some((r) => r[0] === '/api/send')", "ms": 8000}, {"sleep": 300},
                        {"eval": f"[R.find((r) => r[0] === '/api/send')[1].text, {VALUE}, {SEEN}.startsWith('w1')]"}, self.dictate(), self.done(self.EXACT), text="Look here.")
        self.assertEqual(got[0], ["Look here.", "", True])

    def test_with_no_way_to_the_hub_for_the_draft_the_exact_text_comes_as_ever(self):
        self.open(js("window.__lost = true"), self.dictate(), {"until": self.dz_rec(self.VT_DICT), "ms": 8000}, {"sleep": 1500}, {"eval": f"[{SEEN}]"}, self.dictate(), self.done("Look here. " + self.EXACT), text="Look here.")

    def test_an_exact_text_that_fails_leaves_the_field_and_the_recording_for_a_retry(self):
        got = self.open(js("window.__fail = true"), self.dictate(), HEARD, self.dictate(), {"until": "/broken/.test(document.querySelector('form.composer .error-text').textContent)", "ms": 8000},
                        {"eval": f"[{VALUE}, !!document.querySelector('.vd-mirror')]"}, js("window.__fail = false"), js("document.querySelector('form.composer .error-text .linkbtn').click()"), self.done("Look here. " + self.EXACT), text="Look here.")
        self.assertEqual(got[0], ["Look here.", False])

    def test_in_another_session_there_are_no_words_and_the_exact_text_is_not_lost(self):
        # the field of the session left is gone with its page: the words go with it, the exact text is told in that session (as before)
        self.ev("session.requested", "b", session_id="s-b", cwd="/w")
        self.ev("session.started", "b", session_id="s-b")
        got = self.open(self.dictate(), HEARD, js("location.hash = '#/s/b'"), {"until": f"{VALUE} === ''", "ms": 8000}, {"sleep": 600}, {"eval": f"[{SEEN}, !!document.querySelector('.vd-mirror')]"},
                        {"eval": "(import('/static/js/recorder.js').then((m) => m.stop()), 1)"},   # as the silence ends it
                        {"until": "R.some((r) => r[0] === '/api/voice')", "ms": 8000}, {"sleep": 1500},
                        {"eval": f"[{VALUE}, {SEEN}]"}, js("location.hash = '#/s/a'"), {"until": f"{VALUE} === 'Look here.'", "ms": 8000},
                        {"eval": "[document.querySelector('form.composer .error-text').textContent.includes('w1 w2 w3 w4 w5'), !!document.querySelector('.vd-mirror')]"}, text="Look here.")
        self.assertEqual(got, [["", False], ["", ""], [True, False]])

    def test_a_second_tab_gets_no_words_and_its_recording_goes_as_ever(self):
        first = self.open(self.dictate(), HEARD, text="Look here.")
        self.assertEqual(first, [])
        code, got = draftweb.act(self.web, {"id": "f" * 16, "pieces": [{"n": 0, "pcm": "AAAA", "still": 0}]})
        self.assertEqual((code, got), (200, {"text": "", "off": "busy"}))
        self.assertEqual(self.page(self.dictate(), self.done("Look here. " + self.EXACT))[-1]["until"], True)

    def test_a_selection_taken_off_while_speaking_is_not_replaced(self):
        got = self.open(js(f"{FIELD}.setSelectionRange(0, 4)"), self.dictate(), HEARD, js(f"{FIELD}.setSelectionRange(12, 12)"), {"sleep": 100}, self.dictate(),
                        self.done(f"Look {self.EXACT} at this now"), {"eval": f"[{FIELD}.selectionStart - {VALUE}.length]"}, text="Look at this now", at=0)
        self.assertEqual(got[-1], [-4])   # the caret is where it was put: before " now"

    def test_the_caret_past_the_words_stays_when_the_exact_ones_begin_as_the_text_after_them(self):
        got = self.open(self.dictate(), HEARD, js(f"{FIELD}.setSelectionRange(6, 6)"), {"sleep": 100}, self.dictate(), self.done(f"foo {self.EXACT} w1x"), {"eval": f"[{VALUE}.length - {FIELD}.selectionStart]"}, text="foo w1x", at=3)
        self.assertEqual(got[-1], [1])

    def test_a_field_put_anew_by_its_view_keeps_its_text_in_sight(self):
        again = f"(() => {{ const p = {FIELD}.parentNode; p.replaceChildren({FIELD}); }})()"
        got = self.open(self.dictate(), HEARD, js(again), {"until": "!!document.querySelector('.vd-mirror')", "ms": 5000}, {"eval": f"[document.querySelector('.vd-mirror').parentNode === {FIELD}.parentNode, document.querySelector('.vd-typed').textContent]"}, text="Look here.")
        self.assertEqual(got[0], [True, "Look here."])

    def test_a_long_text_scrolls_with_its_words_and_wraps_as_the_field_does(self):
        text = "Look here and there. " * 60
        style = js("document.head.append(Object.assign(document.createElement('style'), { textContent: 'form.composer textarea::-webkit-scrollbar { width: 14px !important; }' }))")
        inner = "((n) => { const c = getComputedStyle(n); return n.clientWidth - parseFloat(c.paddingLeft) - parseFloat(c.paddingRight); })"
        got = self.open(style, self.dictate(), HEARD, {"sleep": 300}, {"eval": f"[{FIELD}.scrollHeight - {FIELD}.clientHeight > 100, {inner}({FIELD}) - {inner}(document.querySelector('.vd-mirror')), "
                        f"Math.abs({FIELD}.scrollHeight - document.querySelector('.vd-mirror').scrollHeight) <= 2, {FIELD}.scrollTop === document.querySelector('.vd-mirror').scrollTop, "
                        "document.querySelector('.vd-draft').getBoundingClientRect().bottom <= document.querySelector('.vd-mirror').getBoundingClientRect().bottom + 1]"}, text=text, size=(700, 500))
        self.assertEqual(got[0], [True, 0, True, True, True])

    @cut.needs("listen")
    def test_with_voice_control_on_the_words_come_and_the_voice_takes_none_of_them(self):
        # both listen to the microphone: while a dictation is recorded its sound is the dictation's alone, and after it the voice hears again
        was = self.web.config()
        self.web.config = lambda: {**was, "extensions": {"dive": {"enabled": True}}}
        # its sounds: short, with quiet between them, until told to be still
        talk = js("window.TALK = setInterval(() => beep(250), 400)")
        got = self.open(D.EARS, {"until": "!!window.started", "ms": 8000}, {"sleep": 400}, self.dictate(), {"until": self.dz_rec(self.VT_DICT), "ms": 8000}, js("window.before = pieces.length"), talk, HEARD, js("window.during = pieces.length"),
                        js("clearInterval(TALK)"), {"sleep": 400}, self.dictate(), self.done("Look here. " + self.EXACT), {"until": "pieces.length > during + 5", "ms": 8000},
                        {"eval": "[started[0], during - before <= 3, told.filter((x) => x === 'on').length, told.filter((x) => x[0] === 'over')]"}, js("X.stop()"), text="Look here.")
        self.assertEqual(got[-1], ["", True, 0, []])

    def test_with_chatgpt_chosen_the_words_come_while_the_person_speaks_too(self):
        service = C.Service()
        C.in_place(self, service)   # (the exact text is made out by a process of its own: no sign-in there, so by the model here)
        got = self.open(self.dictate(), {"until": f"/c1 c2/.test({SEEN})", "ms": 30000}, {"eval": f"{VALUE}"}, self.dictate(), self.done("Look here. " + self.EXACT), text="Look here.")
        self.assertEqual(got[0], "Look here.")
        self.assertGreater(len(service.asked), 1)

    def test_off_nothing_goes_to_the_hub_but_the_recording(self):
        self.live = False
        got = self.open(self.dictate(), {"until": self.dz_rec(self.VT_DICT), "ms": 8000}, {"sleep": 1200}, self.dictate(), self.done("Look here. " + self.EXACT),
                        {"eval": "[R.filter((r) => r[0].startsWith('/api/voice')).map((r) => [r[0], 'draft' in r[1]]), !!document.querySelector('.vd-mirror')]"}, text="Look here.")
        self.assertEqual(got[-1], [[["/api/voice", False]], False])


def load_tests(loader, _standard, _pattern):
    """Only the own tests: the inherited ones run in their own module."""
    return unittest.TestSuite(LiveDictation(n) for n in LiveDictation.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
