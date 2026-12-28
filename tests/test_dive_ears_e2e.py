"""The ears of voice control in Chrome (modules/web/bundled/dive/ears.js), as they are: a tone made on the page stands for the
microphone, and the test answers for the hub's recognition (POST /api/dive/heard). Every sound ends in its text or in the word
that it was not made out: a recognition that failed is not a sound without words, and a short word is not a click."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from tests import test_dive_e2e as D
from tests.fakes import cut

# heard — the sizes of the recordings sent; told — what the ears told; answers(n) — how the n-th recording is answered:
# { status, body }, or nothing — no answer ever comes
EARS = {"eval": """(async () => {
  const sound = new AudioContext({ sinkId: { type: 'none' } }), out = sound.createMediaStreamDestination(), tone = sound.createOscillator(), loud = sound.createGain();
  tone.frequency.value = 300; loud.gain.value = 0; tone.connect(loud); loud.connect(out); tone.start();
  window.beep = (ms) => { loud.gain.setValueAtTime(0.5, sound.currentTime); loud.gain.setValueAtTime(0, sound.currentTime + ms / 1000); };
  navigator.mediaDevices.getUserMedia = async () => out.stream;
  window.heard = []; window.told = []; window.answers = () => ({ status: 200, body: { text: 'yes' } });
  window.begun = { status: 200, body: { run: 'r1', v: 4, wait: 1 } };
  const real = window.fetch, as = (a) => Promise.resolve(new Response(JSON.stringify(a.body), { status: a.status }));
  window.fetch = (u, o) => {
    u = String(u);
    if (u === '/api/dive/start') return as(begun);
    if (u.startsWith('/api/dive/events')) return new Promise(() => {});
    if (u === '/api/dive/stop' || u === '/api/dive/log') return as({ status: 200, body: {} });
    if (u !== '/api/dive/heard') return real(u, o);
    heard.push(atob(JSON.parse(o.body).wav).length);
    const a = answers(heard.length);
    return a ? as(a) : new Promise((_, no) => o.signal.addEventListener('abort', () => no(new DOMException('gone', 'AbortError'))));
  };
  const ears = await import('/ext/dive/ears.js');
  window.X = ears.createEars({ speech: (on) => told.push(on ? 'on' : 'off'), final: (text) => told.push(['final', text]), missed: () => told.push('missed'),
    over: (why) => told.push(['over', why]), part() {}, line() {} });
  window.started = [await X.start()];
})(), 1"""}
ENDS = "told.filter((x) => x === 'missed' || x[0] === 'final')"   # how the sounds ended, in their order


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Ears(D.Dive):
    CHROME_FLAGS = ("--autoplay-policy=no-user-gesture-required",)   # the sound of a page nobody pressed runs

    def hears(self, *steps, begun=None):
        got = self.page(*self.at(), *([D.js(f"window.begun0 = {begun}")] if begun else []),
                        {"eval": EARS["eval"].replace("window.begun = {", "window.begun = window.begun0 || {")}, {"until": "!!window.started", "ms": 8000}, {"sleep": 400}, *steps)
        return [g["eval"] for g in got if isinstance(g.get("eval"), list)]

    def test_a_short_word_is_sent_to_be_made_out_and_a_click_is_not(self):
        # a "no" of a quarter of a second was dropped as a knock: said while an answer counted down, it stopped nothing
        got = self.hears({"eval": "[started[0], X.patience()]"}, D.js("beep(240)"), {"until": f"{ENDS}.length === 1", "ms": 6000}, {"eval": f"[heard.length, heard[0] > 30000, {ENDS}]"},
                         D.js("beep(15)"), {"sleep": 2500}, {"eval": f"[heard.length, {ENDS}.filter((x) => x === 'missed').length]"})
        self.assertEqual(got, [["", 6000], [1, True, [["final", "yes"]]], [1, 0]])   # the wait is the server's own and 5 s more

    def test_a_phrase_the_recognition_failed_on_is_not_a_sound_without_words(self):
        # it was told as "": the page took a "no" that was not made out for a cough and let the answer before it go
        got = self.hears(D.js("window.answers = () => ({ status: 409, body: { error: 'failed', why: 'failed' } })"), D.js("beep(400)"), {"until": f"{ENDS}.length === 1", "ms": 6000},
                         D.js("window.answers = () => ({ status: 200, body: { text: '' } })"), D.js("beep(400)"), {"until": f"{ENDS}.length === 2", "ms": 6000}, {"eval": f"[{ENDS}, told.filter((x) => x[0] === 'over')]"})
        self.assertEqual(got, [[["missed", ["final", ""]], []]])   # the second is a sound without words: the recognition said so

    def test_a_text_that_never_comes_is_waited_for_as_long_as_the_server_may_take_and_then_is_not_made_out(self):
        got = self.hears(D.js("window.answers = (n) => (n === 1 ? null : { status: 200, body: { text: 'two' } })"), D.js("beep(400)"), {"until": "heard.length === 1", "ms": 6000},
                         {"sleep": 1500}, D.js("beep(400)"), {"until": "heard.length === 2", "ms": 6000}, {"sleep": 1500}, {"eval": f"[{ENDS}]"},   # the second text is here and waits for its turn
                         {"until": f"{ENDS}.length === 2", "ms": 9000}, {"eval": f"[{ENDS}]"})
        self.assertEqual(got, [[[]], [["missed", ["final", "two"]]]])

    def test_a_server_of_the_release_before_is_told_as_old(self):
        # it wants a WebRTC offer first and names no reason: the plate said that the voice did not connect
        got = self.hears({"eval": "[started[0]]"}, begun="{ status: 400, body: { error: 'sdp' } }")
        self.assertEqual(got, [["old"]])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the plate, and they run in their own module."""
    return unittest.TestSuite(Ears(n) for n in Ears.__dict__ if n.startswith("test"))
