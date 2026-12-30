"""hub-connect on the hub's side: its keys, its certificates, the paired devices (spec d3121692 §3, §4.1).

In the settings folder (next to hub.json), the folder `connect/` (0700), every key 0600:
- id.key — Ed25519: the hub proves to the hub-connect server that the route is its own; the route is
  base32(SHA-256(public key))[:26];
- tls.key, tls.crt — ECDSA P-256 and a self-signed certificate for the hub's two names; the SHA-256 of its public key
  (SPKI) is `k` in the QR code — the phone pins it, no certificate authority is trusted;
- devices.key, devices.crt — the hub's own authority for devices: it signs a phone's certificate at pairing and the
  hub's TLS server accepts only certificates it signed.
connect.json (settings folder, 0600): on or off, the server's address, the devices (name, model, system, when paired,
last seen, the push key), the one pairing code waiting (its hash, its term, the failed tries), and the direct path at
home (spec d3212826): `direct` (true — on; a pairing sets it when absent) and `direct_ports` (each process's port).

Nothing here goes to the journal, a snapshot or an export without secrets, or to other modules.
"""
import base64
import contextlib
import datetime
import hashlib
import hmac
import json
import os
import secrets
import sys
import time

from core import catalog, cryptolib
from modules.connect import models

V = 1
DIR = "connect"
SETTINGS = "connect.json"
STATUS = "connect-status.json"         # in the state folder: on line or not, since when, the last error
# a pairing code lives two minutes: the link to the app's "Pair with …?" and its request take well under a second on the
# stands (a few seconds with a cold start through the server), the rest is the person's — the camera, reading, the tap;
# a code that leaked has that long, and a new QR voids it at once
PAIR_FOR = 120
PAIR_FAILS = (5, 600)                 # five wrong codes in ten minutes close pairing for ten minutes
CERT_DAYS = 3650
NAME_MAX = 80


def lib(state_dir):
    """The cryptography library (the same one, and the same way, the bus uses)."""
    cryptolib.use_pylib(state_dir, cryptolib.BUS_MIN)
    try:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec, ed25519
        from cryptography.x509.oid import NameOID
    except ImportError as e:
        raise cryptolib.Unavailable("no_lib", f"no cryptography: {e}") from None
    import types
    return types.SimpleNamespace(x509=x509, hashes=hashes, ser=serialization, ec=ec, ed25519=ed25519, NameOID=NameOID)


def settings_dir(state_dir):
    return os.path.dirname(catalog.config_path(state_dir))


def key_dir(state_dir):
    return os.path.join(settings_dir(state_dir), DIR)


def settings_path(state_dir):
    return os.path.join(settings_dir(state_dir), SETTINGS)


def status_path(state_dir):
    return os.path.join(state_dir, STATUS)


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def b32id(data):
    return base64.b32encode(hashlib.sha256(data).digest()).decode().lower()[:26]


# --- settings -------------------------------------------------------------------------------------------------------
def read(state_dir, strict=False):
    """connect.json with its defaults. strict — for whoever writes it back or drops by it (editing, the push tokens):
    only a missing file is a fresh one; a read that failed (too many open files, a broken file) raises, so that the
    defaults are not written over the paired phones."""
    try:
        with open(settings_path(state_dir), encoding="utf-8") as f:
            s = json.load(f)
    except FileNotFoundError:
        s = {}
    except (OSError, ValueError):
        if strict:
            raise
        s = {}
    if not isinstance(s, dict):
        if strict:
            raise ValueError(f"{SETTINGS} is not an object")
        s = {}
    s.setdefault("v", V)
    s.setdefault("enabled", False)
    s.setdefault("server", None)
    if not isinstance(s.get("devices"), dict):
        s["devices"] = {}
    return s


def write(state_dir, s):
    os.makedirs(settings_dir(state_dir), exist_ok=True)
    catalog.write_private(settings_path(state_dir), s)


