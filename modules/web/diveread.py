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
CWDS = 60          # folders a name without its folder is looked for in
# Files that are keys by their kind. "Files" shows them to the owner; the model is not given them: the mask knows a key by
# its look, and a password in such a file has none
KEYS = re.compile(r"(?i)^(.*\.env([._-].*)?|\.envrc|.*\.(pem|key|p12|pfx|jks|keystore|kdbx|keytab|tfvars)|.*\.tfstate(\..*)?|"
                  r"id_(rsa|dsa|ecdsa|ed25519)(\.(?!pub$).*)?|\.netrc|\.npmrc|\.pypirc|\.pgpass|\.my\.cnf|\.htpasswd|\.git-credentials|\.?vault[_-]pass(word)?(\..*)?|"
                  r"credentials(\..*)?|secrets?(\..*)?|.*(credential|secret)s?([._-].*)?\.(json|ya?ml|toml|ini|cfg|conf|config|properties|xml|txt|csv|env)|.*(credential|secret)s?|client_secret.*\.json|service-account.*\.json|auth\.json)$")
BACKUP = re.compile(r"(?i)(\.(bak|old|orig|save|swp)|~)+$")   # a copy of a file of keys is one too
KEY_FOLDERS = {".ssh", ".aws", ".gnupg", ".kube", ".docker"}


LINE = re.compile(r"(:\d+(-\d+)?(:\d+)?|#L\d+(-L?\d+)?)$")   # the lines a session points at: "a.py:12", "a.py:12-20", "a.py#L3"


def keys(*paths):
    """One of the names a file goes by - the one it was asked for by, the one it really has (a link) - is that of a file of
    keys."""
    for path in paths:
        parts = str(path or "").replace("\\", "/").split("/")
        if KEYS.match(BACKUP.sub("", parts[-1])) or any(p.lower() in KEY_FOLDERS for p in parts[:-1]):
            return True
    return False


def _find(web, path, cwds):
    """-> ((root, inner path), the real path) of the file as "Files" opens it, or (None, None). cwds - the folders a name
    without its folder is looked for in, in their order: that of the session on the screen, then those of the others (the
    one that named the file is among them). A path that ends in a line ("a.py:12") is the file."""
    from modules.files import netpaths, paths
    from modules.files.server import Files
    if not isinstance(path, str) or not 0 < len(path) <= PATH_MAX:
        return None, None
    cfg = web.config()
    files = Files(config=lambda: cfg, state_dir=web.state_dir)
    projects = [p.get("path") for p in (cfg.get("projects") or {}).values() if isinstance(p, dict)]
    for name in dict.fromkeys((path, LINE.sub("", path))):
        kept = netpaths.kept(name, lambda: files.roots(False)) if name else None
        for cwd in (cwds or [""]) if kept else ():
            found = paths.resolve(kept, cwd or None, None, [os.path.dirname(catalog.config_path(web.state_dir))], projects)
            hit = files.locate(found, False) if found else None
            real = files.resolve(hit[0], hit[1], False) if hit else None
            if real:
                return hit, real
    return None, None


def read(web, path, cwd=""):
    """-> {ok: True, name, place, text, cut, open} (place - whose file it is and where: "<root>/<path>", the root a project
    or a session's folder by its name; open - that place in "Files", "#/<root>/<path>") | {ok: False, why}: none - no
    such file that "Files" opens; folder; keys - a file of keys by its kind; binary - not a text. cwd - a folder, or a list
    of them (_find)."""
    cwds = [c for c in (cwd if isinstance(cwd, list) else [cwd]) if isinstance(c, str)][:CWDS]
    hit, real = _find(web, path, cwds)
    if not real:
        return {"ok": False, "why": "none"}
    if os.path.isdir(real) or keys(real, hit[1], path):   # by the name it has, and by the one it was asked for by (a link)
        return {"ok": False, "why": "folder" if os.path.isdir(real) else "keys"}
    if not os.path.isfile(real):   # a named pipe, a device: opening one waits for ever
        return {"ok": False, "why": "none"}
    try:
        with open(real, "rb") as f:
            raw = f.read(BYTES + 1)
    except OSError:
        return {"ok": False, "why": "none"}
    if b"\0" in raw[:8192]:
        return {"ok": False, "why": "binary"}
    text = redact.mask(raw[:BYTES].decode("utf-8", "replace"))
    return {"ok": True, "name": os.path.basename(real), "place": f"{hit[0]}/{hit[1]}", "text": text[:MOST], "cut": len(raw) > BYTES or len(text) > MOST,
            "open": f"#/{quote(hit[0])}/{quote(hit[1])}"}
