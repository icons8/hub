"""The folder of the site demo (spec d3646897 §3.1, §3.4): what a plain static host serves, nothing else.

    <out>/index.html              the page as the stand's server rendered it (en), the player first in <head>
    <out>/ru/index.html           the same in Russian (when recorded)
    <out>/static/…, /static/v/<ver>/…, /vendor/…, /vendor/v/<ver>/…   the page's own files of this tree
    <out>/demo/v/<build>/         the build's own files, a new address with every build (a server keeps them for good):
        pack-<hub>-<lang>.js      the opening of the recording: window.__demoPack (a script, so it is there before the
                                  page's code) — the scenes the page opens on; the rest named by address (split)
        rest-<hub>-<lang>.json    every pass of the recording whole, its repeated parts once (packed)
        i18n-<lang>-<hash>.json   the page strings, named by what they hold (one file for both hubs' pages of a
                                  language; the player answers the page's /i18n.json with them)
        player.js, stage.js, stage.css, stage-text.js, faces.css, the pictures
    <out>/demo/player.js, files-player.js, stage.js, …   the same under plain names (the folder's "Files" uses its own)
    <out>/try/index.html          the stage: Nora's hub, Theo's phone beside it on a wide screen; it names the build's
                                  files, and the stage asks the hubs' pages with the build (?v=<build>)

The CSP is in index.html itself (a <meta>), with the hashes of the page's inline scripts: the folder needs no server
settings to keep the page from reaching anything but its own files."""
import base64
import hashlib
import json
import os
import re
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
STATIC = os.path.join(ROOT, "modules", "web", "static")
VENDOR = os.path.join(ROOT, "modules", "web", "vendor")
BUNDLED = os.path.join(ROOT, "modules", "web", "bundled")
WEB = os.path.join(ROOT, "tools", "sitedemo", "web")
sys.path.insert(0, ROOT)

INLINE = re.compile(r"<script(?![^>]*\bsrc=)[^>]*>(.*?)</script>", re.S)
CSP = ("default-src 'self'; script-src 'self' {hashes}; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "media-src 'self' blob:; font-src 'self' data:; connect-src 'self'; worker-src 'self' blob:; frame-src 'none'; "
       "form-action 'none'; base-uri 'none'; object-src 'none'")


def fold(state, event, data):
    """The snapshot after one message of the stream: a snapshot replaces it, a patch replaces its sections."""
    msg = json.loads(data)
    if event == "snapshot":
        return msg
    gone = msg.pop("_gone", [])
    out = {**state, **{k: v for k, v in msg.items() if not k.startswith("_")}}
    for k in gone:
        out.pop(k, None)
    return out


def answer(resp, work):
    """A recorded answer, cleaned: JSON is cleaned by its values, other text as text."""
    from tools.sitedemo import clean
    resp = clean.text(resp, work)
    try:
        return json.dumps(clean.deep(json.loads(resp)), ensure_ascii=False)
    except ValueError:
        return clean.scrub(resp)


# "About" of a demo hub: the machine it says it runs on is Nora's invented one, not the stand's (its system, its
# addresses on the networks, where its programs live)
ABOUT = {"os": "macOS 26.1", "python": "3.12.8", "addresses": [], "repo": "/home/x/hub/code",
         "state": "/home/x/hub", "executable": "/home/x/hub/python/bin/python3"}


def hidden(msg):
    """A snapshot or a patch without the hub's own agents in its session list (scenes.HIDDEN: the landing's frame lists
    the owner's agents only; their feeds stay, the bus still runs through the liaison)."""
    from tools.sitedemo import scenes
    if isinstance(msg, dict) and isinstance(msg.get("sessions"), list):
        msg = {**msg, "sessions": [s for s in msg["sessions"]
                                   if not (isinstance(s, dict) and s.get("name") in scenes.HIDDEN)]}
    return msg


