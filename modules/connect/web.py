"""hub-connect on the page (spec d3121692 §3.5, §4.4): Settings → General → Devices, and the app's hello through the channel.

The page's gates come first (this machine, the tailnet owner, Cloudflare Access, a paired phone — and the page's
password; X-Hub on POST): these paths have no gate of their own.

- GET /api/app/hello from a paired phone (`connect:<device>`): the contract of the hub's apps (v 1) — the hub's name,
  version, language, the Files address of the channel, the oldest phone app this code works with. No proof: the phone
  pinned the hub's key and showed its own certificate, the channel itself is the proof.
- GET /api/connect: on or off, the server, on line or not (each process), the devices.
- POST /api/connect/pair: turn on if needed, a one-time code (keys.PAIR_FOR; a new one voids the last) and the QR
  link that carries it.
- POST /api/connect/revoke {device}; POST /api/connect/off; POST /api/connect/install (the cryptography library);
  POST /api/connect/direct {on} — the direct path at home (modules/connect/direct.py, spec d3212826).
- POST /api/connect/use {server}: the server the phones and the pushes go through (modules/connect/servers.py);
  POST /api/connect/switch {yes}: the answer to "the server does not answer, use the other one?" (watch.py). hello's
  `servers` — the servers' addresses for the phones, the one in use first; the status's `servers` and `offer`.
- hello and the status carry the direct port: hello's `direct` (addresses and ports, to a paired phone only), the
  status's `direct` (on, addresses, ports) and each device's `path` now ("direct", "relay") and `me`.
"""
import json
import os
import sys
import time
import urllib.parse

from modules.connect import keys, models, servers, watch
from modules.connect.link import PEER

MOBILE_MIN = None    # the oldest phone app this hub's code works with; None — any app with hello v1
PAIR_PATH = "/pair"            # the pairing QR's path on the hub-connect server (connect/server.py PAIR_PATH)


def from_phone(handler):
    return str(handler.client_address[0]).startswith(PEER)


def app_origins(handler):
    """Where a paired phone's app shows the page that frames "Files": its WebView loads both from the app's own
    proxy on 127.0.0.1 (two ports chosen by the app, spec §3.6), so "Files" answering a phone lets 127.0.0.1 of any port
    frame it. Nobody else gets this: it holds only for a connection that came through the channel."""
    return ["http://127.0.0.1:*"] if from_phone(handler) else []


def release(state_dir):
    """the release this hub runs, kept a minute (hello is asked on every start of the app): the desktop app's hello
    reads it the same way — a hub of a code layer from its manifest (it has no git tags)"""
    from modules.web import apphello
    return apphello.release_now(state_dir)


def hello(web):
    s = keys.read(web.state_dir)
    try:
        cfg = web.config()
    except (OSError, ValueError):
        cfg = {}
    lang = web.hub_lang(cfg)
    mine = web.instance_name()
    from core import i18n
    files = f"https://{keys.route(web.state_dir)}-f.{s['shard_host']}" if s.get("shard_host") else None
    out = {"v": 1, "hub": mine or "main",
           "name": str(cfg.get("title") or "").strip() or mine or i18n.tr(lang, "web.hub.default_title"),
           "version": release(web.state_dir), "lang": lang, "files": files, "local": False,
           "mobile_min": MOBILE_MIN}
    try:   # the app's icon: the questions waiting for an answer now, as the page's tab counts them (modules/web/push.py)
        out["waits"] = web.push.waits()
    except Exception:  # noqa: BLE001 — an optional number: whatever it fails on, hello (the app's handshake) answers without it
        pass
    d = direct(web.state_dir)
    if d:
        out["direct"] = d
    if order := servers.order(s):    # two servers or more: the phone goes by the first, by the next when it does not answer
        out["servers"] = order
    return out


DIRECT_FRESH = 90    # a process rewrites its direct port's status every 30 s (direct.EVERY): older — it is not there


def _status_file(state_dir, role):
    try:
        with open(os.path.join(state_dir, f"connect-status-{role}.json"), encoding="utf-8") as f:
            st = json.load(f)
    except (OSError, ValueError):
        return {}
    return st if isinstance(st, dict) else {}


def _direct_of(st, now):
    d = st.get("direct")
    if not isinstance(d, dict) or not isinstance(st.get("ts"), (int, float)) or now - st["ts"] > DIRECT_FRESH:
        return None
    addrs = [a for a in d.get("addrs") or [] if isinstance(a, str)]
    port = d.get("port")
    return (addrs, port) if addrs and isinstance(port, int) and not isinstance(port, bool) else None


