"""What voice control hears with, the page's side of it: what the person chose for the hub's voice («Settings → Modules →
Voice»), the same for the dictation and for voice control - a recognition command, ChatGPT (modules/voice/cloudears.py), or a
model on this machine (modules/voice/control.py), also while the dictation itself is turned off with its files kept: that
switch is the microphone of the fields, not this plate. Used by modules/web/diveweb.py.

The model is not downloaded behind the person's back: with nothing chosen the plate offers the recommended one with its
size, and their press brings it, for the dictation too.

- GET /api/dive/model -> {state, …}, what the plate shows before the microphone:
    ready - a talk can start;
    offer - nothing hears yet, the hub can download what will: size - the bytes that would come (the model, with the
            engine, the detector and ffmpeg where they are not here yet);
    running - the download goes on: done and total, bytes, once the first have come; phase "check" - all is here and is
            being checked; stopping - its «Cancel» was pressed and it has not ended yet; other - it is another model's
            download («Settings → Modules → Voice»): no numbers and nothing to cancel from here, ask again when it ends;
    failed - the download this page asked for did not work out: why - network (not a byte came), broken, http,
            checksum, space (need - the bytes of free space it takes), check, check_later, ffmpeg, other;
    cannot - nothing to download here: why - platform (no build of the engine for this machine), lang (no model for the
            hub's language), ffmpeg (the machine has none and the hub has none to download).
- POST /api/dive/model {get: true} starts the download (a second one while it runs is the same one); {cancel: true}
  stops it: what came for it goes, ffmpeg stays. -> the state, as GET."""
import os
import time

from modules.voice import cloudears, control, install, local, warm

STEP = "voice"   # the setup step that brings the recommended model, as the switch of Settings starts it: the microphone of the fields works too
SOON = 20   # s after the download was asked for (by the clock: the step writes its own): until its process has written its state, it is "running"
WHY = ("network", "broken", "http", "checksum", "space", "check", "check_later", "ffmpeg")

_asked = {}   # the state folder -> when its download was asked for


def lang(web):
    """The hub's language as «Settings → Modules → Voice» takes it for its models (the request's: the hub's own, else
    the browser's): the two must not choose their model by different languages. A talk keeps the one it began with
    (diveweb): its sound is made out in threads that have no request."""
    from core import i18n
    asks = getattr(web, "lang_now", None)
    return asks() if callable(asks) else i18n.current()


def who(web):
    """Who is to hear: "cmd" - a recognition command, "cloud" - ChatGPT, "local" - the model on this machine."""
    from modules.voice import transcribe
    return "cmd" if transcribe.command(web.config()) else "cloud" if install.cloud_on(web.state_dir) else "local"


def hears(web, said=None):
    """Something makes the speech out now. A model on this machine is also what hears when ChatGPT is chosen and the sign-in
    is gone; without ffmpeg it hears nothing. said - the language of a talk that goes on."""
    if who(web) == "cmd" or cloudears.ready(web.state_dir, said or lang(web)):
        return True
    return control.named(web.state_dir) is not None and install.has_ffmpeg(web.config())


def in_one(web):
    """What hears takes the sound of a request as one: a command, the cloud row, a model of local.WHOLE. Any other built-in
    model cuts it at its pauses and hears the new words apart from the speech put before them: a lead (diveweb._lead)
    changes nothing of what it writes, and only makes every request longer."""
    if who(web) != "local":
        return True
    record = control.named(web.state_dir)
    return bool(record) and (local.installed(web.state_dir, record) or {}).get("model") in local.WHOLE


def _mine(web):
    """The model the person has chosen, when it is here and only something beside it is missing (ffmpeg): what the plate
    brings is for that one, not the recommended in its place. None - there is none."""
    got = (local.installed(web.state_dir) or {}).get("model")
    return got if got and install.model_pin(lang(web), got) else None


def _shown(web, job, step):
    """A running step as the page is told of it."""
    from modules.setup import job as jobs
    got = job.get("progress")
    stopping = os.path.exists(os.path.join(jobs.folder(web.state_dir), step + ".cancel"))
    return {"state": "running", **({"done": got[0], "total": got[1]} if isinstance(got, list) and len(got) == 2 else {}),
            **({"phase": "check"} if job.get("phase") == "check" else {}), **({"stopping": True} if stopping else {})}


