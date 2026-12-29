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

from modules.voice import control, install

SOON = 20   # s after the download was asked for (by the clock: the step writes its own): until its process has written its state, it is "running"
WHY = ("network", "broken", "http", "checksum", "space", "check", "check_later", "ffmpeg")

_asked = {}   # the state folder -> when its download was asked for


def _lang():
    from core import i18n
    return i18n.current()


def own(web):
    return control.here(_lang())


def hears(web):
    """Something makes the speech out now: voice control's model where it is the one (the dictation's own copy of it is
    taken as it is), else the hub's dictation. Every recording goes to a model through ffmpeg: without it nothing hears."""
    from modules.voice import transcribe
    if not own(web):
        return transcribe.enabled(web.config(), state=web.state_dir)
    return (control.ready(web.state_dir) or control.adopt(web.state_dir)) and install.has_ffmpeg(web.config())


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
    pin = install.model_pin(_lang())
    return "voice", pin["model"]["id"] if pin else None


def _shown(web, job, step):
    """A running step as the page is told of it."""
    from modules.setup import job as jobs
    got = job.get("progress")
    return {"state": "running", **({"done": got[0], "total": got[1]} if isinstance(got, list) and len(got) == 2 else {}),
            **({"phase": "check"} if job.get("phase") == "check" else {}),
            **({"stopping": True} if os.path.exists(os.path.join(jobs.folder(web.state_dir), step + ".cancel")) else {})}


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
            pin = install.model_pin(_lang())
            same = (other.get("model") or (pin and pin["model"]["id"])) == model
            return (_shown(web, other, "voice"), "voice") if same else ({"state": "running", "other": True}, None)
    if (mine.get("started") or 0) < asked and time.time() - asked < SOON:   # its process has not written a word yet
        return {"state": "running"}, step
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
    offer = install.offer(_lang(), cfg=web.config(), state=web.state_dir)
    if offer.get("why"):
        return {"state": "cannot", "why": offer["why"]}
    return {"state": "offer", "size": offer["get"]}


def _get(web, step):
    if step == "voice":   # a start of its own: an earlier «Turn off» or «Cancel» left no mark that would stop it
        install.clear_off(web.state_dir)
    code, said = web.setup().run(step, _lang())
    if code < 300 and not said.get("already"):
        _asked[web.state_dir] = time.time()


def _cancel(web, step, model, wait=3.0):
    """«Cancel» of the download the plate shows. One asked for a moment ago has no process to tell yet: it is waited
    for, a little - a cancel that came to nobody would leave the plate saying "Canceling" for good."""
    end = time.monotonic() + wait
    going, running = _going(web, step, model)
    while going and not going.get("other") and time.monotonic() < end and \
            (web.setup().job(running) or {}).get("state") != "running":
        time.sleep(0.1)
        going, running = _going(web, step, model)
    if not going or going.get("other"):
        return
    if running == "voice":   # also for a step that has not written its file yet (install.mark_stop)
        install.mark_stop(web.state_dir)
    web.setup().cancel(running)
    _asked.pop(web.state_dir, None)   # what it leaves is no failure to tell: the plate is back at its offer


def act(web, body):
    step, model = _step(web)
    if body.get("get") is True and not hears(web):
        _get(web, step)
    elif body.get("cancel") is True:
        _cancel(web, step, model)
    return 200, status(web)


def make_out(web, wav, cancel, until):
    """The WAV of a talk -> its text (modules/voice/transcribe.py: its errors)."""
    from modules.voice import transcribe
    if own(web):
        return control.hear(wav, web.config(), web.state_dir, cancel=cancel, deadline=until)
    # whole: the speech before the new words is in the sound to be heard with them - a built-in model that cut the
    # sound at its pauses heard a short word alone, and gave "File" for it
    return transcribe.transcribe(wav, web.config(), suffix=".wav", state=web.state_dir, cancel=cancel, deadline=until, whole=True)
