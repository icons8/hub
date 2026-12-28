"""The sound of a talk with voice control as one stream, and the text of it as it grows.

The page sends the sound of the microphone all the time it is on, and says with every piece whether a voice sounds now.
Nothing is cut out by the loudness and made out alone: a short phrase heard by itself ("the file", "logs") is taken for
another language or for nothing at all, and the same phrase heard after what was said before it comes out right. So what
is being said is made out again while the person speaks, each time together with the speech before it, and only the new
part of the text is told: `words` as it grows, `said` when the thought has ended - the voice is silent and the text
covers its last sound. A voice that goes on before that is the same thought. The recognition is the one the hub's
dictation has (the caller's `hear`), one request at a time.

The new part is told only when it is certain where it begins: the earlier speech stands in the text, to its last word.
When it is not - the recognition gave the new speech alone, or the earlier one otherwise - nothing is cut by a guess (the
"do not" of "do not send" would go): the thought is made out once more by itself.

Every sound the page reports ends in one `said` (its text; "" - no words in it, or it went on as the same thought) or
one `missed` (it could not be made out), in the order of the sounds: the page counts on it. A thought that was missed is
gone: no text of it comes later."""
import difflib
import re
import threading
import time

RATE = 16000       # samples a second: PCM, 16 bits, one channel
BEFORE = 0.7       # s of sound before the voice was noticed: its first syllable is quieter than the gate
AFTER = 0.4        # s after its last sound
EARLY = 0.25       # s of silence: what was said is made out to its end at once, not when the request before it comes back
CONTEXT = 6.0      # s of earlier speech heard again with the new; a thought longer than that is not heard again at all: a "stop" after a long dictation is not made out together with it
LONGEST = 45.0     # s of a thought made out as one: of a longer one the text so far is kept, and what follows is made out from there
PACE = 0.2         # of the thought's length: while the voice goes on, its requests begin that far apart at least
GAP = 0.3          # s of silence between the pieces of what is made out
KEPT = 90.0        # s of sound kept at all
LIMITED = 8.0      # s the requests are apart at most, when the recognition says there are too many

# a word; in the scripts written without spaces between words, a character
_ALONE = "\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_WORD = re.compile(rf"[{_ALONE}]|[\w'-]+?(?=[{_ALONE}]|[^\w'-]|$)")


def _low(word):
    return word.lower().replace("\u0451", "\u0435")


def words(text):
    return [_low(w) for w in _WORD.findall(text)]


def beyond(earlier, whole, begins=""):
    """`whole` is the text of the earlier speech and the new one made out together; -> the text of the new one, None - it is
    not certain where it begins. earlier - the text the earlier speech had when it was made out before: it comes out a
    little otherwise each time, so the place is found by the words that are the same. begins - what the new speech was made
    out as a moment ago: its first words are where it begins, whatever the earlier speech has come out as this time."""
    spots = list(_WORD.finditer(whole))
    a, b = words(earlier), [_low(m.group()) for m in spots]
    if not a:
        return whole.strip()
    if not b:
        return ""
    at = _begun(b, words(begins), _same(a, b))
    if at is None:
        return None
    return whole[spots[at].start():].strip() if at < len(b) else ""


def _same(a, b):
    """The word of b the earlier speech a ends before, by the words that are the same in both; None - the earlier speech is
    not there to its end: too few of its words, or not its last one."""
    slack = 2 + len(a) // 4   # the earlier speech is not much longer in the new text than it was
    blocks = [x for x in difflib.SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks() if x.size and x.b + x.size <= len(a) + slack]
    if not blocks or sum(x.size for x in blocks) * 2 < len(a) or blocks[-1].a + blocks[-1].size != len(a):
        return None
    return blocks[-1].b + blocks[-1].size


def _begun(b, want, at):
    """The place where b goes on as the new speech began a moment ago (its first three words, or two): the nearest to `at`;
    with no `at`, the only one there is."""
    for n in (3, 2):   # one word is too little to tell the place by: it may stand in the earlier speech too
        hits = [i for i in range(len(b)) if b[i:i + n] == want[:n]] if len(want) >= n else []
        if hits and at is not None:
            return min(hits, key=lambda i: abs(i - at))
        if hits:
            return hits[0] if len(hits) == 1 else None
    return at


