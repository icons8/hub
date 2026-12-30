"""The built-in voice: download, switch and remove (specs d2109189, d2126783). Turned on by a person — «Settings →
Modules → Voice» (the setup step `voice`, modules/setup/job.py) or `hub setup voice on [<model>]`; nothing is downloaded
before that.

What comes: transcribe.cpp's native library for this platform and its ctypes wrapper of the same version
(tools/package/versions.json "transcribe-native"), the model a person chose among the rows of the hub's language — the
recommended one by default — and the speech detector (modules/voice/models.json, made by tools/voice_catalog.py) —
every file by its pinned address, sha256 and size through core/fetch; before them ffmpeg, when the machine has none
(modules/setup/ffmpeg.py: <state>/runtime/ffmpeg/, kept when voice goes). Laid out as

    <state>/runtime/voice/<engine version>/native/   the library (the archive's files, no links)
    <state>/runtime/voice/<engine version>/py/transcribe_cpp/   the wrapper's Python files
    <state>/runtime/voice-models/<file>              the model and the detector
    <state>/runtime/voice.json                       what is installed (modules/voice/local.py reads it)

and checked (local.py --check: loaded, 1 s of silence recognized in the record's language) before voice.json is
written. One model on disk: another one comes while the record still names the old one (voice keeps working), the
record changes in one os.replace after the check, and only then — under the recognition lock, so a recording that
began on the old model ends on it — the files no record names go. An engine already in place is not touched. Remove:
voice.json first (the voice is off from that moment), then the folders."""
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile

from modules.voice import local

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VERSIONS = os.path.join(REPO, "tools", "package", "versions.json")
MODELS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "models.json")
ENGINE = "transcribe-native"
LIBRARY = {"linux": "libtranscribe.so", "mac": "libtranscribe.dylib", "windows": "transcribe.dll"}
CHECK_WAIT = 300   # s: the check waits for the recognition lock (local.LOCK_WAIT) and loads a model of up to 2.5 GB
PRUNE_WAIT = 600   # s: the old model's files wait at most this long for a running recording
MAX_ENTRIES = 500
CLOUD = "chatgpt"   # the cloud row's id (modules/voice/chatgpt.ID): its files are named here too, for the open flavor's off
CLOUD_FILES = ("voice-cloud.json", "voice-cloud-last.json")
ALONE = "voice-install.lock"   # runtime/: held by the one download that goes on
REMOVE_WAIT = 30   # s: «Turn off» waits this long for a recording before it leaves the files to the next prune


class Refused(Exception):
    """Voice cannot be turned on here or the download did not work out; `why` — a short code for the page; `need` —
    the bytes of free disk space it takes (why space), for the page to say in its own words."""

    def __init__(self, text, why, need=None):
        super().__init__(text)
        self.why, self.need = why, need


def _pin(got):
    if not isinstance(got, dict):
        return None
    url, sha, size = got.get("url"), got.get("sha256"), got.get("size")
    if isinstance(url, str) and url.startswith("https://") and isinstance(sha, str) and \
            re.fullmatch(r"[0-9a-f]{64}", sha) and type(size) is int and size > 0:
        return {"url": url, "sha256": sha, "size": size}
    return None


def engine_pin(plat=None, path=VERSIONS):
    """{version, lib: pin, wrapper: pin, platform} of the engine for this platform, or None (no build for it)."""
    import platform
    from modules.setup import chrome
    # the library is loaded into this Python: its own architecture (an x86_64 Python under Rosetta needs the x64
    # build, where chrome.key() names the Mac's own arm64 for a separate Chrome program)
    plat = plat or chrome.key(machine=platform.machine())
    try:
        with open(path, encoding="utf-8") as f:
            item = json.load(f).get(ENGINE)
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(item, dict) or not plat:
        return None
    lib, wrapper = _pin((item.get("files") or {}).get(plat)), _pin(item.get("wrapper"))
    version = str(item.get("version") or "")
    if not (lib and wrapper and re.fullmatch(r"[0-9][0-9.]*", version)):
        return None
    return {"version": version, "lib": lib, "wrapper": wrapper, "platform": plat}


