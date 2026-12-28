"""The server in use does not answer: the hub says so and offers the other one, and goes back when it is there again
(spec d4690251 §4). Nothing is switched without the owner's press.

Runs in the page process: its Link sees whether the hub's control connections hold, its push module whether pushes go out.
"Does not answer" — no control connection for DOWN_FOR seconds (a restart of the server's machine took up to 104 s) while
another server held all that time, or PUSHES pushes in a row that did not go for the network or the server's own error. A
hub with no other server on line offers nothing and forgets the pushes that failed: it is its own network. One offer per failure, whatever the answer; the next one after the server was
back. Switched — `temp` in connect.json (servers.current), and `temp_at`, its time, until the chosen server has held for
BACK_FOR seconds since.

connect.json: `down` — {"shard", "to", "at"[, "no": true]}: the offer open now (or declined). The page shows it from there
(Settings → Phone, the notice in the hub's feed), Telegram by the notice.
"""
import threading
import time

from modules.connect import keys, servers

LOOK = 5.0
DOWN_FOR = 180
BACK_FOR = 600
PUSHES = 2
NOTICE = "connect-down"

_lock = threading.Lock()
_lost = {}          # state dir → pushes in a row that did not go, by the server in use then: (shard, count)


def pushed(state_dir, shard, ok):
    """a push went (the server took it, or refused it on its merits) or did not (the network, a 5xx)"""
    with _lock:
        was = _lost.get(state_dir)
        _lost[state_dir] = (shard, 0 if ok else (was[1] if was and was[0] == shard else 0) + 1)


def lost(state_dir, shard):
    with _lock:
        was = _lost.get(state_dir)
        return was[1] if was and was[0] == shard else 0


def offer(s):
    """the offer waiting for the owner's answer: (the server that does not answer, the one to use meanwhile), or None"""
    d = s.get("down")
    if not isinstance(d, dict) or d.get("no") or s.get("temp"):
        return None
    now = servers.current(s)
    to = next((e for e in servers.every(s) if e["shard"] == d.get("to")), None)
    return (now, to) if to and now and now["shard"] == d.get("shard") and to is not now else None


def answer(state_dir, yes, now=None):
    """The owner's answer to the offer. -> (the server in use after it, True) or (…, False) when no offer is open"""
    with keys.editing(state_dir) as s:
        got = offer(s)
        if got is None:
            return servers.current(s), False
        if yes:
            s["temp"], s["temp_at"] = got[1]["shard"], int(time.time() if now is None else now)
            del s["down"]
        else:
            s["down"]["no"] = True
        return servers.current(s), True


class Watch:
    def __init__(self, link, clock=time.time, put=None):
        self.link, self.clock = link, clock
        self.put = put or self._put
        self.since = {}          # shard → (on line or not, since when) by this process's own look

    def _put(self, kind, data):
        import os

        from core import spool
        spool.put(os.path.join(self.link.state_dir, "spool"), kind, None, {**data, "channel": "core", "owner": False},
                  src="web")

    def held(self, s, now):
        """{shard: (on line, for how many seconds)} of every server of the hub"""
        st = self.link.state
        on = {e["shard"]: bool((st.get("servers") or {}).get(e["shard"], {}).get("online")) for e in servers.every(s)}
        if s.get("shard") in on:
            on[s["shard"]] = bool(st.get("online"))
        for shard, up in on.items():
            if self.since.get(shard, (None,))[0] != up:
                self.since[shard] = (up, now)
                if up:      # it is there again: the pushes that failed before say nothing of it
                    self.forgive(shard)
        if not any(on.values()):
            self.forgive(s.get("temp") or servers.chosen(s)["shard"])
        self.since = {k: v for k, v in self.since.items() if k in on}
        return {k: (up, now - at) for k, (up, at) in self.since.items()}

    def forgive(self, shard):
        if lost(self.link.state_dir, shard):
            pushed(self.link.state_dir, shard, True)

    def look(self):
        s, now = keys.read(self.link.state_dir), self.clock()
        if not s.get("enabled") or len(servers.every(s)) < 2:
            self.since = {}
            return
        held = self.held(s, now)
        if s.get("temp"):
            return self.back(s, held, now)
        cur = servers.current(s)["shard"]
        fails = lost(self.link.state_dir, cur)
        if held[cur][0] and not fails:
            return self.fine(s)
        to = None if s.get("down") else self.instead(s, cur, held, fails)
        if to is not None:
            self.tell(cur, to, now)

    @staticmethod
    def instead(s, cur, held, fails):
        """the server to offer while `cur` does not answer, or None. The other one must have held as long: a hub back from
        its own outage reaches the two at different moments"""
        up, age = held[cur]
        if fails < PUSHES and (up or age < DOWN_FOR):
            return None
        need = 0 if fails >= PUSHES else DOWN_FOR
        return next((e for e in servers.every(s) if e["shard"] != cur and held[e["shard"]][0]
                     and held[e["shard"]][1] >= need), None)

    def tell(self, cur, to, now):
        from core import i18n
        with keys.editing(self.link.state_dir) as s:
            if s.get("down") or s.get("temp") or servers.current(s)["shard"] != cur:
                return      # the owner chose another one meanwhile
            s["down"] = {"shard": cur, "to": to["shard"], "at": int(now)}
            names = {"server": servers.place_name(servers.current(s)), "to": servers.place_name(to)}
        self.put("owner.notify", {"id": NOTICE, "title": i18n.t("web.connect.down_title", **names),
                                  "text": i18n.t("web.connect.down_text", **names), "urgent": False, "push": False,
                                  "connect": {"kind": "down", "shard": cur, "to": to["shard"]}})

    def fine(self, s):
        """the server in use answers: an offer about it is over, answered or not"""
        if not s.get("down"):
            return
        with keys.editing(self.link.state_dir) as s:
            s.pop("down", None)
        self.put("owner.notify_resolved", {"id": NOTICE})

    def back(self, s, held, now):
        """switched for a while: the chosen server held long enough — the phones and the pushes return to it"""
        from core import i18n
        mine = servers.chosen(s)
        up, age = held[mine["shard"]]
        if not up or min(age, now - s.get("temp_at", 0)) < BACK_FOR:
            return
        with keys.editing(self.link.state_dir) as s:
            s.pop("temp_at", None)
            if not s.pop("temp", None):
                return
            s.pop("down", None)
        pushed(self.link.state_dir, mine["shard"], True)
        self.put("owner.notify_resolved", {"id": NOTICE})
        self.put("owner.notify", {"id": NOTICE + "-back", "title": i18n.t("connect.back_title",
                                                                          server=servers.place_name(mine)),
                                  "text": i18n.t("connect.back_text"), "urgent": False, "push": False})

    def run(self):
        while not self.link.stop.wait(LOOK):
            try:
                self.look()
            except Exception:  # noqa: BLE001 — connect.json held by another process: the next look
                pass

    def start(self):
        threading.Thread(target=self.run, daemon=True, name="connect-down").start()
        return self
