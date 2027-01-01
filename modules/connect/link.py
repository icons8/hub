"""hub-connect inside the page and Files processes: the outgoing control connection, a stream per phone connection, the
hub's own TLS server on it, pairing and revocation (spec d3121692 §4.2, §3.3, §3.4, §3.8).

Each process (role `page` or `files`) runs one Link in threads of its own; there is no process of hub-connect and no
exchange between processes — both read connect.json, and a revocation written there is seen by both within a second.

- Control: a WebSocket to `<server>/<shard>/v1/hub?role=<role>`, every request signed by the hub's Ed25519 key, a ping
  every 25 s; a break or a reload of the entrance — again after 1–30 s with a random addition.
- A stream: the server sends tickets; for each the hub opens TLS to the server's host, `CONNECT`, the line
  `HC1 <ticket>` right behind it, reads the answer byte by byte (the head, then exactly the server's one byte — the next
  byte is already the phone's TLS) and becomes the TLS server on it: a socket pair with a pump of one fixed buffer each
  way between the outer connection and one end, `wrap_socket(server_side=True)` on the other.
- Who: TLS 1.3 only; the phone's certificate must be signed by this hub's devices' authority and its device listed in
  connect.json. No certificate — only `POST /connect/v1/pair`; a device not listed — `403 device_revoked`. A known device
  is handed to the process's HTTP server as an ordinary connection whose address is `connect:<device>` — a mark set in
  this process, which no request from the network can forge (core/remote.py, provider connect).
"""
import base64
import copy
import hashlib
import http.client
import json
import os
import random
import socket
import ssl
import sys
import threading
import time
import urllib.parse

import core.net  # noqa: F401 — the hub reaches its own address without the machine's proxy (tests/test_net.py)
from modules.connect import keys, models, servers, watch

PING = 25                    # the hub pings this often by its own clock, whatever the server sends (the server drops a
#                              control it has heard nothing from for 80 s)
LATE = 5                     # an answer to a ping later than this: the server was silent and is back (watch.answered)
SILENT = 2                   # pings in a row with no answer at all: the server is gone without a word (its pong is a frame)
FRAME_FOR = 30               # the rest of a frame once it began
BACKOFF = (1, 30)
HANDSHAKE_FOR = 75           # a pooled stream waits for its phone up to the server's 60 s, then the handshake itself
PAIR_HEAD = 16384
PAIR_BODY = 16384
PEER = "connect:"
WATCH = 1.0                  # connect.json is looked at this often: a revocation reaches open connections within 2 s
LAST_EVERY = 3600            # a device's «last seen» is written at most this often
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def sign_headers(key, method, target, body=b"", now=None):
    from cryptography.hazmat.primitives import serialization
    ts = int(time.time() if now is None else now)
    nonce = b64e(os.urandom(18))
    text = f"hub-connect-v1 {method} {target} {ts} {nonce} {hashlib.sha256(body).hexdigest()}".encode()
    pub = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    return {"X-Hub-Key": b64e(pub), "X-Hub-Time": str(ts), "X-Hub-Nonce": nonce, "X-Hub-Sig": b64e(key.sign(text))}


