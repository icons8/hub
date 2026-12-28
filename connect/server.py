#!/usr/bin/env python3
"""hub-connect: a phone reaches its owner's hub through this server, with no port open on the hub's machine.

The hub keeps an outgoing control connection here (a WebSocket, signed by the hub's Ed25519 key; the key's fingerprint
is the hub's route, so there is no registration and no database). A phone opens TLS to `<route>.<shard>.<domain>`
(Files: `<route>-f.…`); the TLS is the phone's with the hub — this server reads only the name in the ClientHello and
never decrypts. For each phone connection the hub opens one more outgoing stream (TLS to the cluster's entrance, HTTP
CONNECT which the entrance terminates, then the line `HC1 <ticket>`), and the two sockets are joined byte for byte by
connect/splice.py: no frames, no queue, on Linux the bytes never enter this process. While a phone is active the hub
keeps a few streams open ahead (the pool), so a new phone connection does not wait for a round trip to the hub.

What this server sees: which routes are online, the phones' and hubs' addresses, the time and volume of streams. What
it does not: the page, the commands, the answers, the hub's password, the text of pushes (spec d3121692 §2, §7).

Ports: HUB_CONNECT_HTTP (8080: /healthz, /v1/hello, /v1/route/<route>, /<shard>/v1/hub — behind the entrance's HTTPS),
HUB_CONNECT_PHONE (8443: phones' TCP, behind TLS passthrough), HUB_CONNECT_STREAM (8444: hubs' streams, behind CONNECT
terminated by the entrance). Settings: HUB_CONNECT_HOST (0.0.0.0), HUB_CONNECT_DOMAIN (required: the domain the
operator's DNS points here — `<shard>.<domain>` and `*.<shard>.<domain>`),
HUB_CONNECT_SHARD (s1 — this server's shard), HUB_CONNECT_NEW_SHARD (the shard /v1/hello gives new hubs; this one by
default), HUB_CONNECT_SHARDS (JSON {"s2": "http://…:8080"}: the other shards, asked by /v1/route for a route not here),
HUB_CONNECT_BLOCK (routes refused, comma-separated), HUB_CONNECT_FCM or HUB_CONNECT_FCM_FILE (the FCM service account's
JSON: Android pushes, connect/fcm.py; none — POST /<shard>/v1/push answers 503 fcm_off), HUB_CONNECT_APNS or
HUB_CONNECT_APNS_FILE (iPhone pushes, connect/apns.py: the JSON {"key": "<the .p8's PEM>", "key_id", "team_id"[,
"topic" — com.icons8.hub.mobile by default]}; none — 503 apns_off), HUB_CONNECT_TRUST_PROXY=1 (the entrance appends the client's address
to X-Forwarded-For — the last one counts), HUB_CONNECT_RATE (the pod's bytes a second, 200 MB), HUB_CONNECT_PROXY=1 (the entrance
puts a PROXY v2 header before each phone's bytes on 8443: the phone's address for its limits; without it every phone
connection is the entrance's), HUB_CONNECT_LIMITS
(JSON: any of LIMITS by name, e.g. {"routes_addr_day": 2000} for a load stand where every hub has one address),
HUB_CONNECT_PLACE (where this server stands, "US" or "EU": what a hub's Settings call it) and HUB_CONNECT_ALSO (JSON
[{"url": "https://e1.<domain>", "shard": "e1", "s": "e1.<domain>", "place": "EU"}]: the servers next to this one — a hub
whose main server this is keeps a control connection to each and lets its owner choose, spec d4690251),
HUB_CONNECT_IOS_APPS ("<team id>.<bundle id>", comma-separated) and HUB_CONNECT_ANDROID_APPS (JSON {"<package>":
["<its signing certificate's SHA-256, AB:CD:…>"]}): the app the domain hands a hub's pairing QR to (GET /pair — a page
for a browser; /.well-known/apple-app-site-association, /.well-known/assetlinks.json; none set — those two are 404).

  server.py serve      run the server
  server.py check      the image's health check: the data path moves bytes between two sockets
"""
import asyncio
import base64
import collections
import hashlib
import importlib.util
import ipaddress
import signal
import json
import os
import re
import secrets
import socket
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))


