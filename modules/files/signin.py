""""Files" and the page's password (core/pagepass.py): a window without the sign-in hears the hub's own form instead of
raw JSON, and the form works through "Files" too — a paired phone's "Files" are a host of their own (modules/connect/
signedin.py), where the page's cookie never arrives. The form and its words are the page's (modules/web/signin.py)."""
from urllib.parse import urlparse

from core import i18n, instance, pagepass
from modules.connect import signedin
from modules.tailnet import access
from modules.web import signin, signlook

carried = signedin.carried   # a paired phone signed in on the page (or here): its "Files" are open


def ask(files, h, code=401, said=None):
    """A request whose only lack is the sign-in: a document a window asks for — the form; anything else (the page of
    "Files" reading, a picture) — the JSON it reads."""
    lang = h.lang()

    def t(key, **params):
        return i18n.tr(lang, key, **params)

    if h.command == "GET" and "text/html" not in (h.headers.get("Accept") or ""):
        return h.send(401, {"error": t("files.signin"), "code": "signin"})
    # no link to the app's list of hubs: "Files" stand in a sheet of their own, the way to the hubs is the page's
    agent = signlook.SWITCH.sub("", h.headers.get("User-Agent") or "")
    title = signin.title_of(files.config, instance.name(files.state_dir), t)
    return h.send(code, signin.document(title, agent, lang, t, said, action=""), "text/html; charset=utf-8",
                  {"Referrer-Policy": "no-referrer"})


def answered(files, h, let_in):
    """do_POST before its own gate. True — the request is answered here: the sign-in form (a plain form, no X-Hub: the
    same refusal of a foreign site as for the page's), or the 401 of a request whose only lack is the sign-in."""
    form = (h.headers.get("Content-Type") or "").startswith("application/x-www-form-urlencoded")
    if form and not urlparse(h.path).path.startswith("/api/") and not access.cross_site(h) and h.known():
        _try(files, h)
        return True
    if let_in or not h.signin_needed():
        return False
    h.send(401, {"error": i18n.tr(h.lang(), "files.signin"), "code": "signin"})
    return True


def _try(files, h):
    """password=…: right — back to the same address, signed in; wrong — the form again. The body is never logged."""
    password = signin.typed(h)
    if password is None:
        return ask(files, h, 413)
    verdict, wait = pagepass.attempt(password)   # one counter with the page's form
    if verdict not in ("ok", "none"):
        key, params = pagepass.said(verdict, wait)
        return ask(files, h, 429 if verdict == "locked" else 401, i18n.tr(h.lang(), key, **params))
    head = {"Location": "/" + h.path.lstrip("/\\")}   # this server only: "//host" would be another one
    if verdict == "ok":
        cookie = pagepass.set_cookie(pagepass.read(), secure=signin.secure(files, h))
        if signedin.device(files.state_dir, h):
            # no cookie for a phone: «Sign out» on the page could not take back one kept for this host
            if not signedin.note(files.state_dir, h, header=cookie.split(";")[0], typed=True):
                return ask(files, h, 503, i18n.tr(h.lang(), "files.not_saved"))
        else:
            head["Set-Cookie"] = cookie
    return h.send(303, b"", "text/plain", head)