def _going(web, step):
    """-> (the download that goes on as the page is told of it, its step), or (None, None)."""
    asked = _asked.get(web.state_dir, 0)
    mine = web.setup().job(step) or {}
    if mine.get("state") == "running":
        return _shown(web, mine, step), step
    if (mine.get("started") or 0) < asked and time.time() - asked < SOON:   # its process has not written a word yet
        return _shown(web, {}, step), step
    return None, None


def status(web, handler=None):
    if hears(web):
        return {"state": "ready"}
    step = STEP
    going, _ = _going(web, step)
    if going:
        return going
    asked, job = _asked.get(web.state_dir), web.setup().job(step) or {}
    if asked and job.get("state") == "failed" and (job.get("started") or 0) >= asked:
        need = job.get("need")
        return {"state": "failed", "why": job["why"] if job.get("why") in WHY else "other",
                **({"need": need} if type(need) is int else {})}
    offer = install.offer(lang(web), cfg=web.config(), state=web.state_dir, model=_mine(web))
    if offer.get("why"):
        return {"state": "cannot", "why": offer["why"]}
    return {"state": "offer", "size": offer["get"]}


def _get(web, step):
    # a start of its own: an earlier «Turn off» or «Cancel» left no mark that would stop it
    install.clear_off(web.state_dir)
    began = time.time()   # before the step's process is: what it writes is never older than this
    code, said = web.setup().run(step, lang(web), **({"arg": _mine(web)} if _mine(web) else {}))
    if code < 300 and not said.get("already"):
        _asked[web.state_dir] = began


def _cancel(web, step):
    """«Cancel» of the download the plate shows: the step's .cancel, and the mark that holds a step whose process has
    not written a word yet (its own start drops a .cancel left for it) - the plate says "Canceling" until that step
    has answered."""
    going, running = _going(web, step)
    if not going or going.get("other"):
        return
    install.mark_stop(web.state_dir)
    web.setup().cancel(running)


def toggled(web, name, enabled):
    """«Settings → Plugins» turned a plugin on or off: the page's server does it through here. Voice control turned
    off: the files only its record named go (nothing keeps them any more, and with a dictation that has no model of
    its own nothing else would ever take them) - in a thread: a recording may hold the lock for a while."""
    import threading
    out = web.plugin_toggle(name, enabled)
    if name == control.PLUGIN and not enabled and out[0] < 300:
        warm.stop_all()   # a talk that goes on has the model open; its page is told "disabled" at its next request
        threading.Thread(target=install.clear, args=(web.state_dir,), daemon=True, name="voice-clear").start()
    return out


def act(web, body):
    step = STEP
    if body.get("get") is True and not hears(web):
        _get(web, step)
    elif body.get("cancel") is True:
        _cancel(web, step)
    return 200, status(web)


def hold(web, said):
    """The model of this machine loaded for a talk that begins, for as long as it goes on (modules/voice/warm.py), whichever
    is chosen; while a command or ChatGPT hears it is not loaded."""
    return warm.Warm(web.state_dir, lambda: control.named(web.state_dir), idle=who(web) == "cmd" or cloudears.ready(web.state_dir, said))


def make_out(web, wav, cancel, until):
    """The WAV of a talk -> its text (modules/voice/transcribe.py: its errors), by the person's command or by the model on
    this machine: also where ChatGPT has just refused this very sound (modules/web/diveweb.py)."""
    from modules.voice import transcribe
    cfg = web.config()
    if who(web) != "cmd":
        return control.hear(wav, cfg, web.state_dir, cancel=cancel, deadline=until)
    return transcribe.transcribe(wav, cfg, suffix=".wav", state=web.state_dir, cancel=cancel, deadline=until, whole=True)


def name(web):
    """What a sound made out here is made out by, for the hub's log."""
    kind = who(web)
    mine = "the voice command" if kind == "cmd" else control.name(web.state_dir) or "nothing"
    return f"{mine} in place of {cloudears.NAME}" if kind == "cloud" else mine
