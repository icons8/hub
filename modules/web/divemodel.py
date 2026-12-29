"""Voice control's own recognition of speech, the page's side of it (modules/voice/control.py: one model on every hub,
downloaded when the person first turns voice control on). Used by modules/web/diveweb.py.

- own(web) - the hub's language is one the model knows: voice control hears with it alone. Else with what the hub's
  dictation has, as before;
- missing(web) - None when the model is in place (the dictation's own copy of it is taken as it is); else its download
  is on, started now when it was not, and the start of the talk is refused with the code "model";
- GET /api/dive/model -> {state, done?, total?, why?}: ready - a talk can start; running - the download goes on, done
  of total bytes once it has begun; failed - it did not work out, why: network (no way to the files, or it kept breaking
  off), space, platform (no build of the engine for this machine), ffmpeg (none here and none to download), failed
  (anything else); none - not there and nobody asked for it. The page asks while its plate says the model is coming."""
import time

from modules.voice import control

SOON = 20   # s after the download was asked for (by the clock: the step writes its own): until its process has written its state, it is "running"
WHY = {"network": "network", "http": "network", "broken": "network", "space": "space", "platform": "platform",
       "ffmpeg": "ffmpeg"}

_asked = {}   # the state folder -> when its download was asked for


def own(web):
    from core import i18n
    return control.knows(i18n.current())


def hears(web):
    """Something makes the speech out: voice control's model where it is the one, else the hub's dictation."""
    from modules.voice import transcribe
    return control.ready(web.state_dir) if own(web) else transcribe.enabled(web.config(), state=web.state_dir)


def missing(web):
    from core import i18n
    state = web.state_dir
    if control.ready(state) or control.adopt(state):
        return None
    code, said = web.setup().run(control.STEP, i18n.current())
    if code >= 300:
        return "model_failed"
    if not said.get("already"):
        _asked[state] = time.time()
    return "model"


def status(web, handler=None):
    state = web.state_dir
    if not own(web):
        return {"state": "none"}
    if control.ready(state):
        return {"state": "ready"}
    asked = _asked.get(state, 0)
    job = web.setup().job(control.STEP) or {}
    if (job.get("started") or 0) < asked:   # what an earlier download left: this one has not written its own yet
        job = {}
    if job.get("state") == "running" or (not job and time.time() - asked < SOON):
        got = job.get("progress")
        return {"state": "running", **({"done": got[0], "total": got[1]} if isinstance(got, list) and len(got) == 2 else {})}
    if job.get("state") == "failed":
        return {"state": "failed", "why": WHY.get(job.get("why"), "failed")}
    return {"state": "none"}


def make_out(web, wav, cancel, until):
    """The WAV of a talk -> its text (modules/voice/transcribe.py: its errors)."""
    from modules.voice import transcribe
    if own(web):
        return control.hear(wav, web.config(), web.state_dir, cancel=cancel, deadline=until)
    # whole: the speech before the new words is in the sound to be heard with them - a built-in model that cut the
    # sound at its pauses heard a short word alone, and gave "File" for it
    return transcribe.transcribe(wav, web.config(), suffix=".wav", state=web.state_dir, cancel=cancel, deadline=until, whole=True)