def base(lang):
    """A hub language's code as the catalog keys it: pt-BR → pt, zh-CN → zh."""
    return str(lang or "").replace("_", "-").split("-")[0].lower()


_LOADED = {}   # path -> (mtime, size, data): the page asks once a second during a download


def _catalog(path=MODELS):
    try:
        st = os.stat(path)
        key = (st.st_mtime_ns, st.st_size)
        if _LOADED.get(path, (None,))[0] != key:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            _LOADED[path] = (key, data if isinstance(data, dict) else {})
    except (OSError, ValueError):
        return {}
    return _LOADED[path][1]


def choices(lang, path=MODELS):
    """The rows of «Settings → Modules → Voice» for the hub language, the recommended first: [{id, role, name, url,
    sha256, size, file, author, license, file_license, card, langs, english, error, wait30, memory, language}] —
    `language` is the model's own code for it when the model does not tell languages itself, or tells them badly
    (lang_hint: Whisper), and knows several (it is passed to the model then); [] — no model for the language."""
    data, code = _catalog(path), base(lang)
    rows = []
    for item in ((data.get("pick") or {}).get(code) or []):
        if not (isinstance(item, list) and len(item) >= 2):
            continue
        m = (data.get("list") or {}).get(item[0])
        pin = _pin(m)
        if not pin or not re.fullmatch(r"[\w.-]+\.gguf", str(m.get("file"))):
            continue
        langs = [str(x) for x in m.get("languages") or []]
        bases = list(dict.fromkeys(base(x) for x in langs))   # en-US and en-GB are one language
        own = next((x for x in langs if base(x) == code), None)
        if own is None:
            continue
        rows.append({**pin, "id": str(item[0]), "role": str(item[1]), "name": str(m.get("name") or item[0]),
                     "file": m["file"], "author": m.get("author"), "license": m.get("license"),
                     "file_license": m.get("file_license"), "card": m.get("card"), "langs": len(bases),
                     "english": code != "en" and "en" in bases,
                     "error": (m.get("errors") or {}).get(code), "wait30": m.get("wait30"), "memory": m.get("memory"),
                     "language": own if (not m.get("detects") or m.get("lang_hint")) and len(bases) > 1 else None,
                     "lang": code})
    return rows


def cloud_row(lang, state):
    """The cloud row (modules/voice/chatgpt.py) for the hub language, or None: the open flavor has no such file, and a
    page without the state (a test) shows only the local rows."""
    from core import cutout
    if not (state and cutout.present("voice_cloud")):
        return None
    from modules.voice import chatgpt
    rec = local.read_record(state) or {}
    return chatgpt.row(base(lang), state, fallback=rec.get("name") if local.installed(state) else None)


def rows(lang, state=None, path=MODELS):
    """What «Settings → Modules → Voice» lists: the local rows of the hub language, then the cloud row where there is one."""
    out = choices(lang, path)
    cloud = cloud_row(lang, state) if out else None   # no local model for the language — no voice to fall back on
    return out + ([cloud] if cloud else [])


def cloud_on(state):
    """The cloud row is chosen here and its code is in this tree."""
    from core import cutout
    if not (state and cutout.present("voice_cloud")):
        return False
    from modules.voice import chatgpt
    return chatgpt.chosen(state)


def in_use(state):
    """The voice hears with something now: a model installed, or the cloud row chosen with no model on disk."""
    return local.installed(state) is not None or cloud_on(state)


def cloud_answered(state):
    """The cloud row has recognized a recording, or passed its check: its last refusal is history - the row of Settings
    says a refusal only while it is the latest outcome."""
    try:
        os.remove(os.path.join(local.runtime(state), CLOUD_FILES[1]))
    except OSError:
        pass


def drop_cloud(state):
    """The cloud row is no longer chosen: a local row was (its model checked)."""
    try:
        os.remove(os.path.join(local.runtime(state), CLOUD_FILES[0]))
    except OSError:
        pass


def model_pin(lang, model=None, path=MODELS):
    """{model, vad} pins for the hub language — the named row of it or the recommended one — or None (no model for the
    language, or that model is not among its rows)."""
    rows = choices(lang, path)
    row = next((r for r in rows if r["id"] == model), None) if model else (rows[0] if rows else None)
    data = _catalog(path)
    vad = _pin(data.get("vad"))
    if not (row and vad and re.fullmatch(r"[\w.-]+\.gguf", str(data["vad"].get("file")))):
        return None
    return {"model": row, "vad": {**vad, "id": data["vad"].get("id"), "file": data["vad"]["file"]}}


