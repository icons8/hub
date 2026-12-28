"""The sound of a talk with voice control as one stream, and the text of it as it grows.

The page sends the sound of the microphone all the time it is on, and says with every piece whether a voice sounds now.
Nothing is cut out by the loudness and made out alone: a short phrase heard by itself ("the file", "logs") is taken for
another language or for nothing at all, and the same phrase heard after what was said before it comes out right. So what
is being said is made out again and again while the person speaks, each time together with the speech before it, and
only the new part of the text is told: `words` as it grows, `said` when the thought has ended - the voice is silent and
the text covers its last sound. A voice that goes on before that is the same thought. The recognition is the one the
hub's dictation has (the caller's `hear`), one request at a time.

Every sound the page reports ends in one `said` (its text; "" - no words in it, or it went on as the same thought) or
one `missed` (it could not be made out), in the order of the sounds: the page counts on it."""
import difflib
import re
import threading
import time

RATE = 16000       # samples a second: PCM, 16 bits, one channel
BEFORE = 0.7       # s of sound before the voice was noticed: its first syllable is quieter than the gate
AFTER = 0.4        # s after its last sound
EARLY = 0.25       # s of silence: what was said is made out to its end at once, not when the request before it comes back
CONTEXT = 6.0      # s of earlier speech heard again with the new (the last thought whole, though it be longer): more of it makes every request slower
GAP = 0.3          # s of silence between the pieces of what is made out
KEPT = 90.0        # s of sound kept at all
LIMITED = 8.0      # s the requests are apart at most, when the recognition says there are too many

_WORD = re.compile(r"[\w'-]+")


def words(text):
    return [w.lower().replace("\u0451", "\u0435") for w in _WORD.findall(text)]


def beyond(earlier, whole, share=0.5, begins=""):
    """`whole` is the text of the earlier speech and the new one made out together; -> the text of the new one. earlier - the
    text the earlier speech had when it was made out before: it comes out a little otherwise each time, so the place is
    found by the words that are the same. share - how much of the sound is the earlier speech: the place when too few
    words are the same. begins - what the new speech was made out as a moment ago: its first words are where it begins,
    whatever the earlier speech has come out as this time."""
    spots = list(_WORD.finditer(whole))
    a, b = words(earlier), [w.lower().replace("\u0451", "\u0435") for w in (m.group() for m in spots)]
    if not a:
        return whole.strip()
    if not b:
        return ""
    at = _begun(b, words(begins), _same(a, b, share))
    return whole[spots[at].start():].strip() if at < len(b) else ""


def _same(a, b, share):
    """The word of b the earlier speech a ends before, by the words that are the same in both."""
    slack = 2 + len(a) // 4   # the earlier speech is not much longer in the new text than it was
    blocks = [x for x in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if x.size and x.b + x.size <= len(a) + slack]
    if sum(x.size for x in blocks) * 2 >= len(a):
        last = blocks[-1]
        at = last.b + last.size + (len(a) - last.a - last.size)   # the words of the earlier speech after the last same one
    else:
        at = round(len(b) * share)
    return max(0, min(len(b), at))


def _begun(b, want, at):
    """The place nearest to `at` where b goes on as the new speech began a moment ago (its first three words, or two)."""
    for n in (3, 2):   # one word is too little to tell the place by: it may stand in the earlier speech too
        hits = [i for i in range(len(b)) if b[i:i + n] == want[:n]] if len(want) >= n else []
        if hits:
            return min(hits, key=lambda i: abs(i - at))
    return at


