"""The conversation of voice control with its model (spec d4704025): one, for as long as the microphone is on. It begins with
the hub in words (modules/voice/feeds.py); each phrase then brings only what has changed - the news of the feeds, the screen
when it is another, what became of the model's last lines - so the beginning is read from the model's cache and the answer
starts in about a second. The model remembers what was said: "it", a phrase said in two pieces, "no, the other one" need no
code. Nothing is asked of it while the person is silent.

A conversation grows with every phrase. Past GROW, or when more has happened in the hub than a phrase can carry, another is
begun beside it from the hub as it is now, with the last exchanges retold, and takes over between two phrases: never on one.

A backend is whatever holds such a conversation: open(prompt) -> an object with send(text, part, done), alive() and end()
(modules/voice/head_claude.py; the slot "listen" of a build's embed for ChatGPT)."""
import threading
import time

from modules.voice import decide

GROW = 150_000     # characters said past the beginning: about fifty phrases with their screens
STUCK = 30         # s an answer may take: the conversation is ended and begun anew
GONE = 60          # s without a word from the page: it is closed, and nobody has said so
KEPT = 8           # exchanges retold to the conversation begun anew
FIRST = "This is the hub as it is now. Answer with the one word: ok"


class Talk:
    """tell(event) - {k: "part", no, text} as an answer comes, {k: "line", no, text, why?} at its end.
    feeds() -> a Feeds of its own for each conversation; stamp() - what a conversation is opened with (the sign-in): another
    one - it is begun anew."""

    def __init__(self, open_, feeds, tell, stamp=None, grow=GROW):
        self._open, self._feeds, self._tell, self._stamp, self._grow = open_, feeds, tell, stamp or (lambda: None), grow
        self._lock = threading.RLock()
        self._now = self._next = None
        self._last = []          # (said, answered), the newest last
        self._dropped = set()
        self.over, self.seen = False, time.monotonic()
        self._begin()
        threading.Thread(target=self._watch, daemon=True).start()

    def touch(self):
        """The page is there."""
        self.seen = time.monotonic()

    # --- a conversation: {conv, feeds, sent, ready, pending: {no: since}, screen, stamp}
    def _begin(self):
        c = {"conv": None, "feeds": self._feeds(), "sent": 0, "ready": False, "pending": {}, "screen": None, "stamp": self._stamp(),
             "dead": False}
        with self._lock:
            if self._now is None:
                self._now = c
            else:
                self._next = c
        threading.Thread(target=self._start, args=(c,), daemon=True).start()

    def _start(self, c):
        try:
            conv = self._open(decide.prompt())
        except OSError:
            conv = None
        whole = c["feeds"].whole() if conv else ""
        with self._lock:
            told = "\n".join(f"SAID: {s}\nYOU: {a}" for s, a in self._last[-KEPT:])
            c["conv"] = conv
            first = f"{whole}\n\n" + (f"THE TALK SO FAR, begun before this\n{told}\n\n" if told else "") + FIRST
            if self.over or not conv or not conv.send(first, None, lambda said, why: self._ready(c, why)):
                c["dead"] = True
                if conv:
                    conv.end()
            waiting, c["held"] = c.pop("held", []), None
        for no, body in waiting:   # phrases said before it had started
            self._send(c, no, body)

    def _ready(self, c, why):
        with self._lock:
            c["ready"], c["dead"] = not why, c["dead"] or bool(why)
            self._swap()

    def _swap(self):
        """The conversation begun anew takes over when nobody waits for an answer of the old one."""
        n = self._next
        if n and n["dead"]:
            self._next = None
        elif n and n["ready"] and not self._now["pending"]:
            old, self._now, self._next = self._now, n, None
            if old["conv"]:
                old["conv"].end()

    # --- a phrase
    def ask(self, no, said, ctx):
        """False - the conversation is over."""
        ctx = ctx if isinstance(ctx, dict) else {}
        with self._lock:
            if self.over:
                return False
            self._swap()
            c = self._now
            if c["dead"]:   # it could not start or has died: once more, and this phrase is its first
                self._now = None
                self._begin()
                c = self._now
            shown = decide.screen(ctx.get("screen"))
            same, c["screen"] = shown == c["screen"], shown
            body = decide.request(said, c["feeds"].news(), None if same else shown, decide.did(ctx.get("did")))
            c["pending"][no] = (time.monotonic(), said)
            c["sent"] += len(body)
            if c["conv"] is None:
                c.setdefault("held", []).append((no, body))
            due = not self._next and (c["sent"] > self._grow or c["feeds"].stale or c["stamp"] != self._stamp())
        if c["conv"] is not None:
            self._send(c, no, body)
        if due:
            self._begin()
        return True

    def _send(self, c, no, body):
        if c["dead"] or not c["conv"].send(body, lambda piece: self._part(no, piece), lambda said, why: self._done(c, no, said, why)):
            self._done(c, no, "", "failed")

    def _part(self, no, piece):
        if no not in self._dropped and not self.over:
            self._tell({"k": "part", "no": no, "text": piece})

    def _done(self, c, no, said, why):
        with self._lock:
            since, asked = c["pending"].pop(no, (0, ""))
            if not since:
                return   # told of as failed already (stuck)
            c["sent"] += len(said)
            if said:
                self._last = [*self._last, (asked[:400], said[:600])][-KEPT:]
            if why:
                c["dead"] = True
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
                    c["dead"] = True
            for no in late:
                self._done(c, no, "", "slow")
            if late and c["conv"]:
                c["conv"].end()

    def end(self):
        with self._lock:
            self.over, gone = True, [c for c in (self._now, self._next) if c and c["conv"]]
        for c in gone:
            c["conv"].end()
