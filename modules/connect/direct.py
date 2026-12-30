"""The direct path at home (spec d3212826 §4): a paired phone on the same network reaches the hub with no hub-connect
server in between.

Each process (the page, Files) next to its Link keeps a direct port: a TCP listener on each private IPv4 address of
this machine. A connection on it gets exactly what a stream from the server gets — the Link's own TLS server (TLS 1.3,
the hub's key the phone pins, a device certificate of the hub's authority, the devices of connect.json, a revocation
within two seconds) — and is handed to the process's HTTP server as `connect:<device>`. What differs:

- nothing is announced on the network: the phone learns the addresses and ports from `GET /api/app/hello`, inside its
  pinned TLS (modules/connect/web.py);
- no pairing here: a connection without a device certificate is closed (pairing stays with the server's path);
- only a private source (10/8, 172.16/12, 192.168/16) is accepted, and only on private addresses: a machine with a
  public address opens nothing to the internet; 127/8, 169.254/16 and 100.64/10 (CGNAT, the tailnet) are not a home
  network;
- limits the server keeps on its path: handshakes at once, a handshake's time, connections open.

It listens only while the channel is on, a phone is paired (a Mac alone is not enough: models.phones) and `direct` is true in connect.json — a pairing sets it
when it is not there yet; a hub whose phones were paired before this release opens nothing until the owner turns it
on (Settings → General → Devices, `hub remote connect direct on`). The port of each process is chosen once at random and
kept (`direct_ports`): a phone's remembered address outlives a restart, and so does a firewall rule. The addresses are
looked at every EVERY seconds, and at once when connect.json changes: a new address gets a listener, a listener of a
gone one closes with its connections.
"""
import errno
import ipaddress
import random
import socket
import threading
import time

from modules.connect import keys, models

EVERY = 30                 # the addresses and the switch are looked at this often
HANDSHAKES = 16            # connections in the TLS handshake at once; more — closed with no answer
HANDSHAKE_FOR = 10         # seconds a handshake may take
OPEN_MOST = 64             # direct connections open in one process
ADDRS_MOST = 4
ACCEPT_WAIT = 1.0          # the accept thread looks this often whether its listener was closed
BUSY_FOR = 90              # the kept port held by somebody else this long (seconds) — a new one
BUSY = {errno.EADDRINUSE, errno.EACCES, 10048, 10013}   # «somebody holds it»; Windows (exclusive use): WSAE* codes


class Busy(OSError):
    """the port is held by another socket on that address"""
PORTS = (49152, 65535)
ROLES = {"page": "web", "files": "files"}   # the process's role → its name in `direct_ports` and in hello
_PRIVATE = (ipaddress.IPv4Network((10 << 24, 8)), ipaddress.IPv4Network(((172 << 24) | (16 << 16), 12)),
            ipaddress.IPv4Network(((192 << 24) | (168 << 16), 16)))     # RFC 1918


def private(ip):
    """a private IPv4 address of a home or office network (an IPv4 inside IPv6 counts as itself)"""
    try:
        a = ipaddress.ip_address(str(ip).split("%", 1)[0])
    except ValueError:
        return False
    if a.version == 6:
        a = a.ipv4_mapped
        if a is None:
            return False
    return any(a in n for n in _PRIVATE)


