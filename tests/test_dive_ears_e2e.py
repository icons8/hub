"""The ears of voice control in Chrome (modules/web/bundled/dive/ears.js), as they are: a tone made on the page stands for the
microphone, and the test stands for the hub (POST /api/dive/sound, GET /api/dive/events). The sound goes to the hub all the
time the microphone is on, not a phrase cut out by the loudness; what was said comes back from the hub, and every sound of
the page ends in its text or in the word that it was not made out."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from tests import test_dive_e2e as D
from tests.fakes import cut

# pieces — what the page sent: [n, bytes of the sound, speaking, begun, the sample it begins at, ms the voice is still]; told — what the ears told; tell(event) — the hub's word
EARS = {"eval": """(async () => {
  const sound = new AudioContext({ sinkId: { type: 'none' } }), out = sound.createMediaStreamDestination(), tone = sound.createOscillator(), loud = sound.createGain();
  tone.frequency.value = 300; loud.gain.value = 0; tone.connect(loud); loud.connect(out); tone.start();
  window.beep = (ms) => { loud.gain.setValueAtTime(0.5, sound.currentTime); loud.gain.setValueAtTime(0, sound.currentTime + ms / 1000); };
  // the microphone the system has now (window.dev), as the browser names it: a stream of its own for every asking
  window.dev = 'desk'; window.opened = []; window.tracks = [];
  navigator.mediaDevices.getUserMedia = async () => {
    if (window.nomic) throw new DOMException('no microphone', 'NotFoundError');
    const stream = out.stream.clone(), track = stream.getAudioTracks()[0], group = dev;
    track.getSettings = () => ({ groupId: group });
    Object.defineProperty(track, 'label', { value: 'the ' + group + ' microphone' });
    opened.push(group); tracks.push(track);
    return stream;
  };
  navigator.mediaDevices.enumerateDevices = async () => [{ kind: 'audioinput', deviceId: 'default', groupId: dev, label: 'Default - the ' + dev + ' microphone' }];
  window.pieces = []; window.requests = []; window.asked = 0; window.failed = 0; window.flying = 0; window.most = 0; window.told = []; window.events = []; window.waiting = null; window.refuse = null;
  window.tell = (e) => { events.push(e); waiting?.(); };
  window.begun = window.begun0 || { status: 200, body: { run: 'r1', v: 6, wait: 1 } };
  const real = window.fetch, as = (a) => Promise.resolve(new Response(JSON.stringify(a.body), { status: a.status }));
  window.fetch = (u, o) => {
    u = String(u);
    if (u === '/api/dive/start') return as(begun);
    if (u.startsWith('/api/dive/events')) {   // waits for the next word of the hub, as the hub's own does
      const after = Number(new URL(u, location.href).searchParams.get('after'));
      return new Promise((ok) => { const go = () => { if (events.length <= after) return; waiting = null; ok(new Response(JSON.stringify({ events: events.slice(after), next: events.length }))); }; waiting = go; go(); });
    }
    if (u === '/api/dive/stop' || u === '/api/dive/log') return as({ status: 200, body: {} });
    if (u !== '/api/dive/sound') return real(u, o);
    const b = JSON.parse(o.body); asked += 1;
    // a way that fails: the request hangs till it is given up, does not get there, or the hub's server answers with an error
    if (window.hang === asked) return new Promise((ok, no) => o.signal?.addEventListener('abort', () => no(new DOMException('given up', 'AbortError'))));   // (no way to give it up - it hangs for ever)
    if (window.fail > 0) { window.fail -= 1; return Promise.reject(new TypeError('no network')); }
    if (performance.now() < (window.out || 0)) { failed += 1; return Promise.reject(new TypeError('no network')); }   // ... or there is no way for a while
    if (window.bad > 0) { window.bad -= 1; return as({ status: 502, body: {} }); }
    requests.push(b.pieces.length); flying += 1; most = Math.max(most, flying);
    for (const x of b.pieces) pieces.push([x.n, x.adpcm ? x.size * 2 : atob(x.pcm || '').length, x.speaking, x.begun, x.at ?? null, x.still, x.bare ? atob(x.bare).length : 0, x.adpcm ? atob(x.adpcm).length : 0, x.last ? 1 : 0]);
    return new Promise((ok) => setTimeout(() => { flying -= 1; ok(as(refuse || { status: 200, body: { ok: true } })); }, window.slow || 0));
  };
  const ears = await import('/ext/dive/ears.js');
  window.X = ears.createEars({ speech: (on) => told.push(on ? 'on' : 'off'), final: (text) => told.push(['final', text]), missed: (all, text) => told.push(text ? ['missed', text] : 'missed'),
    words: (e) => told.push(['words', e.text]), over: (why) => told.push(['over', why]), part() {}, line() {} });
  window.started = [await X.start()];
})(), 1"""}


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Ears(D.Dive):
    CHROME_FLAGS = ("--autoplay-policy=no-user-gesture-required",)   # the sound of a page nobody pressed runs

    def hears(self, *steps, begun=None):
        got = self.page(*self.at(), *([D.js(f"window.begun0 = {begun}")] if begun else []), EARS, {"until": "!!window.started", "ms": 8000}, {"sleep": 400}, *steps)
        return [g["eval"] for g in got if isinstance(g.get("eval"), list)]

    def test_the_sound_goes_to_the_hub_all_the_time_and_the_voice_is_only_told_of(self):
        # the hearing before sent a phrase when the loudness said it had ended: alone, a short one came back in another language
        got = self.hears({"sleep": 1200}, {"eval": "[started[0], pieces.length > 2, pieces.every((p) => p[2] === false && p[3] === 0)]"},   # silence is sent too
                         D.js("beep(500)"), {"until": "told.includes('off')", "ms": 6000}, {"sleep": 600},
                         {"eval": "[pieces.map((p) => p[0]).every((n, i) => n === i), pieces.every((p) => p[1] === 3200), pieces.some((p) => p[2] && p[3] === 1), "
                                  "pieces.at(-1)[2], pieces.at(-1)[3], told.filter((x) => x === 'on' || x === 'off')]"})
        # numbered in order, a tenth of a second each (16 kHz, 16 bits); the voice is a mark on the pieces, the first sound of the page
        self.assertEqual(got, [["", True, True], [True, True, True, False, 1, ["on", "off"]]])

    def test_a_busy_page_loses_no_sound_and_tells_the_voice_by_the_sounds_own_clock(self):
        # the sound was taken in the page's own thread, and the voice was told by a timer of it: on a page busy with hundreds of
        # sessions the speech came to the hub torn, and its beginning and end were marked where the timer happened to run
        busy = D.js("setInterval(() => { const t = performance.now(); while (performance.now() - t < 300); }, 400)")
        got = self.hears(busy, {"sleep": 1000}, D.js("beep(500)"), {"until": "told.includes('off')", "ms": 15000}, {"sleep": 1200},
                         {"eval": "[pieces.every((p) => p[1] === 3200), pieces.every((p, i) => !i || p[4] === pieces[i - 1][4] + 1600), "
                                  "pieces.filter((p) => p[2]).length, Math.max(...pieces.filter((p) => p[2]).map((p) => p[5])), told.filter((x) => x === 'on' || x === 'off')]"})
        whole, in_a_row, voiced, still, told = got[0]
        self.assertEqual((whole, in_a_row, told), (True, True, ["on", "off"]))   # every piece whole, each where the one before ended
        # half a second of voice and the 700 ms the gate waits after it: the pieces marked as voice are those, by the sound itself
        self.assertTrue(8 <= voiced <= 16 and still <= 800, (voiced, still))

    def test_what_was_said_comes_from_the_hub_as_it_grows_and_every_sound_ends_in_its_text_or_is_missed(self):
        got = self.hears(D.js("beep(400)"), {"until": "told.includes('on')", "ms": 4000}, D.js("tell({ k: 'words', text: 'open' })"), D.js("tell({ k: 'said', text: 'open maps' })"),
                         {"until": "told.some((x) => x[0] === 'final')", "ms": 4000}, D.js("tell({ k: 'missed' })"), D.js("tell({ k: 'said', text: '' })"),
                         {"until": "told.filter((x) => x[0] === 'final').length === 2", "ms": 4000}, {"eval": "[told.filter((x) => x !== 'on' && x !== 'off')]"})
        self.assertEqual(got, [[[["words", "open"], ["final", "open maps"], "missed", ["final", ""]]]])

    def test_a_sound_the_page_gave_up_has_had_its_end_and_what_comes_of_it_later_is_dropped(self):
        # the page waited its time and said "not made out"; the text of that sound came after it and was done as a phrase
        got = self.hears(D.js("beep(400)"), {"until": "told.includes('off')", "ms": 6000}, D.js("X.lose()"),
                         D.js("tell({ k: 'said', text: 'send it', sound: 1 })"), D.js("tell({ k: 'missed', sound: 1 })"),
                         D.js("tell({ k: 'missed', sound: 2, text: 'the first part' })"), D.js("tell({ k: 'said', text: 'stop', sound: 3 })"),
                         {"until": "told.some((x) => x[0] === 'final')", "ms": 4000}, {"eval": "[told.filter((x) => x !== 'on' && x !== 'off')]"})
        self.assertEqual(got, [[[["missed", "the first part"], ["final", "stop"]]]])   # (the beginning of a long one comes with its "missed")

    def test_a_voice_that_began_before_a_send_was_due_is_not_missed_while_the_page_is_busy(self):
        # the countdown of a send waits until the sound past its end has been looked through (send.js, `until`). That moment
        # was taken when the message about the sound was read, though it had waited for a busy page: the "stop" said in time
        # was still in the queue behind it, and the send went. A voice begins 20 ms before the end; the page is busy from
        # the end on: either the voice is heard by then, or the sound is not looked through that far - never neither
        go = """(() => { window.R = []; const nap = (ms) => new Promise((r) => setTimeout(r, ms));
          const one = async (busy) => { told.length = 0; await nap(1300); beep(600); await nap(20);
            const end = performance.now();
            setTimeout(() => { const s = performance.now(); while (performance.now() - s < busy); }, 0);
            while (X.until() < end + 150 && performance.now() < end + 500) await nap(20);
            R.push(X.until() < end + 150 ? 'deaf' : told.includes('on') ? 'heard' : 'SENT');
            await nap(1200); };
          (async () => { for (let i = 0; i < 2; i += 1) for (const b of [200, 300, 400]) await one(b); window.DONE = 1; })(); return 1; })()"""
        got = self.hears({"eval": go}, {"until": "!!window.DONE", "ms": 40000}, {"eval": "[R]"})
        self.assertEqual((len(got[-1][0]), "SENT" in got[-1][0]), (6, False), got[-1][0])

    def test_where_the_owner_keeps_the_talks_the_microphone_goes_along_with_nothing_done_to_it(self):
        # the hub heard something else than was said, and nothing told whether the microphone or the browser's doing (the echo
        # and the noise taken out, the loudness set) had made it so. With the trace on, the same moments go along untouched
        got = self.hears({"sleep": 1500}, {"eval": "[pieces.slice(4).every((p) => p[6] === 3200), told.filter((x) => x[0] === 'over')]"},
                         begun="{ status: 200, body: { run: 'r1', v: 6, wait: 1, trace: true } }")
        self.assertEqual(got, [[True, []]])
        got = self.hears({"sleep": 1200}, {"eval": "[pieces.length > 2, pieces.some((p) => p[6])]"})   # by default nothing of it leaves the page
        self.assertEqual(got, [[True, False]])

    WHOLE = "(() => { const n = pieces.map((p) => p[0]); return [n.length > %d, n.every((v, i) => v === i)]; })()"

    def test_a_request_that_hangs_is_given_up_and_the_sound_goes_on_with_nothing_of_it_lost(self):
        # one request is on its way at a time, and it had no time of its own: the network changed, the fourth request never
        # answered - and no sound reached the hub any more. It is given up, sent again, and the queue goes on
        got = self.hears(D.js("window.hang = asked + 2"), {"sleep": 11500}, {"eval": self.WHOLE % 60}, {"eval": "[asked > hang]"})
        self.assertEqual(got, [[True, True], [True]])   # every piece is there, each once, in its order; and one request did hang

    def test_a_request_that_did_not_get_there_is_sent_again_whole(self):
        # the pieces of a request that failed were lost with it - up to four seconds of speech on a slow way, and the hub put
        # silence there: "do not send it to maps" could come without its "not"
        for how in ("window.fail = 1", "window.bad = 1"):
            with self.subTest(how=how):
                got = self.hears(D.js("window.slow = 500"), {"sleep": 1200}, D.js(how), {"sleep": 4000}, {"eval": self.WHOLE % 25}, {"eval": "[Math.max(...requests) > 3]"})
                self.assertEqual(got, [[True, True], [True]])

    def test_a_way_that_is_gone_for_some_seconds_loses_no_sound_and_is_not_tried_all_the_time(self):
        # a request that failed went again with the very next piece, a tenth of a second later: its three tries were over in a
        # third of a second, and a tunnel that fell for two seconds took the speech of them with it; a hub that did not answer
        # was asked ten times a second. It is tried after a pause, for as long as its pieces wait
        got = self.hears(D.js("window.out = performance.now() + 5000"), {"sleep": 8000}, {"eval": self.WHOLE % 60}, {"eval": "[failed > 2, failed < 12]"})
        self.assertEqual(got, [[True, True], [True, True]])   # every piece is there, each once, in its order

    def test_the_sound_is_squeezed_in_the_phone_app_and_goes_as_it_is_on_a_computer(self):
        # four times less traffic where it is the phone's network; on a computer nothing of what was said is given up for it
        got = self.hears({"sleep": 1200}, {"eval": "[pieces.length > 2, pieces.every((p) => p[1] === 3200 && p[7] === 0)]"})
        self.assertEqual(got, [[True, True]])
        got = self.page(*self.at(), D.js("document.documentElement.classList.add('in-app')"), EARS, {"until": "!!window.started", "ms": 8000}, {"sleep": 1500},
                        {"eval": "[pieces.length > 2, pieces.every((p) => p[1] === 3200 && p[7] === 803)]"})   # 1600 samples in 800 bytes and 3 of their state
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[True, True]])

    def test_on_a_slow_way_the_pieces_go_together_one_request_at_a_time(self):
        # a phone through a tunnel: a request a piece, ten a second, each half a second on its way - they filled every
        # connection of the page and the sound came to the hub half a minute late. One request is on its way at a time, and
        # what came meanwhile goes in the next
        got = self.hears(D.js("window.slow = 600"), {"sleep": 3500},
                         {"eval": "[most, requests.length < pieces.length / 3, Math.max(...requests) > 3, pieces.every((p, i) => p[0] === i), pieces.every((p, i) => !i || p[4] === pieces[i - 1][4] + 1600)]"})
        self.assertEqual(got, [[1, True, True, True, True]])   # ... and nothing of the sound is lost or out of its order

    HAND = "import('/static/js/recorder.js').then((m) => { window.REC = m.V; REC.opening = %s; return 1; })"   # the microphone of a field is pressed, or let go

    def test_while_the_person_records_by_hand_the_voice_does_not_listen(self):
        # the voice was on and they held the microphone of the field to dictate: the same words went twice, as dictated and
        # as said to the voice
        got = self.hears({"eval": self.HAND % "true"}, {"sleep": 500}, D.js("(window.at = pieces.length, told.length = 0, beep(1200))"), {"sleep": 1800},
                         {"eval": "[told, pieces.length - at]"}, {"eval": self.HAND % "false"}, {"sleep": 500}, D.js("beep(1200)"),
                         {"until": "told.includes('on')", "ms": 5000}, {"eval": "[told.includes('on'), pieces.length > at + 3]"})
        self.assertEqual(got[-2:], [[[], 0], [True, True]])   # nothing heard and nothing sent meanwhile; it listens again by itself

    def test_words_begun_before_the_press_are_the_dictations_and_the_voice_makes_nothing_of_them(self):
        # neither a phrase for the model nor "not made out": the sound has its end, with no words, and what the hub makes of
        # it later is dropped. What was said and ended before the press is the voice's own, as it was
        got = self.hears(D.js("beep(900)"), {"until": "told.includes('off')", "ms": 5000}, D.js("beep(4000)"), {"until": "told.filter((x) => x === 'on').length === 2", "ms": 5000},
                         {"sleep": 300}, {"eval": self.HAND % "true"}, {"until": "told.some((x) => x[0] === 'final')", "ms": 5000},
                         D.js("(tell({ k: 'said', text: 'open maps', sound: 1 }), tell({ k: 'said', text: 'the words of the dictation', sound: 2 }))"), {"sleep": 500},
                         {"eval": "[told.filter((x) => x !== 'on' && x !== 'off')]"})
        self.assertEqual(got[-1], [[["final", ""], ["final", "open maps"]]])

    SWAP = D.js("(window.at = pieces.length, window.dev = 'headset', navigator.mediaDevices.dispatchEvent(new Event('devicechange')))")
    TAKEN = {"until": "opened.length === 2 && pieces.length > at + 5", "ms": 8000}

    def test_the_microphone_follows_the_system_when_another_one_becomes_its_own(self):
        # the voice was turned on with the laptop's own microphone, a headset was put on: the browser kept the stream it had
        # opened, the person spoke into a microphone the voice did not hear, and had to turn the voice off and on
        got = self.hears({"sleep": 700}, self.SWAP, self.TAKEN,
                         {"eval": "[opened, X.device(), told.some((x) => x[0] === 'over'), tracks[0].readyState, pieces.slice(at).every((p, i, all) => !i || p[0] === all[i - 1][0] + 1)]"})
        self.assertEqual(got, [[["desk", "headset"], "the headset microphone", False, "ended", True]])   # ... with no word of the plate, and the old one let go

    def test_a_microphone_taken_anew_while_the_page_is_not_seen_stays_deaf_till_it_is(self):
        # another tab is in front and a headset is put on: the new microphone was open, and the room was heard and acted on
        got = self.hears({"sleep": 700}, D.js("X.hear(false)"), {"sleep": 500}, self.SWAP, {"until": "opened.length === 2 && X.device().includes('headset')", "ms": 8000},
                         D.js("(window.at = pieces.length, beep(1000))"), {"sleep": 1500}, {"eval": "[tracks[1].enabled, pieces.length - at]"},
                         D.js("X.hear(true)"), {"until": "pieces.length > at + 3", "ms": 5000}, {"eval": "[tracks[1].enabled]"})
        self.assertEqual(got, [[False, 0], [True]])

    def test_what_was_being_said_into_the_microphone_that_goes_has_its_end(self):
        # its text comes as it is: the sound of the new microphone is not put to it as one phrase
        got = self.hears(D.js("beep(4000)"), {"until": "told.includes('on')", "ms": 5000}, {"sleep": 400}, self.SWAP, self.TAKEN,
                         {"eval": "[told.filter((x) => x === 'on' || x === 'off').slice(0, 2), pieces.slice(at).filter((p) => p[8]).length >= 1]"})
        self.assertEqual(got, [[["on", "off"], True]])

    def test_a_microphone_that_is_gone_is_replaced_and_with_none_left_the_voice_goes_off(self):
        gone = D.js("(window.at = pieces.length, window.dev = 'desk 2', tracks.at(-1).dispatchEvent(new Event('ended')))")
        got = self.hears({"sleep": 700}, gone, self.TAKEN, {"eval": "[opened, told.some((x) => x[0] === 'over')]"},
                         D.js("(window.nomic = true, tracks.at(-1).stop(), tracks.at(-1).dispatchEvent(new Event('ended')))"),
                         {"until": "told.some((x) => x[0] === 'over')", "ms": 5000}, {"eval": "[told.filter((x) => x[0] === 'over')[0]]"})
        self.assertEqual(got, [[["desk", "desk 2"], False], [["over", "mic_none"]]])

    def test_a_hub_that_takes_no_sound_any_more_turns_the_voice_off_with_its_reason(self):
        got = self.hears(D.js("window.refuse = { status: 409, body: { error: 'over', why: 'over' } }"), {"until": "told.some((x) => x[0] === 'over')", "ms": 5000},
                         {"eval": "[told.filter((x) => x[0] === 'over')[0]]"})
        self.assertEqual(got, [[["over", "over"]]])

    def test_a_server_of_the_release_before_is_told_as_old(self):
        # it wants a WebRTC offer first and names no reason: the plate said that the voice did not connect
        got = self.hears({"eval": "[started[0]]"}, begun="{ status: 400, body: { error: 'sdp' } }")
        self.assertEqual(got, [["old"]])
        got = self.hears({"eval": "[started[0]]"}, begun="{ status: 200, body: { run: 'r1', v: 5 } }")   # the hearing by phrases
        self.assertEqual(got, [["old"]])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the plate, and they run in their own module."""
    return unittest.TestSuite(Ears(n) for n in Ears.__dict__ if n.startswith("test"))
