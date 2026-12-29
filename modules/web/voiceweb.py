"""GET/POST /api/voice/local: the hub's dictation for «Settings → Modules → Voice» (modules/voice/install.py; the row's
design of 2026-12-29: one switch, the model by default, the other models folded inside).

POST, one action a request:
- {on: true, model?} - turn the voice on. With nothing named and a model (or the cloud row) already chosen and in
  place, it is only switched back on: no download, no check. Else the setup step `voice` with that model of the hub
  language's rows (none - the recommended one; its own process: the download outlives a page restart); with voice on
  it is a switch - the model in use works until the new one passes its check. A step already running - 409 with its
  model;
- {on: false, keep: true} - turn the voice off and keep what was downloaded (a press by mistake does not cost the
  download): a mark (install.mark_off) that everything asking "is the voice on" reads (transcribe.enabled);
- {on: false} - as a page of before asks it: off, and the files removed;
- {remove: true} - the files of a voice that is off go (what voice control hears with stays, install.records);
- {cancel: true} - stop a running step (a switch keeps the model in use); {ffmpeg: true} - the step ffmpeg again.

-> {on, off?, model, name, lang, hears, size, get, models: [{…, here}], disk, why, cmd, job}: off - turned off with
its files kept; get - the bytes turning it on would download; here - the model's file is on the hub; disk - {count,
size} of what «Remove» would free; job - the setup step (phase "check", need - the bytes for why "space")."""
from modules.voice import install
from modules.voice import transcribe as voice


def _on(web, model):
    """-> (code, error text) when it cannot, else (None, what was started: the model's id, True, or False - nothing had
    to be started)."""
    state = web.state_dir
    if model is not None and model not in [m["id"] for m in install.rows(web.lang_now(), state)]:
        return 400, web.t("web.srv.setup_bad")
    running = web.setup().job("voice") or {}
    if running.get("state") == "running":
        return 409, {"error": web.t("web.voicehelp.busy"), "model": running.get("model")}
    was_off = install.off_marked(state)
    install.clear_off(state)
    if model is None and was_off and voice.enabled(web.config(), state=state):   # what was chosen is in place: back on
        return None, False
    if was_off and voice.enabled(web.config(), state=state):
        # another model installed from a voice that was off: it turns the voice on when it has come whole - cancelled or
        # failed, the voice is off again with what it had (the step's end, install.settle)
        install.mark_back(state)
    code, _ = web.setup().run("voice", web.lang_now(), arg=model)
    if code >= 300:
        return code, web.t("web.srv.setup_bad")
    return None, model or True


def _off(web, keep):
    state = web.state_dir
    running = (web.setup().job("voice") or {}).get("state") == "running"
    if keep and running:
        # a switch of the model is on its way (started in another tab, by `hub setup voice`): it is stopped as its own
        # «Cancel» stops it - the model in use stays - and its end turns the voice off (install.settle). The mark of off
        # itself would tell the step to remove everything
        install.mark_back(state, always=True)
        install.mark_stop(state)
        web.setup().cancel("voice")
        return
    install.mark_off(state)   # also a step spawned a moment ago that has not written its file yet
    web.setup().cancel("voice")
    if not keep and not running:   # a running step stops and removes what came by itself (modules/setup/job.step_voice)
        install.remove(state)


def _do(web, body):
    """-> (code, error) or (None, started)."""
    state = web.state_dir
    if body.get("on") is True:
        return _on(web, body.get("model"))
    if body.get("ffmpeg") is True:   # «Try again» of the row after the step ffmpeg failed: that step alone
        web.setup().run("ffmpeg", web.lang_now())
    elif body.get("cancel") is True:
        install.mark_stop(state)   # also a step spawned a moment ago that has not written its file yet
        web.setup().cancel("voice")
    elif body.get("remove") is True:
        # of a voice that is not on: turned off with its files kept, or never turned on whole (a download whose check
        # did not pass leaves its files for a retry)
        if not voice.enabled(web.config(), state=state) and (web.setup().job("voice") or {}).get("state") != "running":
            install.remove(state)
    elif body.get("on") is False:
        _off(web, body.get("keep") is True)
    else:
        return 400, web.t("web.srv.setup_bad")
    return None, False


def act(web, body=None):
    started = False
    if body is not None:
        code, started = _do(web, body)
        if code:
            return code, started
    cfg = web.config()
    out = install.status(web.state_dir, web.lang_now(), cfg=cfg)
    out.update(cmd=bool(voice.command(cfg)), job=_job(web, cfg, started, out.get("on")))
    return 200, out


def _job(web, cfg, started, on):
    """The setup step the row shows: the voice's own, or the step ffmpeg that failed at the hub's start."""
    job = web.setup().job("voice")
    if started and (job or {}).get("state") != "running":   # the step's process has not written its file yet
        return {"step": "voice", "state": "running", **({"model": started} if isinstance(started, str) else {})}
    if (job or {}).get("state") != "running" and on:
        # the hub's own bringing back of ffmpeg at its start (modules/setup/auto.py) failed: the row says why and
        # offers «Try again» of that step ({ffmpeg: true}) — never «Turn off», which would remove the model
        ff = web.setup().job("ffmpeg") or {}
        if ff.get("state") == "failed" and (ff.get("ts") or 0) > ((job or {}).get("ts") or 0) \
                and not install.has_ffmpeg(cfg):
            return {**ff, "step": "ffmpeg"}
    return job