class Stream:
    def __init__(self, hear, tell, clock=time.monotonic, lead=None):
        """hear(pcm, cancel) -> the text of that sound, "" - no words in it; it raises when it cannot be made out, and
        TooMany when the recognition asks for fewer requests. tell(event): {k: "words", text} - what the thought is so far,
        {k: "said", text}, {k: "missed"}. lead - (pcm, text): a few seconds of speech in the person's language heard before
        their first words, which have no speech of their own before them."""
        self._hear, self._tell, self._clock, self._lead = hear, tell, clock, lead
        self._cond = threading.Condition()
        self._sound, self._base, self._n = bytearray(), 0, 0   # the sound kept; the number of its first sample; samples so far
        self._from = None        # the sample the thought being said begins at; None - nobody speaks
        self._loud = 0           # its last loud sample
        self._over = False       # the page said the voice has ended
        self._begun = 0          # sounds of the page so far
        self._alone = False      # the thought is made out by itself: with the earlier speech nothing new came of it
        self._got = None         # (the sample it is made out up to, its text): the newest text of the thought
        self._failed = None      # the loud sample the newest try that failed covered
        self._done = []          # earlier thoughts, the newest last: (pcm, text)
        self._flying = None      # the loud sample the request on its way covers; its cancel
        self._apart, self._next = 0.0, 0.0   # s between requests (more after TooMany); the moment the next may start
        self._closed = False
        self._speaking = False
        threading.Thread(target=self._run, daemon=True).start()

    # --- the page's side
    def feed(self, pcm, speaking, still=0, begun=None):
        """The next piece of the sound. speaking - a voice sounds (the page's gate); still - ms since its last loud moment;
        begun - the sounds the page has found so far (None - a sound is each time the voice begins): each is answered once."""
        with self._cond:
            if self._closed:
                return
            start = self._n
            self._sound += pcm
            self._n += len(pcm) // 2
            new = max(0, begun - self._begun) if begun is not None else int(bool(speaking) and not self._speaking)
            self._begun = max(self._begun, begun or 0)
            self._begin(new, start)
            if speaking or new:
                self._loud = max(self._loud, self._n - int(still * RATE / 1000))
            if self._from is not None:
                self._over = not speaking
            self._speaking = bool(speaking)
            if self._flying and self._flying[0] < self._loud and self._ended():
                self._flying[1].set()   # the request on its way does not hear the end: the end is made out now
            self._forget()
            self._cond.notify_all()

    def _begin(self, new, start):
        """`new` sounds of the page begin with the piece that starts at the sample `start`."""
        for _ in range(new):
            if self._from is None:
                self._from, self._got, self._failed = max(self._base, start - int(BEFORE * RATE)), None, None
                self._loud = max(self._loud, self._from)
            else:   # the voice went on before the text of the sound before it came: the same thought, and that sound has had its answer
                self._tell({"k": "said", "text": "", "joined": True})

    def _ended(self):
        """The voice is silent: what was said can be made out to its end."""
        return self._over or (self._n - self._loud) / RATE >= EARLY

    def _forget(self):
        """The sound older than what is kept goes, never that of the thought being said."""
        keep = min(self._from if self._from is not None else self._n, self._n - int(KEPT * RATE))
        if keep - self._base > RATE * 10:
            del self._sound[:(keep - self._base) * 2]
            self._base = keep

    def end(self):
        with self._cond:
            self._closed = True
            if self._flying:
                self._flying[1].set()
            self._cond.notify_all()

    # --- making it out
    def _cut(self, a, b):
        a, b = max(a, self._base), min(b, self._n)
        return bytes(self._sound[(a - self._base) * 2:(b - self._base) * 2]) if b > a else b""

    def _due(self):
        """-> what to do now: ("hear", ...) | ("say", text) | ("miss",) | None - wait."""
        if self._from is None:
            return None
        covered = self._got is not None and self._got[0] >= self._loud
        if self._over and (covered or (self._failed is not None and self._failed >= self._loud)):
            return self._closing(covered)
        if covered or self._clock() < self._next:   # all the sound there is has been made out; or it is too soon to ask again
            return None
        if not self._ended() and (self._failed is not None or self._n - self._from < RATE):
            return None   # it failed a moment ago, or there is under a second of it: when the voice is silent
        return ("hear", self._loud, self._cut(self._from, self._loud + int(AFTER * RATE)))

    def _closing(self, covered):
        """The voice has ended and its sound is made out to the end, or could not be: what the thought ends in."""
        if not covered:
            return ("miss",)
        if self._got[1] or self._alone or not (self._done or self._lead):
            return ("say", self._got[1])
        # a voice sounded, and with the earlier speech nothing new came of it: a short word is lost so at times ("yes", "no").
        # It is made out once more by itself before it is taken for a sound with no words
        if self._clock() < self._next:
            return None
        self._alone = True
        return ("hear", self._loud, self._cut(self._from, self._loud + int(AFTER * RATE)))

    def _earlier(self):
        """The earlier speech heard again: (its sound, its text, how long it is)."""
        took, left = [], CONTEXT * RATE * 2
        for pcm, text in reversed(self._done or ([self._lead] if self._lead else [])):
            if len(pcm) > left and took:
                break
            took.insert(0, (pcm, text))
            left -= len(pcm)
        gap = bytes(int(GAP * RATE) * 2)
        return b"".join(p + gap for p, _ in took), " ".join(t for _, t in took), sum(len(p) for p, _ in took)

    def _run(self):
        while True:
            with self._cond:
                while not self._closed and not (do := self._due()):
                    self._cond.wait(0.05)
                if self._closed:
                    return
                if do[0] != "hear":
                    self._settle(do)
                    continue
                _, loud, pcm = do
                before, earlier, size = (b"", "", 0) if self._alone else self._earlier()
                cancel = threading.Event()
                self._flying = (loud, cancel)
                self._next = self._clock() + self._apart
                thought, begins = self._from, self._got[1] if self._got else ""
            got, failed, apart = self._ask(before + pcm, cancel, loud, lambda whole: beyond(earlier, whole, size / max(1, size + len(pcm)), begins))
            with self._cond:
                self._flying = None
                self._apart = apart
                if apart:
                    self._next = self._clock() + apart
                if not self._closed and self._from == thought:
                    self._take(got, failed, loud)

    def _ask(self, pcm, cancel, loud, new):
        """One request -> (the text of the thought or None, the loud sample it failed at or None, s to the next request)."""
        try:
            return new(self._hear(pcm, cancel) or ""), None, 0.0
        except Cancelled:
            return None, None, self._apart
        except TooMany:
            return None, None, min(LIMITED, max(1.0, self._apart * 2))   # fewer requests, not a silence
        except Exception:
            return None, loud, self._apart

    def _take(self, got, failed, loud):
        """What a request has brought for the thought being said."""
        self._failed = failed
        if failed is not None:
            self._next = max(self._next, self._clock() + 1.0)   # a recognition that fails is not asked at once again
        if got is None:
            return
        news = self._got is None or self._got[1] != got
        self._got = (loud, got)
        if news and not (self._over and loud >= self._loud):   # the whole of it is told as `said`
            self._tell({"k": "words", "text": got, "upto": round(loud / RATE, 2)})

    def _settle(self, do):
        """The thought has ended: its text, or the word that it was not made out - the answer to its last sound (those before it
        had theirs when the voice went on)."""
        text = do[1] if do[0] == "say" else None
        upto = round(self._loud / RATE, 2)   # the second of the stream the thought ends at
        # unsure - a voice sounded and no words came of it, heard with the earlier speech and alone: a cough, or a word that
        # was lost. Whoever waits for a "no" must not take it for a silence
        self._tell({"k": "said", "text": text, "upto": upto, **({} if text else {"unsure": True})} if text is not None else {"k": "missed", "upto": upto})
        if text:
            self._done.append((self._cut(self._from, self._loud + int(AFTER * RATE)), text))
            while len(self._done) > 1 and sum(len(p) for p, _ in self._done[1:]) >= CONTEXT * RATE * 2:
                self._done.pop(0)
        self._from, self._got, self._failed, self._over, self._alone = None, None, None, False, False


class Cancelled(Exception):
    """The request was stopped: its sound has no end in it."""


class TooMany(Exception):
    """The recognition asks for fewer requests."""
