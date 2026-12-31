"""The sound of a talk with voice control as one stream (modules/voice/stream.py). The hearing before it cut every sound
out by the loudness and made it out alone: a short phrase came back in another language or empty. Now what is said is made
out again and again together with the speech before it, and only the new part of the text is told. The danger of that is
its own: a text told twice, or cut in the wrong place, when the same sound is made out anew. The recognition of these
tests reads the words out of the sound itself, so whatever sound it is given, in whatever order the requests come back,
the text told must be what was said, once."""
import tests  # noqa: F401 — keep the machine's settings out
import array
import itertools
import math
import threading
import time
import unittest
from unittest import mock

from modules.voice import stream

PIECE = 4000   # samples: a quarter of a second
LEVEL = stream.level   # the stream's own; the sounds of these tests are numbers that stand for words, not loudness


def setUpModule():
    stream.level = bytes


def tearDownModule():
    stream.level = LEVEL
WORDS = ["", "open", "the", "last", "file", "logs", "no", "second", "tell", "maps", "to", "wait", "yes", "stop", "please", "now", "go", "do", "not", "send"]


def sound(*said):
    """The pieces of a microphone: (pcm, speaking, still ms). A word is a piece of its own number; "-" - a piece of silence;
    the voice is told as sounding for three pieces after its last word, as the page's gate tells it."""
    out, quiet = [], 99
    for w in said:
        quiet = 0 if w != "-" else quiet + 1
        out.append((array.array("h", [WORDS.index(w) if w != "-" else 0] * PIECE).tobytes(), quiet < 3, quiet * 250 + (0 if w == "-" else 0)))
    return out


def drawl(*said, word=0.75, gap=0.25):
    """The pieces of a voice that goes on with no pause the gate would notice: a word sounds for most of `word` s, and for
    `gap` s between two words it is quiet, as speech is."""
    a = array.array("h")
    for w in said:
        a.extend([WORDS.index(w)] * int((word - gap) * stream.RATE))
        a.extend([0] * int(gap * stream.RATE))
    return [(a[i:i + PIECE].tobytes(), True, 0) for i in range(0, len(a), PIECE)]


def read(pcm):
    """What the recognition makes of a sound: its words."""
    a, out = array.array("h", pcm), []
    for i in range(0, len(a), 400):
        w = WORDS[a[i]] if 0 < a[i] < len(WORDS) else ""
        if w and (not out or out[-1][1] != i - 400 or out[-1][0] != w):
            out.append([w, i]) if not out or out[-1][0] != w or i - out[-1][1] > 400 else None
        if w and out:
            out[-1][1] = i
    return " ".join(w for w, _ in out)


class Heard:
    """A stream fed in the test's own time, with a recognition that takes `takes` s and may be told to fail."""

    def __init__(self, test, takes=0.0, fail=None, lead=None, **more):
        self.told, self.asked, self.sizes, self.fail, self.takes = [], [], [], fail or (lambda n: None), takes
        self.clock = more.get("clock", time.monotonic)
        self.stream = stream.Stream(self.hear, self.told.append, lead=lead, **more)
        test.addCleanup(self.stream.end)

    def hear(self, pcm, cancel, until):
        self.asked.append(read(pcm))
        self.sizes.append(len(pcm) / 2 / stream.RATE)   # s of sound in the request
        end = time.monotonic() + self.takes
        while time.monotonic() < end:
            if cancel.is_set():
                raise stream.Cancelled()
            if self.clock() >= until:   # as the hub's recognition does: not a moment over the time it is given
                raise RuntimeError("the time is up")
            time.sleep(0.005)
        why = self.fail(len(self.asked))
        if why:
            raise why
        return read(pcm)

    def feed(self, pieces, every=0.0, begun=None):
        for pcm, speaking, still in pieces:
            self.stream.feed(pcm, speaking, still, **({"begun": begun} if begun is not None else {}))
            time.sleep(every)

    def ends(self, n, wait=3.0):
        """The answers to the sounds so far, once there are n of them."""
        end = time.monotonic() + wait
        while time.monotonic() < end and len([e for e in self.told if e["k"] != "words"]) < n:
            time.sleep(0.01)
        return [(e["k"], e.get("text")) for e in self.told if e["k"] != "words"]


