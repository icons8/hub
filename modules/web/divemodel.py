"""What voice control hears with, the page's side of it. One model of its own on every hub (modules/voice/control.py),
whatever the dictation hears with; where that model does not know the hub's language or has no build for this machine -
what the hub's dictation has, as before. Used by modules/web/diveweb.py.

The model is not downloaded behind the person's back: the plate offers it with its size, and their press brings it.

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
  stops it: what came for it goes, ffmpeg stays. -> the state, as GET.

What the press downloads (_step): on a hub whose dictation was never set up - the dictation's own step with the
recommended model, so the one download turns the dictation on as well; where the person has the dictation their way
(another model, a command, the cloud row, turned off) - voice control's own step (control.STEP), and the dictation
stays as they left it."""
import os
import time

from modules.voice import control, install, warm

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


def own(web, said=None):
    return control.here(said or lang(web))


def hears(web, said=None):
    """Something makes the speech out now: voice control's model where it is the one (the dictation's own copy of it is
    taken as it is), else what the hub's dictation has - also when the dictation itself is turned off with its files
    kept: that switch is the microphone of the fields, not this plate. Every recording goes to a model through ffmpeg:
    without it nothing hears. said - the language of a talk that goes on."""
    from modules.voice import transcribe
    if not own(web, said):
        return transcribe.set_up(web.config(), state=web.state_dir)
    return (control.ready(web.state_dir) or control.adopt(web.state_dir)) and install.has_ffmpeg(web.config())


def in_one(web, said=None):
    """What hears takes the sound of a request as one: voice control's model, a command, the cloud row, a model of
    local.WHOLE. Any other built-in model cuts it at its pauses and hears the new words apart from the speech put before
    them: a lead (diveweb._lead) changes nothing of what it writes, and only makes every request longer."""
    from modules.voice import local, transcribe
    if own(web, said):
        return True
    who = [w for w, _ in transcribe.recognizers(web.config(), web.state_dir, off_too=True)]
    return who[:1] != ["local"] or (local.installed(web.state_dir) or {}).get("model") in local.WHOLE


def _never(web):
    """The dictation was never set up on this hub: no model, no command, no cloud row - and nobody turned it off."""
    from modules.voice import transcribe
    return not transcribe.enabled(web.config(), state=web.state_dir) and not install.off_marked(web.state_dir)


def _step(web):
    """-> (the setup step that brings what hears, the model it brings). The dictation's own step with the language's
    recommended model where voice control hears with the dictation - and on a hub whose dictation was never set up:
    one download, and the microphone of the fields works too (there the recommended model is voice control's own).
    Voice control's own step where the person has the dictation their way - another model, a command, the cloud row,
    or turned off: that stays as they left it."""
    if own(web) and not _never(web):
        return control.STEP, control.MODEL
    pin = install.model_pin(lang(web))
    return "voice", pin["model"]["id"] if pin else None


def _shown(web, job, step):
    """A running step as the page is told of it."""
    from modules.setup import job as jobs
    got = job.get("progress")
    stopping = os.path.exists(os.path.join(jobs.folder(web.state_dir), step + ".cancel")) or \
        (step == control.STEP and control.stop_marked(web.state_dir))
    return {"state": "running", **({"done": got[0], "total": got[1]} if isinstance(got, list) and len(got) == 2 else {}),
            **({"phase": "check"} if job.get("phase") == "check" else {}), **({"stopping": True} if stopping else {})}


def _going(web, step, model):
    """-> (the download that goes on as the page is told of it, its step), or (None, None). The dictation's step is
    this one too when it brings the same model; with another model it is somebody else's."""
    asked = _asked.get(web.state_dir, 0)
    mine = web.setup().job(step) or {}
    if mine.get("state") == "running":
        return _shown(web, mine, step), step
    if step != "voice":
        other = web.setup().job("voice") or {}
        if other.get("state") == "running":
            pin = install.model_pin(lang(web))
            same = (other.get("model") or (pin and pin["model"]["id"])) == model
            return (_shown(web, other, "voice"), "voice") if same else ({"state": "running", "other": True}, None)
    if (mine.get("started") or 0) < asked and time.time() - asked < SOON:   # its process has not written a word yet
        return _shown(web, {}, step), step
    return None, None


def status(web, handler=None):
    if hears(web):
        return {"state": "ready"}
    step, model = _step(web)
    going, _ = _going(web, step, model)
    if going:
        return going
    asked, job = _asked.get(web.state_dir), web.setup().job(step) or {}
    if asked and job.get("state") == "failed" and (job.get("started") or 0) >= asked:
        need = job.get("need")
        return {"state": "failed", "why": job["why"] if job.get("why") in WHY else "other",
                **({"need": need} if type(need) is int else {})}
    offer = install.offer(lang(web), cfg=web.config(), state=web.state_dir)
    if offer.get("why"):
        return {"state": "cannot", "why": offer["why"]}
    return {"state": "offer", "size": offer["get"]}


def _get(web, step):
    # a start of its own: an earlier «Turn off» or «Cancel» left no mark that would stop it
    install.clear_off(web.state_dir) if step == "voice" else control.clear_stop(web.state_dir)
    began = time.time()   # before the step's process is: what it writes is never older than this
    code, said = web.setup().run(step, lang(web))
    if code < 300 and not said.get("already"):
        _asked[web.state_dir] = began


def _cancel(web, step, model):
    """«Cancel» of the download the plate shows: the step's .cancel, and the mark that holds a step whose process has
    not written a word yet (its own start drops a .cancel left for it) - the plate says "Canceling" until that step
    has answered."""
    going, running = _going(web, step, model)
    if not going or going.get("other"):
        return
    install.mark_stop(web.state_dir) if running == "voice" else control.mark_stop(web.state_dir)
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
    step, model = _step(web)
    if body.get("get") is True and not hears(web):
        _get(web, step)
    elif body.get("cancel") is True:
        _cancel(web, step, model)
    return 200, status(web)


def hold(web, said):
    """Voice control's model loaded for a talk that begins, for as long as it goes on (modules/voice/warm.py); None - what
    the dictation has hears here, a request at a time (make_out)."""
    return warm.Warm(web.state_dir, control.RECORD) if own(web, said) else None


def make_out(web, wav, cancel, until, said=None):
    """The WAV of a talk -> its text (modules/voice/transcribe.py: its errors). said - the language the talk began in."""
    from modules.voice import transcribe
    if own(web, said):
        return control.hear(wav, web.config(), web.state_dir, cancel=cancel, deadline=until)
    # whole: the speech before the new words is in the sound to be heard with them - a built-in model that cut the
    # sound at its pauses heard a short word alone, and gave "File" for it
    cfg = web.config()
    return transcribe.transcribe(wav, cfg, suffix=".wav", state=web.state_dir, cancel=cancel, deadline=until, whole=True, first=True,
                                 by=transcribe.recognizers(cfg, web.state_dir, whole=True, off_too=True))