@contextlib.contextmanager
def editing(state_dir):
    """connect.json read and written whole under a lock: the page, Files, the bot and the CLI change it, and a stale copy
    written back must not bring an unpaired device back or make a spent pairing code good again"""
    import platforms
    os.makedirs(settings_dir(state_dir), exist_ok=True)
    with platforms.current.exclusive(settings_path(state_dir) + ".lock", timeout=10):
        try:
            s = read(state_dir, strict=True)   # a read that failed (OSError) raises: nothing is written over the file
        except ValueError:
            # a broken file stays aside for a look (connect.json.broken-<time>) and the channel starts afresh, as
            # before: a file nobody can read would otherwise refuse every edit, «Reset the keys» too
            aside = f"{settings_path(state_dir)}.broken-{int(time.time())}"
            platforms.current.replace(settings_path(state_dir), aside)
            print(f"connect: {SETTINGS} could not be parsed, kept as {os.path.basename(aside)}; the channel starts "
                  "afresh (pair the phones again)", file=sys.stderr, flush=True)
            s = read(state_dir, strict=True)
        before = json.dumps(s, sort_keys=True)
        yield s
        if json.dumps(s, sort_keys=True) != before:   # unchanged — not written: the processes do not re-read for nothing
            write(state_dir, s)


def stamp(state_dir):
    """(mtime_ns, size) of connect.json: the processes re-read devices when it changes (a revocation within a second)"""
    try:
        st = os.stat(settings_path(state_dir))
        return st.st_mtime_ns, st.st_size
    except OSError:
        return None


