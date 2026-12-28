"""An environment's download that Python's TLS refuses comes by Windows' own curl.exe (deploy/oneline/wintls.py; the same
in envfetch.py of a new environment): an old copy of a root in the Windows store, or no root yet, stopped the install at
Git for Windows. Here curl.exe is a program of the test that serves a file; the real one is the Windows stand's."""
import ast
import contextlib
import functools
import hashlib
import http.server
import importlib.util
import io
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
import urllib.error
from unittest import mock

import platforms

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WINTLS = os.path.join(ROOT, "deploy", "oneline", "wintls.py")
ENVFETCH = os.path.join(ROOT, "tools", "package", "envfetch.py")
PS1 = os.path.join(ROOT, "deploy", "oneline", "install.ps1")
URL = "https://files.example.test/git.tar.gz"
EXPIRED = ssl.SSLCertVerificationError(1, "certificate has expired")

# an environment's envfetch.py as it was frozen before this: urlopen and nothing else
OLD_INSTALL = '''import hashlib, sys, urllib.request
assert __file__.endswith("install.py") and __name__ == "__main__"
try:
    with urllib.request.urlopen(urllib.request.Request(sys.argv[2]), timeout=60) as r:
        body = b""
        while block := r.read(7):
            body += block
    print(sys.argv[1], hashlib.sha256(body).hexdigest())
except OSError as e:
    print(e)
    sys.exit(3)
'''


def read(path):
    with open(path, encoding="utf-8", newline=None) as f:
        return f.read()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


class OneText(unittest.TestCase):
    def test_install_ps1_carries_wintls_as_it_is(self):
        inner = re.search(r"(?ms)^  \$winTlsPy = @'\n(.*?)^'@$", read(PS1)).group(1)
        self.assertEqual(inner, read(WINTLS))
        self.assertTrue(inner.isascii())

    def test_a_new_environment_downloads_the_same_way(self):
        def shared(path):
            return [ast.dump(n) for n in ast.parse(read(path)).body if getattr(n, "name", "") in ("ByWindows", "open_url")]
        self.assertEqual(len(shared(WINTLS)), 2)
        self.assertEqual(shared(WINTLS), shared(ENVFETCH))

    def test_install_ps1_runs_the_environment_s_installer_through_it(self):
        self.assertIn("$argv = @('-I', '-B', '-X', 'utf8', $runner, $installer, '--contract'", read(PS1))


