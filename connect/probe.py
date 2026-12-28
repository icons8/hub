#!/usr/bin/env python3
"""The whole way through a hub-connect server, for monitoring: a hub and its phone in one process (spec d4690251 §10).

  probe.py --url https://e1.connect.example.com --shard e1 --names e1.connect.example.com --key probe.key
           [--files] [--bytes N] [--hold S] [--at 127.0.0.1:443] [--ca FILE]

The hub: a control connection (WebSocket, signed by the key), then a stream by the server's ticket — TLS, CONNECT, the line
`HC1 <ticket>`. The phone: TCP to `<route>.<names>`, a ClientHello with that name. The hub answers the ClientHello with
N bytes of its own (no TLS server is needed: the server never reads past the name) and the phone checks them. --files takes
the role of Files and its name; --hold keeps the joined pair S seconds before the last byte (a proxy that cuts long
connections shows here); --at dials that address instead of the DNS one; --ca trusts a stand's certificate. Said on
stdout: one line, "ok …" with the times or "failed <step>: <why>". Exit code 0 or 1.

The key file is made when it is missing (0600) and kept: a server takes twenty new routes a day from one address.
"""
import argparse
import base64
import hashlib
import json
import os
import secrets
import socket
import ssl
import sys
import threading
import time
import urllib.parse

WAIT = 15


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def key_of(path):
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    if not os.path.exists(path):
        data = Ed25519PrivateKey.generate().private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(data)
    with open(path, "rb") as f:
        k = ser.load_pem_private_key(f.read(), None)
    pub = k.public_key().public_bytes(ser.Encoding.Raw, ser.PublicFormat.Raw)
    return k, pub, base64.b32encode(hashlib.sha256(pub).digest()).decode().lower()[:26]


def exact(s, n):
    out = bytearray()
    while len(out) < n:
        c = s.recv(n - len(out))
        if not c:
            raise ConnectionError(f"closed after {len(out)} of {n} bytes")
        out += c
    return bytes(out)


def head(s):
    out = bytearray()
    while not out.endswith(b"\r\n\r\n"):
        out += exact(s, 1)
        if len(out) > 16384:
            raise ConnectionError("head too long")
    return bytes(out)


def frame(s):
    """one frame of the server: (opcode, data)"""
    h = exact(s, 2)
    n = h[1] & 0x7F
    if n > 125:
        n = int.from_bytes(exact(s, 2 if n == 126 else 8), "big")
    return h[0] & 0x0F, exact(s, n)


def client_hello(name):
    """a real TLS 1.3 ClientHello with this name"""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    out = ssl.MemoryBIO()
    try:
        ctx.wrap_bio(ssl.MemoryBIO(), out, server_hostname=name).do_handshake()
    except ssl.SSLWantReadError:
        pass
    return out.read()


