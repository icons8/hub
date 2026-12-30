"""What of this machine hears voice control: the model the person chose for the hub's voice («Settings → Modules → Voice»),
one for the dictation and for voice control (the owner's word, 2026-12-30). ChatGPT and a recognition command are chosen
there too: modules/web/divemodel.py asks for them first. TRIED are the ones voice control was tried with; any other may be
chosen, and the page says that it was not.

From 2026-12-29 for a day voice control had a model of its own on every hub, MODEL, with a record of its own next to the
dictation's, <state>/runtime/RECORD (the same form, modules/voice/local.py --record). A hub that has such a record and no
model of the voice goes on hearing by it (named): it is not written any more. What it names is kept while voice control is on
(record, install.records).

Voice control's request is one talk heard as one (local.py --whole)."""
import sys

from modules.voice import install, local

RECORD = "voice-control.json"
MODEL = "parakeet-ultra"
TRIED = (MODEL, install.CLOUD)
PLUGIN = "dive"


def on(cfg):
    """Voice control is turned on in these settings (a bundled plugin that is off until enabled)."""
    mine = ((cfg or {}).get("extensions") or {}).get(PLUGIN)
    return isinstance(mine, dict) and bool(mine.get("enabled")) and not mine.get("disabled")


def record(state):
    """Voice control's record while voice control is on, else None: what it names is kept then (install.records).
    Settings that cannot be read (the owner is mending hub.json) say nothing of it being off: the record is kept -
    a default taken for "off" there would delete a model in use."""
    from core import catalog
    try:
        cfg = catalog.load_config(state)
    except (OSError, ValueError):
        return local.read_record(state, RECORD)
    return local.read_record(state, RECORD) if on(cfg) else None


def named(state):
    """The record of the model on this machine that hears voice control: the voice's own, else the one left of the day
    voice control had its own; None - there is no model here, whole."""
    return next((r for r in (local.RECORD, RECORD) if local.installed(state, r)), None)


def name(state):
    """Its name, "" - there is none."""
    rec = named(state)
    return str((local.installed(state, rec) or {}).get("name") or "") if rec else ""


def argv(state):
    """The command that makes a talk out with that model ({wav} in it)."""
    from modules.voice import transcribe
    return [sys.executable, transcribe.LOCAL, "{wav}", "--state", state, "--record", named(state) or local.RECORD, "--whole"]


def hear(audio, cfg, state, cancel=None, deadline=None):
    """A WAV of a talk -> its text, by the model on this machine alone (transcribe.transcribe: the same errors)."""
    from modules.voice import transcribe
    return transcribe.transcribe(audio, cfg, suffix=".wav", state=state, cancel=cancel, deadline=deadline,
                                 by=[("local", argv(state))], first=True)
