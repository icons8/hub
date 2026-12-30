"""POST /api/teach {id, action} - the line under a result that offers a direction or a specialist (core/teach.py; the
snapshot's `teach`). Every action is the owner's; the core decides.

- shown - the line has been on a screen: only such one, left with no answer, counts;
- no, undo - "Not needed" (for this folder and kind, for good) and its "Undo";
- yes - a direction: what `hub direction new <slug> --repo <folder> --session <name>` does, the session stays the same with its
  conversation and takes the folder's name when it is free; a specialist: the same session gets the role, its line is the
  matter it was given.
-> 202 {ok, session?}; 409 {error, code: "teach_over"} - the offer is over (written on, a day, settled on another device);
409 {error, code: "teach_folder"} - its backlog could not be made (the folder is gone, git, the disk): the line stays."""
import os
import re
import shutil
import sys
import threading
import unicodedata

from core import delegations, forms, reducer, teach

PATHS = ("/api/teach",)
FOLDER_CODE = "teach_folder"
FACTS = {"shown": "teach.shown", "no": "teach.dismissed", "undo": "teach.restored"}
SLUG_MAX = 36   # room for -2, -3
_one = threading.Lock()   # two presses at once: the second finds the first one's direction


def act(web, body):
    oid, action = body.get("id"), body.get("action")
    if not isinstance(oid, int) or isinstance(oid, bool) or action not in ("yes", *FACTS):
        return 400, web.t("web.srv.no_action")
    if action != "yes":
        return answer(web, *web.put_decided(FACTS[action], None, {"id": oid}, raw=True))
    with _one:
        st = web.tail.reader.state
        offer = teach.record(st).get("offer") or {}
        if offer.get("id") != oid or offer.get("state") != "open":
            return 409, {"error": web.said(teach.OVER), "code": teach.OVER_CODE}
        return (lead if offer["kind"] == "direction" else specialist)(web, st, offer)


def answer(web, code, out, **more):
    if code == 409:
        why = forms.code_of(out)
        return 409, {"error": web.said(out), **({"code": why} if why else {})}
    return code, {**(out if isinstance(out, dict) else {"ok": True}), **more}


def about(st, sess):
    """What the specialist is for, in one line: its own line, else the words of its last matter."""
    last = max((d for d in st["delegations"].values() if d.get("session") == sess["name"]), key=delegations.born, default={})
    return reducer.one_line(sess.get("about") or last.get("words") or last.get("context") or teach.short(teach.folder_of(sess)),
                            120, word=True)


def specialist(web, st, offer):
    name = offer["session"]
    return answer(web, *web.put_decided("session.role_set", name, {
        "role": "agent", "about": about(st, st["sessions"][name]), "teach": offer["id"]}, raw=True), session=name)


def slug_of(*words):
    """A direction's name out of the folder's, or of the session's when nothing Latin is left of it."""
    from modules.directions import direction
    for w in words:
        w = unicodedata.normalize("NFKD", w).encode("ascii", "ignore").decode().lower()
        w = re.sub(r"[^a-z0-9]+", "-", w).strip("-")[:SLUG_MAX].strip("-")
        if direction.SLUG.fullmatch(w) and w not in direction.RESERVED:
            return w
    return "project"


def make(name, folder):
    """The direction's backlog, <name> or <name>-2, ...: -> its name; direction.Fail, OSError - none was made."""
    from modules.directions import direction
    n, slug = 1, name
    while os.path.exists(direction.path_of(slug)):
        n += 1
        slug = f"{name}-{n}"
    direction.new(slug, folder)
    return slug


def failed(web, folder, e):
    """Why there is no direction, as the rest of "It did not work: ...": about the folder, not about git."""
    from modules.directions import direction
    name = teach.short(folder)
    print(f"hub-web: no direction for {name}: {type(e).__name__}: {e}", file=sys.stderr, flush=True)
    if not os.path.isdir(folder):
        return web.t("web.srv.teach_gone", name=name)
    return web.t("web.srv.teach_history" if isinstance(e, direction.Fail) else "web.srv.teach_disk", name=name)


def lead(web, st, offer):
    from modules.directions import direction
    name, folder = offer["session"], offer["folder"]
    wanted = slug_of(teach.short(folder), name)
    try:
        slug = make(wanted, folder)
    except (direction.Fail, OSError, ValueError) as e:   # ValueError: an unreadable hub.json (direction.root)
        return 409, {"error": failed(web, folder, e), "code": FOLDER_CODE}
    busy = st["sessions"][name]["state"] in ("starting", "busy", "dialog", "held")
    if not busy:   # before the core's message to it: a new name is a new process
        name = rename(web, st, name, wanted)
    code, out = web.put_decided("task.backlog", None, {"slug": slug, "session": name, "teach": offer["id"]}, raw=True)
    if code == 409:
        shutil.rmtree(direction.path_of(slug), ignore_errors=True)   # made a moment ago, nothing is in it
    elif busy:   # it takes the name when its turn ends
        rename(web, st, name, wanted)
    return answer(web, code, out, session=name)


def rename(web, st, name, wanted):
    """The folder's name for the session, as the owner's `hub session rename`; taken or refused - it keeps its own."""
    if name == wanted or (st["sessions"].get(wanted) or {}).get("state", "removed") != "removed" or wanted in (st.get("runs") or {}):
        return name
    seq, why, _ = web.decide("session.renamed", name, {"to": wanted})
    return wanted if seq is not None and not why else name
