"""A network path in the address of a GET is refused by its text; a network root of "Files" works as before."""
import tests  # noqa: F401 — do not see the machine's settings
import builtins
import http.client
import json
import os
import subprocess
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import quote, urlencode

import platforms
from core import modstate
from modules.files import netpaths, paths
from modules.files.server import Files
from modules.web.server import Web

HOST = "host.invalid"   # a name that never resolves; nothing here may reach the disk functions with it anyway
TAIL = rf"{HOST}\share\a.md"
FORMS = [rf"\\{TAIL}", f"//{HOST}/share/a.md", rf"/\{TAIL}", rf"\/{TAIL}", rf"\\?\UNC\{TAIL}",
         f"//?/UNC/{HOST}/share/a.md", rf"\\.\UNC\{TAIL}", rf"\??\UNC\{TAIL}",
         f"/./??/UNC/{HOST}/share/a.md", f"/x/../??/UNC/{HOST}/share/a.md"]


def far(value):
    """A path the test must never see asked: on the network, or on a disk the address named ("Q:x")."""
    try:
        p = os.fsdecode(value).replace("/", "\\")
    except TypeError:   # a file descriptor
        return False
    return p.startswith(("\\\\", "\\??\\")) and HOST in p or p.lower().startswith("q:")


class Disk:
    """The ways the code asks the disk about a path: a far one is written down and answered without asking."""

    def __init__(self, case):
        self.asked = []
        no = OSError("not asked")
        for owner, names, answer in (
                (os.path, ("exists", "lexists", "isdir", "isfile", "islink"), lambda p: False),
                (os.path, ("realpath",), lambda p: os.fsdecode(p)),
                (os.path, ("getsize", "getmtime"), no),
                (os, ("stat", "lstat", "listdir", "scandir", "open"), no),
                (builtins, ("open",), no),
                (subprocess, ("run",), no)):
            for name in names:
                self.patch(case, owner, name, self.spy(getattr(owner, name), answer))
        # find and resolve took os.path.exists as their default when they were defined
        for fn in (paths.find, paths.resolve):
            exists = os.path.exists
            self.patch(case, fn, "__defaults__", tuple(exists if callable(d) else d for d in fn.__defaults__))

    def spy(self, real, answer):
        def asked(path=".", *args, **kwargs):
            for p in (path if isinstance(path, (list, tuple)) else [path]):   # a command line of subprocess.run
                if isinstance(p, (str, bytes, os.PathLike)) and far(p):
                    self.asked.append(os.fsdecode(p))
                    if isinstance(answer, OSError):
                        raise answer
                    return answer(p)
            return real(path, *args, **kwargs)
        return asked

    @staticmethod
    def patch(case, owner, name, value):
        patcher = mock.patch.object(owner, name, value)
        patcher.start()
        case.addCleanup(patcher.stop)


