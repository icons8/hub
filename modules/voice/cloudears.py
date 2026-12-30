"""ChatGPT in a talk with voice control, where the person chose it for the hub's voice («Settings → Modules → Voice»: one
choice for the dictation and for voice control, the owner's word, 2026-12-30). The service and the hub's sign-in are the
cloud row's (the slot voice_cloud, core/embed.py): with no such code in the tree nothing here runs.

The choice is asked for before every request: a press takes effect with the next words of a talk that goes on. While
ChatGPT hears, no model of the talk is in memory (modules/web/diveweb.py lets it go).

It refused, the limit is over, or it is silent for PATIENCE: that very request is made out by the model on this machine, as
a dictation is, the page is told once why and who hears now, and for REST seconds the talk goes by that model. The late
answer of a request that was given up goes nowhere. With no model here every request asks ChatGPT again."""
import io
import os
import sys
import tempfile
import threading
import time
import wave

from modules.voice import control, install, stream

NAME = "ChatGPT"
PATIENCE = 4.0   # s an answer is waited for (measured: 0.4-2.5 s for 3-20 s of sound, on a busy machine too) ...
SOUND = 10       # ... and one more for so many seconds of the sound
REST = 60.0      # s after a refusal in which ChatGPT is not asked


def signed(state, lang):
    """The hub has a ChatGPT sign-in: the cloud row has nothing left to do before it can hear."""
    from core import cutout
    if not cutout.present("voice_cloud"):
        return False
    from modules.voice import chatgpt
    return chatgpt.row(install.base(lang), state).get("act") is None


def ready(state, lang):
    """ChatGPT hears a talk now: chosen, with a sign-in."""
    return install.cloud_on(state) and signed(state, lang)


class Refused(Exception):
    """ChatGPT gave no text: `code` - the cloud row's (cloud_login, cloud_limit, cloud_failed, cloud_blocked)."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _wav(pcm):
    out = io.BytesIO()
    with wave.open(out, "wb") as f:
        f.setnchannels(1), f.setsampwidth(2), f.setframerate(stream.RATE), f.writeframes(pcm)
    return out.getvalue()


def _asked(state, cfg, lang, pcm):
    """One request to the service -> its text. In this process, a process a request would cost more than the answer on a
    busy machine; by the command only where it needs what the command has: the proxy of the settings (transcribe.cloud_proxy)."""
    from modules.voice import chatgpt, transcribe
    wav, lang = _wav(pcm), install.base(lang)
    if hasattr(chatgpt, "recognize") and not transcribe.cloud_proxy(cfg):
        return chatgpt.recognize(state, wav, lang)
    with tempfile.TemporaryDirectory(prefix="hub-voice-") as tmp:
        path = os.path.join(tmp, "voice.wav")
        with open(path, "wb") as f:
            f.write(wav)
        try:
            return transcribe._recognize(transcribe.cloud_command(state, lang), path, "cloud", None, None, cfg)
        except transcribe.Empty:
            return ""


def answer(state, cfg, lang, pcm, cancel, until):
    """One request of a talk or of a draft -> its text; Refused - with its silence for PATIENCE too; Cancelled - at once."""
    got, came = [], threading.Event()

    def ask():
        try:
            got.append(_asked(state, cfg, lang, pcm))
        except Exception as e:  # noqa: BLE001 - whatever it was, the model here makes the sound out
            code = getattr(e, "code", None) or getattr(e, "kind", None)
            got.append(Refused(code if isinstance(code, str) and code.startswith("cloud_") else "cloud_failed"))
        came.set()
    # a thread: neither a cancel nor the end of the patience waits for the network
    threading.Thread(target=ask, daemon=True, name="voice-cloud").start()
    end = min(until, time.monotonic() + PATIENCE + len(pcm) / 2 / stream.RATE / SOUND)
    while not came.wait(0.02):
        if cancel.is_set():
            raise stream.Cancelled()
        if time.monotonic() >= end:
            raise Refused("cloud_failed")
    if cancel.is_set():
        raise stream.Cancelled()
    if isinstance(got[0], Refused):
        raise got[0]
    return got[0]


class Ears:
    """ChatGPT in one talk. told(event) - to the page: {k: "ears", why, name} - it refused, and `name` hears for now ("" -
    nobody does)."""

    def __init__(self, state, cfg, lang, told):
        self.state, self._cfg, self._lang, self._told = state, cfg, lang, told
        self._again, self._why = 0.0, ""   # the moment it may be asked again; the refusal the page was told of

    def fresh(self):
        """The person has just chosen who hears: a refusal of before is forgotten."""
        self._again, self._why = 0.0, ""

    def hear(self, pcm, cancel, until):
        """The sound -> its text, None - the model on this machine is to make it out. Cancelled - at once."""
        if not install.cloud_on(self.state):
            return None
        if time.monotonic() >= self._again or not control.name(self.state):
            try:
                text = answer(self.state, self._cfg(), self._lang, pcm, cancel, until)
            except Refused as e:
                self._refused(e.code)
                if not control.name(self.state):   # nobody stands in: the stream asks more seldom, as of any recognition
                    raise (stream.TooMany if e.code == "cloud_limit" else RuntimeError)(e.code) from None
            else:
                self.fresh()
                install.cloud_answered(self.state)
                return text
        return None

    def _refused(self, why):
        from modules.voice import chatgpt
        name = control.name(self.state)
        self._again = time.monotonic() + REST
        print(f"voice control: {NAME} gave no text ({why}), {name or 'nothing'} hears", file=sys.stderr, flush=True)
        chatgpt.note_failure(self.state, why, name or None)   # the row of Settings says it, as of a dictation
        if why != self._why:   # once: not again every REST seconds of a day without the limit
            self._why = why
            self._told({"k": "ears", "why": why, "name": name})