# --- a small WebSocket client (control only) ------------------------------------------------------------------------
def ws_send(sock, opcode, data=b""):
    mask = os.urandom(4)
    ln = len(data)
    head = bytes([0x80 | opcode])
    if ln < 126:
        head += bytes([0x80 | ln])
    elif ln < 65536:
        head += bytes([0x80 | 126]) + ln.to_bytes(2, "big")
    else:
        head += bytes([0x80 | 127]) + ln.to_bytes(8, "big")
    masked = (int.from_bytes(data, "big") ^ int.from_bytes((mask * (ln // 4 + 1))[:ln], "big")).to_bytes(ln, "big") \
        if ln else b""
    sock.sendall(head + mask + masked)


def recv_exact(sock, n):
    out = bytearray()
    while len(out) < n:
        c = sock.recv(n - len(out))
        if not c:
            raise ConnectionError("closed")
        out += c
    return bytes(out)


def ws_recv(sock, wait=None):
    """(opcode, payload) of one frame from the server (unmasked, at most 64 KB). `wait` — how long to wait for the frame
    to begin (socket.timeout if none came); once its first byte is here the rest is read with a long timeout, so a
    deadline never cuts a frame in half."""
    if wait is not None:
        sock.settimeout(wait)
    first = recv_exact(sock, 1)
    sock.settimeout(FRAME_FOR)
    try:
        h = first + recv_exact(sock, 1)
        ln = h[1] & 0x7F
        if ln == 126:
            ln = int.from_bytes(recv_exact(sock, 2), "big")
        elif ln == 127:
            ln = int.from_bytes(recv_exact(sock, 8), "big")
        if ln > 65536 or h[1] & 0x80:
            raise ConnectionError("frame")
        return h[0] & 0x0F, recv_exact(sock, ln)
    except (socket.timeout, TimeoutError):
        raise ConnectionError("a frame stopped half-way") from None   # the stream's place is lost: start again


def read_head(sock, most=PAIR_HEAD):
    """an HTTP head byte by byte up to the blank line — nothing past it is taken from the socket"""
    head = bytearray()
    while not head.endswith(b"\r\n\r\n"):
        c = sock.recv(1)
        if not c:
            raise ConnectionError("closed in the head")
        head += c
        if len(head) > most:
            raise ConnectionError("head too long")
    return bytes(head)


def ws_handshake(sock, host, target, headers):
    key = base64.b64encode(os.urandom(16)).decode()
    lines = [f"GET {target} HTTP/1.1", f"Host: {host}", "Upgrade: websocket", "Connection: Upgrade",
             f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13"] + [f"{k}: {v}" for k, v in headers.items()]
    sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode())
    head = read_head(sock)
    status = int(head.split(b" ", 2)[1])
    want = base64.b64encode(hashlib.sha1((key + WS_GUID).encode()).digest())
    if status != 101 or b"sec-websocket-accept: " + want.lower() not in head.lower():
        raise ConnectionRefusedError(f"control refused: {status}")


# --- dialing the server ---------------------------------------------------------------------------------------------
class Dial:
    """How this hub reaches the server: TLS to its host on 443, a public certificate (the entrance's).
    `server` — https://<host>[:port]; `shard` — the hub's shard."""

    def __init__(self, server, shard):
        u = urllib.parse.urlsplit(server)
        self.host, self.port, self.shard = u.hostname, u.port or 443, shard
        self.ctx = ssl.create_default_context()

    def tls(self):
        raw = socket.create_connection((self.host, self.port), timeout=15)
        # an answer goes out in several small writes: the last one does not wait for the far side to confirm those before it
        raw.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return self.ctx.wrap_socket(raw, server_hostname=self.host)

    def control(self, key, role):
        target = f"/{self.shard}/v1/hub?role={role}"
        s = self.tls()
        ws_handshake(s, self.host, target, sign_headers(key, "GET", target))
        return s

    def stream(self, ticket):
        s = self.tls()
        s.sendall(f"CONNECT {self.host}:{self.port} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n"
                  f"X-Hub-Shard: {self.shard}\r\n\r\nHC1 {ticket}\n".encode())
        head = read_head(s)
        if not head.startswith((b"HTTP/1.1 200", b"HTTP/1.0 200")):
            s.close()
            raise ConnectionRefusedError(head.split(b"\r\n", 1)[0].decode(errors="replace"))
        if recv_exact(s, 1) != b"\x01":
            s.close()
            raise ConnectionRefusedError("no stream byte")
        return s

    def get(self, path):
        c = http.client.HTTPSConnection(self.host, self.port, timeout=10, context=self.ctx)
        try:
            c.request("GET", path)
            r = c.getresponse()
            return r.status, json.loads(r.read() or b"{}")
        finally:
            c.close()

    def post(self, key, path, body):
        return _post(http.client.HTTPSConnection(self.host, self.port, timeout=15, context=self.ctx), key, path, body)


class NotSent(ConnectionError):
    """no connection to the server: nothing of the request left the hub (any other error — it may have been taken)"""
    sent = False


def _post(c, key, path, body):
    """a signed POST of the hub to the server: (status, the JSON answer or {})"""
    try:
        try:
            c.connect()
        except OSError as e:
            raise NotSent(f"{type(e).__name__}: {e}") from e
        c.request("POST", path, body, {"Content-Type": "application/json", **sign_headers(key, "POST", path, body)})
        r = c.getresponse()
        data = r.read()
        try:
            return r.status, json.loads(data or b"{}")
        except ValueError:
            return r.status, {}
    finally:
        c.close()


class DirectDial:
    """The test stand: the server's three ports on this machine, no TLS and no entrance (the HC1 line goes straight)."""

    def __init__(self, host, http_port, stream_port, shard):
        self.host, self.http_port, self.stream_port, self.shard = host, http_port, stream_port, shard

    def control(self, key, role):
        target = f"/{self.shard}/v1/hub?role={role}"
        s = socket.create_connection((self.host, self.http_port), timeout=15)
        ws_handshake(s, self.host, target, sign_headers(key, "GET", target))
        return s

    def stream(self, ticket):
        s = socket.create_connection((self.host, self.stream_port), timeout=15)
        s.sendall(f"HC1 {ticket}\n".encode())
        if recv_exact(s, 1) != b"\x01":
            s.close()
            raise ConnectionRefusedError("no stream byte")
        return s

    def get(self, path):
        c = http.client.HTTPConnection(self.host, self.http_port, timeout=10)
        try:
            c.request("GET", path)
            r = c.getresponse()
            return r.status, json.loads(r.read() or b"{}")
        finally:
            c.close()

    def post(self, key, path, body):
        return _post(http.client.HTTPConnection(self.host, self.http_port, timeout=15), key, path, body)


# --- the link -------------------------------------------------------------------------------------------------------
PUMP_ROOM = 65536    # bytes waiting each way; while full, that way's source is not read (TCP's window holds the rest)
LOOK = 5.0           # a pump waiting on its sockets looks this often whether one of them was closed under it
_AGAIN = (ssl.SSLWantReadError, ssl.SSLWantWriteError, BlockingIOError, InterruptedError)


def _pump_read(sock, into):
    """what the socket has, into `into` up to PUMP_ROOM -> True at its end"""
    try:
        got = sock.recv(PUMP_ROOM - len(into))
    except _AGAIN:
        return False
    if not got:
        return True
    into += got
    return False


def _pump_write(sock, frm):
    try:
        n = sock.send(frm)
    except _AGAIN:
        return
    del frm[:n]


def pump(outer, inner):
    """Both ways between the stream to the server (`outer`: TLS to the entrance, or plain TCP on a stand) and the hub's
    end of the socket pair (`inner`), in one thread: one TLS object is never read and written by two threads at once
    (OpenSSL does not allow it). Non-blocking, a fixed room each way, half-closes passed on; the end — both closed.
    The pump owns both sockets: nobody else closes them. A socket closed under it anyway leaves the kernel's selector
    silently (epoll drops a closed descriptor), and a wait on it alone would never end — so the wait looks every LOOK
    seconds and the pump ends on a closed one (16.12: a pump per pooled stream closed with no phone stayed for ever, an
    eventpoll and a socket each, until the page's process ran out of descriptors)."""
    import selectors
    sel = None
    down, up = bytearray(), bytearray()      # outer → inner, inner → outer
    out_eof = in_eof = told_inner = False
    reg = {}

    def want(sock, ev):
        if reg.get(sock) == ev:
            return
        if sock in reg:
            sel.unregister(sock) if not ev else sel.modify(sock, ev)
        elif ev:
            sel.register(sock, ev)
        if ev:
            reg[sock] = ev
        else:
            reg.pop(sock, None)

    read, write = _pump_read, _pump_write

    def step():
        """the events of the next step and whether the stream's read ended in it. Bytes TLS already decrypted wait in
        the object, not in the socket: no select for them — they are read at once."""
        if outer.fileno() == -1 or inner.fileno() == -1:
            raise ValueError("a socket of the pump was closed under it")
        if not out_eof and len(down) < PUMP_ROOM and getattr(outer, "pending", lambda: 0)():
            return sel.select(0), read(outer, down)
        return sel.select(LOOK), False

    try:
        sel = selectors.DefaultSelector()    # too many open files: the stream ends here, both sockets closed below
        for s in (outer, inner):
            s.setblocking(False)
        while True:
            if out_eof and not down and not told_inner:
                told_inner = True
                inner.shutdown(socket.SHUT_WR)        # the hub's TLS server sees the phone's end
            if in_eof and not up:
                # the hub's side ended and every byte of it went out: the phone's further bytes have nobody to read
                # them, and the phone learns of the end by the stream's close (a TLS stream to the entrance has no
                # half-close of its own)
                break
            want(outer, (selectors.EVENT_READ if not out_eof and len(down) < PUMP_ROOM else 0)
                 | (selectors.EVENT_WRITE if up else 0))
            want(inner, (selectors.EVENT_READ if not in_eof and len(up) < PUMP_ROOM else 0)
                 | (selectors.EVENT_WRITE if down else 0))
            events, ended = step()
            out_eof = out_eof or ended
            for key, ev in events:
                if key.fileobj is outer:
                    if ev & selectors.EVENT_READ and not out_eof and len(down) < PUMP_ROOM:
                        out_eof = read(outer, down)
                    if ev & selectors.EVENT_WRITE and up:
                        write(outer, up)
                else:
                    if ev & selectors.EVENT_READ and not in_eof and len(up) < PUMP_ROOM:
                        in_eof = read(inner, up)
                    if ev & selectors.EVENT_WRITE and down:
                        write(inner, down)
    except (OSError, ValueError):
        pass
    finally:
        if sel is not None:
            sel.close()
        try:
            inner.close()
        except OSError:
            pass
        _close_gently(outer)


LINGER = 30.0        # the hub's side of a stream ended: the stream stays open until the phone closes it, at most this long


class _Notifying(ssl.SSLSocket):
    """The hub's TLS socket of a phone's stream: its end of writing (the HTTP server's, the pairing's) is said inside the
    TLS too — a close_notify, which the phone reads as the end and answers by closing; that close comes back through the
    server and ends the stream at once, with no FIN of the hub (see _close_gently). Sent without waiting: with no room
    for it the stream ends by the phone's own close or LINGER. A revocation shuts the descriptor (cut), not this."""

    def shutdown(self, how):
        if how != socket.SHUT_RD and self._sslobj is not None:
            was = self.gettimeout()
            try:
                self.settimeout(0)
                self._sslobj.shutdown()
            except (ssl.SSLError, OSError, ValueError):
                pass        # sent, and the phone's close_notify not here yet — or no room: nothing more to do
            finally:
                try:
                    self.settimeout(was)
                except OSError:
                    pass
        super().shutdown(how)


def _close_gently(sock):
    """The end of a stream once the hub's side ended and all its bytes were handed to the kernel. No FIN of our own:
    the entrance (Envoy, an HTTP CONNECT tunnel) takes a half-close of the hub as the end of the whole tunnel and resets
    the server's side — what was still on its way to the phone (megabytes in the buffers on a slow phone) is lost (P1 of
    07.12: 46 of 50 MB). So: read whatever comes until the phone closes (it does once it read the answer's last byte —
    the end comes back through the server), at most LINGER, then close. Reading also keeps a reset away: a socket closed
    with unread bytes answers with one, and it can overtake the hub's last answer. A revocation (cut) shuts the stream's
    descriptor, which ends the wait at once."""
    try:
        sock.setblocking(True)
        sock.settimeout(0.5)
        until = time.monotonic() + LINGER
        while time.monotonic() < until:
            try:
                if not socket.socket.recv(sock, 65536):
                    break
            except (socket.timeout, TimeoutError, BlockingIOError, InterruptedError):
                continue
    except (OSError, ValueError):
        pass
    try:
        sock.close()
    except OSError:
        pass


class Link:
    """One role's hub-connect in this process. `dispatch(tls_socket, device)` hands a known device's connection to the
    process's HTTP server; `dial` — a Dial (None: from connect.json); `hub_name()` — the name for the pairing answer."""

    def __init__(self, state_dir, role, dispatch, dial=None, hub_name=lambda: "", clock=time.time):
        self.state_dir, self.role, self.dispatch = state_dir, role, dispatch
        self.dial_given = dial
        self.hub_name = hub_name
        self.clock = clock
        self.stop = threading.Event()
        self.conns = {}                      # device → set of (outer socket, tls socket)
        self.lock = threading.Lock()
        self.devices = set()
        self.stamp = None
        self.state = {"online": False, "since": None, "error": None}   # the main server's; the others' — in `servers`
        self.state_lock = threading.RLock()
        self.where = {}                      # device → the shard its last connection through a server came by
        self.main = Held(self, None, self.dial)

    # --- status -----------------------------------------------------------------------------------------------------
    def set_state(self, online, error=None):
        with self.state_lock:
            if online != self.state["online"]:
                self.state["since"] = int(self.clock())
            self.state.update(online=online, error=error)
        self.write_state()

    def set_server(self, shard, online, error=None):
        """the state of a server next to the main one: {shard: {"online", "since", "error"}} in the status file"""
        with self.state_lock:
            was = self.state.setdefault("servers", {}).get(shard) or {}
            self.state["servers"][shard] = {"online": online, "error": error, "since": was.get("since")
                                            if was.get("online") == online else int(self.clock())}
        self.write_state()

    def drop_server(self, shard):
        with self.state_lock:
            had = (self.state.get("servers") or {}).pop(shard, None)
        if had is not None:
            self.write_state()

    def set_direct(self, direct):
        """the direct port's addresses and port ({"addrs", "port"}) or None — written every look of it, so a reader
        knows by `ts` whether the process is alive (modules/connect/direct.py, web.hello)"""
        with self.state_lock:
            self.state["direct"] = direct
        self.write_state()

    def write_state(self):
        path = os.path.join(self.state_dir, f"connect-status-{self.role}.json")
        try:
            from core import catalog
            with self.state_lock:      # several control connections write it, each from its own thread
                said = copy.deepcopy(self.state)
                catalog.write_private(path, dict(said, role=self.role, ts=int(self.clock())))
        except OSError:
            pass

    # --- the TLS server on a stream ---------------------------------------------------------------------------------
    def tls_context(self):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_3
        ctx.load_cert_chain(keys.path(self.state_dir, "tls.crt"), keys.path(self.state_dir, "tls.key"))
        ctx.verify_mode = ssl.CERT_OPTIONAL
        ctx.load_verify_locations(cafile=keys.path(self.state_dir, "devices.crt"))
        ctx.sslsocket_class = _Notifying
        return ctx

    def serve_stream(self, outer, shard=None):
        """the phone's TLS on one stream: pump, handshake, who, then the HTTP server or pairing. Once the pump runs, the
        stream and the pump's end of the pair are its alone: here only the hub's end (`b`, then the TLS socket on it) is
        closed, and the pump, seeing that end, sends out what is left and closes the rest itself."""
        try:
            a, b = socket.socketpair()
        except OSError:   # too many open files: this stream is dropped, the server opens another
            outer.close()
            return
        # one thread both ways (pump): the hub's side ending — the HTTP server or the pairing closed its TLS socket —
        # sends out every byte it wrote, gives the phone's side a moment, then closes both
        try:
            threading.Thread(target=pump, args=(outer, a), daemon=True, name="connect-pump").start()
        except RuntimeError:   # no thread to be had: nobody else would close them
            for s in (a, b, outer):
                s.close()
            return
        b.settimeout(HANDSHAKE_FOR)
        try:
            t = self.tls_context().wrap_socket(b, server_side=True)
        except (ssl.SSLError, OSError, ValueError):
            # not the stream: the pump may be waiting on it this moment — closed here it would leave the pump's
            # selector unseen, and the pump with the alert TLS just wrote for the phone would wait for ever
            b.close()
            return
        try:
            self.who(t, a, outer, shard)
        except Exception:
            t.close()     # whatever broke after the handshake: the pump sees the end and closes the stream
            raise

    def who(self, t, a, outer, shard=None):
        """after the handshake: pairing, a refusal, or the HTTP server"""
        der = t.getpeercert(binary_form=True)
        if not der:
            return self.pairing(t, outer)
        dev = keys.device_of(self.state_dir, der)
        self.refresh()
        if dev not in self.devices:
            return self.refuse(t, outer, 403, {"code": "device_revoked"})
        with self.lock:
            # what a revocation cuts: the pump's end of the pair, the TLS socket's descriptor and the stream's — never
            # the outer TLS object itself, which only the pump thread touches
            self.conns.setdefault(dev, set()).add((a, t, outer))
            self.where[dev] = shard
        try:
            self.seen(dev)
        except (TimeoutError, OSError):
            pass   # «last seen» is a nicety: a lock held too long must not keep the phone waiting
        t.settimeout(60)
        try:
            self.dispatch(t, dev)
        except Exception:  # noqa: BLE001 — the server refused it (slots): the phone retries
            self.forget(dev, a, t, outer)
            t.close()

    def serve_direct(self, sock, handshake_for, handshaken=lambda: None):
        """A phone's TCP connection on the direct port (modules/connect/direct.py): the same TLS server and the same
        check of the device as a stream from the server gets, with no pump (the socket is the transport itself) and no
        pairing — a connection without a device certificate is closed. `handshaken` is called once the handshake
        ended, whichever way. -> (socket, tls socket) handed to the HTTP server, or None."""
        sock.settimeout(handshake_for)
        try:
            t = self.tls_context().wrap_socket(sock, server_side=True)
        except (ssl.SSLError, OSError, ValueError):
            sock.close()
            return None
        finally:
            handshaken()
        dev = None
        try:
            der = t.getpeercert(binary_form=True)
            if not der:
                t.close()
                return None
            dev = keys.device_of(self.state_dir, der)
            self.refresh()
            if dev not in self.devices:
                self.refuse(t, sock, 403, {"code": "device_revoked"})
                return None
            with self.lock:
                # a direct connection's entry: the socket stands first and last (no pump, no stream) — paths() tells it
                self.conns.setdefault(dev, set()).add((sock, t, sock))
            try:
                self.seen(dev)
            except (TimeoutError, OSError):
                pass
            t.settimeout(60)
            self.dispatch(t, dev, direct=True)
        except Exception:  # noqa: BLE001 — the server refused it (slots), a broken file: the phone retries
            if dev is not None:
                self.forget(dev, sock, t, sock)
            try:
                t.close()
            except OSError:
                pass
            return None
        return sock, t

    def paths(self):
        """the devices with a connection open in this process → "direct" (any of them direct) or "relay" """
        with self.lock:
            return {d: ("direct" if any(c[0] is c[2] for c in cs if c[1].fileno() != -1) else "relay")
                    for d, cs in self.conns.items() if any(c[1].fileno() != -1 for c in cs)}

    def forget(self, dev, a, t, outer):
        with self.lock:
            self.conns.get(dev, set()).discard((a, t, outer))

    def refuse(self, t, outer, status, body):
        data = json.dumps(body).encode()
        try:
            t.sendall(b"HTTP/1.1 %d Forbidden\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                      b"Connection: close\r\n\r\n" % (status, len(data)) + data)
            t.shutdown(socket.SHUT_WR)    # the end inside TLS: the phone closes, the stream ends (_Notifying)
        except OSError:
            pass
        # what the phone sent and nobody read is read now: a socket pair closed with bytes unread resets its other end,
        # and the reset can take the answer with it before the pump sent it out
        try:
            t.settimeout(0.5)
            until = time.monotonic() + 2
            while time.monotonic() < until and t.recv(65536):
                pass
        except (OSError, ValueError):
            pass
        try:
            t.close()     # the pump sends the answer out and then closes the stream (serve_stream)
        except OSError:
            pass

    def pairing(self, t, outer):
        """a phone without a device certificate: only POST /connect/v1/pair"""
        try:
            head = read_head(t)
            line = head.split(b"\r\n", 1)[0].decode("latin-1").split(" ")
            n = 0
            for h in head.split(b"\r\n")[1:]:
                if h.lower().startswith(b"content-length:"):
                    n = int(h.split(b":", 1)[1])
            if line[:2] != ["POST", "/connect/v1/pair"] or n > PAIR_BODY:
                return self.refuse(t, outer, 403, {"code": "device_needed"})
            body = json.loads(recv_exact(t, n) or b"{}")
        except (ConnectionError, OSError, ValueError, IndexError):
            return self.refuse(t, outer, 400, {"code": "bad_request"})
        try:
            status, answer = keys.pair(self.state_dir, body, now=self.clock())
        except (TimeoutError, OSError):   # connect.json held too long by another process: the phone tries again
            return self.refuse(t, outer, 503, {"code": "busy"})
        if status == 200:
            answer["hub"] = self.hub_name()
            s = keys.read(self.state_dir)
            if s.get("server"):
                answer["status"] = f"{s['server'].rstrip('/')}/v1/route/{keys.route(self.state_dir)}"
            self.paired(answer["device"])
        data = json.dumps(answer).encode()
        try:
            t.sendall(b"HTTP/1.1 %d %s\r\nContent-Type: application/json\r\nContent-Length: %d\r\n"
                      b"Connection: close\r\n\r\n" % (status, b"OK" if status == 200 else b"Refused", len(data)) + data)
            t.shutdown(socket.SHUT_WR)    # the end inside TLS: the phone closes, the stream ends (_Notifying)
        except OSError:
            pass
        try:
            t.close()     # the pump sends the answer out and then closes the stream (serve_stream)
        except OSError:
            pass

    def paired(self, dev):
        """a new device: a notice to the owner — on the page, and in Telegram with «Unpair» (modules/connect/telegram.py);
        the only guard against a pairing nobody meant is that the owner hears of every one at once"""
        self.refresh(force=True)
        d = keys.read(self.state_dir)["devices"].get(dev) or {}
        name = models.label(d, dev)
        try:
            from core import i18n, spool
            spool.put(os.path.join(self.state_dir, "spool"), "owner.notify", None,
                      {"id": f"connect-{dev}", "title": i18n.t("connect.paired_title", device=name),
                       "text": i18n.t("connect.paired_text"), "urgent": False, **watch.FROM,
                       "connect": {"kind": "paired", "device": dev, "name": d.get("name") or "",
                                   "model": d.get("model") or "", "os": d.get("os") or ""}},
                      src="web" if self.role == "page" else "files")
        except OSError:
            pass

    def seen(self, dev):
        d = keys.read(self.state_dir)["devices"].get(dev)
        if not d or self.clock() - d.get("last", 0) <= LAST_EVERY:
            return
        with keys.editing(self.state_dir) as s:   # re-read under the lock: a device unpaired meanwhile stays unpaired
            d = s["devices"].get(dev)
            if d:
                d["last"] = int(self.clock())

    # --- revocation -------------------------------------------------------------------------------------------------
    def refresh(self, force=False):
        with self.lock:   # connections the HTTP server already closed
            for d in list(self.conns):
                self.conns[d] = {c for c in self.conns[d] if c[1].fileno() != -1}
                if not self.conns[d]:
                    del self.conns[d]
        st = keys.stamp(self.state_dir)
        if force or st != self.stamp:
            try:   # a read that failed (too many open files) is not «every phone unpaired»: the next look reads again
                s = keys.read(self.state_dir, strict=True)
            except OSError:
                return
            except ValueError:   # a broken file: off, as every other reader of it takes it
                s = {}
            self.stamp = st
            self.devices = set(s["devices"]) if s.get("enabled") else set()   # off: every connection closes
            with self.lock:
                gone = [d for d in self.conns if d not in self.devices]
                for d in gone:
                    for c in self.conns.pop(d):
                        cut(*c)

    def watch(self):
        while not self.stop.wait(WATCH):
            try:
                self.refresh()
            except Exception:  # noqa: BLE001
                pass

    # --- the control connections ------------------------------------------------------------------------------------
    def dial(self):
        if self.dial_given is not None:
            return self.dial_given
        s = keys.read(self.state_dir)
        if not s.get("server") or not s.get("shard"):
            return None
        return Dial(s["server"], s["shard"])

    def dial_to(self, e):
        """how a server next to the main one is reached (servers.every)"""
        return Dial(e["url"], e["shard"])

    def open_stream(self, d, ticket):
        try:
            outer = d.stream(ticket)
        except (OSError, ConnectionError, ssl.SSLError):
            return
        self.serve_stream(outer, d.shard)

    def run(self):
        threading.Thread(target=self.watch, daemon=True, name="connect-watch").start()
        self.main.run()

    def start(self):
        threading.Thread(target=self.run, daemon=True, name=f"connect-{self.role}").start()
        return self

    def close(self):
        self.stop.set()
        self.main.close()
        with self.lock:
            for pairs in self.conns.values():
                for c in pairs:
                    cut(*c)
            self.conns.clear()


class Held:
    """One server's control connection of a Link, kept up for ever: the main server's (`shard` None — its state is the
    Link's own) or a neighbour's (modules/connect/servers.py). Tickets of either become phones of the same Link."""

    def __init__(self, link, shard, dial):
        self.link, self.shard, self.dial = link, shard, dial
        self.stop = threading.Event()
        self.sock = None
        self.unsaved = None          # a `ready` whose list is not in connect.json yet

    def set_state(self, online, error=None):
        if self.shard is None:
            self.link.set_state(online, error)
        elif not self.stop.is_set():
            self.link.set_server(self.shard, online, error)

    def ended(self):
        return self.stop.is_set() or self.link.stop.is_set()

    def run_once(self, d):
        key, _ = keys.identity(self.link.state_dir)
        s = self.sock = d.control(key, self.link.role)
        self.set_state(True)
        watch.answered(self.link.state_dir, d.shard)
        pinged, silent = time.monotonic(), 0
        try:
            while not self.ended():
                left = PING - (time.monotonic() - pinged)
                if left <= 0:   # every PING seconds, busy or not: the ping and the look whether the channel is still on
                    if not keys.read(self.link.state_dir).get("enabled"):
                        return "off"
                    if silent >= SILENT:   # the pings before this one had no answer: the connection is gone without a word
                        return "silent"
                    self.save()
                    ws_send(s, 9, b"")
                    pinged, silent = time.monotonic(), silent + 1
                    continue
                try:
                    op, data = ws_recv(s, wait=left)
                except (socket.timeout, TimeoutError):
                    continue
                if silent and time.monotonic() - pinged > LATE or silent > 1:   # it held through a silence (a frozen server)
                    watch.answered(self.link.state_dir, d.shard)
                silent = 0
                why = self.heard(d, op, data)
                if why:
                    return why
        finally:
            try:
                s.close()
            except OSError:
                pass

    def save(self):
        """the neighbours the main server named, into connect.json; not to be written now (held, no space) — the phones'
        connection stands all the same, and the next ping tries again"""
        if self.unsaved is None:
            return
        try:
            servers.learned(self.link.state_dir, self.unsaved)
            self.unsaved = None
        except (OSError, ValueError, TimeoutError) as e:
            print(f"connect: the list of servers was not saved: {type(e).__name__}: {e}", file=sys.stderr, flush=True)

    def heard(self, d, op, data):
        """one frame of the server -> why the connection ends, or None"""
        if op == 8:
            return "closed"
        msg = json.loads(data) if op == 1 else {}
        if msg.get("t") == "open":
            for t in msg.get("tickets") or []:
                threading.Thread(target=self.link.open_stream, args=(d, t), daemon=True, name="connect-stream").start()
        elif msg.get("t") == "ready" and self.shard is None:
            self.unsaved = msg
            self.save()
        elif msg.get("t") == "bye":
            return msg.get("why") or "bye"
        return None

    def run(self):
        link, fails = self.link, 0
        while not self.ended():
            d = self.dial() if keys.read(link.state_dir).get("enabled") else None
            if d is None:
                if self.shard is None and (link.state["online"] or link.state["error"] != "off"):
                    self.set_state(False, "off")
                self.stop.wait(2)
                continue
            try:
                keys.ensure(link.state_dir)
                why = self.run_once(d)
                fails = 0 if why != "limits" else fails + 1
                self.set_state(False, why)
            except Exception as e:  # noqa: BLE001 — the server or the network: try again later
                fails += 1
                self.set_state(False, f"{type(e).__name__}: {str(e)[:200]}")
            # a break of a working connection (the entrance reloaded) — again in 1–3 s; failures in a row — longer, up to
            # 30 s; the random part keeps a thousand hubs from coming back in the same second
            pause = random.uniform(1, 3) if not fails else min(BACKOFF[1], 2 ** min(fails, 5)) + random.uniform(0, 2)
            self.stop.wait(pause)

    def start(self):
        threading.Thread(target=self.run, daemon=True, name=f"connect-{self.link.role}-{self.shard}").start()
        return self

    def close(self):
        self.stop.set()
        if self.sock is not None:
            try:
                socket.socket.shutdown(self.sock, socket.SHUT_RDWR)   # wakes the read at once; the thread closes it
            except (OSError, ValueError):
                pass
        if self.shard is not None:
            self.link.drop_server(self.shard)


def cut(*socks):
    """End a phone's connection from another thread: shutdown of the pump's pair end, of the TLS socket's descriptor
    and of the stream's (the pump would otherwise wait out LINGER for the phone) — plain syscalls; the threads that own
    them (the pump, the HTTP server) see the end and close them themselves"""
    for s in socks:
        try:
            socket.socket.shutdown(s, socket.SHUT_RDWR)
        except (OSError, ValueError, TypeError):
            pass


def hub_name(state_dir):
    """the hub's name for the phone's list: the same the bus gives its card (hub.json title, else the machine)"""
    from core import bus, catalog
    try:
        return bus.hub_label(None, catalog.config_or_last(state_dir))
    except Exception:  # noqa: BLE001
        return "Hub"


def start_in(state_dir, role, server):
    """Start the link of a process; the page and Files call this at their start. While the module is off it only looks
    at connect.json every two seconds — no network. The HTTP server `server` (core/httpd.Server) gets each known
    device's connection as its own request with the address `connect:<device>`; the address's second part says the
    path — 0 through the server, 1 on the direct port at home (spec d3212826 §4.4): the gates read only the first."""
    def dispatch(t, dev, direct=False):
        t.settimeout(server.conn_timeout)
        server.process_request(t, (PEER + dev, 1 if direct else 0))
    from modules.connect import direct as directport
    link = Link(state_dir, role, dispatch, hub_name=lambda: hub_name(state_dir)).start()
    directport.Direct(link).start()
    servers.Neighbours(link).start()
    if role == "page":        # pushes are the page process's too: it sees both signs of a server that does not answer
        from modules.connect import watch
        watch.Watch(link).start()
    return link
