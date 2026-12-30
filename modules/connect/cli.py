"""`hub remote connect …` — the phone's way to the hub through a hub-connect server (modules/connect, spec d3121692 §4.4).

  hub remote connect [status]          on or off, the server, the route, on line or not, the devices
  hub remote connect on                turn on: the server's address, its shard, the keys; the page and Files connect
  hub remote connect off               turn off: the connections close, the devices stay
  hub remote connect revoke <device>   a device by its id or name: its connections close within two seconds
  hub remote connect reset             new TLS keys: every device pairs again (the route stays)
  hub remote connect use <server>      the server the phones and the pushes go through: us, eu (the page's "Server")
  hub remote connect server <url> [--pair-again]   the server's address (https), when the hub's build does not name one;
                                       refused while devices are paired (they know only the old one) without the flag
  hub remote connect direct on|off     at home, a paired phone reaches the hub directly, not through the server

Pairing is only on the page (Settings → General → Devices): the QR code carries a one-time code.
"""
import json
import os
import time

from core import i18n
from modules.connect import keys, models, servers


def _status_of(state_dir, role):
    try:
        with open(os.path.join(state_dir, f"connect-status-{role}.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def status(state_dir):
    s = keys.read(state_dir)
    server, source = keys.known_server(state_dir, s)   # no network: `on` asks the pages when it has to
    out = [i18n.t("connect.cli.state_on" if s.get("enabled") else "connect.cli.state_off"),
           i18n.t("connect.cli.server", url=server or i18n.t("connect.cli.server_none"))]
    if s.get("enabled"):
        try:
            out.append(i18n.t("connect.cli.route", route=keys.route(state_dir), shard=s.get("shard") or "?"))
        except OSError:
            pass
        for role in ("page", "files"):
            st = _status_of(state_dir, role)
            since = time.strftime("%Y-%m-%d %H:%M", time.localtime(st["since"])) if st.get("since") else "?"
            out.append(i18n.t("connect.cli.online" if st.get("online") else "connect.cli.offline", role=role,
                              since=since, why=st.get("error") or ""))
        out += server_lines(s, _status_of(state_dir, "page"))
        from modules.connect import web as connectweb
        d = connectweb.direct_status(state_dir, s)
        if d["state"] == "listening":
            out.append(i18n.t("connect.cli.direct_on", addrs=", ".join(d["addrs"]),
                              ports=", ".join(str(p) for p in d["ports"])))
        else:
            out.append(i18n.t({"off": "connect.cli.direct_off", "no_phone": "connect.cli.direct_no_phone"}
                              .get(d["state"], "connect.cli.direct_none")))
    devs = s["devices"]
    out.append(i18n.t("connect.cli.devices", count=len(devs)))
    for dev, d in sorted(devs.items(), key=lambda kv: kv[1].get("paired", 0)):
        out.append(f"  {dev}  {models.label(d, dev)}")
    return 0, "\n".join(out)


def turn_on(state_dir, hello=None):
    """-> (code, text). The server's address (set, the build's, the pages'), its hello (the shard for this hub), keys."""
    from core import cryptolib
    try:
        keys.lib(state_dir)
    except cryptolib.Unavailable:
        cmd = " ".join(cryptolib.install_command(state_dir))
        return 1, i18n.t("connect.cli.no_lib", command=cmd)
    server, _ = keys.server_of(state_dir)
    if not server:
        return 1, i18n.t("connect.cli.no_server")
    s = keys.read(state_dir)
    was = s.get("server")
    shard = (s.get("shard"), s.get("shard_host")) if s.get("shard") else None
    if shard is None:   # the network call outside the lock: the other processes do not wait for it
        try:
            from modules.connect.link import Dial
            code, h = (hello or (lambda u: Dial(u, "").get("/v1/hello")))(server)
        except Exception as e:  # noqa: BLE001 — the network, the server
            return 1, i18n.t("connect.cli.unreachable", url=server, why=f"{type(e).__name__}: {e}"[:200])
        if code != 200 or not isinstance(h, dict) or h.get("v") != 1 or not h.get("shard") or not h.get("s"):
            return 1, i18n.t("connect.cli.unreachable", url=server, why=f"hello {code}")
        shard = (str(h["shard"]), str(h["s"]))
    keys.ensure(state_dir, shard[1])
    with keys.editing(state_dir) as s:
        if s.get("server") != was:     # `hub remote connect server` changed it meanwhile: its server, its shard
            return 1, i18n.t("connect.cli.changed")
        s["shard"], s["shard_host"] = shard
        s["server"] = server
        s["enabled"] = True
    return 0, i18n.t("connect.cli.on", url=server, shard=shard[0])


def turn_off(state_dir):
    with keys.editing(state_dir) as s:
        s["enabled"] = False
        s.pop("pair", None)      # a QR on a screen pairs nothing any more
    return 0, i18n.t("connect.cli.off")


def revoke(state_dir, what):
    s = keys.read(state_dir)
    hit = [d for d, v in s["devices"].items() if what in (d, v.get("name"))]
    if len(hit) != 1:
        return 1, i18n.t("connect.cli.no_device" if not hit else "connect.cli.many_devices", what=what)
    keys.revoke(state_dir, hit[0])
    return 0, i18n.t("connect.cli.revoked", device=hit[0], name=s["devices"][hit[0]].get("name") or "?")


def reset(state_dir):
    s = keys.read(state_dir)
    keys.reset(state_dir, s.get("shard_host"))
    return 0, i18n.t("connect.cli.reset")


def set_direct(state_dir, on):
    """the direct path at home on or off (spec d3212826 §4.6); each process sees connect.json change within a second
    and opens or closes its port, and closing closes the connections that came through it"""
    with keys.editing(state_dir) as s:
        s["direct"] = bool(on)
    return 0, i18n.t("connect.cli.direct_set_on" if on else "connect.cli.direct_set_off")


def server_lines(s, st):
    """the servers of a hub with more than one: the one in use, and whether the hub is on line on each"""
    all_, now = servers.every(s), servers.current(s)
    if len(all_) < 2:
        return []
    on = {s["shard"]: st.get("online"), **{k: v.get("online") for k, v in (st.get("servers") or {}).items()}}
    say = lambda e: i18n.t("connect.cli.server_on" if on.get(e["shard"]) else "connect.cli.server_off",   # noqa: E731
                           server=servers.place_name(e), shard=e["shard"])
    return [i18n.t("connect.cli.in_use_temp" if s.get("temp") else "connect.cli.in_use", server=servers.place_name(now),
                   chosen=servers.place_name(servers.chosen(s)))] + ["  " + say(e) for e in all_]


def set_use(state_dir, what):
    got = servers.use(state_dir, what)
    if got is None:
        have = ", ".join(f"{(e['place'] or e['shard']).lower()} ({servers.place_name(e)})"
                         for e in servers.every(keys.read(state_dir)))
        return 1, i18n.t("connect.cli.no_such_server", what=what, have=have or i18n.t("connect.cli.server_none"))
    return 0, i18n.t("connect.cli.used", server=servers.place_name(got))


def set_server(state_dir, url, again=False):
    if not keys.good_url(url):
        return 2, i18n.t("connect.cli.bad_url", url=url)
    with keys.editing(state_dir) as s:
        if (s.get("server") or "").rstrip("/") != url.rstrip("/"):
            if s["devices"] and s.get("shard") and not again:   # each of them knows only the old server's name
                return 1, i18n.t("connect.cli.server_paired", url=url.rstrip("/"),
                                 devices=", ".join(models.label(d, dev) for dev, d in s["devices"].items()))
            for k in ("shard", "shard_host", "place", "also", "use", "temp", "temp_at", "down"):
                s.pop(k, None)                         # another server gives its own shard at the next `on`
        s["server"] = url.rstrip("/")
    return 0, i18n.t("connect.cli.server_set", url=url.rstrip("/"))


# a command → (how many words follow it, what runs it)
COMMANDS = {
    "on": (0, turn_on), "off": (0, turn_off), "reset": (0, reset), "status": (0, status), "revoke": (1, revoke),
    "use": (1, set_use), "server": (1, set_server)}


def main(argv, state_dir):
    cmd, rest = (argv[0], list(argv[1:])) if argv else ("status", [])
    again = cmd == "server" and "--pair-again" in rest
    if again:
        rest.remove("--pair-again")
    words, run = COMMANDS.get(cmd, (None, None))
    if cmd == "direct" and rest in (["on"], ["off"]):
        code, text = set_direct(state_dir, rest[0] == "on")
    elif run and len(rest) == words:
        code, text = run(state_dir, *rest, **({"again": True} if again else {}))
    else:
        code, text = 2, __doc__.strip()
    print(text)
    return code