def direct(state_dir, now=None):
    """The direct path at home for hello (spec d3212826 §3.1): {"addrs", "web"[, "files"]} — the page process's
    addresses and port, Files' port when its process listens on the same addresses — or None (off, no listener, the
    status not fresh). Only a paired phone ever gets it: hello answers nobody else."""
    now = time.time() if now is None else now
    page = _direct_of(_status_file(state_dir, "page"), now)
    if not page:
        return None
    out = {"addrs": page[0], "web": page[1]}
    files = _direct_of(_status_file(state_dir, "files"), now)
    if files and set(page[0]) <= set(files[0]):
        out["files"] = files[1]
    return out


def _role(state_dir, role):
    st = _status_file(state_dir, role)
    if not st:
        return {"online": False}
    # a hub with a neighbour's connection only (the main server is down) is on line: its phones reach it there
    also = [x for x in (st.get("servers") or {}).values() if isinstance(x, dict) and x.get("online")]
    if also and not st.get("online"):
        return {"online": True, "since": also[0].get("since"), "error": None}
    return {"online": bool(st.get("online")), "since": st.get("since"), "error": st.get("error")}


def server_status(web, s):
    """the servers for Settings: {"servers": [{"shard", "name", "online"}], "use" — the one chosen, "now" — in use, "offer"
    — {"server", "to"} while the one in use does not answer}; nothing with one server"""
    all_ = servers.every(s)
    if len(all_) < 2:
        return {}
    st = _status_file(web.state_dir, "page")
    also, lang = st.get("servers") or {}, web.hub_lang()
    name = lambda e: servers.place_name(e, lang)     # noqa: E731
    on = lambda e: bool((st if e["shard"] == s["shard"] else also.get(e["shard"]) or {}).get("online"))   # noqa: E731
    offer = watch.offer(s)
    return {"servers": [{"shard": e["shard"], "name": name(e), "online": on(e)} for e in all_],
            "use": servers.chosen(s)["shard"], "now": servers.current(s)["shard"],
            "offer": {"server": name(offer[0]), "to": name(offer[1])} if offer else None}


def _where(link, dev):
    """the shard a device's last connection through a server came by, in this process; None — not known"""
    return getattr(link, "where", {}).get(dev)


def status(web, handler=None):
    s = keys.read(web.state_dir)
    lib = True
    try:
        keys.lib(web.state_dir)
    except Exception:  # noqa: BLE001 — cryptolib.Unavailable
        lib = False
    server = s.get("server")
    if not server and not s.get("enabled"):
        server, _ = keys.known_server(web.state_dir, s)   # no network: the page asks every ten seconds
    link = getattr(web, "connect_link", None)     # the page process's Link: which device is open on which path now
    paths = link.paths() if link is not None else {}
    me = str(handler.client_address[0])[len(PEER):] if handler is not None and from_phone(handler) else None
    devices = [{"id": d, "name": v.get("name") or "", "model": v.get("model") or "", "os": v.get("os") or "",
                "paired": v.get("paired"), "last": v.get("last"), "path": paths.get(d), "at": _where(link, d), "me": d == me, "mac": models.is_mac(v),
                **models.describe(v, d)}   # title, model_name: what the row says (an older page server sends neither)
               for d, v in s["devices"].items()]
    devices.sort(key=lambda d: d.get("paired") or 0)
    # available: anything to show — on, a device, a server known; none of them (most hubs) — no "Devices" section
    return {"available": bool(s.get("enabled") or devices or server),
            "enabled": bool(s.get("enabled")), "server": server, "lib": lib, "devices": devices,
            "page": _role(web.state_dir, "page"), "files": _role(web.state_dir, "files"),
            "direct": direct_status(web.state_dir, s), **server_status(web, s)}


def direct_status(state_dir, s=None):
    """The direct path for Settings and `hub remote connect`: {on, state, addrs, ports}. state: "off" (the switch),
    "no_phone" (on, nothing paired — it listens once a phone is), "listening", "not_listening" (on, a phone paired, no
    fresh listener: no home network address, or the channel is off). The ports are the listening processes' only — a
    port nobody listens on is not one to open in a firewall. `os` — the page's advice differs: the firewalls of
    Windows and macOS allow a program, not a port (Windows' window at the first listen puts a Block rule on the hub's
    Python for a standard account, and a Block outranks any port Allow — L0 probe, spec §15.1), so there it names the
    program — `program` (_program) — and on Linux the ports."""
    import platforms
    s = keys.read(state_dir) if s is None else s
    d = direct(state_dir) or {}
    on = s.get("direct") is True
    state = "off" if not on else "listening" if d else "no_phone" if not models.phones(s["devices"]) else "not_listening"
    return {"on": on, "state": state, "addrs": d.get("addrs") or [],
            "ports": [p for p in (d.get("web"), d.get("files")) if p], "os": platforms.current.APP_OS,
            "program": _program()}