def engine_ready(state, version, plat):
    """The engine of this version is unpacked in place (an earlier install): the library and the wrapper are there."""
    final = os.path.join(local.runtime(state), "voice", version)
    return os.path.isfile(os.path.join(final, "native", library_name(plat))) and \
        os.path.isfile(os.path.join(final, "py", "transcribe_cpp", "__init__.py"))


def has_ffmpeg(cfg):
    """Every recording goes through ffmpeg to the model (transcribe.py): the machine's, or the one the hub downloaded."""
    from modules.voice import transcribe
    path = transcribe.ffmpeg(cfg or {})
    return bool(path and (os.path.isfile(path) or shutil.which(path)))


def ffmpeg_pin(cfg):
    """The ffmpeg turning voice on downloads with the engine (modules/setup/ffmpeg: not in the package, owner
    2026-12-04): its pin when the machine has none, None when it has one; Refused(ffmpeg) — none and none pinned here."""
    from core import i18n
    from modules.setup import ffmpeg
    if cfg is None or has_ffmpeg(cfg):
        return None
    pin = ffmpeg.pinned()
    if not pin:
        raise Refused(i18n.t("web.voicehelp.no_ffmpeg"), "ffmpeg")
    return pin


def _present(path, pin):
    return os.path.isfile(path) and os.path.getsize(path) == pin["size"]


def row_view(r):
    """A row as the page and `hub setup voice` show it."""
    return {k: r.get(k) for k in ("id", "role", "name", "size", "error", "wait30", "langs", "english", "license",
                                  "file_license", "memory", "author", "lang", "cloud", "note", "act", "file")}


def offer(lang, plat=None, cfg=None, state=None, model=None):
    """What «Turn on voice» would download here: {name, lang, size, get, models} — size: the recommended model, with the
    engine and the detector when they are not in place yet (state); get — the bytes that would really come: the same
    without the model when its file is on disk already (model — that one instead of the recommended) — or {why: lang | platform | ffmpeg}."""
    e, m = engine_pin(plat), model_pin(lang, model)
    if not m:
        return {"why": "lang"}
    if not e:
        return {"why": "platform"}
    try:
        ff = ffmpeg_pin(cfg)
    except Refused:
        return {"why": "ffmpeg"}
    extra = 0 if state and engine_ready(state, e["version"], e["platform"]) else e["lib"]["size"] + e["wrapper"]["size"]
    extra += ff["size"] if ff else 0
    if not (state and _present(os.path.join(local.runtime(state), "voice-models", m["vad"]["file"]), m["vad"])):
        extra += m["vad"]["size"]
    here = state and _present(os.path.join(local.runtime(state), "voice-models", m["model"]["file"]), m["model"])
    return {"name": m["model"]["name"], "lang": m["model"]["lang"], "size": m["model"]["size"] + extra, "extra": extra,
            "get": extra + (0 if here else m["model"]["size"]), "models": [row_view(r) for r in rows(lang, state)]}


def _member(name, top):
    """A tar entry's path below the archive's one top folder, or None (another top folder, `..`, absolute)."""
    parts = name.replace("\\", "/").split("/")
    if len(parts) < 2 or parts[0] != top or any(p in ("", "..") for p in parts[1:]) or re.match(r"[A-Za-z]:", name):
        return None
    return "/".join(parts[1:])