@unittest.skipIf(os.name == "nt", "curl.exe here is a shell script; the real one is the Windows stand's")
class ByWindows(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wintls-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.body = b"the archive's bytes\n" * 5000
        self.windows = os.path.join(self.dir, "Windows")
        os.makedirs(os.path.join(self.windows, "System32"))
        self.curl("cat " + os.path.join(self.dir, "body"))
        with open(os.path.join(self.dir, "body"), "wb") as f:
            f.write(self.body)

    def curl(self, does, knows=0):   # knows: 0 - it has --ssl-revoke-best-effort, 2 - it does not
        path = os.path.join(self.windows, "System32", "curl.exe")
        with open(path, "w", encoding="utf-8") as f:
            f.write(f'#!/bin/sh\ncase "$*" in *--version) exit {knows};; esac\n'
                    f'echo "$HTTPS_PROXY $*" >> {self.dir}/asked\n{does}\n')
        os.chmod(path, 0o755)

    def asked(self):
        path = os.path.join(self.dir, "asked")
        return read(path).splitlines() if os.path.exists(path) else []

    def old_environment(self, error="ssl.SSLCertVerificationError(1, 'certificate has expired')", **env):
        """wintls.py as install.ps1 starts it, urlopen refusing with `error` -> (exit code, what was printed)."""
        script = os.path.join(self.dir, "install.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(OLD_INSTALL)
        code = ("import runpy, ssl, sys, urllib.error, urllib.request\n"
                "def refuse(req, timeout=None):\n"
                f"    raise urllib.error.URLError({error})\n"
                "urllib.request.urlopen = refuse\n"
                f"sys.argv = [{WINTLS!r}, {script!r}, '--env', {URL!r}]\n"
                f"runpy.run_path({WINTLS!r}, run_name='__main__')\n")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code], capture_output=True, text=True, timeout=60,
                           env={"PATH": os.environ["PATH"], "SystemRoot": self.windows, **env})
        return r.returncode, r.stdout.strip() + r.stderr

    def test_a_frozen_environment_gets_the_file_windows_downloads(self):
        code, said = self.old_environment()
        self.assertEqual(code, 0, said)
        self.assertIn("--env " + hashlib.sha256(self.body).hexdigest(), said)
        self.assertIn("certificate has expired", said)   # the log says which way it came
        asked, = self.asked()
        self.assertIn(" --ssl-revoke-best-effort ", asked)
        self.assertTrue(asked.strip().startswith("-q ") and asked.endswith(" " + URL), asked)
        self.assertNotRegex(asked, r"insecure|-k\b|no-revoke")   # the certificate is checked, by Windows

    def test_a_curl_before_7_70_goes_without_the_flag_it_does_not_know(self):
        self.curl("cat " + os.path.join(self.dir, "body"), knows=2)
        self.assertEqual(self.old_environment()[0], 0)
        self.assertNotIn("revoke", self.asked()[0])

    def test_the_machine_s_proxy_is_curl_s_too(self):
        self.old_environment(https_proxy="http://203.0.113.5:3128")
        self.assertTrue(self.asked()[0].startswith("http://203.0.113.5:3128 "), self.asked())

    def test_an_error_that_is_not_tls_s_stays_python_s(self):
        code, said = self.old_environment(error="TimeoutError('timed out')")
        self.assertEqual((code, self.asked()), (3, []))
        self.assertIn("timed out", said)

    def test_no_curl_leaves_python_s_words(self):
        os.unlink(os.path.join(self.windows, "System32", "curl.exe"))
        code, said = self.old_environment()
        self.assertEqual(code, 3)
        self.assertIn("certificate has expired", said)

    def test_a_refusal_of_both_says_both(self):
        self.curl("echo 'curl: (60) not trusted' >&2; exit 60")
        code, said = self.old_environment()
        self.assertEqual(code, 3)
        self.assertRegex(said, r"certificate has expired.*; Windows' curl.exe: curl: \(60\) not trusted")

    def test_a_store_of_an_old_root_or_of_none(self):
        # real TLS: what Python trusts here is SSL_CERT_FILE - the root out of its dates, or a root of another; curl.exe
        # is this machine's curl that trusts the root in its dates, as Windows does
        if not shutil.which("curl") or "-not_after" not in subprocess.run(
                ["openssl", "req", "-help"], stdin=subprocess.DEVNULL, capture_output=True, text=True).stderr:
            self.skipTest("no curl, or no openssl with -not_after (3.4+)")
        pem = lambda name: os.path.join(self.dir, name)   # noqa: E731

        def cert(name, key, cn, *more, until="21250101000000Z"):
            subprocess.run(["openssl", "req", "-x509", "-new", "-key", pem(key), "-subj", "/CN=" + cn, "-not_before",
                            "20000101000000Z", "-not_after", until, *more, "-out", pem(name)], check=True,
                           capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        for key in ("root.key", "other.key", "leaf.key"):
            subprocess.run(["openssl", "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", pem(key)],
                           check=True, capture_output=True, stdin=subprocess.DEVNULL, timeout=30)
        ca = ("-addext", "basicConstraints=critical,CA:TRUE", "-addext", "keyUsage=critical,keyCertSign,cRLSign")
        cert("root.pem", "root.key", "Hub Test Root", *ca)
        cert("old.pem", "root.key", "Hub Test Root", *ca, until="20010101000000Z")
        cert("other.pem", "other.key", "Hub Test Other Root", *ca)
        cert("leaf.pem", "leaf.key", "localhost", "-CA", pem("root.pem"), "-CAkey", pem("root.key"),
             "-addext", "subjectAltName=DNS:localhost", "-addext", "basicConstraints=CA:FALSE")
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=self.dir))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(pem("leaf.pem"), pem("leaf.key"))
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        self.curl(f'shift; exec curl -q --cacert {pem("root.pem")} "$@"')
        with open(pem("install.py"), "w", encoding="utf-8") as f:
            f.write(OLD_INSTALL)
        for store, refused in (("old.pem", "certificate has expired"), ("other.pem", "unable to get local issuer")):
            for way, want in (([], (3, refused)), ([WINTLS], (0, hashlib.sha256(self.body).hexdigest()))):
                with self.subTest(store=store, by=way):
                    r = subprocess.run([sys.executable, "-I", "-B", *way, pem("install.py"), "--env",
                                        f"https://localhost:{srv.server_port}/body"], capture_output=True, text=True, timeout=60,
                                       env={"PATH": os.environ["PATH"], "SystemRoot": self.windows, "NO_PROXY": "*",
                                            "SSL_CERT_FILE": pem(store), "SSL_CERT_DIR": pem("none")})
                    self.assertEqual(r.returncode, want[0], r.stdout + r.stderr)
                    self.assertIn(want[1], r.stdout)

    def part(self):
        """An environment with one part to download, its archive what curl.exe brings."""
        tar = io.BytesIO()
        with tarfile.open(fileobj=tar, mode="w:gz") as t:
            info = tarfile.TarInfo("git/cmd/git.exe")
            info.size = 3
            t.addfile(info, io.BytesIO(b"git"))
        body = tar.getvalue()
        with open(os.path.join(self.dir, "body"), "wb") as f:
            f.write(body)
        env = os.path.join(self.dir, "env")
        os.makedirs(env)
        with open(os.path.join(env, "fetch.json"), "w", encoding="utf-8") as f:
            json.dump({"parts": {"git": {"url": URL, "sha256": hashlib.sha256(body).hexdigest(), "size": len(body),
                                         "dest": "runtime/git"}}}, f)
        return env

    def fetch(self, env):
        said = []
        mod = load("envfetch_t", ENVFETCH)
        with mock.patch.dict(os.environ, {"SystemRoot": self.windows}), \
                mock.patch.object(mod.urllib.request, "urlopen", side_effect=urllib.error.URLError(EXPIRED)):
            with contextlib.suppress(OSError):
                mod.fetch_parts(env, said.append)
        return said

    def test_a_new_environment_s_own_download_does_it_too(self):
        env = self.part()
        self.assertEqual(self.fetch(env)[-1], "git: in place")
        self.assertEqual(read(os.path.join(env, "runtime", "git", "cmd", "git.exe")), "git")

    def test_other_bytes_from_curl_are_never_used(self):
        env = self.part()
        with open(os.path.join(self.dir, "body"), "ab") as f:
            f.write(b"x")
        self.assertIn("not the pinned", self.fetch(env)[-1])
        self.assertFalse(os.path.exists(os.path.join(env, "runtime", "git")))


class Update(unittest.TestCase):
    def test_the_update_prepares_a_windows_environment_through_it(self):
        from modules.update import layer
        u = object.__new__(layer.LayerUpdater)
        u.repo = ROOT
        for platform, by in (("windows-x64", [WINTLS]), ("windows-arm64", [WINTLS]), ("mac-arm64", []), ("linux-x64", [])):
            u.app = {"platform": platform}
            self.assertEqual(u._installer("env"), [*by, os.path.join("env", "install.py")], platform)


if __name__ == "__main__":
    unittest.main()
