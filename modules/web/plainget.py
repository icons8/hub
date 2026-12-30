"""Small read-only GET answers of the page: `PLAIN` maps an exact path to a function (web, handler) -> what goes out
as JSON with 200; `ROUTES` maps a path (its query aside) to a function (web, handler) -> (status, body) for a route
that reads its query or answers with a status of its own. The page's server looks a path up here at the place these
routes stood in its do_GET (after the checks of who asks); a function that wrote its answer itself (a stream) returns
None; a route that needs anything more of the server stays there. A module new since the last release is imported here at once, not when asked: after a rollback to a tree
without it, the running page still has it (tests/test_mixed_versions).

GET /api/health — whether the page's process still reads the journal (core/tail.py Tail.health) and, where the system
tells it, how many descriptors it holds: what a watchdog of the machine looks at before the process runs out of them.
200 either way: `ok` says it."""
import json
import os

from modules.web import divemodel, diveweb, iconsearch, library, scheduleweb
from modules.web import voiceweb  # noqa: F401 — loaded with the page's start: its server asks for it when called


def descriptors():
    """the process's open descriptors, or None where the system does not list them (only Linux has /proc/self/fd)"""
    try:
        return len(os.listdir("/proc/self/fd"))
    except OSError:
        return None


def health(web, handler=None):
    reader = web.tail.health()
    out = {"ok": reader["ok"], "journal": reader}
    fds = descriptors()
    if fds is not None:
        out["fds"] = fds
    return out


def signin(web, handler):
    """how the page is signed in to (core/pagepass.py); a signed-out tab hears 401"""
    from core import pagepass
    return {"signin": pagepass.state()}


def connect(web, handler):
    """Settings -> General -> Phone (modules/connect/web.py)"""
    from modules.connect import web as connectweb
    return connectweb.status(web, handler)


def instances(web, handler):
    """Settings -> Main -> Hubs on this computer"""
    from modules.web import instancesweb
    return instancesweb.status(web)


def secrets(web, handler):
    """Settings -> Secrets: the vault without values (modules/web/secretsweb.py)"""
    from modules.web import secretsweb
    return secretsweb.status(web, handler)


def schedule_ended(web, handler):
    """Every finished schedule job: the snapshot carries only the newest (core/views.schedule_view, schedule_ended)"""
    import copy
    from core import views
    with handler.reading():   # a copy of its own: the jobs' lists are the reader's, it goes on changing them
        return copy.deepcopy(views.schedule_ended(web.tail.reader.state))


def past_rows(web, handler, name):
    """What /api/history reads of the reader, under one hold of its lock: the session's live feed, the names of its
    conversations and what the delivery records of the page's messages are built from — the page comes from the live
    feed or the journal's archive, and the core keeps a delivered message for a day or so either way. A copy of the
    two maps, not of the records: they are built for the page's rows only. A second hold for a page already built
    could answer 503 under load."""
    from core import tailwait
    from core.history import names
    with handler.reading():
        st = web.tail.reader.state
        live = list(tailwait.feeds(web.tail.reader).get(name) or [])
        known = {"messages": dict(st["messages"]),   # core/snapcut.records reads these two
                 "sessions": {k: {"inserted_unread": list(s.get("inserted_unread") or ())}
                              for k, s in st["sessions"].items() if s.get("inserted_unread")}}
        return live, names(st, name), known


def past_page(web, page, known):
    """A page of the feed's past (/api/history) as the page reads it: the pictures' sizes, as in /api/timeline, and the
    delivery records of its messages (core/views.Reader.message_records) — the snapshot carries only the newest
    delivered; known — what past_rows took under the reader's lock"""
    from core import snapcut, views
    from modules.web import attach
    found = (known["messages"].get(it.get("id") or "") for it in page["items"] if it.get("kind") == "in")
    return {**page, "items": attach.sized(page["items"], web.shown.servable_many),
            "messages": snapcut.records(known, [m for m in found if m], views.MESSAGE_LABELS)}


def bundled(folder):
    """The manifest of a bundled plugin, or None: not a plugin's folder, or the build carries no code for what it `needs`
    (slots of core/embed.py) — then there is no such plugin here, nor in the list of Settings."""
    try:
        with open(os.path.join(folder, "hub-plugin.json"), encoding="utf-8") as f:
            man = json.load(f)
    except (OSError, ValueError):
        return None
    return man if all(diveweb.carried(s) for s in man.get("needs") or []) else None


PLAIN = {"/api/health": health, "/api/dive": diveweb.status, "/api/dive/model": divemodel.status, "/api/signin": signin, "/api/connect": connect, "/api/instances": instances,
         "/api/secrets": secrets, "/api/schedule/ended": schedule_ended}
# the section "Files" and a chat's "Files" panel (modules/web/library.py): its query, 404 while the library is off
ROUTES = {"/api/library": library.get, "/api/schedule/runs": scheduleweb.runs, "/api/dive/events": diveweb.events,
          "/api/icons/search": iconsearch.search_route, "/api/icons/picture": iconsearch.picture_route,
          "/api/icons/pictures": iconsearch.pictures_route}
