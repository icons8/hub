# --- wintls.py (the same in install.ps1) ---
"""<install.py of an environment> <its arguments>: runs it as Python would, with one more way to download (Windows).

An environment's installer downloads the parts the archive does not hand on (envfetch.py, frozen with the environment:
Git for Windows from GitHub) with Python's own TLS. It takes the certificates Windows holds at that moment: an old copy
of a root among them ends the chain ("certificate has expired"), and a root Windows has not needed yet is not there at
all ("unable to get local issuer certificate") - Windows itself brings it when its own programs ask. So an address
Python's TLS refuses is asked again by Windows' own curl.exe, which checks the certificate the way Windows does. Its
bytes go to the same check of size and sha256 as Python's. The stdlib only; nothing of the hub."""
import os
import runpy
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request


# --- by Windows (the same in tools/package/envfetch.py) ---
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


def main(argv):
    plain = urllib.request.urlopen
    urllib.request.urlopen = lambda req, timeout=60: open_url(req, timeout, plain)
    sys.argv = argv[1:]
    runpy.run_path(argv[1], run_name="__main__")


if __name__ == "__main__":
    main(sys.argv)
# --- end of wintls.py ---
