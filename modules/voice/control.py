"""The model voice control hears with: one on every hub, MODEL, whatever the hub's dictation hears with (the owner's
word, 2026-12-29: nothing to choose and nothing to set up). Neither a recognition command, nor the cloud row, nor another
model of the dictation takes its place. A hub whose language the model does not know (knows) is the one exception: there
voice control hears with what the dictation has, as before.

The model has a record of its own next to the dictation's, <state>/runtime/RECORD, in the same form (modules/voice/
local.py reads either: --record). The files are in the same folders, so the same model for both is one file on disk:

- the dictation already has MODEL - its record is taken as it is (adopt), nothing is downloaded;
- else the setup step STEP downloads it the way «Settings → Modules → Voice» does (modules/voice/install.py: pinned by
  sha256, checked before the record names it), when the person first turns voice control on - never at the hub's start;
- while voice control is on (the plugin PLUGIN), what this record names is kept from the dictation's switch of its model
  and from its turn-off (install.records); the dictation's model is kept from this one the same way. With voice control
  off the record names nothing to keep: the next prune of the dictation takes the files no other record names.

Voice control's request is one talk heard as one (local.py --whole)."""
import os
import subprocess
import sys

from modules.voice import install, local

RECORD = "voice-control.json"
MODEL = "parakeet-ultra"
STEP = "voice_control"   # modules/setup/job.py
PLUGIN = "dive"


def on(cfg):
    """Voice control is turned on in these settings (a bundled plugin that is off until enabled)."""
    mine = ((cfg or {}).get("extensions") or {}).get(PLUGIN)
    return isinstance(mine, dict) and bool(mine.get("enabled")) and not mine.get("disabled")


def knows(lang):
    """The model knows the hub's language: voice control hears with it there."""
    return install.model_pin(lang, MODEL) is not None


def here(lang):
    """Voice control hears with its own model on this hub: the model knows the hub's language, and the engine has a
    build for this machine. Where it does not, voice control hears with what the dictation has - a recognition
    command or the cloud row work on any machine."""
    return knows(lang) and install.engine_pin() is not None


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


def _stop(state):
    return os.path.join(state, "setup", STEP + ".stop")


def mark_stop(state):
    """«Cancel» of the download: it also holds a step whose process has not written its file yet (its own start drops
    a .cancel left for it) - as install.mark_stop does for the dictation's step."""
    os.makedirs(os.path.dirname(_stop(state)), exist_ok=True)
    with open(_stop(state), "w", encoding="utf-8"):
        pass


def clear_stop(state):
    try:
        os.remove(_stop(state))
    except OSError:
        pass


def stop_marked(state):
    return os.path.exists(_stop(state))


def ready(state):
    """The model is on disk, whole, and its record names it."""
    rec = local.installed(state, RECORD)
    return bool(rec) and rec.get("model") == MODEL


def adopt(state):
    """The dictation hears with the same model: its files are voice control's too, by a record of its own - the
    dictation may switch to another model or be turned off after that. -> True when it is so."""
    from core import catalog
    rec = local.read_record(state)
    if not (rec and rec.get("model") == MODEL and local.installed(state)):
        return False
    catalog.write_private(os.path.join(local.runtime(state), RECORD), rec)
    return ready(state)


def argv(state):
    """The command that makes a talk out with voice control's model ({wav} in it)."""
    from modules.voice import transcribe
    return [sys.executable, transcribe.LOCAL, "{wav}", "--state", state, "--record", RECORD, "--whole"]


def hear(audio, cfg, state, cancel=None, deadline=None):
    """A WAV of a talk -> its text, by voice control's model alone (transcribe.transcribe: the same errors)."""
    from modules.voice import transcribe
    return transcribe.transcribe(audio, cfg, suffix=".wav", state=state, cancel=cancel, deadline=deadline,
                                 by=[("local", argv(state))], first=True)


class _Cancelled(Exception):
    """«Cancel» during the download."""


def step(job, run=subprocess.run):
    """The setup step STEP: the model, with the engine, the detector and ffmpeg where the machine has none, downloaded
    and named in voice control's record. A plate closed while it runs changes nothing of it; «Cancel» (the step's
    .cancel) stops it between blocks or after the check, and what came for it goes - not ffmpeg, and nothing the
    dictation's record names. What the page reads of it besides the progress: phase "check" once all is downloaded,
    need - the bytes of free space it takes when there are too few (why space)."""
    from core import catalog, fetch, i18n

    def off():   # .cancel, or «Cancel» pressed before this process started (mark_stop)
        return job.cancelled() or stop_marked(job.state)

    def progress(done, total):
        if off():
            raise _Cancelled()
        job.progress(done, total)
    if off():   # before the first byte: nothing came, nothing to take back
        clear_stop(job.state)
        return job.finish("cancelled")
    try:
        rec = install.install(job.state, i18n.current(), say=job.say, progress=progress, log=job.log, run=run,
                              cancelled=off, cfg=catalog.config_or_last(job.state) or {}, model=MODEL,
                              record=RECORD, stage=lambda name: job.set(phase=name))
    except (_Cancelled, fetch.Failed, install.Refused, OSError, ValueError) as e:
        why = "cancelled" if isinstance(e, _Cancelled) else getattr(e, "why", None) or "unpack"
        if why == "cancelled":
            install.clear(job.state)
            clear_stop(job.state)
            return job.finish("cancelled")
        return job.finish("failed", why=why, text=str(e)[-800:], need=getattr(e, "need", None))
    if not rec:   # voice control was turned off meanwhile: nothing keeps the files
        return job.finish("failed", why="check", text="")
    job.finish("done", version=rec["engine"], kind=rec["model"])