def _load_splice():
    spec = importlib.util.spec_from_file_location("connect_splice", os.path.join(HERE, "splice.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


splice = _load_splice()

V = 1
SIGN_TAG = "hub-connect-v1"
ROUTE = re.compile(r"[a-z2-7]{26}")
SHARD = re.compile(r"[a-z][a-z0-9]{0,15}")
ROLES = ("page", "files")
WINDOW = 300                 # a signed request's time: ± five minutes
NONCE_KEEP = 600
HEAD_MAX = 16384             # an HTTP request's line and headers
BODY_MAX = 65536
READ_FOR = 10                # seconds to read one HTTP request
HELLO_FOR = 5                # seconds for a phone's ClientHello or a hub stream's HC1 line
HELLO_MAX = 16384            # the ClientHello is looked at within this many bytes
TICKET_FOR = 10              # a ticket for a waiting phone must be shown within this
POOL = 4                     # streams kept ahead for a route's role while a phone is active
POOL_FOR = 60                # a pooled stream lives this long (the entrance closes an idle connection at 75 s)
POOL_ACTIVE = 300            # a phone's last connection keeps the pool this long
CONTROL_IDLE = 80            # a control connection with no frame this long is dead (the hub pings every 25 s)
LIMITS = {
    "control_addr": 200,     # control connections from one address (an office behind one NAT: a hundred hubs)
    "routes_addr_day": 20,   # new routes from one address a day
    "streams_pod": 4000,     # phone streams in this pod at once
    "pending_pod": 500,      # connections that have not yet shown a ClientHello or a HC1 line
    "pending_addr": 20,      # of them from one phone address (known only with HUB_CONNECT_PROXY=1)
    "streams_route": 32,     # one route's phone streams at once
    "streams_route_minute": 120,
    "bytes_route_day": 20 * 2 ** 30,
    "loose_addr_minute": 30,  # unsigned or failed requests from one address
    "pushes_route_hour": 300,
    "pushes_token_hour": 60,
}
SEALED_B64_MAX = 2732        # the sealed block of a push, base64url (2048 bytes)
TOKEN_MAX = 4096
FRAGMENTS = 64               # frames of one WebSocket message (the hub sends none in parts)
PROXY_SIG = b"\r\n\r\n\x00\r\nQUIT\n"   # PROXY protocol v2
RATE = 200 * 10 ** 6
REFUSALS_SAID = 30           # lines a minute about refused connections on stdout; the rest go in one line later

# The hub's pairing QR is https://<this server's host>/pair#<the link> (modules/connect/web.py): the phone's camera
# hands it only to the app the domain names (iOS Universal Links, Android App Links, from the two files below), and the
# part after "#" never reaches this server. Opened in a browser instead, it is this page: words, no script, no
# analytics, no hand-over to another scheme — the code stays in the browser's address bar and goes nowhere.
PAIR_PATH = "/pair"
PAIR_PAGE = b"""<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Pair a phone with a hub</title>
<style>
body { font: 17px/1.5 system-ui, -apple-system, sans-serif; margin: 0 auto; max-width: 34em; padding: 24px; }
@media (prefers-color-scheme: dark) { body { background: #121214; color: #eeeef0; } }
</style>
<h1>Open this code in the Hub app</h1>
<p>The code pairs a phone with a hub. It opened in the browser, so the Hub app did not get it.</p>
<ol>
<li>Open the Hub app on this phone.</li>
<li>Tap Scan and point it at the code on the hub's page.</li>
</ol>
<p>No Hub app on this phone yet: install it, then make a new code on the hub's page. A code works for a few
minutes and only once.</p>
"""
PAIR_HEADERS = (b"Cache-Control: no-store\r\nReferrer-Policy: no-referrer\r\nX-Content-Type-Options: nosniff\r\n"
                b"Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; "
                b"form-action 'none'; frame-ancestors 'none'\r\n")
IOS_APP = re.compile(r"[A-Z0-9]{10}\.[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+")          # <team id>.<bundle id>
ANDROID_APP = re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+")     # the package
CERT_SHA256 = re.compile(r"[0-9A-F]{2}(:[0-9A-F]{2}){31}")                        # its signing certificate's SHA-256


def app_files(ios=(), android=None):
    """The two files that tie the pairing link to the app: {path: bytes}. ios — "<team id>.<bundle id>" each;
    android — {package: [the SHA-256 of a signing certificate, "AB:CD:…"]}. A name of the wrong form is a refusal to
    start, not a file that ties the domain to nobody."""
    ios, android = list(ios or ()), dict(android or {})
    for a in ios:
        if not IOS_APP.fullmatch(a):
            raise ValueError(f"not <team id>.<bundle id>: {a!r}")
    for pkg, certs in android.items():
        if not ANDROID_APP.fullmatch(pkg) or not certs or not all(CERT_SHA256.fullmatch(c or "") for c in certs):
            raise ValueError(f"not a package with its certificates' SHA-256: {pkg!r}")
    out = {}
    if ios:
        out["/.well-known/apple-app-site-association"] = json.dumps({"applinks": {"details": [
            {"appIDs": ios, "components": [{"/": PAIR_PATH, "comment": "a hub's pairing QR"}]}]}}).encode()
    if android:
        out["/.well-known/assetlinks.json"] = json.dumps([
            {"relation": ["delegate_permission/common.handle_all_urls"],
             "target": {"namespace": "android_app", "package_name": pkg, "sha256_cert_fingerprints": certs}}
            for pkg, certs in android.items()]).encode()
    return out


def now():
    return time.time()


def route_of(pub):
    """A hub's route: the first 26 letters of base32(SHA-256(the Ed25519 public key)) — spec §3.1."""
    return base64.b32encode(hashlib.sha256(pub).digest()).decode().lower()[:26]


def b64d(s):
    s = s.strip()
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def signed_text(method, target, ts, nonce, body):
    return f"{SIGN_TAG} {method} {target} {ts} {nonce} {hashlib.sha256(body).hexdigest()}".encode()


def verify_ed25519(pub, sig, msg):
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(sig, msg)
        return True
    except (InvalidSignature, ValueError):
        return False


# --- the name in a ClientHello --------------------------------------------------------------------------------------
class NeedMore(Exception):
    pass


def client_hello_name(data):
    """The server name (SNI) of a TLS ClientHello at the start of `data`: str, None (a ClientHello without one) or
    NeedMore (not all of it yet). Anything that is not a ClientHello raises ValueError."""
    if len(data) < 5:
        raise NeedMore
    if data[0] != 22 or data[1] != 3:
        raise ValueError("not a TLS handshake")
    rec = int.from_bytes(data[3:5], "big")
    if rec > HELLO_MAX:
        raise ValueError("record too long")
    # the ClientHello may span records; the name is near its start, so the first record is enough for real clients —
    # but collect the handshake's bytes across records to be exact
    hs = bytearray()
    pos = 0
    while True:
        if len(data) < pos + 5:
            raise NeedMore
        if data[pos] != 22:
            raise ValueError("not a handshake record")
        ln = int.from_bytes(data[pos + 3:pos + 5], "big")
        if len(data) < pos + 5 + ln:
            raise NeedMore
        hs += data[pos + 5:pos + 5 + ln]
        pos += 5 + ln
        if len(hs) >= 4:
            want = 4 + int.from_bytes(hs[1:4], "big")
            if hs[0] != 1:
                raise ValueError("not a ClientHello")
            if want > HELLO_MAX:
                raise ValueError("ClientHello too long")
            if len(hs) >= want:
                break
        if pos >= HELLO_MAX:
            raise ValueError("ClientHello too long")
    b = bytes(hs[4:4 + int.from_bytes(hs[1:4], "big")])
    i = 2 + 32
    i += 1 + b[i]                                         # session id
    i += 2 + int.from_bytes(b[i:i + 2], "big")            # cipher suites
    i += 1 + b[i]                                         # compression methods
    if i + 2 > len(b):
        return None
    end = i + 2 + int.from_bytes(b[i:i + 2], "big")
    i += 2
    while i + 4 <= end:
        typ = int.from_bytes(b[i:i + 2], "big")
        ln = int.from_bytes(b[i + 2:i + 4], "big")
        ext = b[i + 4:i + 4 + ln]
        i += 4 + ln
        if typ == 0 and len(ext) >= 5 and ext[2] == 0:   # server_name: list length, type host_name, length, name
            n = int.from_bytes(ext[3:5], "big")
            return ext[5:5 + n].decode("ascii", "strict").lower().rstrip(".")
    return None


# --- counters in memory ---------------------------------------------------------------------------------------------
class Window:
    """How many events a key had in the last `span` seconds (a bounded deque per key)."""

    def __init__(self, span, cap):
        self.span, self.cap = span, cap
        self.seen = collections.defaultdict(collections.deque)

    def can(self, key, t):
        q = self.seen[key]
        while q and q[0] <= t - self.span:
            q.popleft()
        return len(q) < self.cap

    def hit(self, key, t):
        if not self.can(key, t):
            return False
        self.seen[key].append(t)
        return True

    def prune(self, t):
        for k in [k for k, q in self.seen.items() if not q or q[-1] <= t - self.span]:
            del self.seen[k]


# --- the WebSocket server side (control only: small JSON frames) ----------------------------------------------------
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


async def ws_read(reader):
    """One message: (opcode, payload); masked frames from the client, continuation joined, at most 64 KB."""
    parts, op, total = [], None, 0
    while True:
        h = await reader.readexactly(2)
        fin, opcode, masked, ln = h[0] & 0x80, h[0] & 0x0F, h[1] & 0x80, h[1] & 0x7F
        if ln == 126:
            ln = int.from_bytes(await reader.readexactly(2), "big")
        elif ln == 127:
            ln = int.from_bytes(await reader.readexactly(8), "big")
        if ln > BODY_MAX or not masked:
            raise ValueError("frame")
        key = await reader.readexactly(4)
        data = bytes(await reader.readexactly(ln))
        if ln:
            data = (int.from_bytes(data, "big") ^ int.from_bytes((key * (ln // 4 + 1))[:ln], "big")).to_bytes(ln, "big")
        if opcode >= 8:                                   # control frames come between fragments
            return opcode, data
        op = opcode if op is None else op
        parts.append(data)
        total += len(data)
        if total > BODY_MAX or len(parts) > FRAGMENTS:   # the whole message, not only each frame; empty ones too
            raise ValueError("message")
        if fin:
            return op, b"".join(parts)


def ws_frame(opcode, data=b""):
    ln = len(data)
    head = bytes([0x80 | opcode])
    if ln < 126:
        head += bytes([ln])
    elif ln < 65536:
        head += bytes([126]) + ln.to_bytes(2, "big")
    else:
        head += bytes([127]) + ln.to_bytes(8, "big")
    return head + data


# --- routes ---------------------------------------------------------------------------------------------------------
class Control:
    def __init__(self, server, route, role, writer):
        self.server, self.route, self.role, self.writer = server, route, role, writer
        self.closed = False

    def send(self, msg):
        if self.closed:
            return
        try:
            self.writer.write(ws_frame(1, json.dumps(msg, separators=(",", ":")).encode()))
        except (ConnectionError, RuntimeError):
            self.closed = True

    def bye(self, why):
        self.send({"t": "bye", "why": why})
        self.close()

    def close(self):
        if not self.closed:
            self.closed = True
            try:
                self.writer.write(ws_frame(8, (1000).to_bytes(2, "big")))
                self.writer.close()
            except (ConnectionError, RuntimeError):
                pass


class Route:
    def __init__(self, name):
        self.name = name
        self.controls = {}                       # role → Control
        self.pool = {r: [] for r in ROLES}      # role → [(socket, expiry handle)]
        self.asked = {r: set() for r in ROLES}  # pool tickets given and not yet shown (their ids)
        self.active_until = 0.0
        self.splices = set()


class Ticket:
    __slots__ = ("route", "role", "purpose", "until", "waiter")

    def __init__(self, route, role, purpose, until, waiter=None):
        self.route, self.role, self.purpose, self.until, self.waiter = route, role, purpose, until, waiter


class Server:
    def __init__(self, domain, shard="s1", new_shard=None, shards=None, block=(),
                 trust_proxy=False, rate=RATE, clock=now, limits=None, use_splice=None, proxy=False, apps=None, near=None):
        self.domain, self.shard = domain.lower(), shard
        self.apps = dict(apps or {})              # app_files(): the pairing link's ties to the app
        self.new_shard = new_shard or shard
        self.near = dict(near or {})              # near_of(): this server's place and its neighbours, said in `ready`
        self.shards = dict(shards or {})
        self.block = set(block)
        self.trust_proxy = trust_proxy
        self.proxy = proxy                        # phones come with a PROXY v2 header from the entrance (8443)
        self.pending_addr = collections.Counter()
        self.clock = clock
        self.limits = dict(LIMITS, **(limits or {}))
        self.bucket = splice.Bucket(rate, max(rate // 4, 1 << 20))
        self.use_splice = use_splice
        self.routes = {}
        self.tickets = {}
        self.nonces = {}
        self.gone = {}                            # route → when the server saw its page control leave
        self.pending = 0
        self.streams = 0
        self.loose = Window(60, self.limits["loose_addr_minute"])
        self.minute = Window(60, self.limits["streams_route_minute"])
        self.addr_routes = collections.defaultdict(set)   # (address, day) → routes first seen from it
        self.addr_controls = collections.Counter()
        self.moved = 0
        self.day_bytes = {}                       # (route, day) → bytes
        self.senders = {}                         # platform → a sender: (envelope) -> (status, code) in a thread
        self.push_route = Window(3600, self.limits["pushes_route_hour"])
        self.push_token = Window(3600, self.limits["pushes_token_hour"])
        self.refused = collections.Counter()      # (port, why) → refusals since the start, for /healthz
        self.unsaid = collections.Counter()       # refusals over the line budget, said by the janitor in one line
        self.said = Window(60, REFUSALS_SAID)
        self.out = print

    # --- helpers --------------------------------------------------------------------------------------------------
    def refuse(self, sock, port, why, name=None):
        """Close a connection the pod does not take, with a line on stdout: the port, the reason and the name the
        connection asked for (a phone's SNI with only the characters of a host name kept, a route cut to 8 characters)
        — never an address. At most REFUSALS_SAID lines a minute; the rest are counted and said in one line later."""
        sock.close()
        self.refused[f"{port}/{why}"] += 1
        if not self.said.hit("lines", self.clock()):
            self.unsaid[f"{port}/{why}"] += 1
            return
        shown = re.sub(r"[^a-z0-9.-]", "?", (name or "").lower()[:80])
        self.out(f"refused {port} {why}" + (f" {shown}" if shown else ""), flush=True)

    def say_unsaid(self):
        if self.unsaid:
            self.out("refused, not shown: " + ", ".join(f"{k}={n}" for k, n in sorted(self.unsaid.items())),
                     flush=True)
            self.unsaid.clear()

    def suffix(self):
        return f".{self.shard}.{self.domain}"

    def host_route(self, host):
        """(route, role) of a phone's name, or None"""
        host = (host or "").lower()
        if not host.endswith(self.suffix()):
            return None
        label = host[:-len(self.suffix())]
        role = "page"
        if label.endswith("-f"):
            label, role = label[:-2], "files"
        return (label, role) if ROUTE.fullmatch(label) else None

    def route(self, name):
        r = self.routes.get(name)
        if r is None:
            r = self.routes[name] = Route(name)
        return r

    def stats(self):
        online = sum(1 for r in self.routes.values() if r.controls)
        return {"routes": online, "controls": sum(len(r.controls) for r in self.routes.values()),
                "streams": self.streams, "pending": self.pending, "pooled": sum(len(p) for r in self.routes.values()
                                                                                  for p in r.pool.values()),
                "bytes": self.moved, "refused": dict(self.refused)}

    # --- HTTP on 8080 ---------------------------------------------------------------------------------------------
    async def http(self, reader, writer):
        peer = writer.get_extra_info("peername")
        addr = peer[0] if peer else "?"
        try:
            head = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), READ_FOR)
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ConnectionError):
            writer.close()
            return
        try:
            lines = head.decode("latin-1").split("\r\n")
            method, target, _ = lines[0].split(" ", 2)
            headers = {}
            for ln in lines[1:]:
                if ":" in ln:
                    k, v = ln.split(":", 1)
                    headers[k.strip().lower()] = v.strip()
        except ValueError:
            return self.reply(writer, 400, {"code": "bad_request"})
        if self.trust_proxy and headers.get("x-forwarded-for"):
            addr = headers["x-forwarded-for"].split(",")[-1].strip()
        body = b""
        length = headers.get("content-length") or "0"
        if not (length.isascii() and length.isdigit() and len(length) < 10):
            return self.reply(writer, 400, {"code": "bad_request"})
        n = int(length)
        if n > BODY_MAX:
            return self.reply(writer, 413, {"code": "body"})
        if n:
            try:
                body = await asyncio.wait_for(reader.readexactly(n), READ_FOR)
            except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError):
                writer.close()
                return
        url = urllib.parse.urlsplit(target)
        path = url.path
        if method == "GET" and path == "/healthz":
            return self.reply(writer, 200, {"ok": True, **self.stats()})
        if method == "GET" and path == PAIR_PATH:
            return self.reply_raw(writer, 200, PAIR_PAGE, b"text/html; charset=utf-8", PAIR_HEADERS)
        if method == "GET" and path in self.apps:   # Apple's and Google's checkers fetch it: JSON, no redirect
            return self.reply_raw(writer, 200, self.apps[path], b"application/json")
        if method == "GET" and path in ("/v1/hello", f"/{self.shard}/v1/hello"):
            return self.reply(writer, 200, self.hello())
        m = re.fullmatch(r"(?:/" + re.escape(self.shard) + r")?/v1/route/([a-z2-7]{26})", path)
        if method == "GET" and m:
            return self.reply(writer, 200, await self.route_status(m.group(1), ask_others="local" not in url.query))
        if method == "GET" and path == f"/{self.shard}/v1/hub":
            return await self.control(reader, writer, method, target, headers, body, url, addr)
        if method == "POST" and path == f"/{self.shard}/v1/push":
            status, answer = await self.push(target, headers, body, addr)
            return self.reply(writer, status, answer)
        if not self.loose.hit(addr, self.clock()):
            return self.reply(writer, 429, {"code": "rate"})
        return self.reply(writer, 404, {"code": "not_found"})

    def reply(self, writer, status, obj, extra=b""):
        data = json.dumps(obj, separators=(",", ":")).encode()
        reason = {200: "OK", 400: "Bad Request", 401: "Unauthorized", 403: "Forbidden", 404: "Not Found",
                  413: "Payload Too Large", 429: "Too Many Requests"}.get(status, "Error")
        try:
            writer.write(b"HTTP/1.1 %d %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                         b"Connection: close\r\n%s\r\n" % (status, reason.encode(), len(data), extra) + data)
            writer.close()
        except (ConnectionError, RuntimeError):
            pass

    def reply_raw(self, writer, status, data, ctype, extra=b""):
        try:
            writer.write(b"HTTP/1.1 %d OK\r\nContent-Type: %s\r\nContent-Length: %d\r\nConnection: close\r\n%s\r\n"
                         % (status, ctype, len(data), extra) + data)
            writer.close()
        except (ConnectionError, RuntimeError):
            pass

    def hello(self):
        return {"v": V, "shard": self.new_shard, "s": f"{self.new_shard}.{self.domain}",
                "limits": {k: self.limits[k] for k in ("streams_route", "streams_route_minute", "bytes_route_day")}}

    async def route_status(self, name, ask_others=True):
        r = self.routes.get(name)
        if r is not None and "page" in r.controls:
            return {"online": True}
        if name in self.gone:
            return {"online": False, "since": int(self.gone[name])}
        if ask_others and self.shards:
            answers = await asyncio.gather(*(self._ask(url, name) for s, url in self.shards.items()
                                             if s != self.shard), return_exceptions=True)
            good = [a for a in answers if isinstance(a, dict)]
            for a in good:
                if a.get("online"):
                    return {"online": True}
            for a in good:
                if a.get("since"):
                    return {"online": False, "since": a["since"]}
        return {"online": False}

    async def _ask(self, base, name):
        u = urllib.parse.urlsplit(base)
        r, w = await asyncio.wait_for(asyncio.open_connection(u.hostname, u.port or 80), 1)
        try:
            w.write(f"GET /v1/route/{name}?local=1 HTTP/1.1\r\nHost: {u.hostname}\r\nConnection: close\r\n\r\n".encode())
            data = await asyncio.wait_for(r.read(BODY_MAX), 1)
        finally:
            w.close()
        return json.loads(data.split(b"\r\n\r\n", 1)[1])

    # --- pushes -----------------------------------------------------------------------------------------------------
    async def push(self, target, headers, body, addr):
        """POST /<shard>/v1/push from a hub: one push to one phone, its text sealed for the phone (the server cannot
        read it). The envelope: {token, platform: fcm|apns, env, kind: alert|clear, collapse, expires, h}. -> (status,
        answer); {"code": "unregistered"} tells the hub to drop the token."""
        route, why = self.check_signature("POST", target, headers, body)
        if route is None:
            self.loose.hit(addr, self.clock())
            return 401, {"code": why}
        if route in self.block:
            return 403, {"code": "blocked"}
        try:
            e = json.loads(body)
            ok = (isinstance(e, dict) and isinstance(e.get("token"), str) and 0 < len(e["token"]) <= TOKEN_MAX
                  and e["token"].isprintable() and e.get("platform") in ("fcm", "apns")
                  and e.get("kind") in ("alert", "clear") and isinstance(e.get("h"), str)
                  and 0 < len(e["h"]) <= SEALED_B64_MAX and re.fullmatch(r"[A-Za-z0-9_-]+", e["h"])
                  and (e.get("collapse") is None or isinstance(e["collapse"], str) and len(e["collapse"]) <= 64)
                  and isinstance(e.get("expires", 0), int))
        except ValueError:
            ok = False
        if not ok:
            return 400, {"code": "bad_request"}
        t = self.clock()
        tok = hashlib.sha256(e["token"].encode()).digest()
        if not self.push_route.can(route, t) or not self.push_token.can(tok, t):
            return 429, {"code": "rate"}      # a refused push counts against neither
        self.push_route.hit(route, t)
        self.push_token.hit(tok, t)
        sender = self.senders.get(e["platform"])
        if sender is None:
            return 503, {"code": f"{e['platform']}_off"}
        loop = asyncio.get_running_loop()
        status, code, *reason = await loop.run_in_executor(None, sender, e)   # APNs adds Apple's reason
        return status, ({"code": code, **({"reason": reason[0]} if reason and reason[0] else {})} if code
                        else {"ok": True})

    # --- a hub's control connection -------------------------------------------------------------------------------
    def check_signature(self, method, target, headers, body):
        """(route, pub) of a correctly signed request, or (None, code)"""
        try:
            pub = b64d(headers["x-hub-key"])
            ts = int(headers["x-hub-time"])
            nonce = headers["x-hub-nonce"]
            sig = b64d(headers["x-hub-sig"])
        except (KeyError, ValueError):
            return None, "unsigned"
        t = self.clock()
        if len(pub) != 32 or not 16 <= len(nonce) <= 64:
            return None, "unsigned"
        if abs(t - ts) > WINDOW:
            return None, "clock"
        for k in [k for k, until in self.nonces.items() if until < t]:
            del self.nonces[k]
        if nonce in self.nonces:
            return None, "replay"
        if not verify_ed25519(pub, sig, signed_text(method, target, ts, nonce, body)):
            return None, "bad_signature"
        self.nonces[nonce] = ts + NONCE_KEEP
        return route_of(pub), pub

    async def control(self, reader, writer, method, target, headers, body, url, addr):
        route, why = self.check_signature(method, target, headers, body)
        if route is None:
            self.loose.hit(addr, self.clock())
            return self.reply(writer, 401, {"code": why})
        role = urllib.parse.parse_qs(url.query).get("role", [""])[0]
        if role not in ROLES or headers.get("upgrade", "").lower() != "websocket" or not headers.get("sec-websocket-key"):
            return self.reply(writer, 400, {"code": "bad_request"})
        if route in self.block:
            return self.reply(writer, 403, {"code": "blocked"})
        if self.addr_controls[addr] >= self.limits["control_addr"]:
            return self.reply(writer, 429, {"code": "addr"})
        day = time.strftime("%Y%m%d", time.gmtime(self.clock()))
        known = route in self.routes and self.routes[route].controls
        seen = self.addr_routes[(addr, day)]
        if not known and route not in seen:
            if len(seen) >= self.limits["routes_addr_day"]:
                return self.reply(writer, 429, {"code": "routes"})
            seen.add(route)
        accept = base64.b64encode(hashlib.sha1((headers["sec-websocket-key"] + WS_GUID).encode()).digest())
        writer.write(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                     b"Sec-WebSocket-Accept: " + accept + b"\r\n\r\n")
        r = self.route(route)
        old = r.controls.get(role)
        ctl = Control(self, route, role, writer)
        r.controls[role] = ctl
        if role == "page":
            self.gone.pop(route, None)
        if old is not None:
            old.bye("replaced")
        self.addr_controls[addr] += 1
        ctl.send({"t": "ready", "v": V, "route": route, "role": role, "shard": self.shard, **self.near})
        try:
            while True:
                op, data = await asyncio.wait_for(ws_read(reader), CONTROL_IDLE)
                if op == 8:
                    break
                if op == 9:
                    writer.write(ws_frame(10, data))
        except (asyncio.IncompleteReadError, asyncio.TimeoutError, ConnectionError, ValueError):
            pass
        finally:
            self.addr_controls[addr] -= 1
            if self.addr_controls[addr] <= 0:
                del self.addr_controls[addr]
            if r.controls.get(role) is ctl:
                del r.controls[role]
                self.drop_role(r, role)
                if role == "page":
                    self.gone[route] = self.clock()
                if not r.controls and not r.splices:
                    self.routes.pop(route, None)
            ctl.close()

    def drop_role(self, r, role):
        for sock, timer in r.pool[role]:
            timer.cancel()
            sock.close()
        r.pool[role] = []
        r.asked[role] = set()

    # --- tickets and the pool -------------------------------------------------------------------------------------
    def give_tickets(self, r, role, purpose, n, waiter=None):
        ctl = r.controls.get(role)
        if ctl is None or n <= 0:
            return []
        out = []
        for _ in range(n):
            t = secrets.token_urlsafe(16)
            self.tickets[t] = Ticket(r.name, role, purpose, self.clock() + (TICKET_FOR if purpose == "phone"
                                                                             else POOL_FOR), waiter)
            out.append(t)
        if purpose == "pool":
            r.asked[role].update(out)
        ctl.send({"t": "open", "tickets": out})
        return out

    def top_up(self, r, role):
        if self.clock() < r.active_until:
            # a ticket the hub never showed (its dial failed) or showed too late is gone from self.tickets: it no
            # longer counts, so the pool refills instead of waiting for it for ever
            now = self.clock()
            r.asked[role] = {t for t in r.asked[role] if t in self.tickets and self.tickets[t].until >= now}
            self.give_tickets(r, role, "pool", POOL - len(r.pool[role]) - len(r.asked[role]))

    def take_pooled(self, r, role):
        while r.pool[role]:
            sock, timer = r.pool[role].pop(0)
            timer.cancel()
            try:
                alive = sock.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT) != b""
            except BlockingIOError:
                alive = True
            except OSError:
                alive = False
            if alive:
                return sock
            sock.close()
        return None

    def expire_pooled(self, r, role, sock):
        r.pool[role] = [(s, t) for s, t in r.pool[role] if s is not sock]
        sock.close()
        self.top_up(r, role)

    # --- a hub's stream on 8444 -----------------------------------------------------------------------------------
    async def on_stream(self, sock):
        loop = asyncio.get_running_loop()
        self.pending += 1
        try:
            if self.pending > self.limits["pending_pod"]:
                return self.refuse(sock, "stream", "busy")
            line = await self.peek(sock, lambda d: b"\n" in d or len(d) > 64, 64)
        finally:
            self.pending -= 1
        if not line or b"\n" not in line:
            return self.refuse(sock, "stream", "no_line")
        line = line[:line.index(b"\n") + 1]
        m = re.fullmatch(rb"HC1 ([A-Za-z0-9_-]{16,64})\r?\n", line)
        t = self.tickets.pop(m.group(1).decode(), None) if m else None
        if t is None or t.until < self.clock():
            return self.refuse(sock, "stream", "bad_ticket" if m else "bad_line")
        sock.recv(len(line))                              # exactly the line: the phone's TLS follows it
        try:
            sock.send(b"\x01")                            # the entrance answers the hub's CONNECT on this byte
        except OSError:
            sock.close()
            return
        r = self.routes.get(t.route)
        if r is None or t.role not in r.controls:
            return self.refuse(sock, "stream", "offline", t.route[:8])
        if t.purpose == "phone":
            if t.waiter is not None and not t.waiter.done():
                t.waiter.set_result(sock)
            else:
                self.refuse(sock, "stream", "late", t.route[:8])
            return
        r.asked[t.role].discard(m.group(1).decode())
        timer = loop.call_later(POOL_FOR, self.expire_pooled, r, t.role, sock)
        r.pool[t.role].append((sock, timer))

    async def peek(self, sock, enough, most, timeout=HELLO_FOR):
        """the first bytes of `sock` without taking them, until enough(data) or `most` bytes or the timeout"""
        loop = asyncio.get_running_loop()
        sock.setblocking(False)
        until = loop.time() + timeout
        data = b""
        while True:
            try:
                data = sock.recv(most, socket.MSG_PEEK)
            except BlockingIOError:
                pass
            except OSError:
                return b""
            else:
                if data == b"" or enough(data) or len(data) >= most:
                    return data
            left = until - loop.time()
            if left <= 0:
                return data
            if data:
                # a part is here and the socket stays readable while it is unread: wait a moment for the rest
                await asyncio.sleep(min(0.02, left))
                continue
            fut = loop.create_future()
            loop.add_reader(sock.fileno(), lambda: fut.done() or fut.set_result(None))
            try:
                await asyncio.wait_for(fut, left)
            except asyncio.TimeoutError:
                return data
            finally:
                loop.remove_reader(sock.fileno())

    # --- a phone on 8443 ------------------------------------------------------------------------------------------
    async def proxy_header(self, sock):
        """The PROXY protocol v2 header the entrance puts before a phone's bytes (HUB_CONNECT_PROXY=1): the phone's
        address, or None — no header, a broken one, or a LOCAL one. The header is taken off the socket; what follows is
        the phone's ClientHello, untouched."""
        head = await self.peek(sock, lambda d: len(d) >= 16, 16)
        if len(head) < 16 or head[:12] != PROXY_SIG or head[12] >> 4 != 2:
            return None
        total = 16 + int.from_bytes(head[14:16], "big")
        if total > 536:
            return None
        data = await self.peek(sock, lambda d: len(d) >= total, total)
        if len(data) < total:
            return None
        sock.recv(total)                                   # exactly the header
        if head[12] & 0x0F != 1:
            return None                                    # LOCAL: the entrance's own health check
        fam = head[13] >> 4
        try:
            if fam == 1 and total >= 16 + 12:
                return str(ipaddress.ip_address(data[16:20]))
            if fam == 2 and total >= 16 + 36:
                return str(ipaddress.ip_address(data[16:32]))
        except ValueError:
            return None
        return None

    async def on_phone(self, sock):
        loop = asyncio.get_running_loop()
        self.pending += 1
        addr = None
        try:
            if self.pending > self.limits["pending_pod"]:
                return self.refuse(sock, "phone", "busy")
            if self.proxy:
                addr = await self.proxy_header(sock)
                if addr is None:
                    return self.refuse(sock, "phone", "no_proxy")
                if self.pending_addr[addr] >= self.limits["pending_addr"]:
                    addr = None                            # not counted in: nothing to take back in `finally`
                    return self.refuse(sock, "phone", "addr_pending")
                self.pending_addr[addr] += 1

            def whole(d):
                try:
                    client_hello_name(d)
                    return True
                except NeedMore:
                    return False
                except (ValueError, IndexError, UnicodeError):
                    return True
            data = await self.peek(sock, whole, HELLO_MAX)
        finally:
            self.pending -= 1
            if addr is not None:
                self.pending_addr[addr] -= 1
                if self.pending_addr[addr] <= 0:
                    del self.pending_addr[addr]
        try:
            name = client_hello_name(data)
        except (NeedMore, ValueError, IndexError, UnicodeError):
            name = None
        hit = self.host_route(name)
        if hit is None:
            return self.refuse(sock, "phone", "no_name" if name is None else "bad_name", name)
        r = self.routes.get(hit[0])
        if r is None or hit[1] not in r.controls:
            return self.refuse(sock, "phone", "offline", hit[0][:8])
        if r.name in self.block:
            return self.refuse(sock, "phone", "blocked", hit[0][:8])
        role = hit[1]
        t = self.clock()
        if (self.streams >= self.limits["streams_pod"] or len(r.splices) >= self.limits["streams_route"]
                or not self.minute.hit(r.name, t) or self.over_day(r, 0)):
            return self.refuse(sock, "phone", "limits", hit[0][:8])
        r.active_until = t + POOL_ACTIVE
        hub = self.take_pooled(r, role)
        if hub is None:
            waiter = loop.create_future()
            self.give_tickets(r, role, "phone", 1, waiter)
            self.top_up(r, role)
            try:
                hub = await asyncio.wait_for(waiter, TICKET_FOR)
            except asyncio.TimeoutError:
                return self.refuse(sock, "phone", "hub_late", r.name[:8])
        else:
            self.top_up(r, role)
        self.join(r, sock, hub)

    def over_day(self, r, n):
        """the route's bytes today, kept apart from its Route: a hub that went away and came back does not start the
        day again"""
        key = (r.name, time.strftime("%Y%m%d", time.gmtime(self.clock())))
        self.day_bytes[key] = self.day_bytes.get(key, 0) + n
        return self.day_bytes[key] > self.limits["bytes_route_day"]

    def join(self, r, phone, hub):
        def count(n):
            self.moved += n
            if self.over_day(r, n):
                for sp in list(r.splices):
                    sp.close()
                for ctl in list(r.controls.values()):
                    ctl.send({"t": "bye", "why": "limits"})
        sp = splice.Splice(phone, hub, bucket=self.bucket, count=count, use_splice=self.use_splice)
        r.splices.add(sp)
        self.streams += 1

        def ended(_):
            r.splices.discard(sp)
            self.streams -= 1
            if not r.controls and not r.splices:
                self.routes.pop(r.name, None)
        sp.done.add_done_callback(ended)
        sp.start()

    def close_route(self, name):
        """Close every stream of a route (a blocked route)."""
        r = self.routes.get(name)
        if r is None:
            return
        for sp in list(r.splices):
            sp.close()
        for ctl in list(r.controls.values()):
            ctl.bye("blocked")

    # --- serving --------------------------------------------------------------------------------------------------
    async def accept_loop(self, lsock, handler):
        loop = asyncio.get_running_loop()
        while True:
            sock, _ = await loop.sock_accept(lsock)
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            asyncio.ensure_future(handler(sock))

    async def start(self, host="0.0.0.0", http_port=8080, phone_port=8443, stream_port=8444):
        self.http_server = await asyncio.start_server(self.http, host, http_port, limit=HEAD_MAX)
        self.lsocks = []
        for port, handler in ((phone_port, self.on_phone), (stream_port, self.on_stream)):
            ls = socket.create_server((host, port), backlog=1024, reuse_port=False)
            ls.setblocking(False)
            self.lsocks.append(ls)
            asyncio.ensure_future(self.accept_loop(ls, handler))
        self.ports = (self.http_server.sockets[0].getsockname()[1], self.lsocks[0].getsockname()[1],
                      self.lsocks[1].getsockname()[1])
        asyncio.ensure_future(self.janitor())
        return self

    async def janitor(self):
        while True:
            await asyncio.sleep(30)
            t = self.clock()
            self.say_unsaid()
            self.said.prune(t)
            self.loose.prune(t)
            self.minute.prune(t)
            self.push_route.prune(t)
            self.push_token.prune(t)
            today = time.strftime("%Y%m%d", time.gmtime(t))
            for k in [k for k in self.day_bytes if k[1] != today]:
                del self.day_bytes[k]
            for k in [k for k, tk in self.tickets.items() if tk.until < t]:
                del self.tickets[k]
            day = time.strftime("%Y%m%d", time.gmtime(t))
            for k in [k for k in self.addr_routes if k[1] != day]:
                del self.addr_routes[k]
            for k in [k for k, since in self.gone.items() if since < t - 30 * 86400]:
                del self.gone[k]


def near_of(place, also):
    """What `ready` says of this server's place and of the servers next to it. A list of the wrong form is a refusal to
    start: a hub would drop it without a word, and the operator would look for the reason at the hubs."""
    also = json.loads(also or "[]")
    for e in also:
        u = urllib.parse.urlsplit(e["url"])
        if u.scheme != "https" or not u.hostname or not SHARD.fullmatch(e["shard"]) or not e["s"].endswith(u.hostname):
            raise ValueError(f"HUB_CONNECT_ALSO: {e!r}")
    if place and not re.fullmatch("[A-Z]{2}", place):
        raise ValueError(f"HUB_CONNECT_PLACE is two capital letters: {place!r}")
    return {**({"place": place} if place else {}), **({"also": also} if also else {})}


def from_env():
    env = os.environ
    shards = json.loads(env.get("HUB_CONNECT_SHARDS") or "{}")
    block = [x.strip() for x in (env.get("HUB_CONNECT_BLOCK") or "").split(",") if x.strip()]
    if not env.get("HUB_CONNECT_DOMAIN"):
        raise SystemExit("HUB_CONNECT_DOMAIN is not set: the domain whose names point at this server")
    srv = Server(domain=env["HUB_CONNECT_DOMAIN"],
                 shard=env.get("HUB_CONNECT_SHARD", "s1"), new_shard=env.get("HUB_CONNECT_NEW_SHARD") or None,
                 shards=shards, block=block, trust_proxy=env.get("HUB_CONNECT_TRUST_PROXY") == "1",
                 proxy=env.get("HUB_CONNECT_PROXY") == "1",
                 rate=int(env.get("HUB_CONNECT_RATE") or RATE), near=near_of(env.get("HUB_CONNECT_PLACE"), env.get("HUB_CONNECT_ALSO")),
                 limits={k: int(v) for k, v in json.loads(env.get("HUB_CONNECT_LIMITS") or "{}").items() if k in LIMITS},
                 apps=app_files([a.strip() for a in (env.get("HUB_CONNECT_IOS_APPS") or "").split(",") if a.strip()],
                                json.loads(env.get("HUB_CONNECT_ANDROID_APPS") or "{}")))
    # HUB_CONNECT_FCM(_FILE): the service account, Android; HUB_CONNECT_APNS(_FILE): the .p8 key, iPhones; none — no
    # pushes of that platform (503 <platform>_off)
    for platform, name, cls in (("fcm", "fcm.py", "Fcm"), ("apns", "apns.py", "Apns")):
        spec = importlib.util.spec_from_file_location(f"connect_{platform}", os.path.join(HERE, name))
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        sender = getattr(mod, cls).from_env(env)
        if sender is not None:
            srv.senders[platform] = sender
    return srv


def check():
    """the health check: two loopback connections joined, bytes go both ways"""
    async def run():
        ls = socket.create_server(("127.0.0.1", 0))
        a_out = socket.create_connection(ls.getsockname())
        a_in, _ = ls.accept()
        b_out = socket.create_connection(ls.getsockname())
        b_in, _ = ls.accept()
        ls.close()
        sp = splice.Splice(a_in, b_in).start()
        a_out.sendall(b"ping")
        a_out.shutdown(socket.SHUT_WR)
        loop = asyncio.get_running_loop()
        got = await loop.run_in_executor(None, b_out.recv, 10)
        b_out.close()
        a_out.close()
        await asyncio.wait_for(sp.done, 5)
        return got == b"ping"
    return asyncio.run(run())


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "serve"
    if cmd == "check":
        ok = check()
        print("ok" if ok else "failed")
        return 0 if ok else 1
    if cmd == "serve":
        env = os.environ
        srv = from_env()

        async def run():
            await srv.start(env.get("HUB_CONNECT_HOST", "0.0.0.0"), int(env.get("HUB_CONNECT_HTTP") or 8080),
                            int(env.get("HUB_CONNECT_PHONE") or 8443), int(env.get("HUB_CONNECT_STREAM") or 8444))
            print(f"hub-connect {srv.shard}.{srv.domain}: ports {srv.ports}, splice={splice.HAVE_SPLICE}", flush=True)
            done = asyncio.Event()
            # SIGTERM (a pod stopped, PID 1 has no default handler for it): end at once — the hubs come back on their own
            for sig in (signal.SIGTERM, signal.SIGINT):
                asyncio.get_running_loop().add_signal_handler(sig, done.set)
            await done.wait()
        asyncio.run(run())
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
