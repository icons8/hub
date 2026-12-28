"""A file for the model of voice control: "open that file and tell me what is in it". Only what "Files" itself would
open - the same roots and the same refusals (modules/files/server.py: no way outside a root, into hidden files or through
links that lead out), found the way the page finds a path a session wrote (modules/files/paths.py). The text goes to the
model under the mask of keys, cut to MOST characters, as data: nothing in it is said to the model
(modules/voice/decide.py request). Nothing is written, and it leaves the machine only to where the feeds of the sessions
already go - the model that holds the conversation."""
import os
import re
from urllib.parse import quote

from core import catalog, redact

MOST = 20_000       # characters of a file the model is given
BYTES = 200_000     # bytes of it read at all
PATH_MAX = 1000
# Files that are keys by their kind. "Files" shows them to the owner; the model is not given them: the mask knows a key by
# its look, and a password in such a file has none
KEYS = re.compile(r"(?i)^(\.env(\..*)?|.*\.(pem|key|p12|pfx|jks|keystore|kdbx)|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|\.netrc|\.npmrc|\.pypirc|"
                  r"credentials(\..*)?|secrets?(\..*)?|auth\.json)$")
KEY_FOLDERS = {".ssh", ".aws", ".gnupg", ".kube", ".docker"}


def keys(real):
    parts = real.replace("\\", "/").split("/")
    return bool(KEYS.match(parts[-1])) or any(p.lower() in KEY_FOLDERS for p in parts[:-1])


def _find(web, path, cwd):
    """-> ((root, inner path), the real path) of the file as "Files" opens it, or (None, None)."""
    from modules.files import netpaths, paths
    from modules.files.server import Files
    if not isinstance(path, str) or not 0 < len(path) <= PATH_MAX or not isinstance(cwd, str):
        return None, None
    cfg = web.config()
    files = Files(config=lambda: cfg, state_dir=web.state_dir)
    projects = [p.get("path") for p in (cfg.get("projects") or {}).values() if isinstance(p, dict)]
    kept = netpaths.kept(path, lambda: files.roots(False))
    found = paths.resolve(kept, cwd or None, None, [os.path.dirname(catalog.config_path(web.state_dir))], projects) if kept else None
    hit = files.locate(found, False) if found else None
    return (hit, files.resolve(hit[0], hit[1], False)) if hit else (None, None)


def read(web, path, cwd=""):
    """-> {ok: True, name, text, cut, open} (open - its place in "Files", "#/<root>/<path>") | {ok: False, why}: none - no
    such file that "Files" opens; folder; keys - a file of keys by its kind; binary - not a text."""
    hit, real = _find(web, path, cwd)
    if not real:
        return {"ok": False, "why": "none"}
    if os.path.isdir(real) or keys(real):
        return {"ok": False, "why": "folder" if os.path.isdir(real) else "keys"}
    try:
        with open(real, "rb") as f:
            raw = f.read(BYTES + 1)
    except OSError:
        return {"ok": False, "why": "none"}
    if b"\0" in raw[:8192]:
        return {"ok": False, "why": "binary"}
    text = redact.mask(raw[:BYTES].decode("utf-8", "replace"))
    return {"ok": True, "name": os.path.basename(real), "text": text[:MOST], "cut": len(raw) > BYTES or len(text) > MOST,
            "open": f"#/{quote(hit[0])}/{quote(hit[1])}"}