class Probe:
    def __init__(self, a):
        u = urllib.parse.urlsplit(a.url)
        self.a, self.host, self.port = a, u.hostname, u.port or 443
        self.at = (a.at.rsplit(":", 1)[0], int(a.at.rsplit(":", 1)[1])) if a.at else None
        self.ctx = ssl.create_default_context(cafile=a.ca)
        self.key, self.pub, self.route = key_of(a.key)
        self.role = "files" if a.files else "page"
        self.step, self.took = "control", {}
        self.body = secrets.token_bytes(1024) * (a.bytes // 1024 + 1)
        self.body = self.body[:a.bytes]
        self.failed = None

    def tcp(self, name):
        s = socket.create_connection(self.at or (name, self.port), timeout=WAIT)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        return s

    def tls(self):
        return self.ctx.wrap_socket(self.tcp(self.host), server_hostname=self.host)

    def control(self):
        target = f"/{self.a.shard}/v1/hub?role={self.role}"
        ts, nonce = int(time.time()), b64e(os.urandom(18))
        text = f"hub-connect-v1 GET {target} {ts} {nonce} {hashlib.sha256(b'').hexdigest()}".encode()
        s = self.tls()
        s.sendall((f"GET {target} HTTP/1.1\r\nHost: {self.host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   f"Sec-WebSocket-Key: {base64.b64encode(os.urandom(16)).decode()}\r\nSec-WebSocket-Version: 13\r\n"
                   f"X-Hub-Key: {b64e(self.pub)}\r\nX-Hub-Time: {ts}\r\nX-Hub-Nonce: {nonce}\r\n"
                   f"X-Hub-Sig: {b64e(self.key.sign(text))}\r\n\r\n").encode())
        first = head(s).split(b"\r\n", 1)[0]
        if b" 101 " not in first + b" ":
            raise ConnectionError(first.decode(errors="replace"))
        op, data = frame(s)
        if op != 1 or json.loads(data).get("t") != "ready":
            raise ConnectionError("no ready")
        return s

    def tickets(self, ctl):
        """the hub's side: every ticket becomes a stream that answers the phone (the pool's tickets wait for none)"""
        ctl.settimeout(WAIT + self.a.hold)
        try:
            while True:
                op, data = frame(ctl)
                if op == 8:
                    raise ConnectionError("the control was closed")
                msg = json.loads(data) if op == 1 else {}
                if msg.get("t") == "bye":
                    raise ConnectionError(f"bye {msg.get('why')}")
                for t in msg.get("tickets") or []:
                    threading.Thread(target=self.stream, args=(t,), daemon=True).start()
        except (OSError, ValueError) as e:
            self.failed = self.failed or f"control: {type(e).__name__}: {e}"

    def stream(self, ticket):
        try:
            s = self.tls()
            s.sendall(f"CONNECT {self.host}:{self.port} HTTP/1.1\r\nHost: {self.host}:{self.port}\r\n"
                      f"X-Hub-Shard: {self.a.shard}\r\n\r\nHC1 {ticket}\n".encode())
            first = head(s).split(b"\r\n", 1)[0]
            if b" 200" not in first or exact(s, 1) != b"\x01":
                raise ConnectionError(first.decode(errors="replace"))
        except (OSError, ConnectionError) as e:
            self.failed = self.failed or f"CONNECT: {type(e).__name__}: {e}"
            return
        try:
            s.settimeout(90)              # a stream of the pool may see no phone at all
            if exact(s, 5)[0] != 22:
                raise ConnectionError("the phone's first bytes are not its ClientHello")
            s.sendall(self.body)
            time.sleep(self.a.hold)
            s.sendall(b"!")
            # not closed first: the entrance takes a hub's end for the tunnel's and drops what is still on its way to the
            # phone (modules/connect/link.py, _close_gently) — the phone closes, the end comes back
            while s.recv(65536):
                pass
        except (OSError, ConnectionError):
            pass
        finally:
            s.close()

    def phone(self):
        name = f"{self.route}{'-f' if self.a.files else ''}.{self.a.names}"
        s = self.tcp(name)
        s.sendall(client_hello(name))
        if exact(s, len(self.body)) != self.body:
            raise ConnectionError("other bytes came than the hub sent")
        s.settimeout(WAIT + self.a.hold)
        exact(s, 1)
        s.close()

    def run(self):
        t0 = time.monotonic()
        ctl = self.control()
        self.took["control"] = time.monotonic() - t0
        threading.Thread(target=self.tickets, args=(ctl,), daemon=True).start()
        self.step, t0 = "phone", time.monotonic()
        self.phone()
        self.took["phone"] = time.monotonic() - t0
        ctl.close()


def main(argv):
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    for name in ("--url", "--shard", "--names", "--key"):
        p.add_argument(name, required=True)
    p.add_argument("--files", action="store_true")
    p.add_argument("--bytes", type=int, default=65536)
    p.add_argument("--hold", type=float, default=0)
    p.add_argument("--at")
    p.add_argument("--ca")
    probe = Probe(p.parse_args(argv))
    try:
        probe.run()
    except (OSError, ValueError) as e:
        print(f"failed {probe.step}: {probe.failed or type(e).__name__ + ': ' + str(e)}")
        return 1
    print("ok " + " ".join(f"{k} {v:.2f}s" for k, v in probe.took.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
