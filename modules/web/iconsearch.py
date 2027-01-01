"""The icon of a direction's tile (the Clean theme's picker, static/clean/dir-icons.js) from Icons8, asked for by this page server:
the page's own address policy lets it load pictures and fetch only from itself. Two fixed addresses, the free search of the Forma
Regular pack and the free PNG preview: no key, no account, a limit of time and size. Nothing leaves the machine until a person
types a word in the picker (or, with hub.json directions.auto_icon, a session names one: core/diricon.py); then the word goes, the ids
of what was found (their previews), and the id of the one picked.
The picked picture is kept as a file in the state folder and drawn from there: the list looks the same without the network.

The pictures of what was found come over a few kept connections (iconpool.py) and reach the page as one stream, a line for each as it
comes: a browser opens six connections to the hub and no more, and with a request for each picture a click, a message and the feed
waited behind them. At most BUSY requests of the page wait for Icons8 at a time, whatever happens there: the rest of the server's
connections (core/httpd.MAX_CONNECTIONS) stay with the hub. One the page has given up (the next letter typed) leaves at once."""
import base64
import contextlib
import functools
import json
import os
import queue
import re
import tempfile
import threading
import time
from urllib.parse import parse_qs, quote, urlsplit

from core import httpd, layout, nethttp
from modules.web import iconpool

SEARCH = "https://search.icons8.com/api/iconsets/v5/search"
PREVIEW = "img.icons8.com"
PACK = "forma-regular"
AMOUNT = 48
QUERY_MAX = 50          # the search refuses a longer word
WAIT = 15               # seconds for an answer
PREVIEW_WAIT = 5        # for a picture in the picker's grid; the picked one has WAIT
LIST_WAIT = 60          # seconds for all the pictures of a list; what has not come by then is left out
CONNECTIONS = 6         # to PREVIEW at once
BUSY = 8
LIST_MAX = 1_000_000
PICTURE_MAX = 200_000   # a 96 px mono PNG is ~1 KB; anything this big is not one
SMALL = 20_000          # a bigger preview is not held in memory
PNG = b"\x89PNG\r\n\x1a\n"
KEEP = 3600   # a found list is reused for an hour: the same word typed twice is one request
UNAVAILABLE = {"error": "unavailable"}
REGISTRY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "clean", "icons8.json")
PICTURES = iconpool.Pool(PREVIEW, CONNECTIONS)
SEEN_MAX = 300          # previews held in memory: a pick and the same word again ask nobody
_found, _seen = {}, {}
_busy = threading.BoundedSemaphore(BUSY)


@functools.cache
def bundled():
    """{id: file} of the popular icons, whose files come with the theme."""
    folder = os.path.join(os.path.dirname(REGISTRY), "dir-icons")
    with open(REGISTRY, encoding="utf-8") as f:
        return {i: os.path.join(folder, name + ".png") for name, i in json.load(f)["icons"]["directions"].items()}


def _icons(raw):
    """The Forma Regular icons of an answer of the search: [{id, name}]; ValueError when it is not one."""
    answer = json.loads(raw)
    icons = answer.get("icons") if isinstance(answer, dict) else None
    if not isinstance(icons, list):
        raise ValueError("no icons in the answer")
    icons = [i for i in icons if isinstance(i, dict) and i.get("platform") == PACK]
    return [p for p in (layout.picture({"id": i.get("id"), "name": i.get("commonName") or i.get("name")}) for i in icons) if p]


def search(query, now=None, asking=lambda: None):
    """(status, body): {"icons": [{"id", "name"}]}, or {"error": "unavailable"} with 502. Nothing leaves the machine for an
    empty word. asking() is called when the request is about to go."""
    query = " ".join(str(query or "").split())[:QUERY_MAX]
    if not query:
        return 200, {"icons": []}
    now = time.monotonic() if now is None else now
    hit = _found.get(query.lower())
    if hit and now - hit[0] < KEEP:
        return 200, {"icons": hit[1]}
    asking()
    url = f"{SEARCH}?term={quote(query, safe='')}&platform={PACK}&amount={AMOUNT}"
    try:
        status, _, raw = nethttp.request("GET", url, None, {"Accept": "application/json"}, WAIT, LIST_MAX)
        if status != 200:
            return 502, UNAVAILABLE
        out = _icons(raw)
    except (OSError, ValueError):
        return 502, UNAVAILABLE
    if len(_found) > 64:
        _found.clear()
    _found[query.lower()] = (now, out)
    return 200, {"icons": out}


def _file(state_dir, icon_id):
    return os.path.join(state_dir, "icons8", f"{icon_id}.png")


def _png(data):
    return data if data.startswith(PNG) and len(data) <= PICTURE_MAX else None


def _kept(state_dir, icon_id):
    try:
        with open(bundled().get(icon_id) or _file(state_dir, icon_id), "rb") as f:
            return _png(f.read(PICTURE_MAX + 1))
    except OSError:
        return None


def _here(state_dir, icon_id):
    """What needs no request: the theme's file, the kept one, or a preview fetched a moment ago."""
    return _kept(state_dir, icon_id) or _seen.get(icon_id)


def picture(state_dir, icon_id, wait=WAIT):
    """The PNG of an icon: the kept file, else from Icons8 (not kept: a preview in the picker); None — not to be had."""
    if not layout.picture({"id": icon_id}):
        return None
    data = _here(state_dir, icon_id)
    if data:
        return data
    try:
        status, data = PICTURES.get(f"/?id={icon_id}&format=png&size=96", wait, PICTURE_MAX)
    except OSError:
        return None
    data = _png(data) if status == 200 else None
    if data and len(data) <= SMALL:
        if len(_seen) >= SEEN_MAX:
            _seen.clear()
        _seen[icon_id] = data
    return data


