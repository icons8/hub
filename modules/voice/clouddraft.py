"""The draft of a recording by ChatGPT, where the person chose it for the hub's voice: the ears of modules/voice/draft.py. The
service takes a whole sound and answers with its whole text, so what is being said is asked for again while the person
speaks, as in a talk (cloudears.answer: the same request, the same patience). Not all of it each time: the stream cuts a
long recording into parts (draft.TEMPO), and one that is made out is not sent again. `tempo` keeps the requests of a longer
part further apart: they count toward the person's limit.

It refused, the limit is over, or it is silent: the model on this machine makes that very sound out and the rest of the
recording (localdraft.py), and the recordings of the next REST seconds from their first word. Nobody is told: the words go on.
With no such model here the words end - at once where a next request would be refused too, after FAILS in a row otherwise.
The exact text goes its own way (transcribe.py) and says of a refusal what there is to say.

Another model was chosen in the middle, or the voice was turned off: no more sound goes to the service."""
import sys
import threading
import time

from modules.voice import cloudears, install, localdraft, stream, transcribe

FAILS = 3      # requests in a row that failed, with nobody to stand in
_again = 0.0   # the moment ChatGPT may be asked for a draft again, where a model stands in for it


def source(cfg, state=None):
    """draft.SOURCES: ChatGPT chosen here → a function that opens its ears; else None."""
    from core import i18n
    state = transcribe._state(state)
    return (lambda: Ears(state, cfg, i18n.current(), localdraft.source(cfg, state))) if install.cloud_on(state) else None


def fresh():
    """The person has just chosen ChatGPT: a refusal of before is forgotten."""
    global _again
    _again = 0.0


class Ears:
    tempo = {"pace": 0.15}   # of the length of the part between the beginnings of two requests: 1.8 s at its longest

    def __init__(self, state, cfg, lang, here):
        """here - a function that opens the ears of the model on this machine, None - there is none that gives a draft."""
        self._state, self._cfg, self._lang, self._here = state, cfg, lang, here
        self._took, self._failed = [], 0
        self._why, self._second, self._lock = "", None, threading.Lock()
        if here and time.monotonic() < _again:
            self._stand_in()

    @property
    def off(self):
        return self._why or (self._second.off if self._second else "")

    @property
    def passes(self):
        return [*self._took, *(self._second.passes if self._second else ())]

    @property
    def by(self):
        return f", {cloudears.NAME}" + (f" {len(self._took)} of them, then the model here" if self._second else "")

    def hear(self, pcm, cancel, until):
        if transcribe.turned_off(self._state):   # the voice was switched off in the middle, its choice kept
            self._end("off")
        if self._why:   # (the stream may ask once more before it is told of the end)
            raise RuntimeError(self._why)
        if not self._second and install.cloud_on(self._state):
            began = time.monotonic()
            try:
                text = cloudears.answer(self._state, self._cfg, self._lang, pcm, cancel, until)
            except cloudears.Refused as e:
                self._refused(e.code)
            else:
                self._took.append(time.monotonic() - began)
                self._failed = 0
                return text
        return self._stand_in().hear(pcm, cancel, until)

    def stop(self):
        with self._lock:
            self._why = self._why or "stopped"
        if self._second:
            self._second.stop()

    def _refused(self, code):
        global _again
        self._failed += 1
        print(f"voice draft: {cloudears.NAME} gave no text ({code})", file=sys.stderr, flush=True)
        if self._here:
            _again = time.monotonic() + cloudears.REST
            return
        if code != "cloud_failed" or self._failed >= FAILS:
            self._end(code)
        raise stream.TooMany(code)   # not the same sound again at once, and the next one later each time

    def _stand_in(self):
        """The ears of the model here, opened once."""
        if not self._here:
            self._end("changed")
        with self._lock:   # a stop that comes meanwhile finds them, or they are not opened
            if self._why:
                raise RuntimeError(self._why)
            self._second = self._second or self._here()
            return self._second

    def _end(self, why):
        with self._lock:
            self._why = self._why or why