class Beyond(unittest.TestCase):
    def test_the_new_speech_is_what_stands_after_the_earlier_one(self):
        self.assertEqual(stream.beyond("Open the last file.", "Open the last file. The logs."), "The logs.")
        self.assertEqual(stream.beyond("", "Hello"), "Hello")
        self.assertEqual(stream.beyond("Open maps", "Open maps."), "")   # nothing new: a cough after it
        self.assertEqual(stream.beyond("yes", "Yes. No."), "No.")
        # the same words in the earlier speech and in the new one: the first of them are the earlier speech
        self.assertEqual(stream.beyond("tell maps about the south", "Tell maps about the south, about the south forget"), "about the south forget")

    def test_the_earlier_speech_comes_out_otherwise_each_time_and_the_place_is_still_found(self):
        self.assertEqual(stream.beyond("Does it write the logs for debug?", "Does it write the logs at debug? The file."), "The file.")
        # its end was made out as other words: as many words as it had are the earlier speech
        self.assertEqual(stream.beyond("who waits for me code review", "Who waits for me? Open the review. Does it write"), "Does it write")

    def test_where_the_earlier_speech_is_not_in_the_text_to_its_end_nothing_is_cut_by_a_guess(self):
        # the place was guessed by how much of the sound the earlier speech was: the recognition gave the new phrase alone, and
        # "do not send" was told as "send"
        self.assertIsNone(stream.beyond("open the last file please now go", "do not send"))
        self.assertIsNone(stream.beyond("one two three", "quite another beginning and then the new"))
        # its beginning is there and its end is not: the words after it may be its end made out otherwise, or the new ones
        self.assertIsNone(stream.beyond("open the last file please now go", "open the last file do not send"))
        self.assertEqual(stream.beyond("open the last file please now go", "Open the last file, please, now go. Do not send."), "Do not send.")
        # the new phrase says the words of the earlier one again, and the earlier one is not in the text: they were taken for
        # it, and "wait, do not send it to maps" was told as "to maps"
        self.assertIsNone(stream.beyond("send it", "wait do not send it to maps"))
        self.assertIsNone(stream.beyond("open maps", "tell maps to wait"))
        self.assertEqual(stream.beyond("send it", "Send it. Wait, do not send it to maps."), "Wait, do not send it to maps.")

    def test_a_script_written_without_spaces_is_compared_by_its_characters(self):
        # the whole of such a text was one word: nothing of the earlier speech was found in it, and what was done was done again
        self.assertEqual(stream.beyond("\u6253\u5f00\u5730\u56fe", "\u6253\u5f00\u5730\u56fe\u544a\u8bc9\u5b83\u91cd\u5efa\u5357\u90e8"), "\u544a\u8bc9\u5b83\u91cd\u5efa\u5357\u90e8")
        self.assertEqual(stream.beyond("\u5730\u56f3\u3092\u958b\u3044\u3066", "\u5730\u56f3\u3092\u958b\u3044\u3066\u3002\u30ed\u30b0\u3092\u898b\u305b\u3066"), "\u30ed\u30b0\u3092\u898b\u305b\u3066")
        self.assertEqual(stream.words("maps\u5730\u56fe v2"), ["maps", "\u5730", "\u56fe", "v2"])

    def test_what_the_new_speech_began_with_a_moment_ago_is_where_it_begins(self):
        # the earlier speech came out so otherwise that the place by the same words was wrong, and the beginning of a long
        # phrase was lost: "does it write the logs for debug" came as "the logs for debug"
        earlier, whole = "Do the merge. Who waits for me? Code review.", "Do a merge, and who is waiting? Open the review. Does it write the logs for debug?"
        self.assertEqual(stream.beyond(earlier, whole, "Does it write?"), "Does it write the logs for debug?")
        self.assertEqual(stream.beyond("yes no", "yes no yes no maybe", "yes no"), "yes no maybe")   # the nearest such place
        self.assertEqual(stream.beyond("The file of logs.", "The file of logs. File.", "File."), "File.")   # one word is no place
        # the earlier speech is not there to its end, and the new one begins in two places: not certain
        self.assertIsNone(stream.beyond("one two three", "go now and go now again", "go now"))
        self.assertEqual(stream.beyond("one two three", "do not send it", "do not"), "do not send it")   # in one place: there


