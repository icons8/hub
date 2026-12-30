"""The page's way to the draft of a dictation (modules/web/draftweb.py): the pieces of the sound in their order, one recording
at a time, and a draft that is over before the exact recognition starts."""
import tests  # noqa: F401 — keep the machine's settings out
import base64
import unittest
from unittest import mock

from modules.voice import draft, stream
from modules.web import draftweb, micweb, settings
from tests import waiting

A, B = "a" * 16, "b" * 16
PIECE = base64.b64encode(b"\x01\x00" * 1600).decode()


class Words:
    """A draft that counts its pieces: a word each."""
    def __init__(self):
        self.fed, self.why, self.silent, self.log = [], "", 0, []

    def feed(self, pcm, still):
        self.fed.append((len(pcm), still))

    def text(self):
        return " ".join(f"w{i + 1}" for i in range(len(self.fed)))

    def off(self):
        return self.why

    def quiet(self):
        return self.silent

    def passes(self):
        return "0 passes"

    def stop(self):
        self.why = self.why or "stopped"
        self.log.append("stop")


class Page(unittest.TestCase):
    def setUp(self):
        self.made, self.cfg = [], {"voice": {"live": True}}
        self.web = mock.Mock(state_dir="/nowhere", config=lambda: self.cfg)

        def opener(cfg, state):
            return lambda: self.made.append(Words()) or self.made[-1]
        for p in (mock.patch.object(draft, "opener", opener), mock.patch.object(draftweb.voice, "enabled", lambda cfg, state=None: True),
                  mock.patch.object(draftweb, "_now", None), mock.patch.object(draftweb, "_over", [])):
            p.start()
            self.addCleanup(p.stop)

    def say(self, id_, *numbers, still=0):
        code, got = draftweb.act(self.web, {"id": id_, "pieces": [{"n": n, "pcm": PIECE, **({} if still is None else {"still": still})} for n in numbers]})
        self.assertEqual(code, 200, got)
        return got

    def test_pieces_come_in_order_and_one_sent_again_is_taken_once(self):
        self.assertEqual(self.say(A, 0, still=None), {"text": "w1"})
        self.assertEqual(self.say(A, 0, 1, 2), {"text": "w1 w2 w3"})   # the answer to the request before did not get there
        self.assertEqual(self.made[0].fed, [(3200, None), (3200, 0), (3200, 0)])

    def test_a_lost_piece_ends_the_draft_and_keeps_its_words(self):
        self.say(A, 0, 1)
        self.assertEqual(self.say(A, 3), {"text": "w1 w2", "off": "gap"})
        self.assertEqual(self.made[0].log, ["stop"])
        self.assertEqual(self.say(A, 4), {"text": "", "off": "over"})   # and it does not begin anew
        self.assertEqual(len(self.made), 1)

    def test_one_recording_has_the_draft_until_its_page_is_silent(self):
        self.say(A, 0)
        self.assertEqual(self.say(B, 0), {"text": "", "off": "busy"})
        self.made[0].silent = draftweb.LEFT + 1   # the page of the first one was reloaded
        self.assertEqual(self.say(B, 0), {"text": "w1"})
        self.assertEqual((self.made[0].log, len(self.made)), (["stop"], 2))

    def test_the_draft_is_over_before_the_exact_recognition_starts(self):
        self.say(A, 0)
        seen = []
        self.web.transcribe = lambda body: seen.append(list(self.made[0].log)) or (200, {"text": "exact"})
        self.assertEqual(draftweb.exact(self.web, {"data": "", "draft": A}), (200, {"text": "exact"}))
        self.assertEqual(seen, [["stop"]])
        self.assertEqual(self.say(A, 1), {"text": "", "off": "over"})   # a request of it that was on its way does not hold the lock again

    def test_a_stop_that_overtakes_the_first_piece_holds(self):
        self.assertEqual(draftweb.act(self.web, {"id": A, "stop": True}), (200, {"ok": True}))
        self.assertEqual(self.say(A, 0)["off"], "over")
        self.assertEqual(self.made, [])

    def test_why_the_recognition_gave_up_is_told_with_the_words(self):
        self.say(A, 0)
        self.made[0].why = "slow"
        self.assertEqual(self.say(A, 1), {"text": "w1 w2", "off": "slow"})
        self.assertEqual(self.say(B, 0), {"text": "w1"})   # it holds nothing any more: the next recording has its own

    def test_off_there_is_no_draft_and_no_word_of_it_in_the_snapshot(self):
        self.assertEqual(draftweb.field(self.web, self.cfg, True), {"voice_draft": True})
        self.assertEqual(draftweb.field(self.web, self.cfg, False), {})
        for cfg in ({}, {"voice": {}}, {"voice": {"live": "yes"}}):
            self.cfg = cfg
            self.assertEqual(draftweb.field(self.web, cfg, True), {})
            self.assertEqual(self.say(A, 0), {"text": "", "off": "disabled"})
        self.assertEqual(self.made, [])

    def test_a_recognition_that_gives_no_draft_says_so_in_the_snapshot(self):
        with mock.patch.object(draft, "opener", lambda cfg, state: None):
            self.assertEqual(draftweb.field(self.web, self.cfg, True), {})
            self.assertEqual(self.say(A, 0)["off"], "disabled")

    def test_the_setting_is_there_where_the_recognition_can_and_is_off(self):
        rows = lambda: [r for r in settings.view({}, {}, "en") if r["key"] == "voice.live"]
        with mock.patch.object(draft, "opener", lambda cfg, state=None: object):
            row, = rows()
            self.assertEqual((row["value"], row["place"], row["kind"]), (False, "module:voice", "bool"))
        with mock.patch.object(draft, "opener", lambda cfg, state=None: None):
            self.assertEqual(rows(), [])

    def test_what_is_no_sound_is_refused(self):
        for body in ({}, {"id": "../x", "pieces": []}, {"id": A}, {"id": A, "pieces": []}, {"id": A, "pieces": ["x"]}, {"id": A, "pieces": [{"n": 0}]},
                     {"id": A, "pieces": [{"n": -1, "pcm": PIECE}]}, {"id": A, "pieces": [{"n": True, "pcm": PIECE}]}, {"id": A, "pieces": [{"n": 0, "pcm": "?"}]},
                     {"id": A, "pieces": [{"n": 0, "pcm": "A" * (micweb.PCM_MAX + 4)}]}, {"id": A, "pieces": [{"n": 0, "adpcm": PIECE}]}):
            self.assertEqual(draftweb.act(self.web, body)[0], 400, str(body)[:80])
        self.assertEqual(self.made, [])