def addresses():
    """This machine's private IPv4 addresses, at most ADDRS_MOST: the address of the main route (a UDP socket
    «connected» to a documentation address — no packet leaves), then what the machine's name resolves to (on macOS and
    Windows usually the Wi-Fi's or the cable's address, also when a VPN holds the main route). The name's lookup may ask
    the resolver (DNS, mDNS) and take a moment: it runs only while the direct path is wanted, in the port's own thread.
    A resolved address no longer on this machine is harmless: its bind fails and it is left out (Direct.bind_each)."""
    got = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        got.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    try:
        got += [info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except (OSError, UnicodeError):
        pass
    out = []
    for a in got:
        if private(a) and a not in out:
            out.append(a)
    return out[:ADDRS_MOST]


def wanted(s):
    """connect.json says: listen (on, a phone paired, the switch on)"""
    return bool(s.get("enabled") and models.phones(s.get("devices") or {}) and s.get("direct") is True)


def _good_port(p):
    return isinstance(p, int) and not isinstance(p, bool) and PORTS[0] <= p <= PORTS[1]


class Direct:
    """The direct port of one process. `link` — its Link (the TLS server, the devices, revocation); `find` — this
    machine's addresses; `source_ok` — whether a peer may come (a test lets its own loopback in)."""

    def __init__(self, link, find=addresses, source_ok=private, every=EVERY):
        self.link, self.find, self.source_ok, self.every = link, find, source_ok, every
        self.state_dir, self.role = link.state_dir, link.role
        self.name = ROLES.get(self.role, self.role)
        self.listeners = {}             # address → listening socket
        self.open = {}                  # address → set of (socket, tls socket) handed on from that listener
        self.lock = threading.Lock()
        self.slots = threading.BoundedSemaphore(HANDSHAKES)
        self.port = None
        self.busy_since = None          # since when (monotonic) the kept port has been somebody else's
        self.mono = time.monotonic
        self.published = False          # what publish() wrote last (False — nothing yet)
        self.looks = 0                  # looks done by run(): a test waits for the first one

    # --- the port ---------------------------------------------------------------------------------------------------
    def keep_port(self, p):
        with keys.editing(self.state_dir) as s:
            ports = s.get("direct_ports") if isinstance(s.get("direct_ports"), dict) else {}
            ports[self.name] = p
            s["direct_ports"] = ports

    def bind(self, addr, port):
        """a listener on addr:port -> the socket; OSError as bind raised it (Busy — the port is somebody else's)"""
        import platforms
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            # Linux and Windows: not a port another socket listens on, and past TIME_WAIT on a restart. macOS: none —
            # there SO_REUSEADDR lets this address's bind succeed under another program listening on *:port, and that
            # program's clients on the home network would reach the hub; TIME_WAIT is waited out by BUSY_FOR instead
            if platforms.current.APP_OS != "mac":
                platforms.current.bind_alone(srv)
            srv.bind((addr, port))
            srv.listen(32)
        except OSError as e:
            srv.close()
            raise (Busy(e) if e.errno in BUSY else e) from None
        return srv

    def bind_each(self, addrs, port):
        """listeners on each of `addrs` on `port`, one by one: an address that cannot be bound for its own reason (no
        longer on this machine — a stale name, a lease gone) is left out, the others listen. -> ({addr: socket}, busy)

        One port for all addresses — the one hello names: an address where another program holds that very port stays
        without a listener (tried again every look) while the others listen; a phone on that network goes through the
        server. Moving every address to a new port for one such network would break the others' remembered address."""
        got, busy = {}, False
        for a in addrs:
            try:
                got[a] = self.bind(a, port)
            except Busy:
                busy = True
            except OSError:
                pass
        return got, busy

    def bind_new(self, addrs, kept):
        """The first listeners of this process. The kept port first — a phone remembers it, a firewall rule names it;
        held by somebody else for BUSY_FOR seconds (by the clock, not by looks: a look comes on every write of
        connect.json too; an old process may still be leaving the port, a closed connection may sit in TIME_WAIT) — a
        new random port, kept. No port kept yet — random ones until one is free. -> {addr: socket}"""
        if kept is not None:
            got, busy = self.bind_each(addrs, kept)
            if got or not busy:
                self.busy_since = None
                if got:
                    self.port = kept
                return got
            now = self.mono()
            self.busy_since = now if self.busy_since is None else self.busy_since
            if now - self.busy_since < BUSY_FOR:
                return {}
        for _ in range(20):
            port = random.randint(*PORTS)
            got, busy = self.bind_each(addrs, port)
            if busy:
                for srv in got.values():
                    srv.close()
                continue
            if got:
                try:
                    self.keep_port(port)
                except (OSError, ValueError):   # connect.json not to be written now: no port that would not be kept
                    for srv in got.values():
                        srv.close()
                    return {}
                self.busy_since = None
                self.port = port
            return got
        return {}

    # --- the look every EVERY seconds -------------------------------------------------------------------------------
    def tick(self):
        try:   # a read that failed (too many open files) is not «switched off»: the next look reads again
            s = keys.read(self.state_dir, strict=True)
        except OSError:
            self.publish()     # the listeners go on: their status stays fresh for hello
            return
        except ValueError:   # a broken file: off, as every other reader of it takes it
            s = {}
        want = self.find() if wanted(s) else []
        for a in [a for a in self.listeners if a not in want]:
            self.close_one(a)
        new = [a for a in want if a not in self.listeners]
        if new and self.listeners:      # the port is already known: only the new addresses
            for a, srv in self.bind_each(new, self.port)[0].items():
                self.start_one(a, srv)
        elif new:
            p = (s.get("direct_ports") or {}).get(self.name) if isinstance(s.get("direct_ports"), dict) else None
            for a, srv in self.bind_new(new, p if _good_port(p) else None).items():
                self.start_one(a, srv)
        self.publish()

    def start_one(self, addr, srv):
        with self.lock:
            self.listeners[addr] = srv
            self.open.setdefault(addr, set())
        threading.Thread(target=self.accept, args=(addr, srv), daemon=True, name=f"connect-direct-{self.role}").start()

    def close_one(self, addr):
        """a gone address (or the switch off): its listener and every connection that came through it"""
        from modules.connect.link import cut
        with self.lock:
            srv = self.listeners.pop(addr, None)
            conns = self.open.pop(addr, set())
        if srv is not None:
            # a close alone leaves the socket alive while the accept thread waits in it (connections still queue, the
            # port stays taken): shutdown wakes it on Linux, the accept's timeout everywhere else
            for end in (lambda: srv.shutdown(socket.SHUT_RDWR), srv.close):
                try:
                    end()
                except OSError:
                    pass
        for sock, t in conns:
            cut(sock, t)

    def publish(self):
        """the addresses and the port into this process's status file — hello reads them (modules/connect/web.py).
        Rewritten every look while listening (its `ts` says the process is alive); with nothing to say, only on a change
        — a hub that never turned the channel on writes nothing every half minute"""
        with self.lock:
            addrs = sorted(self.listeners)
        now = {"addrs": addrs, "port": self.port} if addrs and self.port else None
        if now is None and self.published is None:
            return
        self.published = now
        self.link.set_direct(now)

    def count(self):
        with self.lock:
            for a in self.open:
                self.open[a] = {c for c in self.open[a] if c[1].fileno() != -1}
            return sum(len(v) for v in self.open.values())

    # --- a connection -----------------------------------------------------------------------------------------------
    def accept(self, addr, srv):
        srv.settimeout(ACCEPT_WAIT)
        while True:
            with self.lock:
                if self.listeners.get(addr) is not srv:
                    return   # the listener closed (close_one, close)
            try:
                c, peer = srv.accept()
            except (socket.timeout, TimeoutError):
                continue
            except OSError:
                return       # the listener closed (close_one, close)
            if not self.source_ok(peer[0]) or self.count() >= OPEN_MOST or not self.slots.acquire(blocking=False):
                try:
                    c.close()
                except OSError:
                    pass
                continue
            try:
                threading.Thread(target=self.serve, args=(addr, c), daemon=True, name="connect-direct-conn").start()
            except RuntimeError:   # no thread to be had right now: this connection is refused, the port goes on
                self.slots.release()
                try:
                    c.close()
                except OSError:
                    pass

    def serve(self, addr, c):
        try:
            got = self.link.serve_direct(c, HANDSHAKE_FOR, self.slots.release)
        except Exception:  # noqa: BLE001 — after its handshake (the slot is back): the connection only is lost
            try:
                c.close()
            except OSError:
                pass
            return
        if got is not None:
            with self.lock:
                if addr in self.open:
                    self.open[addr].add(got)
                    return
            from modules.connect.link import cut
            cut(*got)    # the address went while the handshake ran

    # --- the loop ---------------------------------------------------------------------------------------------------
    def run(self):
        """a look every EVERY seconds, and at once (within a second) when connect.json changed — the switch, a pairing,
        the channel turned off: the page's "At home, directly" shows its effect while the owner looks at it"""
        seen, last = None, None
        while not self.link.stop.is_set():
            stamp = keys.stamp(self.state_dir)
            if last is None or stamp != seen or self.link.clock() - last >= self.every:
                seen, last = stamp, self.link.clock()
                try:
                    self.tick()
                except Exception:  # noqa: BLE001 — a failed look is tried again at the next one
                    pass
                self.looks += 1
            self.link.stop.wait(1)
        self.close()

    def start(self):
        threading.Thread(target=self.run, daemon=True, name=f"connect-direct-{self.role}").start()
        return self

    def close(self):
        for a in list(self.listeners):
            self.close_one(a)
        self.publish()