def scene_of(entries, scene, state, work):
    """One scene of a pass: its stream (relative times), its other answers, the feeds at its end, the snapshot at its end."""
    from tools.sitedemo import clean
    mine = [e for e in entries if e["scene"] == scene]
    out = {"id": scene, "at": mine[0]["at"] if mine else None, "stream": [], "http": [], "timelines": {}}
    for e in mine:
        if "stream" in e:
            msg = hidden(clean.snapshot(json.loads(clean.text(e["stream"], work))))
            if "version" in msg:   # the stand's own version moves when its settings are written: the page would reload
                msg["version"] = "demo"
            data = json.dumps(msg, ensure_ascii=False)
            state = fold(state, e["event"], data)
            out["stream"].append([e["t"], e["event"], data])
        elif "localized" in e or "files" in e:
            continue   # the page in other languages (first(), lang); "Files" (tools/sitedemo/files.py)
        elif "timelines" in e:
            out["timelines"] = clean.deep(json.loads(clean.text(json.dumps(e["timelines"], ensure_ascii=False), work)))
        elif e["path"].split("?")[0] not in ("/", "/index.html", "/i18n.json", "/api/stream", "/manifest.webmanifest"):
            got = answer(e["resp"], work)
            if e["path"].split("?")[0] == "/api/about" and e["status"] == 200:
                got = json.dumps({**json.loads(got), **ABOUT}, ensure_ascii=False)
            elif e["path"].split("?")[0] == "/api/snapshot" and e["status"] == 200:
                got = json.dumps(hidden(json.loads(got)), ensure_ascii=False)
            out["http"].append([e["method"], clean.text(e["path"], work), clean.text(e["body"], work), e["status"],
                                e["type"], got])
    out["state"] = state
    return out, state


def pass_of(recording, work):
    entries = recording["entries"]
    state, scenes = {}, []
    for scene, _ in recording["plan"]:
        got, state = scene_of(entries, scene, state, work)
        scenes.append(got)
    return settled({"choices": {s: k for s, k in recording["plan"] if k}, "scenes": scenes})


DELIVERED = {"state": "delivered", "label": "delivered"}


def settled(one):
    """A pass without words stuck "on their way": a message still being handed to its session when the story ends (the
    stand's session took no turn on it, e.g. the answer to a card) shows as delivered in every scene of the pass — the
    page would keep "Sending <the core's words>" over the field for good. One handed over within the story keeps its
    moment of "Sending"."""
    story = [s for s in one["scenes"] if not s["id"].startswith("look-")]
    end = (story[-1]["state"] if story else {}).get("messages") or {}
    stuck = {k for k, m in end.items() if isinstance(m, dict) and m.get("state") == "typing"}
    if not stuck:
        return one

    def fix(msg):
        got = msg.get("messages") if isinstance(msg, dict) else None
        if isinstance(got, dict) and stuck & set(got):
            # the label as the core wrote it for a delivered message (its language), else the English one
            said = next((m.get("label") for m in got.values() if isinstance(m, dict) and m.get("state") == "delivered"),
                        DELIVERED["label"])
            done = {**DELIVERED, "label": said}
            msg["messages"] = {k: ({**m, **done} if k in stuck and isinstance(m, dict) else m) for k, m in got.items()}
        return msg

    for s in one["scenes"]:
        s["stream"] = [[t, ev, json.dumps(fix(json.loads(data)), ensure_ascii=False)] for t, ev, data in s["stream"]]
        s["state"] = fix(s["state"])
        s["http"] = [[*row[:5], json.dumps(fix(json.loads(row[5])), ensure_ascii=False)]
                     if row[1].split("?")[0] == "/api/snapshot" and row[3] == 200 else row for row in s["http"]]
    return one


def shared_look(passes):
    """The visitor's own look (the scenes look-<hub>: no trigger, never played) only answers what the page reads off the
    story — Settings, the other sections; every pass recorded the same, a megabyte each. Kept in the first pass only:
    the player reads it there when the pass on screen has no answer (player.js recordedRaw)."""
    for p in passes[1:]:
        for s in p["scenes"]:
            if s["id"].startswith("look-"):
                s["stream"], s["http"] = [], []
    return passes


def first(recording, path, lang="en"):
    """The recorded answer to `path` (index.html, the page strings) in a language: English is what the page itself
    asked, another language what the stand rendered for it (record.localized)."""
    if lang != "en":
        for e in recording["entries"]:
            if "localized" in e and lang in e["localized"]:
                return {"resp": e["localized"][lang][path]}
        return None
    for e in recording["entries"]:
        if e.get("path", "").split("?")[0] == path:
            return e
    return None


def words(lang):
    """The demo's own words (sitedemo.* of the hub's catalogs) in a language, English where it has no translation."""
    from core import i18n
    en = {k: v for k, v in i18n.catalog("en").items() if k.startswith("sitedemo.")}
    mine = {k: v for k, v in i18n.catalog(lang).items() if k.startswith("sitedemo.")} if lang != "en" else {}
    return {**en, **mine}


def stage_text(langs):
    """/demo/stage-text.js: the stage's words in every language of the catalogs; `pages` marks a language the folder
    has the hub's page in (the stage opens the page of its language, else English)."""
    from core import i18n
    out = {lang: {**words(lang), "pages": lang in langs} for lang in sorted(set(i18n.LANGS) | set(langs))}
    return "window.__stageText = " + json.dumps(out, ensure_ascii=False, separators=(",", ":")) + ";\n"