@unittest.skipUnless(os.name == "nt", "a network path is Windows' own")
class FilesAddressTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="netpaths-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        proj = os.path.join(self.dir, "proj")
        os.makedirs(proj)
        cfg = {"projects": {"proj": {"path": proj}}}
        own = mock.patch.object(platforms.current, "disk_roots", create=True,
                                return_value={"own": os.path.abspath(os.sep)})
        own.start()
        self.addCleanup(own.stop)
        self.files = Files(config=lambda: cfg, state_dir=self.dir)
        server = self.files.serve(port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.disk = Disk(self)

    def get(self, url):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", url)
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def refused(self, url, status=404):
        del self.disk.asked[:]
        got = self.get(url)
        self.assertEqual(self.disk.asked, [], url)
        self.assertEqual(got, status, url)

    def test_a_network_path_from_the_address_is_not_asked_about(self):
        for form in FORMS:
            p = quote(form, safe="")
            with self.subTest(form=form):
                self.refused(f"/open?path={p}")
                self.refused(f"/open?path=a.md&cwd={p}")
                self.refused(f"/open?path=a.md&alt={p}")
                self.refused(f"/raw?path={p}")
                self.refused(f"/api/sessions?path={p}", 200)   # the list of sessions, without the file
                for api in ("stat", "read"):
                    self.refused(f"/api/{api}?root=proj&path={p}")
                self.refused(f"/api/list?root=proj&path={p}", 200)   # the path is dropped: the root itself

    def test_a_network_path_in_the_address_itself_is_not_asked_about(self):
        for url in (f"/static///{HOST}/share/a.js", f"/web///{HOST}/share/a.css", f"/vendor///{HOST}/share/a.js",
                    f"/render/proj/%2F%2F{HOST}%2Fshare%2Fa.html", "/static/Q:a.js", "/api/read?root=proj&path=Q:a.md"):
            with self.subTest(url=url):
                self.refused(url)

    def test_a_network_root_still_opens(self):
        root = rf"\\{HOST}\share\proj"
        with mock.patch.object(self.files, "roots", return_value={"net": root}):
            self.get("/open?path=" + quote(root + r"\a.md", safe=""))
        self.assertIn(root + r"\a.md", self.disk.asked)   # let through to the disk

    def test_only_what_is_inside_a_network_root_is_kept(self):
        roots = {"net": rf"\\{HOST}\share\proj", "here": self.dir}
        kept = {"path": f"//{HOST.upper()}/Share/proj/a.md", "alt": os.path.join(self.dir, "a.md"), "line": "3"}
        dropped = [rf"\\{HOST}\share\proj2\a.md", rf"\\{HOST}\share\proj\..\other", rf"\\{HOST}\share",
                   rf"\\?\UNC\{HOST}\share\proj\a.md"]
        for value in dropped:
            with self.subTest(value=value):
                self.assertEqual(netpaths.query(urlencode({**kept, "cwd": value}), lambda: roots), kept)

    def test_a_network_root_is_told_however_it_is_written(self):
        path = rf"\\{HOST}\share\proj\a.md"
        for base in (rf"\\{HOST.upper()}\Share\Proj", f"//{HOST}/share/proj", rf"\\{HOST}\share\proj" + "\\", rf"\\{HOST}\share"):
            with self.subTest(base=base):
                self.assertTrue(netpaths.reachable(path, lambda: {"net": base}))


@unittest.skipUnless(os.name == "nt", "a network path is Windows' own")
class PageAddressTest(unittest.TestCase):
    """The hub's page: /api/file?path= and an absolute path as the address."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="netpaths-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.web = Web(self.dir)
        self.web.decide_wait = 0
        self.web.came_told = True
        server = self.web.serve(port=0)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.web.stop.set)
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.disk = Disk(self)

    def get(self, url):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", url)
        r = c.getresponse()
        r.read()
        c.close()
        return r.status

    def test_a_network_path_from_the_address_is_not_asked_about(self):
        urls = [f"/api/file?path={quote(form, safe='')}" for form in FORMS]
        urls += ["/" + quote(form, safe="") for form in FORMS]   # the path itself as the address
        for url in urls:
            with self.subTest(url=url):
                del self.disk.asked[:]
                got = self.get(url)
                self.assertEqual(self.disk.asked, [], url)
                self.assertEqual(got, 404, url)

    def test_a_file_of_the_page_or_of_a_plugin_is_not_asked_about_on_the_network(self):
        urls = [prefix + form for form in FORMS for prefix in ("/static/", "/static/v/000000000000/")]
        urls += [prefix + quote(form, safe="") for form in FORMS for prefix in ("/ext/demo/", "/mod/demo/web/")]
        # a plugin and a module that are there: their names lead to the disk
        with mock.patch.object(self.web, "extensions", return_value=[{"name": "demo", "dir": self.dir}]), \
                mock.patch.object(modstate.modpages, "one", return_value={"name": "demo"}), \
                mock.patch.object(modstate, "web_of", return_value=(self.dir,)):
            for url in urls:
                with self.subTest(url=url):
                    del self.disk.asked[:]
                    got = self.get(url)
                    self.assertEqual(self.disk.asked, [], url)
                    self.assertEqual(got, 404, url)

    def test_a_network_root_still_opens(self):
        root = rf"\\{HOST}\share\proj"
        with mock.patch.object(Files, "roots", return_value={"net": root}):
            for url in ("/api/file?path=" + quote(root + r"\a.png", safe=""), "/" + quote(root + r"\a.md", safe="")):
                with self.subTest(url=url):
                    del self.disk.asked[:]
                    self.get(url)
                    self.assertTrue(self.disk.asked, url)   # let through to the disk


class TextPathTest(unittest.TestCase):
    """A network path in a text. On every system: only the question "is it a network path" is answered as on Windows."""
    PATH = f"//{HOST}/share/a.md"

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="netpaths-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        Disk.patch(self, netpaths, "remote", lambda p: p.replace("/", "\\").startswith(("\\\\", "\\??\\")))
        self.disk = Disk(self)

    def test_the_page_does_not_look_up_a_network_path_of_a_text(self):
        web = Web(self.dir)
        self.addCleanup(web.stop.set)
        self.assertEqual(web.resolve_paths([{"path": self.PATH, "cwd": self.dir}], True), [{}])
        self.assertEqual(self.disk.asked, [])
        with mock.patch.object(Files, "roots", return_value={"net": f"//{HOST}/share"}):   # added to "Files"
            web.resolve_paths([{"path": self.PATH, "cwd": self.dir}], True)
        self.assertTrue(self.disk.asked)

    def test_the_page_does_not_look_up_the_file_a_step_named(self):
        web = Web(self.dir)
        self.addCleanup(web.stop.set)
        self.assertEqual(web.resolve_paths([{"path": "a.md", "cwd": self.dir, "hint": self.PATH}], True), [{}])
        self.assertEqual(self.disk.asked, [])
        with mock.patch.object(Files, "roots", return_value={"net": f"//{HOST}/share"}):   # added to "Files"
            web.resolve_paths([{"path": "a.md", "cwd": self.dir, "hint": self.PATH}], True)
        self.assertTrue(self.disk.asked)

    def test_the_page_does_not_look_into_a_folder_on_the_network(self):
        web = Web(self.dir)
        self.addCleanup(web.stop.set)
        item = {"path": "a.md", "cwd": f"//{HOST}/share"}
        self.assertEqual(web.resolve_paths([item], True), [{}])
        self.assertEqual(self.disk.asked, [])
        with mock.patch.object(Files, "roots", return_value={"net": f"//{HOST}/share"}):   # added to "Files"
            web.resolve_paths([item], True)
        self.assertTrue(self.disk.asked)

    def test_telegram_does_not_look_up_a_network_path_of_a_text(self):
        from modules.telegram import fmt
        code = f"<code>{self.PATH}</code>"
        self.assertEqual(fmt.link_paths(code, "http://x", self.dir, exists=os.path.exists), code)
        words = f"see {self.PATH} first"
        self.assertEqual(fmt.link_text(words, "http://x", self.dir, exists=os.path.exists), words)
        self.assertEqual(self.disk.asked, [])

    def test_the_library_does_not_look_up_a_network_path_of_a_text(self):
        from types import SimpleNamespace
        from modules.web import library
        roots = {}
        gate = SimpleNamespace(files=SimpleNamespace(roots=lambda local=False: roots), local=True, roots_sig="",
                               web=SimpleNamespace(library=None), in_git=lambda p: False, ways=lambda p, copy, source: os.path.exists(p) and {})
        f = {"key": self.PATH, "how": "named", "last": {"path": self.PATH}, "apps": [1]}
        self.assertIsNone(library._disk(f, gate, None, "image"))
        self.assertEqual(self.disk.asked, [])
        roots["net"] = f"//{HOST}/share"   # added to "Files"
        library._disk(f, gate, None, "image")
        self.assertTrue(self.disk.asked)

    def test_a_network_picture_of_a_report_is_not_a_file(self):
        from modules.telegram import rich
        report = os.path.join(self.dir, "report.md")
        with open(report, "w", encoding="utf-8") as f:
            f.write(f"![x](//{HOST}/share/a.png)")
        self.assertEqual(rich.build(report).files, [])
        self.assertEqual(self.disk.asked, [])

    def test_the_page_of_a_file_that_did_not_open_names_the_path(self):
        from modules.files import lost
        self.assertEqual(lost.asked("path=" + quote(self.PATH, safe="")), self.PATH)
        self.assertEqual(lost.asked(""), "")


if __name__ == "__main__":
    unittest.main()
