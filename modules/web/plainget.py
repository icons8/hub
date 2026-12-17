"""Small read-only GET answers of the page: `PLAIN` maps an exact path to a function (web, handler) -> what goes out
as JSON with 200; `ROUTES` maps a path (its query aside) to a function (web, handler) -> (status, body) for a route
that reads its query or answers with a status of its own. The page's server looks a path up here at the place these
routes stood in its do_GET (after the checks of who asks); a route that needs anything more (headers, a stream) stays
there. A module new since the last release is imported here at once, not when asked: after a rollback to a tree
without it, the running page still has it (tests/test_mixed_versions).

GET /api/health — whether the page's process still reads the journal (core/tail.py Tail.health) and, where the system
tells it, how many descriptors it holds: what a watchdog of the machine looks at before the process runs out of them.
200 either way: `ok` says it."""
import os

from modules.web import library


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
    from core import views
    with handler.reading():
        return views.schedule_ended(web.tail.reader.state)


def past_page(web, handler, page):
    """A page of the feed's past (/api/history) as the page reads it: the pictures' sizes, as in /api/timeline, and the
    delivery records of its messages — the snapshot carries only the newest delivered (core/views.Reader.message_records)"""
    from modules.web import attach
    with handler.reading():
        records = web.tail.reader.message_records(page["items"])
    return {**page, "items": attach.sized(page["items"], web.shown.servable_many), "messages": records}


PLAIN = {"/api/health": health, "/api/signin": signin, "/api/connect": connect, "/api/instances": instances,
         "/api/secrets": secrets, "/api/schedule/ended": schedule_ended}
# the section "Files" and a chat's "Files" panel (modules/web/library.py): its query, 404 while the library is off
ROUTES = {"/api/library": library.get}