def version():
    """What the demo was built from: the tag and the commit of this tree."""
    import subprocess
    try:
        return subprocess.run(["git", "describe", "--tags", "--always"], cwd=ROOT, capture_output=True, text=True,
                              timeout=20).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def pack(recordings, hub, lang):
    """The pack of one hub in one language from its passes; refuses when the clean check finds anything."""
    from tools.sitedemo import clean, scenes
    i18n = json.loads(first(recordings[0], "/i18n.json", lang)["resp"])
    out = {"hub": hub, "lang": lang, "title": scenes.TITLES[hub], "version": version(), "i18n": clean.strings(i18n),
           "refusal": words(lang).get("sitedemo.refusal"), "storage": scenes.storage(),
           # the hub's answer to the visitor's own words (player.js ownWords) and its link
           "script_reply": words(lang).get("sitedemo.script_reply"), "install": words(lang).get("sitedemo.install"),
           "script_reply_free": words(lang).get("sitedemo.script_reply_free"),
           "script_reply_end": words(lang).get("sitedemo.script_reply_end"),
           "script_reply_next": words(lang).get("sitedemo.script_reply_next"),
           "script_reply_next_here": words(lang).get("sitedemo.script_reply_next_here"),
           "script_reply_next_above": words(lang).get("sitedemo.script_reply_next_above"),
           "triggers": scenes.triggers(hub), "passes": shared_look([pass_of(r, r.get("work", "")) for r in recordings]),
           **({"agent": scenes.AGENTS_UA[hub]} if hub in scenes.AGENTS_UA else {}), "appAgent": scenes.APP_UA,
           **({"voice_text": scenes.VOICE[hub]} if hub in scenes.VOICE else {})}
    bad = clean.check(clean.pack_text(out))
    if bad:
        raise SystemExit("the demo's pack carries what it may not, not writing it:\n  " + "\n  ".join(bad[:20]))
    return out


def page(recording, scripts, work="", lang="en", faces="/demo/faces.css", ver=""):
    """index.html of the recording with the player's scripts first and the CSP with the hashes of its inline scripts. ver —
    the folder of the page's files here (files()): the files of two builds never lie under one address."""
    from tools.sitedemo import clean
    html = clean.text(first(recording, "/", lang)["resp"], work)
    html = re.sub(r"/static/v/[0-9a-f]{12}/", f"/static/v/{ver}/", html) if ver else html
    tags = "".join(f'<script src="{s}"></script>\n' for s in scripts)
    html = re.sub(r'(<meta charset="utf-8">\n?)', lambda m: m.group(1) + tags, html, count=1)
    # the page's strings come from the player (it fetches the build's file at once): the page's own preload of
    # /i18n.json would fetch a file the demo does not have
    html = re.sub(r'<link rel="preload" href="/i18n\.json[^"]*"[^>]*>\n?', "", html)
    # the demo's own look over the page (the heads' gradients of the landing's frame), after the page's styles
    html = html.replace("</head>", f'<link rel="stylesheet" href="{faces}">\n</head>', 1)
    hashes = " ".join(f"'sha256-{base64.b64encode(hashlib.sha256(m.group(1).encode()).digest()).decode()}'"
                      for m in INLINE.finditer(html))
    meta = f'<meta http-equiv="Content-Security-Policy" content="{CSP.format(hashes=hashes)}">\n'
    return re.sub(r'(<meta charset="utf-8">\n?)', lambda m: m.group(1) + meta, html, count=1)


def files(out):
    """The page's own files under their plain and versioned addresses (index.html names the versioned ones), and the
    page extensions the core brings with it (modules/web/bundled: Flow, Usage) under /ext/<name>/, as the server
    serves them."""
    from modules.web import pagecache
    ver, vver = pagecache.walk(STATIC)[0], pagecache.walk(VENDOR)[0]
    skip = shutil.ignore_patterns(".*", "__pycache__", "index.html")
    shutil.copytree(STATIC, os.path.join(out, "static"), ignore=skip, dirs_exist_ok=True)
    shutil.copytree(STATIC, os.path.join(out, "static", "v", ver), ignore=skip, dirs_exist_ok=True)
    shutil.copytree(VENDOR, os.path.join(out, "vendor"), ignore=skip, dirs_exist_ok=True)
    shutil.copytree(VENDOR, os.path.join(out, "vendor", "v", vver), ignore=skip, dirs_exist_ok=True)
    shutil.copytree(BUNDLED, os.path.join(out, "ext"), ignore=skip, dirs_exist_ok=True)
    return ver