# --- keys and certificates ------------------------------------------------------------------------------------------
def _write_key(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def _pem_key(c, k):
    return k.private_bytes(c.ser.Encoding.PEM, c.ser.PrivateFormat.PKCS8, c.ser.NoEncryption())


def _name(c, cn):
    return c.x509.Name([c.x509.NameAttribute(c.NameOID.COMMON_NAME, cn)])


def _cert(c, subject, pub, issuer, issuer_key, ca=False, sans=(), days=CERT_DAYS):
    now = datetime.datetime.now(datetime.timezone.utc)
    b = (c.x509.CertificateBuilder().subject_name(_name(c, subject)).issuer_name(_name(c, issuer)).public_key(pub)
         .serial_number(c.x509.random_serial_number()).not_valid_before(now - datetime.timedelta(minutes=10))
         .not_valid_after(now + datetime.timedelta(days=days))
         .add_extension(c.x509.BasicConstraints(ca=ca, path_length=0 if ca else None), critical=True))
    if sans:
        b = b.add_extension(c.x509.SubjectAlternativeName([c.x509.DNSName(s) for s in sans]), critical=False)
    if ca:
        b = b.add_extension(c.x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                            data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                            crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
    else:
        b = b.add_extension(c.x509.ExtendedKeyUsage([c.x509.oid.ExtendedKeyUsageOID.CLIENT_AUTH if issuer == "devices"
                                                     else c.x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
    return b.sign(issuer_key, c.hashes.SHA256())


def path(state_dir, name):
    return os.path.join(key_dir(state_dir), name)


def ensure(state_dir, shard_host=None):
    """Make what is missing: the identity key, the TLS key and certificate, the devices' authority. The route never
    changes once the identity key is there. -> the route."""
    c = lib(state_dir)
    d = key_dir(state_dir)
    import platforms
    platforms.current.makedirs_private(d)
    if not os.path.exists(path(state_dir, "id.key")):
        k = c.ed25519.Ed25519PrivateKey.generate()
        _write_key(path(state_dir, "id.key"), _pem_key(c, k))
    r = route(state_dir)
    if not os.path.exists(path(state_dir, "tls.crt")) or not os.path.exists(path(state_dir, "tls.key")):
        new_tls(state_dir, r, shard_host)
    if not os.path.exists(path(state_dir, "devices.crt")) or not os.path.exists(path(state_dir, "devices.key")):
        k = c.ec.generate_private_key(c.ec.SECP256R1())
        _write_key(path(state_dir, "devices.key"), _pem_key(c, k))
        crt = _cert(c, "devices", k.public_key(), "devices", k, ca=True)
        _write_key(path(state_dir, "devices.crt"), crt.public_bytes(c.ser.Encoding.PEM))
    return r


def new_tls(state_dir, r=None, shard_host=None):
    c = lib(state_dir)
    r = r or route(state_dir)
    k = c.ec.generate_private_key(c.ec.SECP256R1())
    sans = [f"{r}.{shard_host}", f"{r}-f.{shard_host}"] if shard_host else [f"{r}.hub-connect", f"{r}-f.hub-connect"]
    crt = _cert(c, r, k.public_key(), r, k, sans=sans)
    _write_key(path(state_dir, "tls.key"), _pem_key(c, k))
    _write_key(path(state_dir, "tls.crt"), crt.public_bytes(c.ser.Encoding.PEM))


def identity(state_dir):
    """(the Ed25519 private key object, its raw public key)"""
    c = lib(state_dir)
    with open(path(state_dir, "id.key"), "rb") as f:
        k = c.ser.load_pem_private_key(f.read(), None)
    pub = k.public_key().public_bytes(c.ser.Encoding.Raw, c.ser.PublicFormat.Raw)
    return k, pub


def route(state_dir):
    return b32id(identity(state_dir)[1])


def spki(state_dir, der):
    c = lib(state_dir)
    cert = c.x509.load_der_x509_certificate(der)
    return cert.public_key().public_bytes(c.ser.Encoding.DER, c.ser.PublicFormat.SubjectPublicKeyInfo)


def pin(state_dir):
    """`k` of the QR code: base64url of SHA-256 of the hub certificate's public key"""
    c = lib(state_dir)
    with open(path(state_dir, "tls.crt"), "rb") as f:
        cert = c.x509.load_pem_x509_certificate(f.read())
    return b64e(hashlib.sha256(cert.public_key().public_bytes(c.ser.Encoding.DER,
                                                              c.ser.PublicFormat.SubjectPublicKeyInfo)).digest())


def device_of(state_dir, der):
    """the device id of a client certificate (DER): base32 of SHA-256 of its public key, 26 letters"""
    return b32id(spki(state_dir, der))


def sign_device(state_dir, csr_pem):
    """A device's certificate for its CSR: the key must be P-256 and the CSR signed by it. -> (device id, cert PEM)"""
    c = lib(state_dir)
    csr = c.x509.load_pem_x509_csr(csr_pem.encode() if isinstance(csr_pem, str) else csr_pem)
    if not csr.is_signature_valid:
        raise ValueError("csr signature")
    pub = csr.public_key()
    if not isinstance(pub, c.ec.EllipticCurvePublicKey) or pub.curve.name != "secp256r1":
        raise ValueError("csr key")
    with open(path(state_dir, "devices.key"), "rb") as f:
        ca_key = c.ser.load_pem_private_key(f.read(), None)
    der_pub = pub.public_bytes(c.ser.Encoding.DER, c.ser.PublicFormat.SubjectPublicKeyInfo)
    dev = b32id(der_pub)
    crt = _cert(c, dev, pub, "devices", ca_key)
    return dev, crt.public_bytes(c.ser.Encoding.PEM).decode()


def reset(state_dir, shard_host=None):
    """«Reset the keys»: a new TLS key (`k` changes, every phone must pair again), a new devices' authority, no devices.
    The route stays — the identity key is not touched (spec §3.8)."""
    for name in ("tls.key", "tls.crt", "devices.key", "devices.crt"):
        try:
            os.remove(path(state_dir, name))
        except OSError:
            pass
    with editing(state_dir) as s:
        s["devices"] = {}
        s.pop("pair", None)
    return ensure(state_dir, shard_host)


# --- the server's address -------------------------------------------------------------------------------------------
PAGES_FILE = "/v1/connect.json"   # the open build's pages: {"server": "https://…"} (the pages do not carry it yet)


def good_url(url):
    """https to any host; http only to this machine (a test stand)"""
    from urllib.parse import urlsplit
    if not isinstance(url, str):     # a list or a number from a file or a page: no address
        return False
    try:
        u = urlsplit(url or "")
    except ValueError:
        return False
    return bool(u.hostname) and (u.scheme == "https" or u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost")) \
        and not u.path.strip("/") and not u.query and not u.username


_pages = {}   # state dir -> the address the open build's pages named, once found (read_pages)


def read_pages(state_dir):
    """The open build's pages this hub was installed from (v1/connect.json, next to the public relay's line): asked
    only when the owner turns the channel on (`hub remote connect on`, "Pair a phone"), never on a view or at a
    start — a module off by default sends nothing out — and only by a hub installed from them (a hub from git or of
    the team build has no pages). A found address is kept for the process; a miss is asked again at the next `on`."""
    if _pages.get(state_dir):
        return _pages[state_dir]
    got = None
    try:
        from core import busflow, fetch
        base = busflow._source(state_dir)
        if base:
            status, body = fetch.small(base + PAGES_FILE, allow=lambda u: fetch.asset_ok(u, base), timeout=10)
            got = json.loads(body.decode("utf-8")).get("server") if status == 200 else None
    except Exception:  # noqa: BLE001 — no pages, no network, a wrong answer: no address
        got = None
    if good_url(got):
        _pages[state_dir] = got.rstrip("/")
    return _pages.get(state_dir)


def known_server(state_dir, s=None):
    """(the hub-connect server's address, where it came from) or (None, None), with no network. No address is written
    in the core (spec d3121692 §18, decision 5): the owner's `hub remote connect server <url>`; else the company build's
    defaults (modules/private.json of its embed, "connect"); else what the pages named, when this process has read
    them (read_pages)."""
    s = read(state_dir) if s is None else s
    if good_url(s.get("server")):
        return s["server"].rstrip("/"), "set"
    from core import embed
    try:
        with open(embed.file("modules/private.json") or "", encoding="utf-8") as f:
            got = json.load(f).get("connect")
        if good_url(got):
            return got.rstrip("/"), "build"
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    if _pages.get(state_dir):
        return _pages[state_dir], "pages"
    return None, None


def server_of(state_dir):
    """known_server, asking the pages when this process has not yet (turning the channel on)"""
    got = known_server(state_dir)
    if got[0] is None and read_pages(state_dir):
        return _pages[state_dir], "pages"
    return got


def available(state_dir):
    """Whether the module has anything to show on this hub: on, a paired device, or a server it knows (no network).
    A hub with none of them shows no "Devices" section and no /devices in Telegram."""
    s = read(state_dir)
    return bool(s.get("enabled") or s["devices"] or known_server(state_dir, s)[0])


# --- pairing --------------------------------------------------------------------------------------------------------
def new_code(state_dir, now=None):
    """A one-time pairing code for the QR (128 bits); only its hash is kept. -> (code, until)"""
    now = time.time() if now is None else now
    code = secrets.token_urlsafe(16)
    with editing(state_dir) as s:
        fails = [t for t in (s.get("pair") or {}).get("fails", []) if t > now - PAIR_FAILS[1]]
        s["pair"] = {"hash": hashlib.sha256(code.encode()).hexdigest(), "until": now + PAIR_FOR, "fails": fails}
    return code, now + PAIR_FOR


def add_device(s, dev, body, push_key, now):
    """a device that has just paired, into the settings `s`: what it said of itself, and the direct path at home"""
    d = s["devices"][dev] = {
        "name": str(body.get("name") or "")[:NAME_MAX], "model": str(body.get("model") or "")[:NAME_MAX],
        "os": str(body.get("os") or "")[:NAME_MAX], "paired": int(now), "last": int(now), "push_key": push_key}
    # a pairing turns the direct path at home on (spec d3212826 §4.6) unless the owner turned it off: a hub whose
    # phones were paired before it has no field and opens no port by an update alone. A Mac has no use for the port
    if not models.is_mac(d):
        s.setdefault("direct", True)


def pair(state_dir, body, now=None):
    """POST /connect/v1/pair from a phone without a device certificate. -> (status, answer). On success the device is
    written to connect.json and the code is spent."""
    now = time.time() if now is None else now
    push_key = body.get("push_key") if isinstance(body, dict) else None
    if push_key is not None:
        try:
            raw = base64.urlsafe_b64decode(push_key + "=" * (-len(push_key) % 4))
        except (ValueError, TypeError):
            raw = b""
        if len(raw) != 32:
            return 400, {"code": "bad_request"}
    with editing(state_dir) as s:       # the check and the spending of the code — one step for every process
        if not s.get("enabled"):
            return 403, {"code": "pair_token"}    # turned off: no code is good (turn_off drops the one waiting)
        p = s.get("pair") or {}
        fails = [t for t in p.get("fails", []) if t > now - PAIR_FAILS[1]]
        if len(fails) >= PAIR_FAILS[0]:
            return 429, {"code": "pair_rate"}
        token = body.get("token") if isinstance(body, dict) else None
        good = (isinstance(token, str) and p.get("hash") and now <= p.get("until", 0)
                and hmac.compare_digest(hashlib.sha256(token.encode()).hexdigest(), p["hash"]))
        if not good:
            p["fails"] = fails + [now]
            s["pair"] = p
            return 403, {"code": "pair_token"}
        try:
            dev, cert = sign_device(state_dir, body.get("csr") or "")
        except (ValueError, TypeError):
            return 400, {"code": "bad_request"}
        add_device(s, dev, body, push_key, now)
        s.pop("pair", None)                           # spent: one code, one device
    return 200, {"device": dev, "cert": cert}


def revoke(state_dir, dev):
    with editing(state_dir) as s:
        if dev not in s["devices"]:
            return False
        del s["devices"][dev]
    return True
