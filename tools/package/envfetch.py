"""The parts an environment does not hand on, downloaded from their authors when it is installed (owner 2026-12-04:
nothing that is not ours to hand on goes into the package; git — "why carry its code and grow the package?"): git —
dugite-native's build for a Mac, Git for Windows for Windows (versions.json "install"). The factory names them in the
environment's fetch.json ({"parts": {part: {url, sha256, size, version, dest, drop, msys, append}}}, build.at_install);
this downloads each by its pinned sha256 and size and unpacks it where it goes, before the hub runs:

    install.py prepare — the one-line install, the update's new environment, a Mac app's environment from its seed
    app.py install     — Setup.exe (Windows), through app.fetch_parts (msys's links made as msys's own files)

Windows: an address whose certificate this Python refuses is asked by Windows' own curl.exe (ByWindows): the stores
Python reads may hold an old copy of a root and lack the one Windows would fetch when asked. An environment built before
2026-12-28 has no such way here: deploy/oneline/wintls.py runs its installer with it.

It lies in the environment folder next to install.py and, like it, is frozen at build time. The stdlib only; nothing
of the hub. What it says goes to tell(text): a line per step, and "<part>: <N>%" while a download runs (an installer's
screen can show it)."""
import fnmatch
import hashlib
import json
import os
import shutil
import ssl
import subprocess
import sys
import tarfile
import urllib.error
import urllib.parse
import urllib.request

FETCH = "fetch.json"
FETCHED = ".agents-hub-fetched"   # in a part's folder: its archive's sha256 — the part is whole
TRIES = 3
STEP = 10   # percent between two lines of progress


# --- by Windows (the same in deploy/oneline/wintls.py) ---
class ByWindows:
    """The bytes of an https address from Windows' own curl.exe, read as a response of urlopen is."""

    def __init__(self, url, refused):
        self.refused = refused
        env = dict(os.environ)
        proxy = urllib.request.getproxies().get("https")   # Windows' settings too: curl.exe reads the environment alone
        if proxy and not urllib.request.proxy_bypass(urllib.parse.urlsplit(url).netloc):
            env["HTTPS_PROXY"] = proxy
        # -q: nobody's .curlrc (it may switch the check of certificates off)
        curl = [os.path.join(os.environ["SystemRoot"], "System32", "curl.exe"), "-q"]
        quiet = {"env": env, "stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
                 "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
        # a list of revoked certificates that is not named or does not answer (a network that inspects TLS) is no refusal,
        # as in a browser; one that names the certificate is. A curl.exe before 7.70 has no such flag and goes without
        soft = ["--ssl-revoke-best-effort"]
        if subprocess.run([*curl, *soft, "--version"], **quiet).returncode:
            soft = []
        # an address with no byte for a minute ends
        self.curl = subprocess.Popen(
            [*curl, *soft, "-sS", "--fail", "--location", "--proto", "=https", "--proto-redir", "=https",
             "--connect-timeout", "60", "--speed-limit", "1", "--speed-time", "60", url], **quiet)

    def read(self, n=-1):
        block = self.curl.stdout.read(n)
        if not block and self.curl.wait():
            said = self.curl.stderr.read().decode("utf-8", "replace").strip()
            raise OSError(f"{self.refused}; Windows' curl.exe: {said or f'exit code {self.curl.returncode}'}")
        return block

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.curl.kill()
        self.curl.communicate()


def open_url(req, timeout, plain):
    """plain(req, timeout=timeout) - urlopen; an https address whose TLS it refuses comes by Windows (ByWindows)."""
    try:
        return plain(req, timeout=timeout)
    except OSError as e:
        why = e.reason if isinstance(e, urllib.error.URLError) else e
        if not isinstance(why, ssl.SSLError) or not os.environ.get("SystemRoot"):
            raise
        try:
            got = ByWindows(req.full_url, why)
        except OSError:   # no curl.exe (Windows before 10 1803)
            raise e from None
        print(f"Python refused the address ({why}): Windows' curl.exe downloads it", file=sys.stderr, flush=True)
        return got
# --- end of by Windows ---


def _download(url, dest, sha, size, tell, key):
    """url into dest when its bytes have this sha256 and size (a mismatch is deleted, never used); OSError otherwise."""
    last = None
    for attempt in range(TRIES):
        h, got, shown = hashlib.sha256(), 0, 0
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "agents-hub (install)"})
            with open_url(req, 60, urllib.request.urlopen) as r, open(dest + ".part", "wb") as f:
                while block := r.read(1 << 20):
                    got += len(block)
                    if got > size:
                        break
                    h.update(block)
                    f.write(block)
                    if got * 100 // size >= shown + STEP:
                        shown = got * 100 // size // STEP * STEP
                        tell(f"{key}: {shown}%")
            if got == size and h.hexdigest() == sha:
                os.replace(dest + ".part", dest)
                return dest
            last = OSError(f"{url}: {got} bytes, sha256 {h.hexdigest()} — not the pinned {size} bytes, sha256 {sha}")
        except (OSError, urllib.error.URLError) as e:
            last = e
        try:
            os.unlink(dest + ".part")
        except OSError:
            pass
        tell(f"{key}: download {attempt + 1} of {TRIES} did not work out: {last}")
    raise OSError(str(last))


