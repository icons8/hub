"""The conversation of voice control with its model (spec d4704025): one, for as long as the microphone is on. It begins with
the hub in words (modules/voice/feeds.py); each phrase then brings only what has changed - the news of the feeds, the screen
when it is another, what became of the model's last lines - so the beginning is read from the model's cache and the answer
starts in about a second. The model remembers what was said: "it", a phrase said in two pieces, "no, the other one" need no
code. Nothing is asked of it while the person is silent.

A conversation grows with every phrase. Past GROW, or when more has happened in the hub than a phrase can carry, another is
begun beside it from the hub as it is now, with the last exchanges retold, and takes over between two phrases: never on one.
What was said to the old one meanwhile is told to the new one with its first phrase. Whatever is retold has gone through the
mask of keys first, as the phrase itself has.

A backend is whatever holds such a conversation: open(prompt) -> an object with send(text, part, done), alive() and end()
(modules/voice/head_claude.py; the slot "listen" of a build's embed for ChatGPT). A conversation that has failed, or that
nobody needs any more, is always ended: its process does not outlive it."""
import sys
import threading
import time

from core import redact
from modules.voice import decide

GROW = 150_000     # characters said past the beginning: about fifty phrases with their screens
STUCK = 30         # s an answer may take: the conversation is ended and begun anew
GONE = 60          # s without a word from the page: it is closed, and nobody has said so
KEPT = 8           # exchanges retold to the conversation begun anew
SAID, ANSWERED = 400, 600   # characters of an exchange that are retold
FIRST = "This is the hub as it is now. Answer with the one word: ok"


def _retold(rows):
    return "\n".join(f"SAID: {said}\nYOU: {answered}" for _, _, said, answered in rows)


