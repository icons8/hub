"""The sound of a talk with voice control as one stream, and the text of it as it grows.

The page sends the sound of the microphone all the time it is on, and says with every piece whether a voice sounds now.
Nothing is cut out by the loudness and made out alone: a short phrase heard by itself ("the file", "logs") is taken for
another language or for nothing at all, and the same phrase heard after what was said before it comes out right. So what
is being said is made out again while the person speaks, each time together with the speech before it, and only the new
part of the text is told: `words` as it grows, `said` when the thought has ended - the voice is silent and the text
covers its last sound. A voice that goes on before that is the same thought. The recognition is the one the hub's
dictation has (the caller's `hear`), one request at a time.

The new part is told only when it is certain where it begins: the earlier speech stands in the text, from its first word
to its last. When it is not - the recognition gave the new speech alone, or the earlier one otherwise - nothing is cut by
a guess (the "do not" of "do not send" would go): the thought is made out once more by itself.

Every sound the page reports ends in one `said` (its text; "" - no words in it, or it went on as the same thought) or
one `missed` (it could not be made out), in the order of the sounds: the page counts on it. A thought whose voice has
ended is answered within `most` seconds, whatever was tried; one that was missed is gone, no text of it comes later -
but the beginning of a long one that was made out already is told with the `missed`: not done, and not lost."""
import array
import difflib
import re
import threading
import time

RATE = 16000       # samples a second: PCM, 16 bits, one channel
BEFORE = 0.7       # s of sound before the voice was noticed: its first syllable is quieter than the gate
AFTER = 0.4        # s after its last sound
EARLY = 0.15       # s of silence: what was said is made out to its end at once, not when the request before it comes back
CONTEXT = 6.0      # s of earlier speech heard again with the new; a thought longer than that is not heard again at all: a "stop" after a long dictation is not made out together with it
AS_ONE = 24.0      # s of a request the built-in model hears as one (modules/voice/local.py as_one): what would make it longer is not put before the thought
MISSES = 3         # thoughts in a row made out without the lead, and none with it before: this recognition does not write it
LONGEST = 45.0     # s of a thought made out as one: a longer one is made out in parts
SEAM = 10.0        # s before that in which the part ends: at the quietest moment of them, not in the middle of a word
PACE = 0.2         # of the thought's length: while the voice goes on, its requests begin that far apart at least
GAP = 0.3          # s of silence between the pieces of what is made out
KEPT = 90.0        # s of sound kept at all
LIMITED = 8.0      # s the requests are apart at most, when the recognition says there are too many
LEVEL = 0.5        # of the full height: every speech of a request is brought to this loudness - the earlier ones and the new one
RAISED = 16        # times at most: what is quieter than that is no speech to raise
SPOKEN = 1.0       # s of a voice with no words made of it: that long it was speech, not a thump
MOST = 30.0        # s after the end of the voice in which its thought is answered, unless the caller says

# a word; in the scripts written without spaces between words, a character
_ALONE = "\u0e00-\u0e7f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_WORD = re.compile(rf"[{_ALONE}]|[\w'-]+?(?=[{_ALONE}]|[^\w'-]|$)")


def _low(word):
    return word.lower().replace("\u0451", "\u0435")


def words(text):
    return [_low(w) for w in _WORD.findall(text)]