class Thoughts(unittest.TestCase):
    def test_a_phrase_is_told_once_whatever_the_order_the_sound_and_the_texts_come_in(self):
        # the main danger of making the same sound out again: a text told twice, or a piece of the phrase before in it
        quiet = ["-"] * 8
        talk = ["open", "the", "last", "file", *quiet, "logs", *quiet, "no", "second", *quiet]
        for takes, every in itertools.product((0.0, 0.03, 0.12, 0.3, 0.6), (0.0, 0.01, 0.05)):
            with self.subTest(takes=takes, every=every):
                h = Heard(self, takes)
                h.feed(sound(*talk), every)
                got = h.ends(3, wait=6.0)
                time.sleep(takes + 0.15)
                self.assertEqual(h.ends(3), got)   # and nothing after
                # every sound has its answer, and what was said is told whole and once, in its order
                self.assertEqual(([k for k, _ in got], " ".join(t for _, t in got if t)), (["said"] * 3, "open the last file logs no second"))
                if takes < every * len(quiet) - 0.1:   # the text came before the voice sounded again: three phrases
                    self.assertEqual([t for _, t in got], ["open the last file", "logs", "no second"])
                    # the phrase before was heard again with each new one: alone, a short phrase is taken for another language
                    self.assertIn("open the last file logs", h.asked)

    def test_a_voice_that_goes_on_is_the_same_thought_and_every_sound_has_one_answer(self):
        # "tell maps to" - a pause the gate takes for the end - "wait": one thought, whole; the first sound is answered at once
        pause = ["-"] * 4   # the gate has said that the voice ended
        for takes in (0.0, 0.4):
            with self.subTest(takes=takes):
                h = Heard(self, takes)
                h.feed(sound("tell", "maps", "to", *pause), 0.01)
                h.feed(sound("wait", "-", "-", "-", "-", "-"), 0.01)
                # a quick recognition has told the first piece before the voice went on: then they are two phrases, each whole
                self.assertEqual(h.ends(2), [("said", ""), ("said", "tell maps to wait")] if takes else [("said", "tell maps to"), ("said", "wait")])

    def test_the_sounds_the_page_counted_are_answered_each_once_also_when_no_piece_showed_the_silence_between(self):
        # the gate ended a sound and began the next one between two pieces: the hub saw one voice, the page waited for two answers
        h = Heard(self, 0.05)
        first, second = sound("tell", "maps", "to"), sound("wait", "-", "-", "-", "-", "-")
        h.feed(first, 0.01, begun=1)
        h.feed(second, 0.01, begun=2)
        self.assertEqual(h.ends(2), [("said", ""), ("said", "tell maps to wait")])

    def test_a_sound_with_no_words_is_told_as_such_and_is_not_heard_again_with_the_next(self):
        h = Heard(self)
        cough = [(array.array("h", [99] * PIECE).tobytes(), True, 0), *sound("-", "-", "-", "-")]   # a noise: no word of the recognition
        h.feed(sound("yes", "-", "-", "-", "-") + cough + sound("stop", "-", "-", "-", "-"), 0.01)
        self.assertEqual(h.ends(3), [("said", "yes"), ("said", ""), ("said", "stop")])
        # it was made out with the earlier speech and once more by itself; nobody can tell a cough from a word that was lost
        self.assertEqual(([e.get("unsure") for e in h.told if e["k"] == "said"], h.asked.count("")), ([None, True, None], 1))

    def test_a_short_word_lost_when_heard_with_the_earlier_speech_is_made_out_by_itself(self):
        # "yes", "no" after a phrase: the recognition gave the earlier speech and nothing new, and the word was taken for a
        # silence - an answer that was counting down went though the person had said "no"
        h = Heard(self)
        lossy = h.hear
        h.stream._hear = lambda *a: (lambda text: "open the last file" if text == "open the last file no" else text)(lossy(*a))
        h.feed(sound("open", "the", "last", "file", "-", "-", "-", "-", "-", "-") + sound("no", "-", "-", "-", "-", "-"), 0.01)
        self.assertEqual(h.ends(2), [("said", "open the last file"), ("said", "no")])
        self.assertEqual(h.asked[-2:], ["open the last file no", "no"])

    def test_a_sound_that_cannot_be_made_out_is_missed_not_silent_and_too_many_requests_come_further_apart(self):
        h = Heard(self, fail=lambda n: RuntimeError("the recognition failed") if n else None)
        h.feed(sound("no", "second", "-", "-", "-", "-"), 0.01)
        self.assertEqual(h.ends(1), [("missed", None)])
        # "too many" while the voice goes on: fewer requests, and the phrase is told when it has ended
        h = Heard(self, fail=lambda n: stream.TooMany() if n == 1 else None)
        h.feed(sound("open", "the", "last", "file", "logs", "no", "second"), 0.05)
        self.assertEqual(len(h.asked), 1)
        h.feed(sound("-", "-", "-", "-"), 0.01)
        self.assertEqual(h.ends(1, wait=4.0), [("said", "open the last file logs no second")])

    def test_too_many_requests_when_the_voice_has_ended_is_a_sound_not_made_out_at_once_and_its_text_never_comes(self):
        # the recognition was asked again and again and the page was told nothing: it said "not made out" by itself half a
        # minute later, and when the limit was lifted the old text came as a phrase and was done, with what they had said again
        limited = [True]
        h = Heard(self, fail=lambda n: stream.TooMany() if limited[0] else None)
        h.feed(sound("do", "not", "send", "-", "-", "-", "-"), 0.01)
        self.assertEqual(h.ends(1, wait=1.0), [("missed", None)])
        asked = len(h.asked)
        limited[0] = False
        h.feed(sound("-", "-", "-", "-", "-", "-", "-", "-"), 0.05)
        self.assertEqual((h.ends(1), len(h.asked)), ([("missed", None)], asked))   # nothing of it later, and it is asked about no more
        h.feed(sound("stop", "-", "-", "-", "-"), 0.01)
        self.assertEqual(h.ends(2), [("missed", None), ("said", "stop")])

    def test_the_recognition_gave_the_new_phrase_alone_and_it_is_told_whole(self):
        # "open the last file please now go", then "do not send": the text had no earlier speech in it, its place was guessed by
        # the share of the sound, and "send" was told - the opposite of what was said
        h = Heard(self)
        whole = h.hear
        h.stream._hear = lambda *a: whole(*a).split("go ", 1)[-1]
        h.feed(sound("open", "the", "last", "file", "please", "now", "go", *["-"] * 6) + sound("do", "not", "send", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(2), [("said", "open the last file please now go"), ("said", "do not send")])
        self.assertEqual(h.asked[-1], "do not send")   # made out once more by itself, not cut by a guess

    def test_a_short_word_after_a_long_dictation_is_not_made_out_together_with_it(self):
        # the last thought was heard again whole, however long: every "stop" after a dictation waited as long as the dictation
        # took, or fell by the time allowed, until the next phrase that came through
        long = ["tell", "maps", "to", "wait", "open", "the", "last", "file"] * 4   # 8 s: longer than what is heard again
        h = Heard(self)
        h.feed(sound("yes", *["-"] * 6) + sound(*long, *["-"] * 6) + sound("stop", *["-"] * 6), 0.005)
        self.assertEqual(h.ends(3), [("said", "yes"), ("said", " ".join(long)), ("said", "stop")])
        self.assertEqual(h.asked[-1], "yes stop")   # with the short speech before it, without the dictation
        self.assertLess(h.sizes[-1], 4.0)

    def test_a_request_that_fails_with_the_earlier_speech_is_tried_once_more_by_itself(self):
        h = Heard(self)
        h.fail = lambda n: RuntimeError("too long a sound") if h.asked[-1] == "yes stop" else None
        h.feed(sound("yes", *["-"] * 6) + sound("stop", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(2), [("said", "yes"), ("said", "stop")])
        self.assertEqual(h.asked[-2:], ["yes stop", "stop"])

    def test_speech_with_no_pause_is_made_out_in_parts_and_no_request_carries_all_of_it(self):
        # a call or a film beside the microphone: the whole of the sound went anew in every request, six minutes of it in the
        # last one. A thought longer than LONGEST keeps its text so far, and what follows is made out from there
        # The parts end where it is quietest, between two words: cut where a word sounds, its piece was heard in both parts
        said = ["tell", "maps", "to", "wait", "open", "the", "last", "file", "logs", "no"] * 4   # 30 s without a pause
        with mock.patch.object(stream, "LONGEST", 5.0), mock.patch.object(stream, "SEAM", 2.0):
            h = self.long(said)
            self.assertEqual(h.ends(1), [("said", " ".join(said))])   # whole, every word once
        self.assertLess(max(h.sizes), 2 * 5.0 + 1)
        self.assertLess(len(h.asked), 60)   # a request is the further from the one before, the longer the part is: not one a piece

    def long(self, said, fail=None, **how):
        """A speech with no pause the gate would notice, fed in the sound's own time: a request a few seconds of it apart."""
        fed = [0]
        h = Heard(self, clock=lambda: fed[0] * 0.25, **how)
        if fail:
            h.fail = lambda n: fail(h)
        for piece in drawl(*said) + sound(*["-"] * 6):
            h.stream.feed(*piece)
            fed[0] += 1
            time.sleep(0.004)
        return h

    def test_the_end_of_a_long_speech_fails_and_what_was_made_out_of_it_is_told_with_the_word_that_it_was_not(self):
        # the whole of a long dictation was lost with its last part, though its beginning had been made out and shown
        said = ["tell", "maps", "to", "wait", "open", "the", "last", "file", "logs", "no"] * 2
        with mock.patch.object(stream, "LONGEST", 5.0), mock.patch.object(stream, "SEAM", 2.0):
            h = self.long(said, fail=lambda h: RuntimeError("the recognition failed") if h.stream._head else None)   # once a part is made out
            self.assertEqual(h.ends(1), [("missed", " ".join(said[:5]))])   # its beginning: not done, and not lost

    def test_a_part_asked_for_while_the_voice_went_on_is_asked_for_again_and_one_made_out_late_is_taken(self):
        h = Heard(self)
        s, part = h.stream, {"loud": 50, "part": True, "bare": True}
        with s._cond:   # (the stream's own thread waits meanwhile)
            s._from, s._loud, s._over, s._seam = 0, 100, True, 50
            s._take({**part, "final": False}, None, True)   # it failed just after the voice had ended: there is time for one more try
            self.assertIsNone(s._failed)
            s._take({**part, "final": True}, None, True)    # the try made after the end of the voice: the thought is not made out
            self.assertEqual(s._failed, 100)
            s._failed, s._dead = None, True   # too long without luck - and then the part on its way came through
            s._take({**part, "final": False}, "tell maps", False)
            self.assertEqual((s._dead, s._head, s._from), (False, ["tell maps"], 50))
            s._from = None

    def test_a_speech_that_could_not_be_made_out_for_too_long_is_not_told_as_if_it_were_whole(self):
        # after a minute and a half without luck the beginning of the sound was dropped, and what came then was told as the
        # whole of what was said: "do not send ..." without its "do not"
        said = ["do", "not", "send", "the", "file", "to", "maps", "now", "please", "go"] * 2
        lifted = [False]
        with mock.patch.object(stream, "LONGEST", 2.0), mock.patch.object(stream, "SEAM", 1.0):
            h = Heard(self, fail=lambda n: None if lifted[0] else RuntimeError("the recognition failed"))
            for n, piece in enumerate(drawl(*said) + sound(*["-"] * 6)):
                lifted[0] = n > 30   # it works again when the speech is 7 s long: more than twice the longest
                h.stream.feed(*piece)
                time.sleep(0.01)
            self.assertEqual(h.ends(1), [("missed", None)])

    def test_a_thought_with_a_hole_in_its_sound_is_not_made_out(self):
        # sound that never came had silence put in its place, and the rest was told as the whole of what was said: "send it to
        # maps" of "send it to maps... no, do not". A hole was judged by its length, and only while a voice sounded after it
        quiet = sound(*["-"] * 6)
        ways = {"the voice goes on after it": (sound("send", "to", "maps"), sound("now", "please") + quiet, 1, 1),
                "it is quiet after it": (sound("send", "to", "maps"), quiet, 1, 1),
                "the voice began and ended inside it": (sound("-", "-"), quiet, 0, 1)}
        for way, (before, after, had, has) in ways.items():
            with self.subTest(way=way):
                h = Heard(self)
                h.feed(before, 0.01, begun=had)
                h.stream.feed(*after[0], begun=has, hole=True)
                h.feed(after[1:], 0.01, begun=has)
                self.assertEqual(h.ends(1), [("missed", None)])
                time.sleep(0.2)
                self.assertEqual((h.ends(1), h.stream._from), ([("missed", None)], None))   # one end, and nothing of it is still asked

    def test_a_hole_in_the_sound_takes_nothing_from_a_thought_that_had_ended_and_none_from_the_next(self):
        h = Heard(self, takes=0.3)
        h.feed(sound("yes", "-", "-", "-"), 0.01, begun=1)   # the voice has ended, and its text is on its way
        h.stream.feed(*sound("-")[0], begun=1, hole=True)
        self.assertEqual(h.ends(1), [("said", "yes")])
        h.takes = 0.0
        h.stream.feed(*sound("-")[0], begun=1, hole=True)    # nobody spoke: a hole in the silence is silence
        h.feed(sound("tell", "maps", *["-"] * 6), 0.01, begun=2)
        self.assertEqual(h.ends(2), [("said", "yes"), ("said", "tell maps")])

    def test_a_part_of_a_long_thought_that_comes_after_a_hole_does_not_make_it_whole_again(self):
        # the part on its way came through and the thought went on being made out - from its end, over the hole
        h = Heard(self)
        s = h.stream
        with s._cond:   # (the stream's own thread waits meanwhile)
            s._from, s._loud, s._seam, s._over = 0, 100, 50, False
            s._torn(0, True)
            s._take({"loud": 50, "part": True, "bare": True, "final": False}, "tell maps", False)
            self.assertEqual((s._dead, s._head), (True, ["tell maps"]))
            s._from = None

    def test_both_tries_of_a_voice_that_has_ended_share_one_time_and_nothing_comes_after_it(self):
        # the try with the earlier speech failed late, the try alone got a time of its own: the page said "not made out", and
        # the text came after that and was done
        h = Heard(self, takes=0.0, most=1.0)
        h.fail = lambda n: RuntimeError("the recognition failed") if h.asked[-1] == "yes stop" else None
        h.feed(sound("yes", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(1), [("said", "yes")])
        h.takes = 0.7   # two of them do not fit into the time of one voice
        h.feed(sound("stop", *["-"] * 6), 0.01)
        self.assertEqual((h.ends(2, wait=3.0), h.asked[-2:]), ([("said", "yes"), ("missed", None)], ["yes stop", "stop"]))
        # one end, and it is final: the try by itself was stopped when the time was up, and nothing of the thought is on its way
        with h.stream._cond:
            self.assertEqual((h.stream._from, h.stream._flying), (None, None))

    def test_after_a_refusal_a_pause_in_the_voice_is_not_one_more_request(self):
        # "too many requests", and every breath of the person was a new request: the limit kept itself up
        h = Heard(self, fail=lambda n: stream.TooMany())
        h.feed(sound(*["open", "the", "last", "file", "-", "-"] * 6, "-", "-", "-", "-"), 0.01)   # six pauses, the voice goes on
        self.assertEqual(h.ends(1), [("missed", None)])
        self.assertLessEqual(len(h.asked), 3)

    def test_a_try_that_failed_while_the_voice_went_on_does_not_take_the_earlier_speech_from_its_end(self):
        h = Heard(self)
        failed = []
        h.fail = lambda n: (failed.append(n), RuntimeError("the recognition failed"))[1] if not failed and h.asked[-1].startswith("yes open") else None
        h.feed(sound("yes", *["-"] * 6), 0.01)
        h.feed(sound("open", "the", "last", "file", "logs", "no", "second"), 0.06)
        h.feed(sound(*["-"] * 6), 0.01)
        self.assertEqual((h.ends(2), len(failed)), ([("said", "yes"), ("said", "open the last file logs no second")], 1))
        self.assertEqual(h.asked[-1], "yes open the last file logs no second")   # its end is heard with the earlier speech

    def test_the_answers_name_the_sound_they_are_of(self):
        h = Heard(self)
        h.feed(sound("yes", *["-"] * 6), 0.01, begun=1)
        h.ends(1)
        h.feed(sound("tell", "maps", "to"), 0.01, begun=2)
        h.feed(sound("wait", *["-"] * 6), 0.01, begun=3)
        h.ends(3)
        self.assertEqual([(e["k"], e.get("text"), e["sound"]) for e in h.told if e["k"] != "words"], [("said", "yes", 1), ("said", "", 2), ("said", "tell maps to wait", 3)])

    def test_the_stream_ends_when_nobody_is_there_to_hear_it(self):
        # the browser fell: the talk ended by itself, and the stream kept its sound and went on asking the recognition
        gone = [False]
        h = Heard(self, gone=lambda: gone[0])
        h.feed(sound("tell", "maps", "to", "wait"), 0.01)
        gone[0] = True
        end = time.monotonic() + 2.0
        while time.monotonic() < end and not h.stream._closed:
            time.sleep(0.01)
        self.assertTrue(h.stream._closed)
        self.assertEqual((len(h.stream._sound), h.ends(0)), (0, []))

    def test_every_speech_of_a_request_is_brought_to_one_loudness(self):
        # the lead was recorded at full height and the person spoke a tenth as loud: the recognition gave the lead alone,
        # every time, and their words after it were no speech to it - also with a microphone that heard them well
        loud, quiet = array.array("h", [30000, -30000] * 8000).tobytes(), array.array("h", [900, -900] * 2000).tobytes()
        heard = []

        def hear(pcm, cancel, until):
            a = array.array("h", pcm)
            heard.append((max(a[:16000]), max(a[-6000:-2000])))   # the lead, and the words after it
            return "tell maps to wait yes"
        with mock.patch.object(stream, "level", LEVEL):
            s = stream.Stream(hear, lambda e: None, lead=(loud, "tell maps to wait"))
            self.addCleanup(s.end)
            for n in range(12):
                s.feed(quiet if n < 6 else bytes(8000), n < 6, 0 if n < 6 else (n - 5) * 250)
                time.sleep(0.01)
            for _ in range(200):
                if heard:
                    break
                time.sleep(0.01)
        lead, said = heard[0]
        self.assertTrue(15000 < lead < 17000 and 13000 < said < 17000, heard[0])   # both about half the height

    def test_a_muffled_sound_is_not_made_out_whatever_the_recognition_makes_of_it(self):
        # a microphone behind a closed lid gave a sound with nothing over a thousand hertz, and the recognition made a name out
        # of it that nobody had said: the model was asked about it and answered. Such a sound is told as not made out, with why
        from modules.voice import sound as heard
        low = array.array("h", [int(6000 * math.sin(2 * math.pi * 200 * i / stream.RATE)) for i in range(PIECE)]).tobytes()
        clear = array.array("h", [int(4000 * math.sin(2 * math.pi * 200 * i / stream.RATE) + 2500 * math.sin(2 * math.pi * 2500 * i / stream.RATE)) for i in range(PIECE)]).tobytes()
        told = []
        s = stream.Stream(lambda pcm, cancel, until: "a name nobody said", told.append, dull=lambda pcm, text, short, bare: heard.muffled(pcm))
        self.addCleanup(s.end)
        for count, tone in enumerate((low, clear, low), 1):
            for n in range(10):
                s.feed(tone if n < 4 else bytes(PIECE * 2), n < 4, 0 if n < 4 else (n - 3) * 250)
                time.sleep(0.01)
            for _ in range(300):   # its answer has come
                if len([e for e in told if e["k"] != "words"]) >= count:
                    break
                time.sleep(0.01)
        got = [(e["k"], e.get("text"), e.get("why")) for e in told if e["k"] != "words"]
        self.assertEqual(got, [("missed", None, "muffled"), ("said", "a name nobody said", None), ("missed", None, "muffled")])
        # a thump (short, no words made of it) is a sound with no words, not a muffled microphone
        told.clear()
        s._hear = lambda pcm, cancel, until: ""
        for n in range(8):
            s.feed(low if n < 1 else bytes(PIECE * 2), n < 1, 0 if n < 1 else n * 250)
            time.sleep(0.01)
        for _ in range(300):
            if told:
                break
            time.sleep(0.01)
        self.assertEqual([(e["k"], e.get("why")) for e in told if e["k"] != "words"], [("said", None)])

    def test_a_short_word_made_out_in_the_hubs_language_is_not_dropped_for_its_low_sounds(self):
        # "uh-huh", "wait", "no" said alone have nothing over a thousand hertz by themselves: they were taken for a muffled
        # microphone and dropped, though the recognition had made them out. Muffled is what a microphone is, not what a word is
        from modules.voice import sound as heard
        from modules.web import diveweb
        low = array.array("h", [int(6000 * math.sin(2 * math.pi * 200 * i / stream.RATE)) for i in range(stream.RATE)]).tobytes()
        self.assertTrue(heard.muffled(low))
        own = "".join(map(chr, (0x423, 0x433, 0x443))) + "."   # a word in the letters of the hub's language
        self.assertEqual([heard.native(t, "ru") for t in (own, "Bu.", "Pawe" + chr(0x142) + " Malaj.", "", own + " ok")], [True, False, False, False, True])
        self.assertEqual([heard.native(t, "en") for t in ("Uh-huh.", "Bu.", "")], [True, True, False])   # Latin letters tell nothing
        with mock.patch("core.i18n.current", return_value="ru"):
            dull = diveweb._dull()
        said, made_up = own, "Bu."
        self.assertEqual([dull(low, said, True), dull(low, made_up, True), dull(low, "", False)], ["", "muffled", "muffled"])
        self.assertEqual(dull(low, "2", True, True), "")   # the number of an option is a word of any language

    def test_a_whole_phrase_made_out_of_a_muffled_microphone_is_heard_and_a_made_up_word_is_not(self):
        # the built-in microphone of a laptop gave a sound with nothing over a thousand hertz, the recognition made the whole
        # phrase out right - and it was thrown away for the sound of the microphone: "not made out, say it again". Only a
        # short word of the hub's language was let through. What the recognition makes up of such a sound is in other letters
        from modules.voice import sound as heard
        from modules.web import diveweb
        low = array.array("h", [int(6000 * math.sin(2 * math.pi * 200 * i / stream.RATE)) for i in range(3 * stream.RATE)]).tobytes()
        clear = array.array("h", [int(4000 * math.sin(2 * math.pi * 200 * i / stream.RATE) + 2500 * math.sin(2 * math.pi * 2500 * i / stream.RATE)) for i in range(stream.RATE)]).tobytes()
        self.assertEqual((heard.muffled(low), heard.muffled(clear)), (True, False))
        word = lambda *codes: "".join(map(chr, codes))  # noqa: E731
        phrase = " ".join((word(0x41f, 0x43e, 0x447, 0x435, 0x43c, 0x443), word(0x43c, 0x438, 0x43a, 0x440, 0x43e, 0x444, 0x43e, 0x43d), word(0x43c, 0x43e, 0x43b, 0x447, 0x438, 0x442))) + "?"
        with mock.patch("core.i18n.current", return_value="ru"):
            dull = diveweb._dull()
        self.assertEqual([dull(low, phrase, False, False), dull(low, "Na.", False, False), dull(low, "Yo.", False, True)], ["", "muffled", "muffled"])
        # a clear sound: a name in other letters said after other speech is said ("Playground"); made of a short sound
        # heard with nothing before it - a cough - it is no words at all, and nothing is asked again
        self.assertEqual([dull(clear, "Playground.", True, False), dull(clear, "Pawe" + chr(0x142) + " Malaj.", True, True), dull(clear, phrase, True, True)], ["", "none", ""])
        # letters tell nothing of a language written in Latin ones: a long muffled sound that gave a word or two is not made
        # out, a whole phrase is
        with mock.patch("core.i18n.current", return_value="en"):
            dull = diveweb._dull()
        self.assertEqual([dull(low, "Thank you.", False, False), dull(low, "Why does the laptop microphone work now?", False, False), dull(low, "No.", True, True)], ["muffled", "", ""])

    def test_words_nobody_said_made_of_a_short_sound_are_a_sound_with_no_words(self):
        # neither an order nor "not made out": the person coughed
        told, seen = [], []
        s = stream.Stream(lambda pcm, cancel, until: "a name nobody said", told.append, dull=lambda pcm, text, short, bare: (seen.append((text, short, bare)), "none")[1])
        self.addCleanup(s.end)
        tone = array.array("h", [3000] * PIECE).tobytes()
        for n in range(8):
            s.feed(tone if n < 2 else bytes(PIECE * 2), n < 2, 0 if n < 2 else (n - 1) * 250)
            time.sleep(0.01)
        for _ in range(300):
            if told:
                break
            time.sleep(0.01)
        self.assertEqual([(e["k"], e.get("text"), e.get("unsure")) for e in told if e["k"] != "words"], [("said", "", True)])
        self.assertEqual(seen, [("a name nobody said", True, True)])   # the judge is told that it was heard with nothing before it

    def test_a_sound_of_which_nothing_new_came_is_heard_once_more_after_the_lead_alone_not_by_itself(self):
        # by itself a cough came back as a name nobody had said, and a quiet "yes" as a word of another language: with nothing
        # before the sound the recognition has nothing to tell the language by. After the lead neither happened
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        h.feed(sound("open", "the", "file", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(1), [("said", "open the file")])
        whole = h.hear

        def loses(pcm, cancel, until):   # with the earlier thought before it the short word is lost, as it is at times
            text = whole(pcm, cancel, until)
            return text.replace(" yes", "") if "open the file" in text else text
        h.stream._hear = loses
        h.feed(sound("yes", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(2), [("said", "open the file"), ("said", "yes")])
        self.assertEqual(h.asked[-2:], ["open the file tell maps to wait yes", "tell maps to wait yes"])
        # the first sound of a talk is heard after the lead alone at once: nothing new of it is the answer, not one more request
        g = Heard(self, lead=lead)
        g.stream._hear = lambda pcm, cancel, until: (g.asked.append(read(pcm)), "tell maps to wait")[1]
        g.feed(sound("yes", *["-"] * 6), 0.01)
        self.assertEqual(([(e["k"], e.get("text"), e.get("unsure")) for e in g.told if e["k"] != "words"] or g.ends(1) and
                          [(e["k"], e.get("text"), e.get("unsure")) for e in g.told if e["k"] != "words"]), [("said", "", True)])
        with g.stream._cond:   # the thought has had its end: nothing more of it is asked
            self.assertEqual((g.stream._from, g.stream._flying, g.asked), (None, None, ["tell maps to wait yes"]))

    def test_a_lead_the_recognition_does_not_write_is_dropped_and_no_first_word_is_lost_to_it(self):
        # the lead's own words came out otherwise every time (another model than the one it was made with): the place where the
        # person's words begin was never found, and each of them was told as a sound with no words
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        whole = h.hear
        h.stream._hear = lambda *a: whole(*a).replace("tell maps to wait", "no such words at all")
        said = ["file", "logs", "stop", "no", "yes"]
        for n, word in enumerate(said, 1):
            h.feed(sound(word, *["-"] * 6), 0.01)
            self.assertEqual(h.ends(n), [("said", w) for w in said[:n]])
        lead_in = [a.split()[-1] for a in h.asked if "tell maps to wait" in a]
        self.assertEqual(list(dict.fromkeys(lead_in)), said[:stream.MISSES])   # it is not heard again in this talk

    def test_a_long_first_phrase_is_one_miss_of_the_lead_and_its_own_words_do_not_prove_it(self):
        # a phrase is several requests as it grows: three of them without the lead's words took it from the whole talk. And the
        # phrase found again by its own beginning is not the lead found
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        odd = Heard(self, clock=lambda: fed[0] * 0.25, lead=lead)
        whole, fed = odd.hear, [0]
        odd.stream._hear = lambda *a: whole(*a).replace("tell maps to wait", "no such words at all")
        for piece in drawl("open", "the", "last", "file", "logs", "no", "stop") + sound(*["-"] * 6):
            odd.stream.feed(*piece)
            fed[0] += 1
            time.sleep(0.01)
        self.assertEqual(odd.ends(1), [("said", "open the last file logs no stop")])
        self.assertGreater(sum("tell maps" in a for a in odd.asked), 1)
        self.assertEqual((odd.stream._led, odd.stream._unled, bool(odd.stream._lead)), (False, 1, True))

    def test_an_earlier_phrase_of_nearly_six_seconds_is_heard_again(self):
        fed = [0]
        h = Heard(self, clock=lambda: fed[0] * 0.25)
        for piece in drawl("open", "the", "last", "file", "tell", "maps", word=0.92) + sound(*["-"] * 6):   # and the silence kept around them
            h.stream.feed(*piece)
            fed[0] += 1
            time.sleep(0.004)
        h.ends(1)
        n = len(h.stream._done[-1][0]) / 2 / stream.RATE
        self.assertTrue(stream.CONTEXT - stream.GAP < n <= stream.CONTEXT, n)
        h.feed(sound("logs", *["-"] * 6), 0.01)
        h.ends(2)
        self.assertIn("open the last file tell maps logs", h.asked)

    def test_one_text_without_the_lead_does_not_take_it_from_the_talk(self):
        # the first sound of a talk came back alone, as it does at times: the lead was gone, and the next short word was heard
        # with nothing before it
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        whole = h.hear
        h.stream._hear = lambda *a: whole(*a).replace("tell maps to wait ", "") if not h.asked else whole(*a)
        h.feed(sound("file", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(1), [("said", "file")])
        h.feed(sound("logs", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(2)[-1], ("said", "logs"))
        self.assertEqual(h.asked, ["tell maps to wait file", "file", "file tell maps to wait logs"])

    def test_a_word_is_not_lost_when_the_leads_end_came_out_otherwise(self):
        # the place of the new words was not found with the lead alone before them: "no words" was told of a word that was heard
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        h.feed(sound("open", "the", "file", *["-"] * 6), 0.01)
        h.ends(1)
        whole = h.hear
        h.stream._hear = lambda *a: whole(*a).replace("to wait", "to way")
        h.feed(sound("stop", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(2)[-1], ("said", "stop"))
        self.assertEqual(h.asked[-2:], ["tell maps to wait stop", "stop"])

    def test_what_was_made_out_a_moment_ago_never_takes_a_not_away_and_never_brings_the_lead_back(self):
        # the first try of a growing phrase lost its "not"; the whole of it had one, and it was cut off as if it were not theirs
        self.assertEqual(stream.beyond("tell maps to wait", "Tell maps to wait. Do not send the file.", "send the file", firm=True), "Do not send the file.")
        self.assertEqual(stream.beyond("open maps", "Open maps. Do not send the file.", "send the file"), "Do not send the file.")   # after their own words too
        # ... and a first try that was a piece of the lead put the whole lead into their words
        self.assertEqual(stream.beyond("tell maps to wait", "Tell maps to wait. Open the logs.", "tell maps", firm=True), "Open the logs.")
        # words of theirs that begin as the earlier ones did: what was done is not asked for again
        self.assertEqual(stream.beyond("send it to maps", "Send it to maps. No, send it to Bob.", "send it to Bob"), "No, send it to Bob.")
        self.assertEqual(stream.beyond("open the file", "Open the file. Please open the logs.", "open the lock"), "Please open the logs.")
        # the lead's last word came out otherwise, and they said that word themselves: it is not the lead's end
        self.assertEqual(stream.beyond("tell maps to wait", "Tell maps to weight. Do not wait for me.", "do not", firm=True), "Do not wait for me.")
        # the lead's last word written twice is not theirs
        self.assertEqual(stream.beyond("tell maps to wait", "Tell maps to wait. Wait. Open the logs.", "open the", firm=True), "Open the logs.")
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        whole = h.hear
        h.stream._hear = lambda *a: (lambda t: t if "now" in t else t.replace("do not ", ""))(whole(*a))
        h.feed(sound("do", "not", "send", "the", "file"), 0.05)
        end = time.monotonic() + 3
        while time.monotonic() < end and not any(e["k"] == "words" and e["text"].startswith("send the") for e in h.told):
            time.sleep(0.01)
        self.assertTrue([e for e in h.told if e["k"] == "words" and e["text"].startswith("send the")])
        h.feed(sound("now", *["-"] * 6), 0.05)
        self.assertEqual(h.ends(1), [("said", "do not send the file now")])

    def test_a_lead_takes_nothing_from_the_earlier_speech_that_is_heard_again(self):
        lead = (b"".join(p for p, _, _ in drawl("tell", "maps", "to", "wait", word=1.25)), "tell maps to wait")   # five seconds
        h = Heard(self, lead=lead)
        h.feed(sound("open", "the", "last", "file", *["-"] * 6) + sound("logs", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(2), [("said", "open the last file"), ("said", "logs")])
        self.assertEqual(h.asked[-1], "open the last file tell maps to wait logs")

    def test_nothing_is_put_before_a_thought_that_would_not_be_heard_as_one_with_it(self):
        # the built-in model hears a request of up to 24 s as one: a longer one it cuts at its pauses, and a short word between
        # two of them is heard by itself again
        lead = (b"".join(p for p, _, _ in drawl("tell", "maps", "to", "wait", word=1.25)), "tell maps to wait")
        h = self.long(["open", "the", "last", "file", "logs", "no"] * 5, lead=lead)   # half a minute and no pause
        h.ends(1)
        self.assertTrue(any(s < 20 and a.startswith("tell") for s, a in zip(h.sizes, h.asked)))
        for size, asked in zip(h.sizes, h.asked):
            self.assertTrue(size <= stream.AS_ONE or not asked.startswith("tell maps"), (size, asked))
        self.assertEqual(h.ends(1), [("said", " ".join(["open", "the", "last", "file", "logs", "no"] * 5))])

    def test_a_lead_that_was_written_once_stays_whatever_comes_of_one_request(self):
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        whole, odd = h.hear, []
        h.stream._hear = lambda *a: "" if not h.asked and whole(*a) else whole(*a)   # the first request gives no words at all: that says nothing of the lead
        h.feed(sound("file", *["-"] * 6), 0.01)
        h.ends(1)
        self.assertIsNotNone(h.stream._lead)
        h.feed(sound("logs", *["-"] * 6), 0.01)
        h.ends(2)

        def once(*a):
            text = whole(*a)
            return text if odd or odd.append(1) else text.replace("tell maps to wait", "no such words at all")
        h.stream._hear = once
        h.feed(sound("stop", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(3)[-1], ("said", "stop"))
        self.assertEqual(h.asked[-1], "tell maps to wait stop")   # made out once more after the lead alone, as before
        self.assertIsNotNone(h.stream._lead)

    def test_the_end_of_a_long_speech_is_no_made_up_word_though_it_is_heard_by_itself(self):
        # a part after the first is heard with nothing before it; its short end in other letters ("... to maps") was taken for
        # words nobody said, and the rest was told as the whole of what was said
        asked = []
        h = Heard(self, dull=lambda pcm, text, short, bare: asked.append(bare) or ("none" if bare else ""), tempo={"longest": 3.0, "seam": 1.0})
        h.feed(drawl("open", "the", "last", "file", "tell") + sound("-", "-", "-", "-"), every=0.02)
        self.assertEqual(h.ends(1), [("said", "open the last file tell")])
        self.assertEqual(asked, [False])

    def test_a_muffled_end_of_a_long_speech_does_not_take_its_beginning_away(self):
        # the last part of a long dictation was taken for muffled, and the parts made out before it went with it: the plate
        # said "not made out", and half a minute of what was said was nowhere
        said = ["tell", "maps", "to", "wait", "open", "the", "last", "file", "logs", "no"] * 2
        with mock.patch.object(stream, "LONGEST", 5.0), mock.patch.object(stream, "SEAM", 2.0):
            h = self.long(said, dull=lambda pcm, text, short, bare: True)
            h.ends(1)
            (end,) = [e for e in h.told if e["k"] != "words"]
            self.assertEqual((end["k"], end.get("why")), ("missed", "muffled"))
            self.assertTrue(end.get("text") and " ".join(said).startswith(end["text"]) and len(end["text"]) < len(" ".join(said)), end)
            # ... and a last part with no words in it leaves the thought as its parts made out, as before
            fed = [0]
            h = Heard(self, clock=lambda: fed[0] * 0.25, dull=lambda pcm, text, short, bare: True)
            whole = h.hear
            h.stream._hear = lambda *a: whole(*a) if h.stream._head == [] else ""   # after the first part nothing more is made out
            for piece in drawl(*said[:9]) + sound(*["-"] * 6):
                h.stream.feed(*piece)
                fed[0] += 1
                time.sleep(0.004)
            h.ends(1)
            (end,) = [e for e in h.told if e["k"] != "words"]
            self.assertEqual((end["k"], end.get("why"), bool(end["text"])), ("said", None, True))

    def test_the_first_words_are_heard_after_a_lead_in_the_persons_language_and_its_text_is_not_theirs(self):
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        h.feed(sound("file", "-", "-", "-", "-", "-") + sound("logs", "-", "-", "-", "-", "-"), 0.01)
        self.assertEqual(h.ends(2), [("said", "file"), ("said", "logs")])
        self.assertEqual(h.asked[0], "tell maps to wait file")
        # their own speech is heard again too, and the lead stands last, right before the new words: it comes out the same
        # each time, and the new words are told from it
        self.assertEqual(h.asked[-1], "file tell maps to wait logs")

    def test_the_new_speech_is_told_from_the_lead_and_a_short_word_before_it_may_come_out_anyhow(self):
        # a single short word is made out otherwise each time, or not at all: when the earlier speech ended in one, the place of
        # the new speech was never certain, and every short phrase was made out once more by itself - in another language
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        garbled = h.hear
        h.stream._hear = lambda *a: garbled(*a).replace("yes ", "")   # "yes" heard again is lost every time
        h.feed(sound("yes", *["-"] * 6) + sound("stop", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(2), [("said", "yes"), ("said", "stop")])
        self.assertEqual((h.asked[-1], h.asked.count("stop")), ("yes tell maps to wait stop", 0))   # "stop" needed no second try by itself

    def test_without_a_lead_the_newest_thought_of_several_words_stands_last_in_what_is_heard_again(self):
        h = Heard(self)
        h.feed(sound("logs", *["-"] * 6) + sound("open", "the", "last", "file", *["-"] * 6) + sound("yes", *["-"] * 6) + sound("stop", *["-"] * 6), 0.01)
        self.assertEqual(h.ends(4), [("said", "logs"), ("said", "open the last file"), ("said", "yes"), ("said", "stop")])
        self.assertEqual(h.asked[-1], "logs yes open the last file stop")

    def test_what_stands_before_a_lead_may_be_lost_and_the_place_is_still_certain(self):
        lead = "tell maps to wait"
        self.assertEqual(stream.beyond(lead, "Yes. Tell maps to wait. Stop.", before="logs yes", firm=True), "Stop.")   # one word of two came out
        self.assertEqual(stream.beyond(lead, "Lux. Jess. Tell maps to wait. Stop.", before="logs yes", firm=True), "Stop.")   # otherwise
        self.assertEqual(stream.beyond(lead, "Tell maps to wait. Stop.", before="yes", firm=True), "Stop.")   # not at all

    def test_the_persons_own_words_may_be_said_again_and_are_found_only_where_they_stand(self):
        # they said a phrase again, and then the next: the first of the two same ones was taken for the last of the earlier
        # speech, and the second was told again with the new phrase - what it asked for would be done twice
        self.assertEqual(stream.beyond("open maps", "send it open maps open maps send it to maps", before="send it open maps"), "send it to maps")
        self.assertEqual(stream.beyond("yes", "go yes yes do not stop", before="go yes"), "do not stop")
        # the earlier speech is not in the text, and the new phrase has its words: found a word off, it lost its "not"
        self.assertIsNone(stream.beyond("send it", "wait do not send it to maps", before="no stop"))
        self.assertIsNone(stream.beyond("open maps", "do not open maps now", before="no"))
        self.assertIsNone(stream.beyond("send it", "wait do not send it to maps", before="yes"))


if __name__ == "__main__":
    unittest.main()
