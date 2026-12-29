"""The draft of a recording: the words while the person still speaks. The exact text stays the one of the recognition
after the stop (transcribe.py); the draft is only what the person sees until then.

A draft is given by the recognizer that gives the exact text, or by none: two different ones would disagree in front of the
person. Which recognizer that is, nobody above this file knows: `opener` says whether there is a draft here, and `Draft`
is one recording. A recognizer that can give a draft has a row in SOURCES: (cfg, state) → a function that opens its ears
for one recording, or None. The ears: `hear(pcm, cancel, until)` as modules/voice/stream.py asks for it, `off` — why there
is no more of the draft ("" — there is), `stop()` — nothing of it runs any more when it returns.

    draft = opener(cfg, state)()          # the recording begins
    draft.feed(pcm, speaking, still)      # 16 kHz, 16 bits, one channel, about ten times a second
    draft.text()                          # what is made out so far
    draft.stop()                          # before the exact recognition starts; → the last text

A draft that fails takes nothing with it: the recording and its exact text do not pass through here."""
import threading
import time

from modules.voice import localdraft, stream, transcribe

SOURCES = {"local": localdraft.source}   # voice.cmd and the cloud: no draft
SILENT = 120   # s without a piece of sound: the page went without a word


def opener(cfg, state=None):
    """→ a function that begins the draft of one recording, or None: the recognizer of the exact text here gives none."""
    plan = transcribe.recognizers(cfg, state)
    source = SOURCES.get(plan[0][0]) if plan else None
    ears = source(cfg, state) if source else None
    return (lambda: Draft(ears())) if ears else None


class Draft:
    def __init__(self, ears, clock=time.monotonic):
        self._ears, self._clock, self._lock = ears, clock, threading.Lock()
        self._done, self._now, self._fed = [], "", clock()
        self._stream = stream.Stream(ears.hear, self._told, clock=clock, gone=self._gone)

    def feed(self, pcm, speaking, still=0, begun=None, hole=False):
        """The next piece of the sound and what the page's gate says of it (stream.Stream.feed)."""
        self._fed = self._clock()
        if self._ears.off:
            self._stream.end()
        else:
            self._stream.feed(pcm, speaking, still, begun, hole)

    def text(self):
        with self._lock:
            return " ".join(x for x in (*self._done, self._now) if x)

    def off(self):
        """Why no more words will come ("" — they will)."""
        return self._ears.off

    def stop(self):
        self._stream.end()
        self._ears.stop()
        return self.text()

    def _told(self, event):
        with self._lock:
            if event["k"] == "words":
                self._now = event["text"]
            elif not event.get("joined"):   # (joined: the same thought goes on, its words stay)
                # a thought that was not made out to its end keeps the words the person has seen
                text = event["text"] if event["k"] == "said" else self._now or event.get("text", "")
                self._done.append(text)
                self._now = ""

    def _gone(self):
        if self._clock() - self._fed <= SILENT:
            return False
        self._ears.stop()
        return True
