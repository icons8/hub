"""The trace of a talk with voice control, for looking into a trial afterwards: each phrase as it was heard, what the model
answered and how long it took, and from the page - every sound's text, what the plate said and what went where. Off unless
the owner has turned it on (hub.json: "voice_control": {"trace": true}): by default nothing of the words is written anywhere
but the messages that went to sessions.

One file in the hub's logs (this machine's own: no export and no report takes them), readable by the owner alone. The mask
of keys goes over every text; lines older than a week are dropped when a conversation begins."""
import json
import os
import time

import platforms
from core import redact

NAME = "voice-trace.jsonl"
KEEP = 7 * 24 * 3600
SAID, ANSWERED, NAMED = 2000, 4000, 200
NOTES = {"heard", "missed", "plate", "sent", "not sent", "answered", "not answered",   # what the page tells of the talk
         "words",   # ... and the stream of its sound: what a thought is so far, each time it is made out (modules/voice/stream.py)
         "read"}    # a file the model read (modules/web/diveread.py): its name and how much of it, never its text


def wanted(cfg):
    return isinstance(cfg.get("voice_control"), dict) and cfg["voice_control"].get("trace") is True


class Trace:
    def __init__(self, state_dir, run, model):
        self.path, self.run, self.model = os.path.join(state_dir, "logs", NAME), run, model
        self._fresh()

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

    def phrase(self, no, said, sent, answered, why, first, whole):
        """One phrase: sent - characters of the whole request, first and whole - s to the first piece of the answer and to its end."""
        row = {"ts": round(time.time(), 3), "run": self.run, "k": "phrase", "model": self.model, "no": no, "said": redact.mask(str(said))[:SAID],
               "answered": redact.mask(str(answered))[:ANSWERED], "sent": sent, "first": round(first, 2), "whole": round(whole, 2),
               **({"why": why} if why else {})}
        self._write(json.dumps(row, ensure_ascii=False) + "\n", os.O_WRONLY | os.O_CREAT | os.O_APPEND)