def _unpack(archive, tmp, drop, msys, link):
    """A part's tar archive into tmp (one top folder dropped): `drop` globs are not unpacked, `msys` globs are made by
    link(path, target) (Windows: msys's own link files, no rights needed) and as folders; hard and symbolic links stay
    inside tmp (tarfile's data filter). -> the part's root."""
    clean = lambda name: name.replace("\\", "/").removeprefix("./").rstrip("/")   # noqa: E731
    hit = lambda name, globs: any(fnmatch.fnmatchcase(clean(name), g) for g in globs)   # noqa: E731
    recorded = {}

    def keep(m, path):
        if hit(m.name, drop):
            return None
        if hit(m.name, msys):
            recorded[clean(m.name)] = m.linkname if m.issym() else None if m.isdir() else False
            return None
        return tarfile.data_filter(m, path)
    with tarfile.open(archive) as t:
        t.extractall(tmp, filter=keep)
    top = os.listdir(tmp)
    root = os.path.join(tmp, top[0]) if len(top) == 1 and os.path.isdir(os.path.join(tmp, top[0])) else tmp
    if root != tmp:
        recorded = {n.removeprefix(top[0] + "/"): v for n, v in recorded.items() if n != top[0]}
    for name, target in sorted(recorded.items()):
        path = os.path.join(root, *name.split("/"))
        if target is None:
            os.makedirs(path, exist_ok=True)
        elif target:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            link(path, target)
    return root


def fetch_parts(env, tell=None, link=None):
    """fetch.json of the environment: each part downloaded and unpacked where it goes. A part already whole (its mark
    names the same archive) is left: a rerun is harmless. -> how many came; OSError (or a tarfile error) — what did not
    (the install stops and says it; nothing of a half-done part stays)."""
    tell = tell or (lambda text: None)
    try:
        with open(os.path.join(env, FETCH), encoding="utf-8") as f:
            parts = json.load(f).get("parts") or {}
    except FileNotFoundError:
        return 0
    made = 0
    for key, p in sorted(parts.items()):
        dest = os.path.join(env, *p["dest"].split("/"))
        try:
            with open(os.path.join(dest, FETCHED), encoding="utf-8") as f:
                if f.read().strip() == p["sha256"]:
                    continue
        except OSError:
            pass
        if p.get("msys") and link is None:
            raise OSError(f"{key}: msys's links need the Windows shell (app.py)")
        downloads = os.path.join(env, ".download")
        os.makedirs(downloads, exist_ok=True)
        archive = os.path.join(downloads, f"{key}-{p['sha256'][:16]}")
        tell(f"{key} {p.get('version') or ''}: downloading {p['size'] / 1e6:.0f} MB from {p['url']}")
        tmp = dest + ".part"
        try:
            _download(p["url"], archive, p["sha256"], p["size"], tell, key)
            shutil.rmtree(tmp, ignore_errors=True)
            os.makedirs(tmp)
            root = _unpack(archive, tmp, p.get("drop") or (), p.get("msys") or (), link)
            for rel, text in (p.get("append") or {}).items():
                path = os.path.join(root, *rel.split("/"))
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "a", newline="\n", encoding="utf-8") as f:
                    f.write(text)
            with open(os.path.join(root, FETCHED), "w", encoding="utf-8") as f:
                f.write(p["sha256"] + "\n")
            shutil.rmtree(dest, ignore_errors=True)
            os.replace(root, dest)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
            shutil.rmtree(downloads, ignore_errors=True)
        tell(f"{key}: in place")
        made += 1
    return made
