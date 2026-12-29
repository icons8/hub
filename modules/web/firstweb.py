"""The first screen of a new hub (core/firstrun.py, js/first.js). Every action is the owner's; the core decides.

- POST /api/first/task {key: disk | downloads | document, text, attachments?} — a ready task: the core raises its helper
  at once, by the name and the face of READY, with the person's words as the task; the words and the reply stand in the
  hub's feed (core/infeed.py). -> 202 {ok, seq, session}. The name is taken — disk-2.
- POST /api/first/drop {session} — "Remove" before the sign-in: the words, the task and the helper go. 409 — it has
  started already.
- POST /api/first/sign {opened?: true} — the person chose to sign in to Claude while it downloads (or opened its page):
  kept beside the steps of the setup (<state>/setup/pick.json), so a reload of the page and a phone say the same."""
import json
import os

from core import firstrun, reducer, workspace

PATHS = ("/api/first/task", "/api/first/drop", "/api/first/sign")
READY = firstrun.KNOWN   # the ready tasks and their faces
MAX_TEXT = 4000
PICK = "pick.json"


def free_name(st, name):
    """The name, or name-2, name-3…: one a session of the hub has is taken (a removed one gives its name back)."""
    taken = {n for n, s in st["sessions"].items() if s.get("state") != "removed"} | set(st.get("runs") or {})
    n, out = 1, name
    while out in taken:
        n += 1
        out = f"{name}-{n}"
    return out


def task(web, body):
    key, text = body.get("key"), body.get("text")
    files = body.get("attachments") or []
    if key not in READY or not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT \
            or not isinstance(files, list) or not all(isinstance(f, dict) and web.own_file(f.get("path")) for f in files):
        return 400, web.t("web.srv.no_action")
    st = web.tail.reader.state
    if not firstrun.new(st):
        return 409, web.t("web.srv.no_action")
    name = free_name(st, key)
    import uuid
    seq, why, _ = web.decide("session.requested", name, {
        "cwd": workspace.path(web.state_dir, name), "session_id": str(uuid.uuid4()), "icon": READY[key], "task": text.strip(),
        "deliver": True, "in_feed": True, "words": True, "attachments": files})
    if why:
        return 409, web.said(why)
    return web.queued() if seq is None else (202, {"ok": True, "seq": seq, "session": name})


def drop(web, body):
    name = str(body.get("session") or "")
    if not reducer.NAME.fullmatch(name):
        return 400, web.t("web.srv.no_action")
    return web.put_decided("in_feed.dropped", name, {})


def sign(web, body):
    import platforms
    folder = os.path.join(web.state_dir, "setup")
    platforms.current.makedirs_private(folder)
    path = os.path.join(folder, PICK)
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"opened": body.get("opened") is True}, f)
    platforms.current.replace(path + ".tmp", path)
    return 200, {"ok": True}


def pick(state_dir):
    """{opened} the person pressed "Sign in to Claude", None — not yet."""
    try:
        with open(os.path.join(state_dir, "setup", PICK), encoding="utf-8") as f:
            got = json.load(f)
    except (OSError, ValueError):
        return None
    return {"opened": got.get("opened") is True} if isinstance(got, dict) else None


def setup(web, status):
    """GET /api/setup of a hub in its first run: what the person chose, and the machine's name (a browser elsewhere)."""
    if not firstrun.on(web.tail.reader.state):
        return status
    import socket
    return {**status, "pick": pick(web.state_dir), "machine": socket.gethostname().split(".")[0]}


def act(web, path, body):
    return {"task": task, "drop": drop, "sign": sign}[path.rsplit("/", 1)[1]](web, body)
