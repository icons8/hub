"""The sign-in of a paired phone (core/pagepass.py), seen by the page and honored by "Files".

Through hub-connect the page and "Files" of a hub are two host names, and the app's proxy keeps a cookie jar per host
(mobile: CookieJar): the cookie the page's form gives never reaches "Files". In a browser on one host name the two ports
share it. So the page notes in connect.json that a device presented a valid sign-in, and "Files" takes that note from the
same device: it is proven by its certificate on both hosts (modules/connect/link.PEER).

The note holds no cookie: the issue time, and an HMAC of it and the device under the password's secret. It ends with the
cookie's term, a new password, «Sign out» on the page, and unpairing (the device's entry goes)."""
import hmac
import time

from core import pagepass
from modules.connect import keys
from modules.connect.link import PEER


def device(state_dir, h):
    """The listed paired device whose connection this request came on, or None."""
    peer = h.client_address[0]
    if not (isinstance(peer, str) and peer.startswith(PEER)):
        return None
    from core import remote
    got = remote.identify(state_dir, h.headers.get("Host"), peer, h.headers)
    return peer[len(PEER):] if got and got.get("provider") == "connect" else None


def _sign(rec, dev, at):
    return hmac.new(bytes.fromhex(rec["cookie"]), f"phone\0{dev}\0{at}".encode(), "sha256").hexdigest()


def _noted(rec, dev, entry):
    """The issue time of the sign-in noted for this device, while it counts; else None."""
    note = entry.get("signed") if isinstance(entry, dict) else None
    at = note.get("at") if isinstance(note, dict) else None
    now = time.time()
    if not isinstance(at, int) or not now - pagepass.MAX_AGE <= at <= now + pagepass.SKEW:
        return None
    return at if hmac.compare_digest(str(note.get("sig")).encode(), _sign(rec, dev, at).encode()) else None


def _news(rec, dev, entry, at, typed):
    """Whether a sign-in of this issue time is to be written. A cookie of before the device's last «Sign out» (a request
    sent before it, the stream's re-check) does not count; the password typed now does."""
    if not isinstance(entry, dict):
        return False
    old = _noted(rec, dev, entry)
    return (old is None or old < at) and (typed or at > (entry.get("signed_out") or 0))


def note(state_dir, h, header=None, typed=False):
    """This request's device is signed in. header — the Cookie header that proves it (by default the request's own);
    typed — the password was given in this very request. A failure to write is logged: the page's request goes on.
    -> False: it was not written, "Files" of this device stay closed."""
    try:
        dev = device(state_dir, h)
        rec = pagepass.read() if dev else None
        if not rec:
            return True
        at = pagepass.issued(h.headers.get("Cookie") if header is None else header, rec)
        if at is None or not _news(rec, dev, keys.read(state_dir)["devices"].get(dev), at, typed):
            return True
        with keys.editing(state_dir) as s:
            entry = s["devices"].get(dev)
            if _news(rec, dev, entry, at, typed):
                entry["signed"] = {"at": at, "sig": _sign(rec, dev, at)}
        return True
    except Exception as e:  # noqa: BLE001 — "Files" stays closed then, the page must not
        print(f"connect: the phone's sign-in was not noted: {e!r}", flush=True)
        return False


def _as_cookie(h):
    """Whether the sign-in's cookie (SameSite=Lax) would go with this request. The note stands for that cookie and opens
    no more: what an HTML report ("Files", /render) loads or frames is cross-site. The app's web view names the site of
    every request; one that names none is the app's own download of a file, and gets only that (/raw answers with
    Cross-Origin-Resource-Policy: a browser gives it to no page of another origin)."""
    site = h.headers.get("Sec-Fetch-Site")
    if site in ("same-origin", "same-site", "none"):
        return True
    if h.command != "GET":
        return False
    if site is None:
        return h.path.partition("?")[0] == "/raw"
    return site == "cross-site" and h.headers.get("Sec-Fetch-Dest") == "document"


def carried(state_dir, h):
    """Whether this request's device is signed in by the note (for "Files"); anything unreadable is a closed door."""
    try:
        dev = device(state_dir, h) if _as_cookie(h) else None
        rec = pagepass.read() if dev else None
        return bool(rec) and _noted(rec, dev, keys.read(state_dir)["devices"].get(dev)) is not None
    except Exception as e:  # noqa: BLE001
        print(f"connect: the phone's sign-in could not be read: {e!r}", flush=True)
        return False


def forget(state_dir, h):
    """«Sign out» from this request's device, of its cookie too. A failure to write raises: the sign-out must not look
    done."""
    dev = device(state_dir, h)
    if not dev:
        return
    issued = pagepass.issued(h.headers.get("Cookie"), pagepass.read()) or 0   # after the clock was set back it is ahead of now
    with keys.editing(state_dir) as s:
        entry = s["devices"].get(dev)
        if entry is not None:
            entry.pop("signed", None)
            entry["signed_out"] = max(int(time.time()), issued)