class Talk:
    """tell(event) - {k: "part", no, text} as an answer comes, {k: "line", no, text, why?} at its end.
    feeds() -> a Feeds of its own for each conversation; stamp() - what a conversation is opened with (the sign-in): another
    one - it is begun anew."""

    def __init__(self, open_, feeds, tell, stamp=None, grow=GROW, trace=None):
        self._open, self._feeds, self._tell, self._stamp, self._grow = open_, feeds, tell, stamp or (lambda: None), grow
        self._trace, self._times = trace, {}   # the owner's own trace of the talk (modules/voice/trace.py); phrase -> [sent, first piece at]
        self._lock = threading.RLock()
        self._now = self._next = None
        self._last, self._serial = [], 0   # (number, the conversation it was in, said, answered), the newest last: masked
        self._dropped = set()
        self.over, self.seen = False, time.monotonic()
        self._begin()
        threading.Thread(target=self._watch, daemon=True).start()

    def touch(self):
        """The page is there."""
        self.seen = time.monotonic()

    # --- a conversation: {conv - once it has been told of the hub, opened - from its first moment, feeds, sent, ready, dead, pending: {no: (since, said)}, screen, stamp, told, held}
    def _begin(self):
        c = {"conv": None, "opened": None, "feeds": self._feeds(), "sent": 0, "ready": False, "pending": {}, "screen": None, "stamp": self._stamp(),
             "dead": False, "told": 0, "held": []}
        with self._lock:
            if self._now is None:
                self._now = c
            elif self._next is None:
                self._next = c
            else:
                return   # two phrases close together both found it due: one is begun
        threading.Thread(target=self._start, args=(c,), daemon=True).start()

    def _start(self, c):
        whole = ""
        try:
            c["opened"] = self._open(decide.prompt())
            whole = c["feeds"].whole()
        except Exception as e:   # noqa: BLE001 - whatever it was, a phrase that waits for this conversation is told so
            if not isinstance(e, OSError):
                print(f"voice control: the conversation did not begin: {type(e).__name__}", file=sys.stderr, flush=True)
        with self._lock:
            told, c["told"] = _retold(self._last[-KEPT:]), self._serial
            dead = self.over or c["dead"] or not whole
        first = f"{whole}\n\n" + (f"THE TALK SO FAR, begun before this\n{told}\n\n" if told else "") + FIRST
        # not under the lock: a process that hangs at its start does not read its input, and nothing could end it
        sent = not dead and c["opened"].send(first, None, lambda said, why: self._ready(c, why))
        with self._lock:
            c["conv"] = c["opened"]
            if self.over or not sent:
                self._kill(c)
            waiting, c["held"] = c["held"], []
        for no, body in waiting:   # phrases said before it had started
            self._send(c, no, body)

    def _kill(self, c):
        """It answers nobody any more, and its process goes. From a thread of its own: a backend ends under its own lock, and
        tells of the answers it will never give."""
        c["dead"] = True
        if c["opened"] and not c.get("ended"):
            c["ended"] = True
            threading.Thread(target=c["opened"].end, daemon=True).start()

    def _ready(self, c, why):
        with self._lock:
            c["ready"] = not why
            if why or self.over:
                self._kill(c)
            self._swap()

    def _swap(self):
        """The conversation begun anew takes over when nobody waits for an answer of the old one."""
        n = self._next
        if n and n["dead"]:
            self._next = None
            self._kill(n)
        elif n and n["ready"] and not self._now["pending"]:
            old, self._now, self._next = self._now, n, None
            self._kill(old)

    # --- a phrase
    def _current(self):
        """The conversation the next phrase goes to: the one begun anew when it is ready; one that could not start or has
        died is begun once more, and this phrase is its first."""
        self._swap()
        if self._now["dead"]:
            self._kill(self._now)
            self._now = None
            self._begin()
        return self._now

    def _body(self, c, said, ctx, file=None, by=""):
        """The phrase with what has changed since the one before, for this conversation."""
        shown = decide.screen(ctx.get("screen"))
        same, c["screen"] = shown == c["screen"], shown
        # what was said to another conversation while this one was starting
        missed = _retold([x for x in self._last if x[0] > c["told"] and x[1] is not c][-KEPT:]) if c["conv"] is not None else ""
        if c["conv"] is not None:
            c["told"] = self._serial
        # a phrase said before the conversation has begun brings no news: the hub in words is still to be read, whole
        news = c["feeds"].news() if c["conv"] is not None else ""
        return decide.request(said, news, None if same else shown, decide.did(ctx.get("did")), missed, file, by)

    def ask(self, no, said, ctx, file=None, by=""):
        """False - the conversation is over. file - a file the model asked to read, from the server's own hands (the page
        cannot put one in): it goes with this phrase. by - what made its words out."""
        ctx = ctx if isinstance(ctx, dict) else {}
        with self._lock:
            if self.over:
                return False
            c = self._current()
            body = self._body(c, said, ctx, file, by)
            c["pending"][no] = (time.monotonic(), said)
            c["sent"] += len(body)
            self._times[no] = [len(body), 0]
            ahead = c["conv"] is None
            if ahead:
                c["held"].append((no, body))
            due = not self._next and (c["sent"] > self._grow or c["feeds"].stale or c["stamp"] != self._stamp())
        if not ahead:
            self._send(c, no, body)
        if due:
            self._begin()
        return True

    def _send(self, c, no, body):
        if c["dead"] or not c["conv"].send(body, lambda piece: self._part(no, piece), lambda said, why: self._done(c, no, said, why)):
            self._done(c, no, "", "failed")

    def _part(self, no, piece):
        if no in self._times and not self._times[no][1]:
            self._times[no][1] = time.monotonic()
        if no not in self._dropped and not self.over:
            self._tell({"k": "part", "no": no, "text": piece})

    def _done(self, c, no, said, why):
        with self._lock:
            since, asked = c["pending"].pop(no, (0, ""))
            if not since:
                return   # told of as failed already (stuck)
            sent, first = self._times.pop(no, (0, 0))
            if self._trace:
                now = time.monotonic()
                self._trace.phrase(no, asked, sent, said, why, (first or now) - since, now - since)
            c["sent"] += len(said)
            if said:
                self._serial += 1
                # masked before it is cut: half a key is known to the mask no more
                self._last = [*self._last, (self._serial, c, redact.mask(asked)[:SAID], redact.mask(said)[:ANSWERED])][-2 * KEPT:]
            if why:
                self._kill(c)
            quiet = no in self._dropped or self.over
            self._dropped.discard(no)
            self._swap()
        if not quiet:
            self._tell({"k": "line", "no": no, "text": said, **({"why": why} if why and not said else {})})

    def drop(self, no):
        """Nobody waits for the answer about this phrase any more. The model still gives it: the conversation is one."""
        with self._lock:
            if any(no in c["pending"] for c in (self._now, self._next) if c):
                self._dropped.add(no)

    def _watch(self):
        while not self.over:
            time.sleep(1)
            now = time.monotonic()
            if now - self.seen > GONE:
                return self.end()
            with self._lock:
                c = self._now
                late = [no for no, (since, _) in c["pending"].items() if now - since > STUCK] if c else []
                if late:
                    self._kill(c)
            for no in late:
                self._done(c, no, "", "slow")

    def end(self):
        with self._lock:
            self.over = True
            for c in (self._now, self._next):
                if c:
                    self._kill(c)
