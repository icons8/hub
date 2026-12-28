"""Kept connections to one host: the previews of the icon search (modules/web/iconsearch.py) are dozens of small files, and a new
connection for each — TLS up to the owner's proxy, CONNECT, TLS up to the host — took ten times longer than the file itself.

At most `size` connections at once, in use and idle together; one idle for IDLE seconds is closed. The way out is the owner's proxy,
as everywhere (core/net.connection). An answer that breaks the limit of size, or closes the connection, ends that connection: the
rest of it can never be read as the next answer."""
import http.client
import threading
import time

from core import net

IDLE = 30     # seconds an unused connection stays open
STALE = 2     # seconds a kept connection has to begin its answer: one cut off without a word (sleep, another network) says nothing


class Pool:
    def __init__(self, host, size, port=443):
        self.host, self.port, self.size = host, port, size
        self._slots = threading.BoundedSemaphore(size)
        self._lock = threading.Lock()
        self._out = 0         # connections in use or being opened
        self._idle = []       # [(connection, idle since)], the longest unused first
        self._timer = None

    def get(self, target, timeout, limit):
        """(status, body) of GET target; OSError — no answer within `timeout` (the wait for a free connection included), a network
        failure, or a body longer than `limit`. A kept connection that failed is replaced by a new one, once."""
        end = time.monotonic() + timeout
        if not self._slots.acquire(timeout=timeout):
            raise TimeoutError("no free connection")
        try:
            with self._lock:
                self._out += 1
                conn = self._idle.pop()[0] if self._idle else None
            if conn:
                try:
                    return self._ask(conn, target, end, limit, STALE)
                except _Unanswered:
                    self._drop_idle()   # the others were most likely cut off with it
            return self._ask(self._open(end), target, end, limit, timeout)
        finally:
            self._back()

    def _back(self):
        with self._lock:
            self._out -= 1
        self._slots.release()

    def warm(self, timeout):
        """Open the connections that are missing, in the background: they are ready by the time the pictures are asked for."""
        with self._lock:
            missing = self.size - len(self._idle) - self._out
        for _ in range(missing):
            threading.Thread(target=self._warm, args=(timeout,), daemon=True).start()

    def _warm(self, timeout):
        if not self._slots.acquire(blocking=False):   # all in use: they stay open afterwards
            return
        with self._lock:
            full = len(self._idle) + self._out >= self.size
            self._out += 1
        try:
            if not full:
                self._keep(self._open(time.monotonic() + timeout))
        except OSError:
            pass   # the request itself will say so
        finally:
            self._back()

    def _open(self, end):
        try:
            conn = net.connection("https", self.host, self.port, _left(end))
            if conn.sock is None:   # a proxy on TLS: net.connection has already connected
                conn.connect()
            return conn
        except (http.client.HTTPException, ValueError, TypeError) as e:   # a proxy setting that is not an address, too
            raise OSError(type(e).__name__) from e

    def _ask(self, conn, target, end, limit, first):
        """One request over conn, which is kept or closed after it; `first` — the wait for the beginning of the answer."""
        whole = False
        try:
            try:
                conn.sock.settimeout(min(first, _left(end)))
                conn.request("GET", target)
                sock = conn.sock   # an answer that closes the connection takes it off conn; its body is still to be read
                resp = conn.getresponse()
            except (OSError, http.client.HTTPException) as e:
                raise _Unanswered(type(e).__name__) from e
            body = b""
            try:
                while len(body) <= limit and not resp.isclosed() and resp.length != 0:   # piece by piece: `end` is for the whole answer, a socket's timeout is for each read
                    sock.settimeout(_left(end))
                    piece = resp.read1(limit + 1 - len(body))
                    if not piece:
                        break
                    body += piece
            except http.client.HTTPException as e:   # the answer broke off
                raise OSError(type(e).__name__) from e
            if len(body) > limit or resp.length:   # length: what was promised and has not come (http.client is silent about it)
                raise OSError("the answer is too long" if len(body) > limit else "the answer broke off")
            resp.close()
            whole = not resp.will_close and conn.sock is not None
            return resp.status, body
        finally:
            if whole:
                self._keep(conn)
            else:
                conn.close()

    def _keep(self, conn):
        with self._lock:
            self._idle.append((conn, time.monotonic()))
            self._later()

    def _later(self):   # under the lock
        if self._idle and not self._timer:
            self._timer = threading.Timer(max(0.0, self._idle[0][1] + IDLE - time.monotonic()), self._sweep)
            self._timer.daemon = True
            self._timer.start()

    def _sweep(self):
        with self._lock:
            old = time.monotonic() - IDLE
            gone = [c for c, since in self._idle if since <= old]
            self._idle = [x for x in self._idle if x[1] > old]
            self._timer = None
            self._later()
        for conn in gone:
            conn.close()

    def _drop_idle(self):
        with self._lock:
            gone, self._idle = self._idle, []
        for conn, _ in gone:
            conn.close()


class _Unanswered(OSError):
    """The connection gave no answer at all: safe to ask again over a new one."""


def _left(end):
    left = end - time.monotonic()
    if left <= 0:
        raise TimeoutError("out of time")
    return left