class Stream:
    def __init__(self, hear, tell, clock=time.monotonic, lead=None, gone=lambda: False):
        """hear(pcm, cancel) -> the text of that sound, "" - no words in it; it raises when it cannot be made out, and
        TooMany when the recognition asks for fewer requests. tell(event): {k: "words", text} - what the thought is so far,
        {k: "said", text}, {k: "missed"}. lead - (pcm, text): a few seconds of speech in the person's language heard before
        their first words, which have no speech of their own before them. gone() - nobody is there to hear it any more."""
        self._hear, self._tell, self._clock, self._lead, self._gone = hear, tell, clock, lead, gone
        self._cond = threading.Condition()
        self._sound, self._base, self._n = bytearray(), 0, 0   # the sound kept; the number of its first sample; samples so far
        self._from = None        # the sample the thought being said begins at; None - nobody speaks
        self._loud = 0           # its last loud sample
        self._over = False       # the page said the voice has ended
        self._begun = 0          # sounds of the page so far
        self._head = []          # the text of its beginning, when it is longer than what is made out as one
        self._alone = False      # the thought is made out by itself: with the earlier speech its place was not certain, or nothing new came of it
        self._got = None         # (the sample it is made out up to, its text, heard by itself): the newest text of the thought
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
                self._head, self._alone = [], False
                self._loud = max(self._loud, self._from)
            else:   # the voice went on before the text of the sound before it came: the same thought, and that sound has had its answer
                self._tell({"k": "said", "text": "", "joined": True})

    def _ended(self):
        """The voice is silent: what was said can be made out to its end."""
        return self._over or (self._n - self._loud) / RATE >= EARLY

    def _forget(self):
        """The sound older than what is kept goes, never that of the thought being said - but a thought that could not be
        made out for twice the longest one loses its beginning: no request carries more."""
        if self._from is not None and self._n - self._from > 2 * LONGEST * RATE:
            self._from, self._got = self._n - int(LONGEST * RATE), None
        keep = min(self._from if self._from is not None else self._n, self._n - int(KEPT * RATE))
        if keep - self._base > RATE * 10:
            del self._sound[:(keep - self._base) * 2]
            self._base = keep

    def end(self):
        with self._cond:
            self._close()
            self._cond.notify_all()

    def _close(self):
        self._closed = True
        if self._flying:
            self._flying[1].set()
        self._sound, self._done, self._from = bytearray(), [], None

    # --- making it out
    def _cut(self, a, b):
        a, b = max(a, self._base), min(b, self._n)
        return bytes(self._sound[(a - self._base) * 2:(b - self._base) * 2]) if b > a else b""

    def _due(self):
        """-> what to do now: ("hear", ...) | ("say", text) | ("miss",) | None - wait."""
        if self._from is None:
            return None
        covered = self._got is not None and self._got[0] >= self._loud
        failed = self._failed is not None and self._failed >= self._loud
        if self._over and (covered or failed):
            return self._closing(covered)
        if covered or failed:   # all the sound there is has been made out, or could not be: until there is more of it
            return None
        # the voice is silent: its end is made out at once, however many requests there were. While it goes on - not too
        # soon after the request before, and not under a second of it
        if not self._ended() and (self._clock() < self._next or self._n - self._from < RATE):
            return None
        return ("hear", self._loud, self._cut(self._from, self._loud + int(AFTER * RATE)))

    def _closing(self, covered):
        """The voice has ended and its sound is made out to the end, or could not be: what the thought ends in."""
        if not covered:
            return ("miss",)
        if self._got[1] or self._got[2] or self._head or self._alone:   # (alone, and that try failed: a sound with no words)
            return ("say", self._got[1])
        # a voice sounded, and with the earlier speech nothing new came of it: a short word is lost so at times ("yes", "no").
        # It is made out once more by itself before it is taken for a sound with no words
        self._alone = True
        return ("hear", self._loud, self._cut(self._from, self._loud + int(AFTER * RATE)))

    def _earlier(self):
        """The earlier speech heard again: (its sound, its text)."""
        took, left = [], CONTEXT * RATE * 2
        for pcm, text in reversed(self._done or ([self._lead] if self._lead else [])):
            if len(pcm) > left and took:
                break
            took.insert(0, (pcm, text))
            left -= len(pcm)
        gap = bytes(int(GAP * RATE) * 2)
        return b"".join(p + gap for p, _ in took), " ".join(t for _, t in took)

    def _wait(self):
        """-> what is due, once something is; None - the stream is over."""
        while not self._closed and not (do := self._due()):
            if self._gone():   # the page went without a word: nothing is kept or made out for nobody
                self._close()
                break
            self._cond.wait(0.05)
        return None if self._closed else do

    def _asking(self, loud, pcm):
        """The request that is about to go, and the marks of it."""
        before, earlier = (b"", "") if self._alone else self._earlier()
        cancel = threading.Event()
        self._flying = (loud, cancel)
        self._next = self._clock() + max(self._apart, PACE * (loud - self._from) / RATE)
        return {"loud": loud, "sound": before + pcm, "earlier": earlier, "begins": self._got[1] if self._got else "", "bare": not before,
                "final": self._ended(), "cancel": cancel, "thought": self._from}

    def _run(self):
        while True:
            with self._cond:
                do = self._wait()
                if do is None:
                    return
                if do[0] != "hear":
                    self._settle(do)
                    continue
                q = self._asking(do[1], do[2])
            got, failed, apart, alone = self._ask(q)
            with self._cond:
                self._flying = None
                self._apart = apart
                if apart:
                    self._next = max(self._next, self._clock() + apart)
                if self._closed or self._from != q["thought"]:
                    continue
                if alone:
                    self._alone = True   # asked again by itself, at once when the voice is silent
                else:
                    self._take(q, got, failed)

    def _ask(self, q):
        """One request -> (the text of the thought or None, the loud sample it failed at or None, s to the next request,
        whether the thought is to be made out by itself instead)."""
        try:
            new = beyond(q["earlier"], self._hear(q["sound"], q["cancel"]) or "", q["begins"])
            return new, None, 0.0, new is None
        except Cancelled:
            return None, None, self._apart, False
        except TooMany:
            # fewer requests while the voice goes on; of a voice that has ended nobody knows what it said - that is told at
            # once, and its text does not come when the recognition is free again
            return None, q["loud"] if q["final"] else None, min(LIMITED, max(1.0, self._apart * 2)), False
        except Exception:
            # with the earlier speech it failed (the sound is longer so): once more by itself
            return None, q["loud"] if q["bare"] else None, self._apart, not q["bare"]

    def _take(self, q, got, failed):
        """What a request has brought for the thought being said."""
        loud = q["loud"]
        self._failed = failed
        if failed is not None:
            self._next = max(self._next, self._clock() + 1.0)   # a recognition that fails is not asked at once again
        if got is None:
            return
        if not self._over and loud - self._from >= LONGEST * RATE:
            # longer than what is made out as one: its text so far is kept, the rest is made out from here, by itself
            self._head.append(got)
            self._from, self._got, self._alone = loud, None, True
            return
        news = self._got is None or self._got[1] != got
        self._got = (loud, got, q["bare"])
        if news and not (self._over and loud >= self._loud):   # the whole of it is told as `said`
            self._tell({"k": "words", "text": " ".join([*self._head, got]).strip(), "upto": round(loud / RATE, 2)})

    def _settle(self, do):
        """The thought has ended: its text, or the word that it was not made out - the answer to its last sound (those before it
        had theirs when the voice went on)."""
        last = do[1] if do[0] == "say" else None
        text = " ".join(x for x in [*self._head, last] if x) if last is not None else None
        upto = round(self._loud / RATE, 2)   # the second of the stream the thought ends at
        # unsure - a voice sounded and no words came of it, heard with the earlier speech and alone: a cough, or a word that
        # was lost. Whoever waits for a "no" must not take it for a silence
        self._tell({"k": "said", "text": text, "upto": upto, **({} if text else {"unsure": True})} if text is not None else {"k": "missed", "upto": upto})
        pcm = self._cut(self._from, self._loud + int(AFTER * RATE)) if last else b""
        if pcm and len(pcm) <= CONTEXT * RATE * 2:   # a longer one is not heard again with what is said next
            self._done.append((pcm, last))
            while sum(len(p) for p, _ in self._done) > CONTEXT * RATE * 2:
                self._done.pop(0)
        self._from, self._got, self._failed, self._over, self._alone, self._head = None, None, None, False, False, []


class Cancelled(Exception):
    """The request was stopped: its sound has no end in it."""


class TooMany(Exception):
    """The recognition asks for fewer requests."""