class Steady(unittest.TestCase):
    """What the person sees of what the recognition gives on the way (draft.Steady)."""
    def seen(self, *texts):
        s, out = draft.Steady(), []
        for t in texts:
            s.end(t[1]) if isinstance(t, tuple) else s.words(t)
            out.append(s.text())
        return out

    def test_a_phrase_that_flips_between_languages_does_not_flip_on_the_screen(self):
        # as it came, a phrase of two languages was rewritten three times over in front of the person
        got = self.seen("sdelai rebase", "\u03ba\u03ac\u03bd\u03b5 rebase \u03c3\u03c4\u03bf", "sdelai rebase na main", "\u03ba\u03ac\u03bd\u03b5 rebase \u03c3\u03c4\u03bf main",
                        "\u03ba\u03ac\u03bd\u03b5 rebase \u03c3\u03c4\u03bf main \u03ba\u03b1\u03b9 open", "\u03ba\u03ac\u03bd\u03b5 rebase \u03c3\u03c4\u03bf main \u03ba\u03b1\u03b9 open it")
        self.assertEqual(got[:4], [""] * 4)
        self.assertTrue(got[5].startswith("\u03ba\u03ac\u03bd\u03b5 rebase \u03c3\u03c4\u03bf main \u03ba\u03b1\u03b9 open"), got)
        shown = [g.split() for g in got]
        self.assertTrue(all(b[:len(a)] == a for a, b in zip(shown, shown[1:])), got)   # what was shown stays

    def test_a_word_two_passes_agree_on_is_never_changed(self):
        got = self.seen("one two", "one two three four", "One too three four five", "one two three for five six")
        self.assertEqual(got[1].split()[:2], ["one", "two"])
        self.assertEqual(got[-1].split()[:3], ["one", "two", "three"])

    def test_an_end_gives_all_its_words_and_one_not_made_out_keeps_what_was_seen(self):
        self.assertEqual(self.seen("one two three", "one two three", ("end", "one two three."))[-1], "one two three")
        got = self.seen("one two three", "one two three four five", ("end", None), "six", "six seven")
        self.assertEqual(got[2], got[1])
        self.assertTrue(got[-1].startswith(got[1]) and "six" in got[-1], got)


class Dictation(unittest.TestCase):
    """A pause is no end of a dictation, and does not interrupt the pass on its way (draft.Draft over stream.Stream)."""
    def test_a_pause_does_not_end_the_thought_and_a_long_silence_does(self):
        with mock.patch.object(stream, "Stream") as made:
            d = draft.Draft(mock.Mock(off="", tempo={}))
            d.feed(b"\0\0", None)
            d.feed(b"\0\0", 0)
            d.feed(b"\0\0", 5000)
            d.feed(b"\0\0", 10_000)
        told = [c.args for c in made.return_value.feed.call_args_list]
        self.assertEqual(told, [(b"\0\0", False, 0), (b"\0\0", True, 0), (b"\0\0", True, 5000), (b"\0\0", False, 10_000)])

    def test_the_words_go_on_after_minutes_of_thinking(self):
        # the stream gives up what it has not made out for a minute and a half; with no end of the first words a dictation held
        # through a long silence showed nothing more, and said nothing of it
        ears = mock.Mock(off="", tempo={}, hear=lambda pcm, cancel, until: " ".join(f"w{i + 1}" for i in range(len(pcm) // 32000)))
        d = draft.Draft(ears)
        self.addCleanup(d.stop)
        for i in range(40):
            d.feed(b"\0\x10" * 1600, 0)
        self.assertTrue(waiting.until(lambda: d.feed(b"\0\x10" * 1600, 0) or d.text()))
        for i in range(1200):
            d.feed(bytes(3200), (i + 1) * 100)
            if i == 101:   # (in the test the minutes go by at once: the thought has the time it has in life to end)
                self.assertTrue(waiting.until(lambda: d._stream._from is None))
        seen = d.text()
        self.assertTrue(waiting.until(lambda: d.feed(b"\0\x10" * 1600, 0) or len(d.text()) > len(seen) + 3), d.text())


if __name__ == "__main__":
    unittest.main()
