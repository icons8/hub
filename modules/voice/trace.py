"""The trace of a talk with voice control, for looking into a trial afterwards: each phrase as it was heard, what the model
answered and how long it took, and from the page - every sound's text, what the plate said and what went where. Off unless
the owner has turned it on (hub.json: "voice_control": {"trace": true}): by default nothing of the words is written anywhere
but the messages that went to sessions.

One file in the hub's logs (this machine's own: no export and no report takes them), readable by the owner alone. The mask
of keys goes over every text; lines older than a week are dropped when a conversation begins. Beside it, in a folder as
private and kept as long, the sound of every request to the recognition as it went (`request`): what was heard wrongly is
looked into by listening to what was sent."""
import cmath
import json
import math
import os
import threading
import time
import wave

import platforms
from core import redact

NAME = "voice-trace.jsonl"
KEEP = 7 * 24 * 3600
SAID, ANSWERED, NAMED = 2000, 4000, 200
NOTES = {"heard", "missed", "plate", "sent", "not sent", "answered", "not answered",   # what the page tells of the talk
         "page",    # ... and of itself: the sound it has (samples a second, the microphone, what the browser does to it), the browser
         "words"}   # ... and the stream of its sound: what a thought is so far, each time it is made out (modules/voice/stream.py)
SOUNDS = "voice-sound"   # the folder beside the trace: the sound of every request to the recognition, as it went
RATE = 16000
# Hz: a voice has its vowels in the first two and its consonants above them; a sound with nothing over a thousand is muffled,
# and no recognition makes words out of it
BANDS = ((60, 300), (300, 1000), (1000, 2000), (2000, 4000), (4000, 7500))
WINDOW = 4   # s of the talk's sound in one file, and in one line about how it sounds


