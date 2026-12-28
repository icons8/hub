"""Which hub-connect servers this hub stands on, and which of them its phones and pushes go through (spec d4690251).

The hub's main server is the one in connect.json (`server`, `shard`, `shard_host`): every paired phone knows its name from
the QR, so it never changes while a phone is paired. The main server names its neighbours in the `ready` of the control
connection (`also`); the hub keeps a control connection to each of them too, whatever is chosen — nobody waits for the
phones to move, and a phone whose server does not answer finds the hub on the other one.

connect.json: `place` — the main server's place ("US"); `also` — [{"url", "shard", "s", "place"}]; `use` — the shard the owner
chose (absent: the main one); `temp` — the shard used while the chosen one does not answer (modules/connect/watch.py).
The order goes to the phones in hello (`servers`, the one in use first), a push goes through the one in use.
"""
import re
import threading
import urllib.parse

from modules.connect import keys

ALSO_MOST = 3
SHARD = re.compile(r"[a-z][a-z0-9]{0,15}")
HOST = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+")
PLACE = re.compile(r"[A-Z]{2}")
LOOK = 1.0          # the list is looked at this often: a neighbour named or gone, the channel turned off


def _under(host, base):
    """a neighbour's name: under the main server's own host — an operator's list never leads a hub to another domain"""
    return isinstance(host, str) and len(host) <= 200 and bool(HOST.fullmatch(host)) and host.endswith("." + base)


def _place(p):
    return p if isinstance(p, str) and PLACE.fullmatch(p) else None


def _good(e, base, shard):
    """one named neighbour: https, both names under the main server's, a shard of its own"""
    if not isinstance(e, dict) or not keys.good_url(e.get("url")) or not isinstance(e.get("shard"), str):
        return False
    u = urllib.parse.urlsplit(e["url"])
    return (u.scheme == "https" and _under(u.hostname, base) and _under(e.get("s"), base)
            and bool(SHARD.fullmatch(e["shard"])) and e["shard"] != shard)


def neighbours(also, server, shard):
    """`also` of a server's `ready`, only what this hub may use"""
    base = urllib.parse.urlsplit(server or "").hostname or ""
    out = {}
    for e in also if isinstance(also, list) else []:
        if _good(e, base, shard):
            out.setdefault(e["shard"], {"url": e["url"].rstrip("/"), "shard": e["shard"], "s": e["s"],
                                        "place": _place(e.get("place"))})
    return list(out.values())[:ALSO_MOST]


def every(s):
    """the servers of this hub, the main one first; none before the channel was ever turned on"""
    if not s.get("server") or not s.get("shard"):
        return []
    also = [e for e in s.get("also") or [] if isinstance(e, dict) and e.get("shard") and e.get("url") and e.get("s")]
    return [{"url": s["server"], "shard": s["shard"], "s": s.get("shard_host"), "place": s.get("place")}] + also


def _named(s, shard):
    return next((e for e in every(s) if e["shard"] == shard), None)


def chosen(s):
    """the server the owner chose; the main one with no choice, or once the chosen one is no longer named"""
    return _named(s, s.get("use")) or next(iter(every(s)), None)


def current(s):
    """the server in use now: the temporary one while there is one"""
    return _named(s, s.get("temp")) or chosen(s)


def order(s):
    """the phones' addresses for hello, the server in use first; [] with one server — there is nothing to choose"""
    all_, now = every(s), current(s)
    if len(all_) < 2 or not all(e["s"] for e in all_):
        return []
    return [now["s"]] + [e["s"] for e in all_ if e["shard"] != now["shard"]]


def learned(state_dir, msg):
    """the main server's `ready`: its place and its neighbours into connect.json. A server that names none any more (an
    operator's rollback, an older one) takes the list away, and with it a choice of a server that is gone"""
    with keys.editing(state_dir) as s:       # read under the lock, a failed read raises: nothing is dropped for its sake
        found = {"place": _place(msg.get("place")), "also": neighbours(msg.get("also"), s.get("server"), s.get("shard"))}
        for k, v in found.items():
            if v:
                s[k] = v
            else:
                s.pop(k, None)
        for k in ("use", "temp"):
            if s.get(k) and not _named(s, s[k]):
                del s[k]


def use(state_dir, what):
    """The owner's choice, by the shard or the place. -> the server, or None (no such one). Any choice ends a temporary
    switch and an offer of one"""
    with keys.editing(state_dir) as s:
        hit = [e for e in every(s) if str(what).lower() in (e["shard"], (e["place"] or "").lower())]
        if len(hit) != 1:
            return None
        s["use"] = hit[0]["shard"]
        for k in ("temp", "temp_at", "down"):
            s.pop(k, None)
        return hit[0]


def place_name(e, lang=None):
    """a server's name for a person: "US", "Europe"; an unknown place — its code, none — the shard; no server — so said"""
    from core import i18n
    say = (lambda k: i18n.tr(lang, k)) if lang else i18n.t
    if e is None:
        return say("connect.cli.server_none")
    known = {"US": "connect.place.us", "EU": "connect.place.eu"}.get(e.get("place"))
    return say(known) if known else e.get("place") or e["shard"]


class Neighbours:
    """The control connections of one process's Link to the servers next to the main one: a thread per server named in
    connect.json, stopped when it is named no more."""

    def __init__(self, link):
        self.link, self.held = link, {}      # (url, shard) → link.Held

    def look(self):
        from modules.connect.link import Held
        s = keys.read(self.link.state_dir)
        want = {(e["url"], e["shard"]): e for e in every(s)[1:]} if s.get("enabled") else {}
        for k in [k for k in self.held if k not in want]:
            self.held.pop(k).close()
        for k, e in want.items():
            if k not in self.held:
                self.held[k] = Held(self.link, e["shard"], lambda e=e: self.link.dial_to(e)).start()

    def run(self):
        while not self.link.stop.is_set():
            try:
                self.look()
            except Exception:  # noqa: BLE001 — a file being written, no thread to be had: the next look
                pass
            self.link.stop.wait(LOOK)
        for h in self.held.values():
            h.close()

    def start(self):
        threading.Thread(target=self.run, daemon=True, name=f"connect-also-{self.link.role}").start()
        return self