def _program():
    """The program a firewall sees listening in this process (the page's; Files' runs on the same one): a rule binds to
    the file itself, so links are resolved; past a venv's launcher to the base interpreter (on Windows hub-up starts
    the parts with it); a macOS framework build (Homebrew, python.org) runs its Python.app — its bin/python3 is a stub
    that executes that app, and the app is what the firewall allows."""
    if getattr(sys, "_framework", None):
        return os.path.join(sys.base_prefix, "Resources", "Python.app")
    return os.path.realpath(getattr(sys, "_base_executable", None) or sys.executable)


def qr_link(state_dir, code, name):
    """https://<the server's host>/pair#v=1&s=…&r=…&k=…&t=…&n=…: the camera hands it only to the app the server's domain
    names (Universal Links, App Links) — a scheme of its own any app on the phone may claim; the code is after "#", so a
    browser that opens it sends it nowhere (the server's /pair is a page of words)."""
    s = keys.read(state_dir)
    u = urllib.parse.urlsplit(s["server"])
    q = urllib.parse.urlencode({"v": 1, "s": s["shard_host"], "r": keys.route(state_dir), "k": keys.pin(state_dir),
                                "t": code, "n": name}, quote_via=urllib.parse.quote)
    return f"{u.scheme}://{u.netloc}{PAIR_PATH}#{q}"


def register_push(web, handler, body):
    """POST /api/push/register from a paired phone: its APNs or FCM token (`platform`) for pushes through the server,
    bound to the device the connection proved — no other device's token can be put here. -> (status, body)"""
    if not web.push.connect_on():
        return 409, json.dumps({"error": web.t("web.srv.push_off"), "code": "push_off"}, ensure_ascii=False)
    dev = str(handler.client_address[0])[len(PEER):]
    ok = web.push.register(body.get("token"), body.get("env") or "production", body.get("mode"), body.get("caps"),
                           via="connect", platform=body.get("platform"), device=dev)
    if not ok:
        return 400, json.dumps({"error": web.t("web.srv.push_no_token"), "code": "bad_token"}, ensure_ascii=False)
    return 200, json.dumps({"ok": True})


def act_direct(web, body):    # "At home, directly" (spec d3212826 §4.6): the processes open or close their port in ≤30 s
    from modules.connect import cli
    if not isinstance(body.get("on"), bool):
        return 400, {"error": web.t("web.connect.unknown")}
    cli.set_direct(web.state_dir, body["on"])
    return 200, {"status": status(web)}


def act_use(web, body):
    if not isinstance(body.get("server"), str) or servers.use(web.state_dir, body["server"]) is None:
        return 404, {"error": web.t("web.connect.no_server")}
    return 200, {"status": status(web)}


def act_switch(web, body):
    if not isinstance(body.get("yes"), bool):
        return 400, {"error": web.t("web.connect.unknown")}
    now, taken = watch.answer(web.state_dir, body["yes"])
    if not taken:    # answered elsewhere, or the server is back: nothing to switch
        return 409, {"error": web.t("connect.down_over", server=servers.place_name(now, web.hub_lang())), "status": status(web)}
    return 200, {"status": status(web)}


ACTS = {"direct": act_direct, "use": act_use, "switch": act_switch}


def act(web, what, body):
    """-> (status, answer dict)"""
    from modules.connect import cli
    if what in ACTS:
        return ACTS[what](web, body)
    if what == "pair":
        s = keys.read(web.state_dir)
        if not s.get("enabled") or not s.get("shard_host"):   # off, or on with the shard of a server since changed
            code, text = cli.turn_on(web.state_dir)
            if code:
                return 409, {"error": text, "status": status(web)}
        code, until = keys.new_code(web.state_dir)
        from modules.connect.link import hub_name
        # "left": the seconds the code lives — the page times its QR on its own clock, which may be off the hub's
        return 200, {"link": qr_link(web.state_dir, code, hub_name(web.state_dir)), "until": int(until),
                     "left": max(0, round(until - time.time())), "status": status(web)}
    if what == "revoke":
        dev = body.get("device")
        if not isinstance(dev, str) or not keys.revoke(web.state_dir, dev):
            return 404, {"error": web.t("web.connect.no_device")}
        return 200, {"status": status(web)}
    if what == "off":
        cli.turn_off(web.state_dir)
        return 200, {"status": status(web)}
    if what == "install":
        import platforms
        from core import cryptolib
        cmd = cryptolib.install_command(web.state_dir, minimum=cryptolib.BUS_MIN)
        try:
            done = platforms.current.run(cmd, 600, capture_output=True, text=True)
        except (OSError, ValueError) as e:
            return 502, {"error": web.t("web.connect.install_failed", error=type(e).__name__)}
        if done.returncode != 0:
            tail = ((done.stderr or done.stdout or "").strip().splitlines() or [""])[-1][:200]
            return 502, {"error": web.t("web.connect.install_failed", error=tail)}
        return 200, {"status": status(web)}
    return 404, {"error": web.t("web.connect.unknown")}