def where_of(out, hub, lang):
    """The folder of a hub's page: Nora's at the root, another hub's under its name; another language under its tag."""
    from tools.sitedemo import scenes
    return os.path.join(out, *([] if lang == "en" else [lang]), *([] if hub == scenes.NORA else [hub]))


def build_id(texts, ver):
    """The build's name: of what its files are made of (the packs, the demo's own files, the page's version), so the
    same build is the same address and any change a new one."""
    h = hashlib.sha256(ver.encode())
    for name in sorted(os.listdir(WEB)):
        with open(os.path.join(WEB, name), "rb") as f:
            h.update(name.encode() + b"\0" + f.read())
    for key in sorted(texts, key=repr):
        h.update(repr(key).encode() + b"\0" + texts[key].encode())
    return h.hexdigest()[:12]


def own_files(out, build, ver, langs):
    """The demo's own files under plain names and under /demo/v/<build>/; the stage names the build's. The stage's font
    is the page's own versioned file (one download for both)."""
    v = os.path.join(out, "demo", "v", build)
    os.makedirs(v, exist_ok=True)
    os.makedirs(os.path.join(out, "try"), exist_ok=True)
    for name in os.listdir(WEB):
        with open(os.path.join(WEB, name), "rb") as f:
            data = f.read()
        if name == "stage.html":
            with open(os.path.join(out, "try", "index.html"), "wb") as f:
                f.write(data.replace(b'"/demo/', f'"/demo/v/{build}/'.encode()))
            continue
        shutil.copy(os.path.join(WEB, name), os.path.join(out, "demo", name))
        if name == "stage.css":
            data = data.replace(b'url("/static/clean/', f'url("/static/v/{ver}/clean/'.encode())
        with open(os.path.join(v, name), "wb") as f:
            f.write(data)
    text = stage_text(langs)   # (in the build's name: build_id)
    for where in (os.path.join(out, "demo"), v):
        with open(os.path.join(where, "stage-text.js"), "w", encoding="utf-8") as f:
            f.write(text)
    return v


def write(out, packs, pages):
    """The whole folder: packs {(hub, lang): pack}, pages {(hub, lang): the recording whose index.html it is}; the
    stage at /try/. Each pack goes in two parts and its strings apart (packing.split, packing.packed)."""
    from tools.sitedemo import packing
    os.makedirs(os.path.join(out, "demo"), exist_ok=True)
    ver = files(out)
    dump = lambda v: json.dumps(v, ensure_ascii=False, separators=(",", ":"))   # noqa: E731
    langs = sorted({lang for _, lang in pages})
    # everything the build's files are made of: the packs, the stage's words (stage-text.js), the page's version
    texts = {**{key: dump(p) for key, p in packs.items()}, "stage-text": stage_text(langs)}
    build = build_id(texts, ver)
    v = own_files(out, build, ver, langs)
    base = f"/demo/v/{build}"
    for (hub, lang), p in packs.items():
        opening, passes = packing.split(p)
        rest = packing.packed(passes)
        if not packing.same(passes, rest):
            raise SystemExit(f"the packed recording of {hub} ({lang}) does not unpack to itself")
        # the strings named by what they hold: both hubs' pages of a language read one file (one download)
        strings = dump(p["i18n"])
        i18n = f"i18n-{lang}-{hashlib.sha256(strings.encode()).hexdigest()[:8]}.json"
        opening = {**opening, "rest": f"{base}/rest-{hub}-{lang}.json", "i18n_url": f"{base}/{i18n}"}
        with open(os.path.join(v, f"pack-{hub}-{lang}.js"), "w", encoding="utf-8") as f:
            f.write("window.__demoPack = " + dump(opening) + ";\n")
        with open(os.path.join(v, f"rest-{hub}-{lang}.json"), "w", encoding="utf-8") as f:
            f.write(dump(rest))
        with open(os.path.join(v, i18n), "w", encoding="utf-8") as f:
            f.write(strings)
    for (hub, lang), rec in pages.items():
        where = where_of(out, hub, lang)
        os.makedirs(where, exist_ok=True)
        html = page(rec, [f"{base}/pack-{hub}-{lang}.js", f"{base}/player.js"], rec.get("work", ""), lang,
                    faces=f"{base}/faces.css", ver=ver)
        with open(os.path.join(where, "index.html"), "w", encoding="utf-8") as f:
            f.write(html)
        man = first(rec, "/manifest.webmanifest")
        if man and lang == "en" and where == out:
            from tools.sitedemo import clean
            with open(os.path.join(out, "manifest.webmanifest"), "w", encoding="utf-8") as f:
                f.write(clean.text(man["resp"], rec.get("work", "")))