def pictures(state_dir, ids, left=lambda: False):
    """(id, PNG or None) of each id as it comes, over all the connections at once: one that fails or is slow holds up no other.
    left() — nobody waits for them any more: no new one is asked for. As many failures as there are connections and no picture at all:
    the host does not answer, the rest are not tried."""
    todo, done, stop = queue.SimpleQueue(), queue.SimpleQueue(), threading.Event()
    for icon_id in ids:
        todo.put(icon_id)

    def work():
        while not stop.is_set():
            try:
                icon_id = todo.get_nowait()
            except queue.Empty:
                return
            data = None
            try:
                data = picture(state_dir, icon_id, PREVIEW_WAIT)
            finally:
                done.put((icon_id, data))
    for _ in range(min(CONNECTIONS, len(ids))):
        threading.Thread(target=work, daemon=True).start()
    end, waiting, bad, good = time.monotonic() + LIST_WAIT, len(ids), 0, 0
    try:
        while waiting and (good or bad < CONNECTIONS) and time.monotonic() < end and not left():
            try:
                got = done.get(timeout=0.5)
                waiting, bad, good = waiting - 1, bad + (not got[1]), good + bool(got[1])
                yield got
            except queue.Empty:
                pass
    finally:
        stop.set()


def keep(state_dir, icon_id):
    """The picked picture is a file on this machine: it came with the theme, was kept before, or is fetched and kept now."""
    if icon_id in bundled() or _kept(state_dir, icon_id):
        return True
    data, path = picture(state_dir, icon_id), _file(state_dir, icon_id)
    if not data:
        return False
    tmp = None
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=icon_id + ".", suffix=".tmp", dir=os.path.dirname(path))   # its own: two picks at once
        with open(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except OSError:
        if tmp:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        return bool(_kept(state_dir, icon_id))   # the other pick of the same icon may have written it
    return True


def choose(web, name, body):
    """POST /api/session/icon: {icon} — the session's emoji (empty: removed); {picture: {id, name} | null} — the picture of a
    direction's tile, its emoji stays as it is: Classic, Telegram, plugins and an earlier core show it."""
    if "picture" not in body:
        return web.put_decided("session.iconed", name, {"icon": body.get("icon") or None})
    pic = body["picture"]
    if pic is not None:
        pic = layout.picture(pic)
        if not pic:
            return 400, "not a picture of an icon"
        if not keep(web.state_dir, pic["id"]):
            return 502, web.t("web.clean.dir_icon_unsaved")
    own = (web.tail.reader.state["sessions"].get(name) or {}).get("own_icon")
    return web.put_decided("session.iconed", name, {"icon": own, "picture": pic})


def _asked(handler, key):
    return (parse_qs(urlsplit(handler.path).query).get(key) or [""])[0]


def _held(handler, ask):
    """ask() while the page waits for it, in one of the BUSY places; None: they are all taken. The page left: httpd.Gone at once, so a
    word typed letter by letter does not fill the places with searches nobody waits for (what they bring is remembered)."""
    if not _busy.acquire(blocking=False):
        return None
    try:
        got = queue.SimpleQueue()

        def run():
            try:
                got.put(ask())
            except BaseException:
                got.put(None)
                raise
        threading.Thread(target=run, daemon=True).start()
        while True:
            try:
                return got.get(timeout=0.2)
            except queue.Empty:
                if httpd.gone(handler.connection):
                    raise httpd.Gone() from None
    finally:
        _busy.release()


def search_route(web, handler):
    """GET /api/icons/search?q=<word>"""
    # its pictures are asked for next: their connections are opened while the search goes on
    code, body = _held(handler, lambda: search(_asked(handler, "q"), asking=lambda: PICTURES.warm(PREVIEW_WAIT))) or (503, UNAVAILABLE)
    return code, json.dumps(body, ensure_ascii=False, separators=(",", ":"))


def picture_route(web, handler):
    """GET /api/icons/picture?id=<id>: an icon's PNG never changes"""
    icon_id = _asked(handler, "id")
    data = _here(web.state_dir, icon_id) if layout.picture({"id": icon_id}) else None
    data = data or _held(handler, lambda: picture(web.state_dir, icon_id))
    if data:
        return 200, data, "image/png", "private, max-age=31536000, immutable"
    return 502, json.dumps(UNAVAILABLE)


def pictures_route(web, handler):
    """GET /api/icons/pictures?ids=<id>,<id>…: a line {"id", "png": base64 or null} for each picture as it comes. None: answered here."""
    ids = [i for i in dict.fromkeys(_asked(handler, "ids").split(",")) if layout.picture({"id": i})][:AMOUNT]
    if not _busy.acquire(blocking=False):
        return 503, json.dumps(UNAVAILABLE)
    try:
        handler.send_response(200)
        handler.send_header("Content-Type", "application/x-ndjson")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Connection", "close")   # no length: only closing ends it
        handler.end_headers()
        for icon_id, data in pictures(web.state_dir, ids, lambda: httpd.gone(handler.connection)):
            png = base64.b64encode(data).decode() if data else None
            handler.wfile.write(json.dumps({"id": icon_id, "png": png}, separators=(",", ":")).encode() + b"\n")
    finally:
        _busy.release()
    return None