def _spectrum(frame):
    """The power of each frequency of a frame (its length a power of two), by the fast Fourier transform."""
    n = len(frame)
    x = [complex(frame[int(f"{i:0{n.bit_length() - 1}b}"[::-1], 2)]) for i in range(n)]
    size = 2
    while size <= n:
        turn = [cmath.exp(-2j * cmath.pi * k / size) for k in range(size // 2)]
        for at in range(0, n, size):
            for k in range(size // 2):
                a, b = x[at + k], x[at + k + size // 2] * turn[k]
                x[at + k], x[at + k + size // 2] = a + b, a - b
        size *= 2
    return [abs(v) ** 2 for v in x[:n // 2]]


def bands(pcm, rate=RATE, frame=1024, most=24):
    """How loud a sound (PCM, 16 bits) is in each of BANDS: dB, where a sine of the full height is -3; -120 - nothing there.
    Up to `most` frames of it, spread over its whole length. None - shorter than a frame."""
    view = memoryview(bytes(pcm[:len(pcm) // 2 * 2])).cast("h")
    count = len(view) // frame
    if not count:
        return None
    hann = [0.5 - 0.5 * math.cos(2 * math.pi * i / frame) for i in range(frame)]
    weight, power = sum(w * w for w in hann), [0.0] * len(BANDS)
    picked = [i * count // min(count, most) for i in range(min(count, most))]
    for f in picked:
        got = _spectrum([view[f * frame + i] / 32768 * hann[i] for i in range(frame)])
        for b, (lo, hi) in enumerate(BANDS):
            power[b] += 2 * sum(got[lo * frame // rate:hi * frame // rate + 1]) / (frame * weight)
    return [round(10 * math.log10(max(p / len(picked), 1e-12)), 1) for p in power]


def wanted(cfg):
    return isinstance(cfg.get("voice_control"), dict) and cfg["voice_control"].get("trace") is True


def sweep(state_dir):
    """A conversation begins with the trace off: what an earlier trace left is still dropped when it is a week old, lines
    and sounds - a trace turned off leaves nothing lying past its time. -> None"""
    logs = os.path.join(state_dir, "logs")
    if os.path.exists(os.path.join(logs, NAME)) or os.path.isdir(os.path.join(logs, SOUNDS)):
        Trace(state_dir, "", "")   # its beginning is the sweep; it writes nothing more


class Trace:
    def __init__(self, state_dir, run, model):
        self.path, self.run, self.model = os.path.join(state_dir, "logs", NAME), run, model
        self.sounds, self._asked = os.path.join(state_dir, "logs", SOUNDS), 0
        self._air, self._windows = {"sent": bytearray(), "bare": bytearray()}, 0
        self._jobs, self._busy, self._lock = [], False, threading.Lock()
        self._fresh()
        self._stale()

    def _aside(self, job):
        """A sound is written out and its bands are counted beside the talk, one after another: nothing of the talk waits for
        its own trace."""
        with self._lock:
            self._jobs.append(job)
            if self._busy:
                return
            self._busy = True
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        while True:
            with self._lock:
                if not self._jobs:
                    self._busy = False
                    return
                job = self._jobs.pop(0)
            try:
                job()
            except Exception:   # a trace that cannot be written stops no talk
                pass

    def settled(self):
        """Everything told so far is written."""
        with self._lock:
            return not self._busy

    def _stale(self):
        """... and the sounds as old."""
        try:
            for name in os.listdir(self.sounds):
                path = os.path.join(self.sounds, name)
                if name.endswith(".wav") and os.path.getmtime(path) < time.time() - KEEP:
                    os.unlink(path)
        except OSError:
            pass

    def _fresh(self):
        """What is older than a week goes."""
        try:
            with open(self.path, encoding="utf-8") as f:
                rows = f.readlines()
        except OSError:
            return
        keep = []
        for raw in rows:
            try:
                if json.loads(raw).get("ts", 0) > time.time() - KEEP:
                    keep.append(raw)
            except ValueError:
                pass
        if len(keep) != len(rows):
            self._write("".join(keep), os.O_WRONLY | os.O_CREAT | os.O_TRUNC)

    def _write(self, text, how):
        try:
            os.makedirs(os.path.dirname(self.path), exist_ok=True)
            fd = os.open(self.path, how, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(text)
            platforms.current.close_private(self.path)   # also a file that was there before, with other rights
        except OSError:
            pass   # a trace that cannot be written stops no talk

    def note(self, row):
        """What the page tells of the talk (modules/web/bundled/dive/main.js): k - heard (the text of a sound, "" - no words in
        it), missed (a sound that was not made out), plate (what the plate said), sent / not sent (words for a session: to,
        text, why), answered / not answered (a card: to, text). -> whether it was a line of the trace."""
        k = row.get("k")
        if k not in NOTES:
            return False
        out = {"ts": round(time.time(), 3), "run": self.run, "k": k}
        for key, most in (("text", ANSWERED), ("to", NAMED), ("why", NAMED)):
            if isinstance(row.get(key), str) and (row[key] or key == "text"):
                out[key] = redact.mask(row[key])[:most]
        self._write(json.dumps(out, ensure_ascii=False) + "\n", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        return True

    def row(self, k, **numbers):
        """A line of the hub's own about the sound: a hole in it (hole: the piece n came ms after the one before ended)."""
        row = {"ts": round(time.time(), 3), "run": self.run, "k": k, **{key: v for key, v in numbers.items() if isinstance(v, (int, float)) and not isinstance(v, bool)}}
        self._write(json.dumps(row, ensure_ascii=False) + "\n", os.O_WRONLY | os.O_CREAT | os.O_APPEND)

    def request(self, pcm, text=None, why=""):
        """A request to the recognition as it went: its sound (PCM, 16 kHz, 16 bits, one channel) in a file of its own beside
        the trace, the owner's alone and kept as long, and the whole of the answer - before the earlier speech is cut out of
        it - or why there was none. s - how long the sound is, peak - its loudest sample, of 1."""
        self._asked += 1
        head, name, pcm = {"ts": round(time.time(), 3), "run": self.run, "k": "request"}, f"{self.run}-{self._asked:04d}.wav", bytes(pcm)
        tail = {"why": redact.mask(str(why))[:NAMED]} if text is None else {"text": redact.mask(str(text))[:ANSWERED]}
        self._aside(lambda: self._write(json.dumps({**head, **self._kept(name, pcm), **tail}, ensure_ascii=False) + "\n", os.O_WRONLY | os.O_CREAT | os.O_APPEND))

    def _kept(self, name, pcm):
        """A sound goes into a file of its own -> what the trace says of it: wav - the file ("" - it could not be kept: that
        stops no talk), s - how long it is, peak - its loudest sample, of 1, bands - how loud it is in each of BANDS."""
        pcm = bytes(pcm[:len(pcm) // 2 * 2])
        try:
            platforms.current.makedirs_private(self.sounds)
            fd = os.open(os.path.join(self.sounds, name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f, wave.open(f, "wb") as w:
                w.setnchannels(1), w.setsampwidth(2), w.setframerate(RATE), w.writeframes(pcm)
            platforms.current.close_private(os.path.join(self.sounds, name))
        except OSError:
            name = ""
        peak = max(map(abs, memoryview(pcm).cast("h")), default=0) / 32768
        return {"wav": name, "s": round(len(pcm) / 2 / RATE, 2), "peak": round(peak, 3), "bands": bands(pcm)}

    def heard(self, sent, bare):
        """The sound of the talk as it comes, a piece at a time: sent - what goes to the recognition (the browser has taken the
        echo and the noise out of it and set its loudness), bare - the same moment of the microphone with none of that done.
        Every WINDOW s both go into files side by side with one line about them (sound: n, sent, bare - each as `request`
        tells of its sound): when what was said is not what was heard, the two tell whether the microphone or the browser's
        doing made it so."""
        self._air["sent"] += sent
        self._air["bare"] += bare
        size = WINDOW * RATE * 2
        if len(self._air["sent"]) < size:
            return
        self._windows += 1
        row, n = {"ts": round(time.time(), 3), "run": self.run, "k": "sound", "n": self._windows}, self._windows
        both = {kind: bytes(pcm[:size * 2]) for kind, pcm in self._air.items() if pcm}   # (never more than twice the window)
        for pcm in self._air.values():
            pcm.clear()

        def write():
            for kind, pcm in both.items():
                row[kind] = self._kept(f"{self.run}-{kind}-{n:04d}.wav", pcm)
            self._write(json.dumps(row, ensure_ascii=False) + "\n", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
        self._aside(write)

    def phrase(self, no, said, sent, answered, why, first, whole):
        """One phrase: sent - characters of the whole request, first and whole - s to the first piece of the answer and to its end."""
        row = {"ts": round(time.time(), 3), "run": self.run, "k": "phrase", "model": self.model, "no": no, "said": redact.mask(str(said))[:SAID],
               "answered": redact.mask(str(answered))[:ANSWERED], "sent": sent, "first": round(first, 2), "whole": round(whole, 2),
               **({"why": why} if why else {})}
        self._write(json.dumps(row, ensure_ascii=False) + "\n", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
