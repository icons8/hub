"""Pushes to a paired phone through the hub-connect server (spec d3121692 §3.7, §4.6).

The core's push module (modules/web/push.py) decides what to send and when, as for the direct APNs path; for a token a
paired phone registered through the channel it hands the push here. The whole push — the reconciliation object the
app knows (rev, key, kind, closed, open, card) and the text of the banner — is sealed for the phone's own X25519 key
with HPKE (RFC 9180 base mode, the suite of the hub bus: DHKEM(X25519, HKDF-SHA256), HKDF-SHA256, ChaCha20-Poly1305),
`info` = "hub-connect-v1 push|<route>|<device>". The server, Apple and Google see only the envelope: the token, the
platform, alert or clear, the collapse key, the expiry and the sealed block `h`. The phone's notification extension
opens it; anything it cannot open shows as "New in the hub". `id` and `ts` inside stop a replayed old push.
"""
import base64
import hashlib
import http.client
import json
import secrets
import time

from modules.connect import keys

INFO = "hub-connect-v1 push|{route}|{device}"
SEALED_MAX = 2048            # the sealed block in bytes: base64url ≤ 2732, the APNs body ≤ 4096 with the envelope
OVERHEAD = 32 + 16           # the encapsulated X25519 key and the AEAD tag
EXPIRE = 24 * 3600


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def plain(hub, alert=None, now=None, name="", pid=None):
    """What the phone opens: the push module's `hub` object, an id (`pid` — the push's own, one for all its tries) and the
    time, the hub's name, the banner's title, body and where a press leads. Fitted into SEALED_MAX: first `open` goes, then
    the oldest `closed`, then the body is cut."""
    now = time.time() if now is None else now
    p = {"v": 1, "id": pid or secrets.token_hex(16), "ts": int(now), "name": name, "hub": dict(hub)}
    if alert is not None:
        p.update(title=str(alert.get("title") or ""), body=str(alert.get("body") or ""))
        if alert.get("session"):
            card = str(alert.get("card") or "").removeprefix("q")   # the core's asks carry "q474", a number may come
            p["url"] = f"#/s/{alert['session']}" + (f"/q{card}" if card else "")
    room = SEALED_MAX - OVERHEAD
    size = lambda: len(json.dumps(p, ensure_ascii=False, separators=(",", ":")).encode())   # noqa: E731
    if size() > room:
        p["hub"].pop("open", None)
    while size() > room and p["hub"].get("closed"):
        p["hub"]["closed"] = p["hub"]["closed"][1:]
    while size() > room and p.get("body"):
        p["body"] = p["body"][:max(0, len(p["body"]) - 64)]
    return p


def seal(state_dir, push_key, data, device):
    """the sealed block `h` (base64url) of `data` for the device's push key (base64url, 32 bytes of X25519)"""
    from core import bus
    lib = bus.crypto(state_dir)
    pk = lib.x25519.X25519PublicKey.from_public_bytes(b64d(push_key))
    info = INFO.format(route=keys.route(state_dir), device=device).encode()
    blob = lib.suite.encrypt(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode(), pk, info=info)
    if len(blob) > SEALED_MAX:
        raise ValueError("sealed push too long")
    return b64e(blob)


def envelope(meta, kind, key, h, now=None):
    """the body of POST /<shard>/v1/push: nothing in it the server could read the push by"""
    now = time.time() if now is None else now
    return {"token": meta["token"], "platform": meta.get("platform") or "fcm",
            "env": "sandbox" if meta.get("env") == "sandbox" else "production",
            "kind": "alert" if kind == "alert" else "clear",
            "collapse": hashlib.sha256(str(key or "").encode()).hexdigest()[:16] if key else None,
            "expires": int(now + EXPIRE) if kind == "alert" else 0, "h": h}


def theirs(answer):
    """a 5xx that is Apple's or Google's word on this push, said with its code: the server did its part, the other one
    would get the same. Not theirs: no code (the entrance's own answer), no way to them from this server ("network"), no
    key on it ("…_off") or a key they do not take"""
    code = str((answer.get("code") or "") if isinstance(answer, dict) else "")
    return bool(code) and code != "network" and not code.endswith("_off") and "ProviderToken" not in str(answer.get("reason"))


def post(state_dir, body, dial=None):
    """-> (status, answer) of the server in use (servers.current: the one chosen in Settings, or the temporary one); the
    request signed by the hub's key as every request of the channel. No other server is tried: one that does not answer is
    offered to be switched (modules/connect/watch.py), so each outcome is counted there"""
    from modules.connect import link, servers, watch
    now = servers.current(keys.read(state_dir))
    d = dial or link.Dial(now["url"], now["shard"])
    key, _ = keys.identity(state_dir)
    ok = said = False
    try:
        status, answer = d.post(key, f"/{d.shard}/v1/push", json.dumps(body, separators=(",", ":")).encode())
        ok, said = 0 < status < 500 or theirs(answer), isinstance(answer, dict) and bool(answer.get("code"))
        return status, answer
    finally:
        if hasattr(watch, "refused"):
            watch.pushed(state_dir, d.shard, ok, body.get("platform"))
            if said and not ok:
                watch.refused(state_dir, d.shard)
        else:   # a page process started before this file: its watch knows neither
            watch.pushed(state_dir, d.shard, ok)


def device_key(state_dir, device):
    """the push key the device gave at pairing, or None (revoked, or it gave none); a read that failed raises (OSError,
    ValueError) — it says nothing of the device"""
    s = keys.read(state_dir, strict=True)
    d = s["devices"].get(device) if s.get("enabled") else None
    return (d or {}).get("push_key")


def send(state_dir, meta, hub, kind, alert=None, now=None, dial=None):
    """One push for one token registered through the channel (meta["push_id"] — its id, the push module's). -> (code,
    text): 200 — taken; 410 — the token is no longer valid (unregistered) or the device is gone; 0 and "unsent" or "no
    answer" — the server did not send it, surely or perhaps (modules/web/pushwait.py: it waits for the server); anything
    else — the push module's usual handling."""
    try:
        pk = device_key(state_dir, meta.get("device"))
    except (OSError, ValueError) as e:   # not a 410: the token stays, the push module tries again as on a lost answer
        return 0, f"connect.json: {type(e).__name__}"
    if not pk:
        return 410, "device"
    from modules.connect import link
    data = plain(hub, alert if kind == "alert" else None, now, link.hub_name(state_dir), meta.get("push_id"))
    h = seal(state_dir, pk, data, meta["device"])
    try:
        status, answer = post(state_dir, envelope(meta, kind, hub.get("key"), h, now), dial)
    except (OSError, http.client.HTTPException) as e:
        return 0, "unsent" if isinstance(e, getattr(link, "NotSent", ())) else "no answer"
    code = (answer or {}).get("code") if isinstance(answer, dict) else None
    if status >= 500 and not theirs(answer):
        # "network" may be Apple's answer that did not come: a push that went. An Android drops the repeats, an iPhone rings
        return 0, "no answer" if status == 504 or code == "network" and meta.get("platform") == "apns" else "unsent"
    if code == "unregistered":
        return 410, code
    return status, code or ""