def level(pcm):
    """A speech at the loudness every speech of a request has. A lead recorded at full height stood before words said a
    tenth as loud, and the recognition gave the lead alone: the quiet words after it were no speech to it."""
    a = array.array("h")
    a.frombytes(bytes(pcm[:len(pcm) // 2 * 2]))
    peak = max(max(a, default=0), -min(a, default=0))
    gain = min(RAISED, LEVEL * 32767 / peak) if peak else 1
    if 0.9 < gain < 1.1:
        return bytes(pcm)
    return array.array("h", [max(-32768, min(32767, int(v * gain))) for v in a]).tobytes()


def beyond(earlier, whole, begins="", before="", firm=False):
    """`whole` is the text of the earlier speech and the new one made out together; -> the text of the new one, None - it is
    not certain where it begins. earlier - the text of the speech that stands right before the new one, as it was made out
    before: the place is found by its words. before - the text of what stands before that: a short word of it comes out
    otherwise each time or not at all, so only its length is counted on - and how far it may be off, only when `earlier`
    is firm: words nobody says by themselves (the lead). The person's own words may be said again, in what stands before
    and in the new speech, and a place found a word off may be the wrong one of two. begins - what the new speech was made
    out as a moment ago: its first words are where it begins when the earlier speech is not found, or was found to end a
    little after them. Not further on than the place found: what stands between is the person's, made out since ("send the
    file" a moment ago, "do not send the file" now) - unless it is the end of the lead over again."""
    spots = list(_WORD.finditer(whole))
    a, b = words(earlier), [_low(m.group()) for m in spots]
    if not a:
        return whole.strip()
    if not b:
        return ""
    ahead = len(words(before))
    at = _same(a, b, ahead, ahead // 3 + 1 if firm and ahead else 0)
    at = _begun(b, words(begins), at, ahead + len(a), a if firm else [])
    if at is None:
        return None
    return whole[spots[at].start():].strip() if at < len(b) else ""


def _same(a, b, ahead=0, play=0):
    """The word of b the earlier speech a ends before, by the words that are the same in both; None - it is not there from
    its beginning to its end. A few of its words may have come out otherwise, one in four; its last word must be there,
    and it must begin where it is looked for - after the `ahead` words before it, `play` more or fewer: the new speech may
    say the words of the earlier one again ("send it" - "wait, do not send it to maps"), and then they are not it."""
    slack = len(a) // 4
    lo = max(0, ahead - play)
    part = b[lo:ahead + play + len(a) + 2 + slack]
    blocks = [x for x in difflib.SequenceMatcher(None, a, part, autojunk=False).get_matching_blocks() if x.size]
    if not blocks or sum(x.size for x in blocks) < len(a) - slack:
        return None
    if blocks[-1].a + blocks[-1].size != len(a) or lo + blocks[0].b - blocks[0].a > ahead + play + slack:
        return None
    return lo + blocks[-1].b + blocks[-1].size


def _begun(b, want, at, due, lead):
    """The place where b goes on as the new speech began a moment ago (its first three words, or two): the nearest to `at`,
    from where the earlier speech is due to end (one nearer its beginning is its own words: they said the same again) up to
    `at`, or after the lead's last words written twice; with no `at`, the only one there is."""
    for n in (3, 2):   # one word is too little to tell the place by: it may stand in the earlier speech too
        hits = [i for i in range(len(b)) if b[i:i + n] == want[:n]] if len(want) >= n else []
        if at is not None:
            hits = [i for i in hits if due - 1 <= i <= at or i > at and b[at:i] == lead[at - i:]]
            if hits:
                return min(hits, key=lambda i: abs(i - at))
        elif hits:
            return hits[0] if len(hits) == 1 else None
    return at


class Stream:
    def __init__(self, hear, tell, clock=time.monotonic, lead=None, gone=lambda: False, most=MOST, dull=None, tempo=None):
        """hear(pcm, cancel, until) -> the text of that sound, "" - no words in it; it raises when it cannot be made out
        (by the moment `until` of the clock at the latest), and TooMany when the recognition asks for fewer requests.
        tell(event): {k: "words", text} - what the thought is so far, {k: "said", text}, {k: "missed", text?}. lead - (pcm,
        text): a few seconds of speech in the person's language heard before their first words, which have no speech of
        their own before them. gone() - nobody is there to hear it any more. most - s after the end of a voice in which its
        thought is answered: less than the page waits for it. dull(pcm, text, short, bare) - whether the text made of this
        sound was said: "" - it was; "muffled" (or True) - the sound has nothing of a voice's consonants in it (a muffled
        microphone) and the text is not to be trusted: told as not made out, with why; "none" - words nobody said, made of a
        short sound heard with nothing before it: a sound with no words. tempo - {longest, seam, pace,
        early}: other than LONGEST, SEAM, PACE and EARLY, for whoever waits for no end of a thought (the draft of a dictation:
        modules/voice/draft.py)."""
        tempo = {"longest": LONGEST, "seam": SEAM, "pace": PACE, "early": EARLY, **(tempo or {})}
        self._longest, self._seam_in, self._pace, self._early = (tempo[k] for k in ("longest", "seam", "pace", "early"))
        self._hear, self._tell, self._clock, self._gone, self._most, self._dull = hear, tell, clock, gone, most, dull
        self._lead = (level(lead[0]), lead[1]) if lead else None
        self._led, self._unled = False, 0   # the lead was found in a text once: this recognition writes it as its words are; until then - the thoughts without it
        self._missed = None      # ... and the last of them: a thought is several requests
        self._bare = None        # the loud sample of a sound to be heard with nothing before it: the lead was not found in its text
        self._cond = threading.Condition()
        self._sound, self._base, self._n = bytearray(), 0, 0   # the sound kept; the number of its first sample; samples so far
        self._from = None        # the sample the thought being said begins at; None - nobody speaks
        self._loud = 0           # its last loud sample
        self._over = False       # the page said the voice has ended
        self._until = 0.0        # ... and the moment its thought is answered by
        self._begun = 0          # sounds of the page so far: the last of them is the one the thought being said ends in
        self._head = []          # the texts of its parts made out already, when it is longer than what is made out as one
        self._seam = None        # the sample its next part ends at
        self._dead = False       # it could not be made out for so long that nothing more of it is asked
        self._holed = False      # a piece of its sound never came: it stays not made out, whatever comes of its parts
        self._alone = None       # the loud sample that is made out by itself: with the earlier speech its place was not certain, or nothing new came of it
        self._got = None         # (the sample it is made out up to, its text, heard apart from the earlier thoughts, with nothing before it at all): the newest text of the thought
        self._failed = None      # the loud sample the newest try that failed covered
        self._done = []          # earlier thoughts, the newest last: (pcm, text)
        self._flying = None      # the request on its way: (the loud sample it covers, its cancel, it is a part)
        self._apart = 0.0        # s between requests after TooMany
        self._next = 0.0         # the moment the next request may start while the voice goes on
        self._hold = 0.0         # ... and after a refusal or a failure, until the voice has ended
        self._closed = False
        self._speaking = False
        threading.Thread(target=self._run, daemon=True).start()

    # --- the page's side
    def feed(self, pcm, speaking, still=0, begun=None, hole=False):
        """The next piece of the sound. speaking - a voice sounds (the page's gate); still - ms since its last loud moment;
        begun - the sounds the page has found so far (None - a sound is each time the voice begins): each is answered once.
        hole - sound before this piece never came: a thought said then is not made out."""
        with self._cond:
            if self._closed:
                return
            start = self._n
            self._sound += pcm
            self._n += len(pcm) // 2
            new = max(0, begun - self._begun) if begun is not None else int(bool(speaking) and not self._speaking)
            self._begun += new
            self._begin(new, start)
            if hole:
                self._torn(new, speaking)
            if speaking or new:
                self._loud = max(self._loud, self._n - int(still * RATE / 1000))
            if self._from is not None:
                if not speaking and not self._over:
                    self._until = self._clock() + self._most
                self._over = not speaking
            self._speaking = bool(speaking)
            if self._flying and not self._flying[2] and self._flying[0] < self._loud and self._ended():
                self._flying[1].set()   # the request on its way does not hear the end: the end is made out now
            self._forget()
            self._cond.notify_all()

    def _begin(self, new, start):
        """`new` sounds of the page, the last of the `_begun` so far, begin with the piece that starts at the sample `start`."""
        for no in range(self._begun - new + 1, self._begun + 1):
            if self._from is None:
                self._from, self._got, self._failed = max(self._base, start - int(BEFORE * RATE)), None, None
                self._head, self._seam, self._dead, self._alone, self._holed = [], None, False, None, False
                self._loud = max(self._loud, self._from)
            else:   # the voice went on before the text of the sound before it came: the same thought, and that sound has had its answer
                self._tell({"k": "said", "text": "", "joined": True, "sound": no - 1})

    def _torn(self, new, speaking):
        """Sound before the piece just taken never came. The voice sounded into the hole, or sounds after it, or the page found
        a voice inside it: nobody knows the words of the hole. With silence in their place the rest would be told as the
        whole of what was said ("send it to maps" of "send it to maps... no, do not"), and the two halves put together are a
        phrase that was never said. The thought is not made out. One that had ended before the hole is whole."""
        if self._from is not None and (not self._over or new or speaking):
            self._dead = self._holed = True

    def _ended(self):
        """The voice is silent: what was said can be made out to its end."""
        return self._over or (self._n - self._loud) / RATE >= self._early

    def _forget(self):
        """The sound older than what is kept goes, never that of the thought being said - unless it could not be made out
        for twice the longest one: then nothing more of it is asked, and it ends as not made out when the voice does."""
        if self._from is not None and self._n - self._from > 2 * LONGEST * RATE:
            self._dead = True
        keep = min(self._from if self._from is not None and not self._dead else self._n, self._n - int(KEPT * RATE))
        if keep - self._base > RATE * 10:
            del self._sound[:(keep - self._base) * 2]
            self._base = keep

    def relead(self, lead):
        """Another recognition hears from now on: the lead it is to be given, None - none; whether it writes it is found anew."""
        with self._cond:
            self._lead = (level(lead[0]), lead[1]) if lead else None
            self._led, self._unled, self._missed = False, 0, None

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

    def _quietest(self, a, b):
        """The sample in the middle of the quietest fifth of a second between two samples: a long thought is cut there. Cut
        where a word sounds, its piece would be heard in both parts, as two words or as another one."""
        a = max(a, self._base)
        view, step, span = memoryview(self._cut(a, b)).cast("h"), RATE // 50, 10
        levels = [sum(map(abs, view[i:i + step])) for i in range(0, len(view) - step + 1, step)]
        if len(levels) < span:
            return b
        sums = [sum(levels[i:i + span]) for i in range(len(levels) - span + 1)]
        return a + (min(range(len(sums)), key=sums.__getitem__) + span // 2) * step

    def _due(self):
        """-> what to do now: ("hear", the loud sample, its sound, it is a part) | ("say", text) | ("miss",) | None - wait."""
        if self._from is None:
            return None
        now = self._clock()
        covered = self._got is not None and self._got[0] >= self._loud
        failed = self._failed is not None and self._failed >= self._loud
        if self._over and (failed or self._dead or now >= self._until):
            return ("miss",)   # it could not be made out, or not in the time there is: whatever was tried
        if self._dead:
            return None
        if self._over and covered:
            return self._closing()
        return self._part(now) if self._long(covered) else self._whole(now, covered, failed)

    def _long(self, covered):
        """The thought is longer than what is made out as one: the place its next part ends at is found."""
        if self._seam is None and not covered and self._loud - self._from >= self._longest * RATE:
            self._seam = self._quietest(self._from + int((self._longest - self._seam_in) * RATE), self._from + int(self._longest * RATE))
        return self._seam is not None

    def _part(self, now):
        if not self._over and now < max(self._next, self._hold):
            return None
        return ("hear", self._seam, self._cut(self._from, self._seam), True)

    def _whole(self, now, covered, failed):
        if covered or failed:   # all the sound there is has been made out, or could not be: until there is more of it
            return None
        # the voice has ended: its end is made out at once, whatever was refused before. A pause in it - at once too, but not
        # after a refusal: every breath would be one more request, and the limit would never be lifted. While it sounds -
        # not too soon after the request before, and not under a second of it
        if not self._over and (now < self._hold or not self._ended() and (now < self._next or self._n - self._from < RATE)):
            return None
        return ("hear", self._loud, self._cut(self._from, self._loud + int(AFTER * RATE)), False)

    def _closing(self):
        """The voice has ended and its sound is made out to the end: what the thought ends in."""
        if self._got[1] or self._got[2] or self._head or (self._lead and not self._done):   # (after the lead alone already)
            return ("say", self._got[1])
        # a voice sounded, and with the earlier thoughts nothing new came of it: a short word is lost so at times ("yes", "no").
        # It is made out once more apart from them before it is taken for a sound with no words
        self._alone = self._loud
        return ("hear", self._loud, self._cut(self._from, self._loud + int(AFTER * RATE)), False)

    def _room(self, pcm):
        """Bytes of sound that may stand before this one, the lead's own taken out; None - not even the lead may: with it a long
        thought would be cut at its pauses, and it needs no speech before it to be told in its language."""
        room = AS_ONE * RATE * 2 - len(pcm) - (len(self._lead[0]) + int(GAP * RATE) * 2 if self._lead else 0)
        return room if room >= 0 else None

    def _first(self, pcm):
        """The lead alone before the sound, as the first words of a talk are heard: (its sound, its text, ""); nothing
        where there is no lead."""
        fits = self._lead and self._room(pcm) is not None
        return (self._lead[0] + bytes(int(GAP * RATE) * 2), self._lead[1], "") if fits else (b"", "", "")

    def _earlier(self, pcm):
        """The earlier speech heard again: (its sound, the text of what stands last in it, the text of what stands before
        that). The new speech is told from the last one, so the last is what comes out the same each time: the lead where
        there is one (beside the CONTEXT seconds of their own words: it takes nothing from those), else the newest thought of
        two words or more - a single short word is made out otherwise every time, or not at all."""
        room = self._room(pcm)
        if room is None:
            return b"", "", ""
        took, left, gap = [], CONTEXT * RATE * 2, bytes(int(GAP * RATE) * 2)
        for said, text in reversed(self._done):
            room -= len(said) + len(gap)
            if len(said) > left or room < 0:
                break
            took.insert(0, (said, text))
            left -= len(said)
        firm = [x for x in took if len(words(x[1])) > 1]
        if self._lead:
            took.append(self._lead)
        elif firm and firm[-1] is not took[-1]:
            took.remove(firm[-1])
            took.append(firm[-1])
        return b"".join(p + gap for p, _ in took), took[-1][1] if took else "", " ".join(t for _, t in took[:-1])

    def _wait(self):
        """-> what is due, once something is; None - the stream is over."""
        while not self._closed and not (do := self._due()):
            if self._gone():   # the page went without a word: nothing is kept or made out for nobody
                self._close()
                break
            self._cond.wait(0.05)
        return None if self._closed else do

    def _asking(self, loud, pcm, part):
        """The request that is about to go, and the marks of it. By itself: a part after the first of a long thought, and
        the very sound that was not certain with the earlier speech - not what is said after it."""
        # apart - not with the earlier thoughts: a part after the first of a long thought (by itself), and the very sound that
        # was not certain with them, or of which nothing new came - that one after the lead alone, where there is a lead. By
        # itself such a sound comes back as words nobody said: a name out of a cough, a quiet "yes" in another language. So
        # with nothing before it only what the lead was not found before
        bare = bool(self._head) or self._bare == loud
        apart = bare or self._alone == loud
        before, earlier, ahead = (b"", "", "") if bare else self._first(pcm) if apart else self._earlier(pcm)
        now, cancel = self._clock(), threading.Event()
        self._flying = (loud, cancel, part)
        self._next = now + self._pace * (loud - self._from) / RATE
        return {"loud": loud, "sound": before + level(pcm), "earlier": earlier, "ahead": ahead, "begins": self._got[1] if self._got and not part else "", "bare": not before, "apart": apart or not before,
                "part": part, "final": self._over, "cancel": cancel, "thought": self._from,
                "until": self._until if self._over else now + self._most}   # both tries of a voice that has ended share its time

    def _run(self):
        while True:
            with self._cond:
                do = self._wait()
                if do is None:
                    return
                if do[0] != "hear":
                    self._settle(do)
                    continue
                q = self._asking(*do[1:])
            got, failed, apart, alone = self._ask(q)
            with self._cond:
                self._flying = None
                self._apart = apart
                if apart:
                    self._hold = self._clock() + apart
                if self._closed or self._from != q["thought"]:
                    continue
                if alone:   # this very sound once more by itself: at once when the voice has ended, within its time
                    self._alone, self._bare = q["loud"], q["loud"] if alone == "bare" else self._bare
                else:
                    self._take(q, got, failed)

    def _ask(self, q):
        """One request -> (the text or None, it failed, s between requests from now on, how this sound is to be made out
        instead: "apart" from the earlier speech, "bare" - with not even the lead before it, "" - it is made out)."""
        try:
            heard = self._hear(q["sound"], q["cancel"], q["until"]) or ""
            new = beyond(q["earlier"], heard, q["begins"], q["ahead"], bool(self._lead))
            if heard and self._lead and q["earlier"] == self._lead[1]:
                # by its own words alone: `begins` finds the place where the lead has not been written at all
                self._count(beyond(q["earlier"], heard, "", q["ahead"], True) is not None, q["thought"])
            # the place is not found after the lead alone: words were heard, and which of them are the person's nobody knows -
            # they are not lost, the sound is heard with nothing before it
            return new, False, 0.0, "" if new is not None else "bare" if q["apart"] or not q["ahead"] else "apart"
        except Cancelled:
            return None, False, self._apart, ""
        except TooMany:
            # fewer requests while the voice goes on; of a voice that has ended nobody knows what it said - that is told at
            # once, and its text does not come when the recognition is free again
            return None, q["final"], min(LIMITED, max(1.0, self._apart * 2)), ""
        except Exception:
            # with the earlier speech it failed (the sound is longer so): once more apart from it
            return None, q["apart"], self._apart, "" if q["apart"] else "apart"

    def _count(self, found, thought):
        """A lead that has not been found in one of the first MISSES thoughts is of no use with this recognition, and is dropped
        for the rest of the talk: kept, it would cost every thought one more request."""
        self._led = self._led or found
        if self._led or thought == self._missed:
            return
        self._missed, self._unled = thought, self._unled + 1
        if self._unled >= MISSES:
            self._lead = None

    def _take(self, q, got, failed):
        """What a request has brought for the thought being said."""
        loud = q["loud"]
        if failed:
            self._hold = max(self._hold, self._clock() + 1.0)   # a recognition that fails is not asked at once again
            if not q["part"] or q["final"]:   # (a part asked for while the voice went on is asked for again)
                self._failed = self._loud if q["part"] else loud
            return
        if got is None:
            return
        if q["part"]:   # the text of the part is kept, and what follows is made out from its end, by itself
            self._head.append(got)
            self._from, self._seam, self._got, self._failed, self._dead = loud, None, None, None, self._holed   # (a hole in it stays one)
            return
        news = self._got is None or self._got[1] != got
        self._got, self._failed = (loud, got, q["apart"], q["bare"]), None
        if news and not (self._over and loud >= self._loud):   # the whole of it is told as `said`
            self._tell({"k": "words", "text": " ".join([*self._head, got]).strip(), "upto": round(loud / RATE, 2)})

    def _settle(self, do):
        """The thought has ended: its text, or the word that it was not made out - the answer to its last sound (those before it
        had theirs when the voice went on)."""
        last = do[1] if do[0] == "say" else None
        pcm = self._cut(self._from, self._loud + int(AFTER * RATE)) if last is not None else b""
        head = " ".join(x for x in self._head if x)
        end = {"upto": round(self._loud / RATE, 2), "sound": self._begun}   # upto - the second of the stream it ends at
        # (a last part with no words after parts that were made out: the thought is those parts, as it was)
        doubt = self._judged(pcm, last) if last is not None and (last or not head) else ""
        if doubt == "none":   # words nobody said, made of a short sound with nothing before it: a sound with no words
            last = ""
        if doubt == "muffled":
            # whatever the recognition made of such a sound was not said: a name, a word of another language. The parts of a
            # long thought made out before it are told with it, as with any end that was not made out: not done, not lost
            self._tell({"k": "missed", **end, "why": "muffled", **({"text": head} if head else {})})
        elif last is None:
            # ... and what was made out of its beginning: nobody knows how it ended, so it is not done - and not lost
            self._tell({"k": "missed", **end, **({"text": head} if head else {})})
        else:
            self._said(" ".join(x for x in (head, last) if x), end, pcm, last)
        self._from, self._got, self._failed, self._over, self._alone, self._head, self._seam, self._dead = None, None, None, False, None, [], None, False
        self._holed = False

    def _said(self, text, end, pcm, last):
        # unsure - a voice sounded and no words came of it, heard with the earlier speech and alone: a cough, or a word that
        # was lost. Whoever waits for a "no" must not take it for a silence
        self._tell({"k": "said", "text": text, **end, **({} if text else {"unsure": True})})
        if last and len(pcm) <= CONTEXT * RATE * 2:   # a longer one is not heard again with what is said next
            self._done.append((level(pcm), last))
            while sum(len(p) for p, _ in self._done) > CONTEXT * RATE * 2:
                self._done.pop(0)

    def _judged(self, pcm, text):
        """What whoever judges the sound says of the text made of it: "" - it was said; "muffled" - the sound has nothing of a
        voice's consonants and the text is not to be trusted: not made out; "none" - no words at all. With no words made of
        it, only a sound as long as speech is judged: a thump is muffled too, and is nothing to tell of. The judge is told
        whether the sound is short (under a second of voice: a short word may be all low sounds by itself) and whether it
        was heard with nothing before it."""
        long = len(pcm) >= (BEFORE + AFTER + SPOKEN) * RATE * 2
        # the last part of a long thought is heard by itself too, but words stood before it: a name at the end of a phrase is
        # no made-up word, and dropped it would leave the rest told as the whole
        alone = bool(self._got and self._got[3]) and not any(self._head)
        if not self._dull or not (text or long):
            return ""
        doubt = self._dull(pcm, text, not long, alone)
        return "muffled" if doubt is True else doubt or ""


class Cancelled(Exception):
    """The request was stopped: its sound has no end in it."""


class TooMany(Exception):
    """The recognition asks for fewer requests."""
