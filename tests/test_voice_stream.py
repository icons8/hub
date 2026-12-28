"""The sound of a talk with voice control as one stream (modules/voice/stream.py). The hearing before it cut every sound
out by the loudness and made it out alone: a short phrase came back in another language or empty. Now what is said is made
out again and again together with the speech before it, and only the new part of the text is told. The danger of that is
its own: a text told twice, or cut in the wrong place, when the same sound is made out anew. The recognition of these
tests reads the words out of the sound itself, so whatever sound it is given, in whatever order the requests come back,
the text told must be what was said, once."""
import tests  # noqa: F401 — keep the machine's settings out
import array
import itertools
import threading
import time
import unittest
from unittest import mock

from modules.voice import stream

PIECE = 4000   # samples: a quarter of a second
WORDS = ["", "open", "the", "last", "file", "logs", "no", "second", "tell", "maps", "to", "wait", "yes", "stop", "please", "now", "go", "do", "not", "send"]


def sound(*said):
    """The pieces of a microphone: (pcm, speaking, still ms). A word is a piece of its own number; "-" - a piece of silence;
    the voice is told as sounding for three pieces after its last word, as the page's gate tells it."""
    out, quiet = [], 99
    for w in said:
        quiet = 0 if w != "-" else quiet + 1
        out.append((array.array("h", [WORDS.index(w) if w != "-" else 0] * PIECE).tobytes(), quiet < 3, quiet * 250 + (0 if w == "-" else 0)))
    return out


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
        self.stream = stream.Stream(self.hear, self.told.append, lead=lead, **more)
        test.addCleanup(self.stream.end)

    def hear(self, pcm, cancel):
        self.asked.append(read(pcm))
        self.sizes.append(len(pcm) / 2 / stream.RATE)   # s of sound in the request
        end = time.monotonic() + self.takes
        while time.monotonic() < end:
            if cancel.is_set():
                raise stream.Cancelled()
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
        h.stream._hear = lambda pcm, cancel: (lambda text: "open the last file" if text == "open the last file no" else text)(lossy(pcm, cancel))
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
        h.stream._hear = lambda pcm, cancel: whole(pcm, cancel).split("go ", 1)[-1]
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
        fed = [0]
        said = ["tell", "maps", "to", "wait", "open", "the", "last", "file", "logs", "no"] * 12   # 30 s without a pause
        with mock.patch.object(stream, "LONGEST", 5.0):
            h = Heard(self, clock=lambda: fed[0] * 0.25)   # the stream's time is the sound's: a request a few seconds of it apart
            for piece in sound(*said, *["-"] * 6):
                h.stream.feed(*piece)
                fed[0] += 1
                time.sleep(0.004)
            self.assertEqual(h.ends(1), [("said", " ".join(said))])   # whole, every word once
        self.assertLess(max(h.sizes), 2 * 5.0 + 1)
        self.assertLess(len(h.asked), 60)   # a request is the further from the one before, the longer the part is: not one a piece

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

    def test_the_first_words_are_heard_after_a_lead_in_the_persons_language_and_its_text_is_not_theirs(self):
        lead = (b"".join(p for p, _, _ in sound("tell", "maps", "to", "wait")), "tell maps to wait")
        h = Heard(self, lead=lead)
        h.feed(sound("file", "-", "-", "-", "-", "-") + sound("logs", "-", "-", "-", "-", "-"), 0.01)
        self.assertEqual(h.ends(2), [("said", "file"), ("said", "logs")])
        self.assertEqual(h.asked[0], "tell maps to wait file")
        self.assertNotIn("wait", h.asked[-1])   # once they have spoken, their own speech is what is heard again


class Lead(unittest.TestCase):
    def test_the_lead_is_the_owners_own_file_with_the_hub_and_without_it_the_first_words_are_heard_alone(self):
        import os
        import shutil
        import tempfile
        import types
        import wave
        from modules.voice import local
        from modules.web import diveweb
        state = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, state, ignore_errors=True)
        web = types.SimpleNamespace(state_dir=state)
        self.assertIsNone(diveweb._lead(web))
        os.makedirs(local.runtime(state))
        base = os.path.join(local.runtime(state), "voice-lead-en")

        def record(rate, seconds=2):
            with wave.open(base + ".wav", "wb") as f:
                f.setnchannels(1), f.setsampwidth(2), f.setframerate(rate), f.writeframes(bytes(rate * seconds * 2))
        record(stream.RATE)
        self.assertIsNone(diveweb._lead(web))   # the sound without its text is of no use: the text is cut out of what is heard
        with open(base + ".txt", "w") as f:
            f.write("A few words said before.\n")
        self.assertEqual([(len(p), t) for p, t in [diveweb._lead(web)]], [(stream.RATE * 2 * 2, "A few words said before.")])
        record(48000)
        self.assertIsNone(diveweb._lead(web))   # not the sound the stream is made of
        record(stream.RATE, diveweb.LEAD_MOST + 1)
        self.assertIsNone(diveweb._lead(web))   # too long: every request would carry it


if __name__ == "__main__":
    unittest.main()
