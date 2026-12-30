"""The draft of a recording: the words while the person still speaks. The exact text stays the one of the recognition
after the stop (transcribe.py); the draft is only what the person sees until then.

A draft is given by the recognizer that gives the exact text, or by none: two different ones would disagree in front of the
person (the one exception: ChatGPT refused in the middle, and the model on this machine goes on - clouddraft.py). Which
recognizer that is, nobody above this file knows: `opener` says whether there is a draft here, and `Draft` is one recording.
A recognizer that can give a draft has a row in SOURCES: (cfg, state) → a function that opens its ears for one recording, or
None. The ears: `hear(pcm, cancel, until)` as modules/voice/stream.py asks for it, `off` — why there is no more of the draft
("" — there is), `stop()` — nothing of it runs any more when it returns; `tempo`, where they have one, — what of TEMPO is
other for them.

    draft = opener(cfg, state)()          # the recording begins
    draft.feed(pcm, still)                # 16 kHz, 16 bits, one channel, about ten times a second
    draft.text()                          # what is made out so far
    draft.stop()                          # before the exact recognition starts; → the last text

What the recognition gives while a person speaks changes on the way: a word half said is another word, and a phrase of two
languages comes out now in one, now in the other. Shown as it comes, it was rewritten in front of the person (up to 115 and
even 300 words of 100 on one recording). So `Steady` shows of it what is not going to change: a word that two passes in a row
gave is fixed for good; what stands after it is shown when the pass has confirmed two words or more, four words of it at most and without
its last one, which is not said to its end yet; a pass that contradicts the one before it changes nothing.

A draft that fails takes nothing with it: the recording and its exact text do not pass through here."""
import difflib
import re
import threading
import time

from modules.voice import clouddraft, localdraft, stream, transcribe

SOURCES = {"local": localdraft.source, "cloud": clouddraft.source}   # voice.cmd: no draft
SILENT = 15   # s without a piece of sound: the page went without a word
RATE = stream.RATE
# how the sound is asked for (stream.Stream): made out as one up to 12 s, a longer one is cut at the quietest moment of the last
# 5 - a pass stays short however long the person speaks; the next pass as soon as the one before it and the ears' own rest
# allow; and a pass on its way is not stopped at a pause: that is for a talk, where the end of a phrase is waited for
TEMPO = {"longest": 12.0, "seam": 5.0, "pace": 0.0, "early": float("inf")}
SURE = 2       # words a pass has to confirm for what stands after them to be shown
AHEAD = 4      # words shown after the confirmed ones at most: on a busy machine a dozen of them come with one pass, and go with the next
PAUSE = 10.0   # s of silence that end what is being said after all: what has no end is given up by the stream after a while


def opener(cfg, state=None):
    """→ a function that begins the draft of one recording, or None: the recognizer of the exact text here gives none."""
    plan = transcribe.recognizers(cfg, state)
    source = SOURCES.get(plan[0][0]) if plan else None
    ears = source(cfg, state) if source else None
    return (lambda: Draft(ears())) if ears else None


class Steady:
    """The words the person sees. words(text) - what is said since the last end, as the newest pass gave it; end(text) - and
    as it is for good (None - it was not made out: what was seen stays)."""

    def __init__(self):
        self._fixed = []   # the words that do not change any more
        self._from = 0     # the first of them that belongs to what is being said
        self._last = []    # what the pass before gave after them
        self._tail = []    # the words shown after them

    def text(self):
        return _joined((*self._fixed, *self._tail))

    def words(self, text):
        new = self._after(_split(text))
        n = 0
        while n < min(len(new), len(self._last)) and _same(new[n], self._last[n]):
            n += 1
        self._fixed += new[:n]
        self._last = new[n:]
        if n >= SURE:
            self._tail = new[n:-1][:AHEAD]
        elif n:
            self._tail = self._tail[1:] if self._tail and _same(self._tail[0], new[0]) else []
        # else it contradicts the pass before it, or there was none: what is seen stays as it is

    def end(self, text):
        self._fixed += self._tail if text is None else self._after(_split(text))
        self._from, self._last, self._tail = len(self._fixed), [], []

    def _after(self, new):
        """The words of a pass that stand after those fixed: a pass gives all of what is said, and some of the fixed words
        may have come out otherwise this time, or one of them as two."""
        fixed = [_plain(w) for w in self._fixed[self._from:]]
        if not fixed:
            return new
        blocks = [b for b in difflib.SequenceMatcher(None, fixed, [_plain(w) for w in new], autojunk=False).get_matching_blocks() if b.size]
        if not blocks:
            return new[len(fixed):]
        at = blocks[-1]
        return new[at.b + at.size + len(fixed) - at.a - at.size:]


# a word with the space it had before it; in the scripts written without spaces, a character: a whole sentence taken for one word
# was shown only once two passes gave it to the letter, and nothing was ever put to it
_ALONE = f"[{stream._ALONE}]"
_WORD = re.compile(rf"(\s*)({_ALONE}[^\w\s]*|(?:(?!{_ALONE})\S)+)")


def _split(text):
    return [" " * bool(space) + word for space, word in _WORD.findall(text.strip())]


def _joined(words):
    out = ""
    for w in words:
        # (the first word of a pass has no space of its own: the words that stand before it were told apart from it)
        out += " " + w if out and not (w[0] == " " or re.match(_ALONE, w) or re.search(rf"{_ALONE}[^\w\s]*$", out)) else w
    return out.strip()


def _plain(word):
    return "".join(stream.words(word))


def _same(a, b):
    return _plain(a) == _plain(b)


class Draft:
    def __init__(self, ears, clock=time.monotonic):
        self._ears, self._clock, self._lock = ears, clock, threading.Lock()
        self._seen, self._fed = Steady(), clock()
        self._stream = stream.Stream(ears.hear, self._told, clock=clock, gone=self._gone, tempo={**TEMPO, **getattr(ears, "tempo", {})})

    def feed(self, pcm, still):
        """The next piece of the sound. still - ms since its last loud moment; None - there has been none yet. The recording is
        one thought, whatever the pauses under PAUSE: a short one ends a thought in a talk, but whoever dictates stops to
        think in the middle of a sentence, and made out from there on it lost words. While the person is silent there is no
        new loud moment, and nothing is asked."""
        self._fed = self._clock()
        if self._ears.off:
            self._stream.end()
        else:
            self._stream.feed(pcm, still is not None and still < PAUSE * 1000, still or 0)

    def text(self):
        with self._lock:
            return self._seen.text()

    def off(self):
        """Why no more words will come ("" — they will)."""
        return self._ears.off

    def passes(self):
        """For the log: how many passes there were, how long one took and by whom, where the ears say it."""
        took = sorted(getattr(self._ears, "passes", ()))
        return f"{len(took)} passes" + (f", {took[len(took) // 2]:.2f} s each" if took else "") + getattr(self._ears, "by", "")

    def quiet(self):
        """s since the last piece of the sound."""
        return self._clock() - self._fed

    def stop(self):
        self._stream.end()
        self._ears.stop()
        return self.text()

    def _told(self, event):
        with self._lock:
            if event["k"] == "words":
                self._seen.words(event["text"])
            elif not event.get("joined"):   # (joined: the same thought goes on)
                self._seen.end(event["text"] if event["k"] == "said" else None)

    def _gone(self):
        if self.quiet() <= SILENT:
            return False
        self._ears.stop()
        return True