def unpack_native(archive, dest):
    """The engine's archive into dest: its regular files only (links, devices and paths outside are refused)."""
    with tarfile.open(archive, "r:gz") as t:
        members = t.getmembers()
        if len(members) > MAX_ENTRIES or not members:
            raise Refused(f"{len(members)} entries", "unpack")
        top = members[0].name.replace("\\", "/").split("/")[0]
        for m in members:
            rel = _member(m.name, top)
            if m.isdir() or (rel is None and m.name.rstrip("/") == top):
                continue
            if rel is None or not m.isfile():
                raise Refused(m.name, "unpack")
            path = os.path.join(dest, *rel.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with t.extractfile(m) as src, open(path, "wb") as out:
                shutil.copyfileobj(src, out, 1 << 20)


def unpack_wrapper(wheel, dest):
    """The wrapper's Python files (transcribe_cpp/*.py, py.typed) from its wheel into dest."""
    with zipfile.ZipFile(wheel) as z:
        names = [n for n in z.namelist() if re.fullmatch(r"transcribe_cpp/[\w]+\.py|transcribe_cpp/py\.typed", n)]
        if "transcribe_cpp/__init__.py" not in names:
            raise Refused("no transcribe_cpp in the wheel", "unpack")
        for n in names:
            path = os.path.join(dest, *n.split("/"))
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with z.open(n) as src, open(path, "wb") as out:
                shutil.copyfileobj(src, out)


def library_name(plat):
    return LIBRARY[plat.split("-")[0]]


def install(state, lang, say=None, progress=None, log=None, run=subprocess.run, plat=None, cancelled=None, cfg=None,
            model=None, record=local.RECORD, stage=None):
    """Download, check and name in runtime/voice.json the model `model` of the hub language's rows (None — the
    recommended one); -> the record (local.installed). Refused (lang, model, platform, ffmpeg, space, unpack, check,
    cancelled — `cancelled()` said so before the record was written) or fetch.Failed (the network, a checksum). cfg —
    the hub's settings: without an ffmpeg (theirs, PATH, the hub's) it is downloaded first (ffmpeg_pin), and with none
    pinned for this platform nothing is downloaded. The record keeps naming the model in use
    until the new one passes its check; the files no record names go after (prune). record — the record that names
    the model: the dictation's, or voice control's own (modules/voice/control.py), which changes nothing of what the
    dictation hears with. One download at a time (ALONE): the other waits and finds the files it shares in place.
    stage(name) — told "check" when the files are there and the check begins."""
    from core import i18n
    say = say or (lambda text: None)
    e, m = engine_pin(plat), model_pin(lang, model)
    if not m:
        if model and model_pin(lang):
            raise Refused(i18n.t("cli.setup.voice_no_model", model=model), "model")
        raise Refused(i18n.t("cli.setup.voice_no_lang"), "lang")
    if not e:
        raise Refused(i18n.t("cli.setup.voice_no_platform"), "platform")
    ff = ffmpeg_pin(cfg)
    rt = local.runtime(state)
    os.makedirs(os.path.join(state, "downloads"), exist_ok=True)
    os.makedirs(rt, exist_ok=True)
    with _alone(rt, cancelled):
        rec = _fetched(state, e, m, ff, say, progress, log, run)
        (stage or (lambda name: None))("check")   # all is downloaded: the page says the check, not a number that stands
        _named(state, rec, record, say, run, cancelled)
        if record == local.RECORD:
            drop_cloud(state)   # a local row chosen: the cloud row is no longer
        _pruned(state)
    return local.installed(state, record)


@contextlib.contextmanager
def _alone(rt, cancelled=None):
    """One download at a time: the dictation's model and voice control's come to the same folder, the engine and the
    detector to the same files. The one that waits hears its «Cancel» while it does."""
    import platforms
    with contextlib.ExitStack() as held:
        while True:
            try:
                held.enter_context(platforms.current.exclusive(os.path.join(rt, ALONE), timeout=1))
                break
            except TimeoutError:
                if cancelled and cancelled():
                    raise Refused("cancelled", "cancelled") from None
        yield   # (outside the try: a time-out of the download itself is its own, not a lock still held)


def _wanted(state, e, m, ff=None):
    """-> (the engine's two downloads — none when it is in place, all the files with them, those of them still to
    download); Refused(space) — the disk has no room for these and ffmpeg (ff)."""
    from core import fetch, i18n
    rt, downloads = local.runtime(state), os.path.join(state, "downloads")
    ready = engine_ready(state, e["version"], e["platform"])   # in use by the model of now: not touched
    engine = [] if ready else [("lib", e["lib"], os.path.join(downloads, f"transcribe-native-{e['version']}.tar.gz")),
                               ("wrapper", e["wrapper"], os.path.join(downloads, f"transcribe_cpp-{e['version']}.whl"))]
    files = engine + [("vad", m["vad"], os.path.join(rt, "voice-models", m["vad"]["file"])),
                      ("model", m["model"], os.path.join(rt, "voice-models", m["model"]["file"]))]
    pending = [(k, pin, dest) for k, pin, dest in files
               if not (_present(dest, pin) and fetch.sha256(dest) == pin["sha256"])]
    need = sum(pin["size"] for _, pin, _ in pending)
    need += 3 * (e["lib"]["size"] + e["wrapper"]["size"]) if engine else 0   # the archive and what it unpacks to
    need += 4 * ff["size"] if ff else 0   # ffmpeg's archives and what they unpack to (a static Mac build: about 4×)
    if need and shutil.disk_usage(rt).free < need * 1.1:
        raise Refused(i18n.t("cli.setup.voice_no_space", gb=f"{need * 1.1 / 1e9:.1f}"), "space", need=int(need * 1.1))
    return engine, files, pending


def _download(pin, dest, progress, log, say):
    """One file by its pin. A download that broke off without a byte having come is no connection (fetch.Failed
    network), not a download that broke off: the page says the two differently."""
    from core import fetch, i18n
    part = dest + ".part"
    had = os.path.getsize(part) if os.path.isfile(part) else 0
    try:
        fetch.download(pin["url"], dest, pin["sha256"], pin["size"], os.path.basename(dest),
                       i18n.t("cli.setup.voice_again"), progress=progress, log=log, say=say)
    except fetch.Failed as e:
        if e.why == "broken" and (os.path.getsize(part) if os.path.isfile(part) else 0) <= had:
            raise fetch.Failed("network", str(e)) from None
        raise


def _fetched(state, e, m, ff, say, progress, log, run):
    """The files of the pins e (the engine), m (the model and the detector) and ff (ffmpeg, or None) downloaded, those
    not in place yet, and the engine unpacked -> the record that names them."""
    from core import i18n
    rt = local.runtime(state)
    engine, files, pending = _wanted(state, e, m, ff)
    total = sum(pin["size"] for _, pin, _ in pending)
    done = ff["size"] if ff else 0   # one bar for all: ffmpeg first, then the engine and the model
    total += done
    if ff:   # first, and kept: voice without it recognizes nothing, and it is no part of a model to take back
        from modules.setup import ffmpeg
        try:
            ffmpeg.install(state, ff, say=say, progress=(lambda d, t: progress and progress(d, total)), log=log,
                           run=run)
        except ffmpeg.Refused as err:
            raise Refused(str(err), "ffmpeg") from None
    say(i18n.t("cli.setup.voice_downloading", name=m["model"]["name"], mb=f"{(total - done) / 1e6:.0f}"))
    for _, pin, dest in pending:
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        _download(pin, dest, (lambda d, t, off=done: progress and progress(off + d, total)), log, say)
        done += pin["size"]
    final = os.path.join(rt, "voice", e["version"])
    if engine:
        _unpacked(engine, final, e["platform"])
    lib = os.path.join(final, "native", library_name(e["platform"]))
    vad_path, model_path = files[-2][2], files[-1][2]
    rec = {"engine": e["version"], "model": m["model"]["id"], "name": m["model"]["name"], "lang": m["model"]["lang"],
           "files": {"lib": {"path": os.path.relpath(lib, rt), "size": os.path.getsize(lib)},
                     "py": {"path": os.path.relpath(os.path.join(final, "py"), rt)},
                     "model": {"path": os.path.relpath(model_path, rt), "size": m["model"]["size"]},
                     "vad": {"path": os.path.relpath(vad_path, rt), "size": m["vad"]["size"]}}}
    if m["model"].get("language"):
        rec["language"] = m["model"]["language"]
    return rec


def _unpacked(engine, final, plat):
    """The engine's two downloads (the library's archive, the wrapper's wheel) unpacked into `final`, whole or not at
    all; the downloads go after."""
    tmp = final + ".new"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        unpack_native(engine[0][2], os.path.join(tmp, "native"))
        unpack_wrapper(engine[1][2], os.path.join(tmp, "py"))
        if not os.path.isfile(os.path.join(tmp, "native", library_name(plat))):
            raise Refused(f"no {library_name(plat)} in the archive", "unpack")
        shutil.rmtree(final, ignore_errors=True)
        os.replace(tmp, final)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    for _, _, path in engine:
        try:
            os.remove(path)
        except OSError:
            pass


def _named(state, rec, record, say, run, cancelled):
    """The record `record` names what rec says, once the engine and the model have passed their check."""
    from core import catalog, i18n
    path = os.path.join(local.runtime(state), record)
    trial = path + ".check"
    catalog.write_private(trial, rec)
    say(i18n.t("cli.setup.voice_checking"))
    try:
        why, kind = _wont_load(state, trial, run)
        if why is not None:   # engine_failed: it does not load; else a recording held the lock, a time-out, a kill
            raise Refused(i18n.t("cli.setup.voice_no_load", output=why), "check" if kind == "engine_failed" else "check_later")
        if cancelled and cancelled():   # «Cancel» after the last block: the record stays as it was
            raise Refused("cancelled", "cancelled")
        os.replace(trial, path)
    finally:
        if os.path.exists(trial):
            os.remove(trial)


def records(state):
    """The records that name files in use: the dictation's, and the one voice control had of its own for a day,
    while voice control is on (modules/voice/control.py)."""
    from modules.voice import control
    return [r for r in (local.read_record(state), control.record(state)) if r]


def _kept(recs):
    """-> (the names of the model and detector files, the engine versions) the records name."""
    files = set()
    for rec in recs:
        named = rec.get("files") if isinstance(rec.get("files"), dict) else {}
        files |= {os.path.basename(str((named.get(k) or {}).get("path") or "")) for k in ("model", "vad")}
    return files, {str(rec.get("engine")) for rec in recs}


def prune(state, wait=PRUNE_WAIT):
    """The model files and engine versions no record names go — the earlier model after a switch, a cancelled
    or failed download's file — under the recognition lock: a recording that began on the earlier model ends on it.
    The records: voice.json and, while voice control is on, its own (records): each keeps its model from the other's
    switch and turn-off, and one model for both is one file.
    -> the names removed; a recording that holds the lock longer than `wait` — nothing now (the next install prunes).
    A file that will not go (gone already — «Turn off» at the same moment, no permission) is left: the record is what
    names the model in use, a leftover only takes room. Not while a download goes on (ALONE): the files it has not
    finished are named by no record yet, and its own end prunes."""
    import platforms
    rt = local.runtime(state)
    if not os.path.isdir(rt):
        return []
    try:
        with platforms.current.exclusive(os.path.join(rt, ALONE), timeout=0.2):
            return _pruned(state, wait)
    except (TimeoutError, OSError):
        return []


def _pruned(state, wait=PRUNE_WAIT):
    """prune, for the one that holds ALONE."""
    import platforms
    rt = local.runtime(state)
    gone = []
    try:
        with platforms.current.exclusive(os.path.join(rt, local.LOCK), timeout=wait):
            recs = records(state)
            if not recs:   # no record names anything: «Turn off» (remove) is what clears then, not this
                return []
            keep, engines = _kept(recs)
            for folder, name in _entries(os.path.join(rt, "voice-models")):
                if name not in keep:
                    try:
                        os.remove(os.path.join(folder, name))
                        gone.append(name)
                    except OSError:
                        pass
            for folder, name in _entries(os.path.join(rt, "voice")):
                if name not in engines:
                    shutil.rmtree(os.path.join(folder, name), ignore_errors=True)
                    gone.append(name)
    except (TimeoutError, OSError):
        return gone
    return gone


def _entries(folder):
    try:
        return [(folder, name) for name in sorted(os.listdir(folder))]
    except OSError:
        return []


def _wont_load(state, trial, run):
    """Why the engine and the model named by the record `trial` (a file in runtime/) did not pass the check: (text,
    kind) — kind engine_failed when they do not load or do not recognize, else what stopped the check (engine_busy,
    timeout, a process killed — out of memory) — or (None, None) when they did: voice.json is written only after this."""
    try:
        r = run([sys.executable, os.path.join(REPO, "modules", "voice", "local.py"), "--check", "--state", state,
                 "--record", os.path.basename(trial)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL,
                timeout=CHECK_WAIT)
    except (OSError, subprocess.SubprocessError) as e:
        return f"{type(e).__name__}: {e}"[:400], "timeout" if isinstance(e, subprocess.TimeoutExpired) else "start"
    if r.returncode == 0:
        return None, None
    try:
        kind = json.loads((r.stdout or "").strip().splitlines()[-1]).get("error")
    except (ValueError, IndexError, AttributeError):
        kind = None
    return ((r.stderr or "") + (r.stdout or "")).strip()[-400:] or str(r.returncode), kind or f"exit {r.returncode}"


def _off_mark(state):
    return os.path.join(state, "setup", "voice.off")


def mark_off(state, keep=False):
    """The voice is turned off. A plain one («Turn off and remove» of the command and of a page of before): a step that
    has not started yet (its .cancel would be dropped by its own start) or runs sees it, ends cancelled and removes
    everything (remove_asked). keep - the switch of the row: off for all that ask (transcribe.enabled), and what was
    downloaded stays; no step removes anything by it, and it holds through the download of another model - that one
    turns the voice on only when it has come whole (settle)."""
    path = _off_mark(state)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if keep:
        # in one move: a step that reads the mark while it is written must not see a plain one and remove everything
        try:
            with open(path + ".new", "w", encoding="utf-8") as f:
                f.write("keep")
            return os.replace(path + ".new", path)
        except OSError:   # Windows, the mark open in a step at this moment: written in place
            pass
    with open(path, "w", encoding="utf-8") as f:
        f.write("keep" if keep else "")


def kept_off(state):
    """Off by the switch, with its files kept."""
    try:
        with open(_off_mark(state), encoding="utf-8") as f:
            return f.read().strip() == "keep"
    except OSError:
        return False


def remove_asked(state):
    """«Turn off and remove»: a step that runs stops and removes everything."""
    return off_marked(state) and not kept_off(state)


def clear_off(state, whole=False):
    """«Turn on» or a press on a model: neither an earlier «Turn off and remove» nor an earlier «Cancel» holds the new
    step. An off that keeps the files is not ended by a step's start - only by `whole`: the switch turned on again, or
    the step that turned the voice on (settle)."""
    for path in (*(() if kept_off(state) and not whole else (_off_mark(state),)), _stop_mark(state)):
        try:
            os.remove(path)
        except OSError:
            pass


def _stop_mark(state):
    return os.path.join(state, "setup", "voice.stop")


def mark_stop(state):
    """«Cancel» of a switch: like mark_off, it holds a step that has not written its file yet (its own start drops a
    .cancel), but the model in use stays."""
    os.makedirs(os.path.dirname(_stop_mark(state)), exist_ok=True)
    with open(_stop_mark(state), "w", encoding="utf-8"):
        pass


def stop_marked(state):
    return os.path.exists(_stop_mark(state))


def off_marked(state):
    return os.path.exists(_off_mark(state))


def settle(state, done):
    """A step of the voice has ended. done - it turned the voice on: an off kept through its download (a model
    installed from a voice that was off) is over. Cancelled or failed - the voice is as it was, off included."""
    if done:
        clear_off(state, whole=True)


def remove(state):
    """Voice off: the record first (from that moment nothing uses the files), then the files, the engine's downloads
    included. -> True when anything was there. What voice control's own record names stays while voice control is on
    (records). While another download goes on (voice control's: ALONE is held) the folders are left to it — its end
    prunes what no record names."""
    rt = local.runtime(state)
    had = False
    for path in (os.path.join(rt, local.RECORD), os.path.join(rt, local.RECORD + ".check"),
                 *(os.path.join(rt, name) for name in CLOUD_FILES)):
        if os.path.exists(path):
            os.remove(path)
            had = True
    return clear(state) or had


def clear(state):
    """The files no record names go, all of them when no record is left (a download given up before its record was
    written). -> True when anything was there; nothing while another download goes on (ALONE)."""
    import platforms
    try:
        with platforms.current.exclusive(os.path.join(local.runtime(state), ALONE), timeout=0.2):
            return _cleared(state)
    except (TimeoutError, OSError):   # (no runtime folder: nothing was ever downloaded)
        return False


def _cleared(state):
    """The files of remove: all of them, or those no record names any more. -> True when anything was there."""
    rt = local.runtime(state)
    had = False
    if records(state):
        had = bool(_pruned(state, wait=REMOVE_WAIT))
    else:
        from modules.voice import control
        for d in ("voice", "voice-models"):
            if os.path.isdir(os.path.join(rt, d)):
                shutil.rmtree(os.path.join(rt, d), ignore_errors=True)
                had = True
        try:   # voice control's record of before, turned off since: its files went with the rest
            os.remove(os.path.join(rt, control.RECORD))
        except OSError:
            pass
    downloads = os.path.join(state, "downloads")
    for name in os.listdir(downloads) if os.path.isdir(downloads) else ():
        if re.match(r"transcribe(-native|_cpp)-", name):
            os.remove(os.path.join(downloads, name))
            had = True
    return had


def status(state, lang, plat=None, cfg=None):
    """For the page and `hub setup`: {on, model, name, lang, engine, hears, models…} when installed — hears: the model
    knows the hub's language of now (the hub's language may have changed since) — else {on: false, offer…}. The cloud
    row chosen: model chatgpt and cloud — its words for the page (modules/voice/chatgpt.summary)."""
    out = _status(state, lang, offer(lang, plat, cfg, state))
    for m in out.get("models") or []:   # the model's file is on the hub: choosing it downloads nothing
        m["here"] = bool(m.get("file")) and os.path.isfile(os.path.join(local.runtime(state), "voice-models", m["file"]))
    out["disk"] = on_disk(state)
    out["keeps"] = True   # this server turns the voice off with its files kept ({on: false, keep: true}); one of before removed them
    if out["on"] and off_marked(state):   # turned off with its files kept: what would be switched back on, and `off`
        out.update(on=False, off=True)
    return out


def _status(state, lang, out):
    rec = local.installed(state)
    if cloud_on(state) and not out.get("why"):
        from modules.voice import chatgpt
        got = chatgpt.last(state) if hasattr(chatgpt, "last") else None   # the last refusal by its code, for the page's own words
        return {**out, "on": True, "model": CLOUD, "name": "ChatGPT", "lang": base(lang), "hears": True,
                "cloud": {**chatgpt.summary(state, rec.get("name") if rec else None),
                          **({"why": got.get("why"), "by": got.get("by")} if isinstance(got, dict) else {})}}
    raw = None if rec else local.read_record(state)
    missing = raw is not None   # a record whose files are gone: recordings are routed to it (transcribe.enabled)
    if missing:
        rec = {k: raw.get(k) for k in ("engine", "model", "name", "lang")}
    if not rec:
        return {"on": False, **out}
    known = ((_catalog().get("list") or {}).get(rec.get("model")) or {}).get("languages")
    hears = any(base(x) == base(lang) for x in known) if isinstance(known, list) else rec.get("lang") == base(lang)
    return {**out, "on": True, "model": rec.get("model"),
            "name": rec.get("name"), "lang": rec.get("lang"), "engine": rec.get("engine"), "hears": hears,
            **({"missing": True} if missing else {})}


def on_disk(state):
    """{count, size}: the models «Remove» would free - those of the dictation, without the one voice control's own
    record keeps (modules/voice/control.py) and without the detector."""
    from modules.voice import control
    keep, _ = _kept([r for r in (control.record(state),) if r])
    detectors = {str((_catalog().get("vad") or {}).get("file"))}
    for rec in (local.read_record(state), local.read_record(state, control.RECORD)):
        named = rec.get("files") if rec and isinstance(rec.get("files"), dict) else {}
        detectors.add(os.path.basename(str((named.get("vad") or {}).get("path") or "")))
    count = size = 0
    for folder, name in _entries(os.path.join(local.runtime(state), "voice-models")):
        if name.endswith(".gguf") and name not in keep and name not in detectors:
            try:
                count, size = count + 1, size + os.path.getsize(os.path.join(folder, name))
            except OSError:   # gone between the listing and this look: a switch's prune in another process
                pass
    return {"count": count, "size": size}
