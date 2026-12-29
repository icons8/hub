"""The first screen of a new hub (core/firstrun.py, js/first.js). Every action is the owner's; the core decides.

- POST /api/first/task {key: disk | downloads | document, text, attachments?, client_id?} — a ready task: the core raises its helper
  at once, by the name and the face of READY, with the person's words as the task; the words and the reply stand in the
  hub's feed (core/infeed.py). -> 202 {ok, seq, session}. The name is taken — disk-2;
  the same client_id again is the same task.
- POST /api/first/drop {session} — "Remove" before the sign-in: the words, the task and the helper go; {id: mN} — the
  person's own words to the hub. 409 — it is on its way already.
- POST /api/first/sign {opened?: true} — the person chose to sign in to Claude while it downloads (or opened its page):
  kept beside the steps of the setup (<state>/setup/pick.json), so a reload of the page and a phone say the same."""
import json
import os
import re

from core import firstrun, reducer, workspace

PATHS = ("/api/first/task", "/api/first/drop", "/api/first/sign")
READY = firstrun.KNOWN   # the ready tasks and their faces
MAX_TEXT = 20000   # as /api/send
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
    key, text, files, cid = body.get("key"), body.get("text"), body.get("attachments") or [], body.get("client_id")
    if not isinstance(text, str) or not 0 < len(text.strip()) <= MAX_TEXT:
        return 400, web.t("web.srv.message_size", max=MAX_TEXT)
    if key not in READY or not ours(web, files) or cid is not None and not (isinstance(cid, str) and 0 < len(cid) <= 80):
        return 400, web.t("web.srv.no_action")
    st = web.tail.reader.state
    if not firstrun.new(st):
        return 409, web.t("web.srv.no_action")
    had = cid and taken(st, cid)
    if had:   # sent again after a lost answer: one task
        return 202, {"ok": True, "session": had}
    name = free_name(st, key)
    import uuid
    seq, why, _ = web.decide("session.requested", name, {
        "cwd": workspace.path(web.state_dir, name), "session_id": str(uuid.uuid4()), "icon": READY[key], "task": text.strip(),
        "deliver": True, "in_feed": True, "words": True, "attachments": files, **({"client_id": cid} if cid else {})})
    return outcome(web, seq, why, name, cid)


def ours(web, files):
    return isinstance(files, list) and all(isinstance(f, dict) and web.own_file(f.get("path")) for f in files)


def outcome(web, seq, why, name, cid):
    """What the core said of it: the task, the one this very request has raised already, or the refusal."""
    if why:   # the reader may be a line behind the core
        had = cid and web.tail.peek(lambda r: taken(r.state, cid), 2, poll=True)
        had = had if isinstance(had, str) else None   # Tail.BUSY
        return (202, {"ok": True, "session": had}) if had else (409, web.said(why))
    if seq is None:
        return 202, {**web.queued()[1], "session": name}
    return 202, {"ok": True, "seq": seq, "session": name}


def taken(st, cid):
    """The session a request with this id has raised already."""
    return next((n for n, s in st["sessions"].items() if s.get("first_cid") == cid and s["state"] != "removed"), None)


def drop(web, body):
    """The helper's task (session), or the person's own words to the hub (id): the core decides, a message already on its
    way is not taken back."""
    name, mid = str(body.get("session") or ""), body.get("id")
    if isinstance(mid, str) and re.fullmatch(r"m\w+", mid):
        return web.put_decided("message.cancel", mid, {})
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
