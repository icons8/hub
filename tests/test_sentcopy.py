"""The kept copy of a sent file in "Files" for a client off the machine (modules/files/sentcopy.py): exactly the copy the page's
/api/file gives as sent, by its own address, to read only — and nothing else of the attachments."""
import tests  # noqa: F401 — keep the machine's settings out
import http.client
import json
import os
import tempfile
import threading
import unittest
from unittest import mock
from urllib.parse import quote, unquote

import platforms
from core import journal, shown
from modules.files import sentcopy, server, shows
from modules.files.server import Files
from modules.tailnet import access

ROOT = quote(sentcopy.ROOT)


class SentCopy(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="sentcopy-"))
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.proj = os.path.join(self.dir, "proj")
        os.makedirs(self.proj)
        self.journal = journal.Journal(os.path.join(self.dir, "journal.jsonl"))
        self.files = Files(config=lambda: {"projects": {"proj": {"path": self.proj}}}, state_dir=self.dir)
        server = self.files.serve(port=0)
        self.port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        off = mock.patch.object(access, "local", return_value=False)   # the owner off the machine; allowed() stays real
        off.start()
        self.addCleanup(off.stop)
        allowed = mock.patch.object(access, "allowed", side_effect=lambda *a, **k: self.let_in)
        allowed.start()
        self.addCleanup(allowed.stop)
        self.let_in = True

    def attachment(self, *rel, text="# The plan\n"):
        path = os.path.join(self.dir, "attachments", *rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def sent(self, *rel, text="# The plan\n", source=None):
        path = self.attachment(*rel, text=text)
        self.journal.append("owner.file", None, {"path": path, "source": source or os.path.join(self.dir, "gone", rel[-1]),
                                                 "channel": "session", "sender": "maps", "owner": False})
        return path

    def ask(self, path, method="GET", body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, json.dumps(body) if body is not None else None,
                  {"Host": f"127.0.0.1:{self.port}", "X-Hub": "1", "Content-Type": "application/json", **(headers or {})})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, data

    def reads(self, rel, root=sentcopy.ROOT):
        """The answers of every reading address for the path: all the same."""
        q = f"root={quote(root)}&path={quote(rel)}"
        return [self.ask(p)[0] for p in (f"/api/read?{q}", f"/raw?{q}", f"/api/stat?{q}", f"/render/{quote(root)}/{quote(rel)}")]

    def test_the_link_of_a_sent_file_opens_the_copy_when_the_source_is_gone_or_outside(self):
        outside = os.path.join(self.dir, "elsewhere.md")
        with open(outside, "w") as f:
            f.write("x")
        for n, source in enumerate((os.path.join(self.dir, "gone", "plan.md"), outside)):
            copy = self.sent(f"c{n}", "plan.md", source=source)
            code, head, _ = self.ask(f"/open?path={quote(source)}&alt={quote(copy)}&session=maps")
            self.assertEqual((code, unquote(head["location"])), (302, f"/#/{sentcopy.ROOT}/c{n}/plan.md?session=maps"))
            code, _, data = self.ask(f"/api/read?root={ROOT}&path=c{n}/plan.md")
            self.assertEqual((code, json.loads(data)["text"]), (200, "# The plan\n"))
            self.assertEqual(self.reads(f"c{n}/plan.md"), [200] * 4)
        self.assertEqual(self.ask(f"/open?path={quote(copy)}")[0], 302)                    # sent with no source kept

    def test_a_live_source_in_a_project_opens_itself(self):
        source = os.path.join(self.proj, "plan.md")
        with open(source, "w") as f:
            f.write("now")
        copy = self.sent("c1", "plan.md", source=source)
        self.assertEqual(self.ask(f"/open?path={quote(source)}&alt={quote(copy)}")[1]["location"], "/#/proj/plan.md")

    def test_nothing_else_of_the_attachments_opens(self):
        copy = self.sent("c1", "plan.md")
        neighbour, other = self.attachment("c1", "notes.md"), self.attachment("c2", "upload.md")   # never sent by a session
        for path in (neighbour, other, os.path.dirname(copy), os.path.join(self.dir, "attachments")):
            self.assertEqual(self.ask(f"/open?path=/gone&alt={quote(path)}")[0], 404, path)
            self.assertEqual(self.ask(f"/open?path={quote(path)}")[0], 404, path)
        for rel in ("c1/notes.md", "c2/upload.md", "c1", "", "c1/../c1/plan.md", "c1/./plan.md", "c1//plan.md", "../journal.jsonl",
                    "c1/../../journal.jsonl", "/c1/plan.md", "c1\\plan.md", "c1/plan.md/", "c1/plan.md\0"):
            self.assertEqual(self.reads(rel), [404] * 4, rel)
        self.assertEqual(self.ask(f"/raw?path={quote(neighbour)}")[0], 404)
        self.assertEqual(self.reads("c1/plan.md", root="attachments"), [404] * 4)

    def test_there_is_no_folder(self):
        self.sent("c1", "plan.md")
        for rel in ("", "c1"):
            self.assertEqual(self.ask(f"/api/list?root={ROOT}&path={rel}")[0], 404)
        self.assertNotIn(sentcopy.ROOT, [r["name"] for r in json.loads(self.ask("/api/roots")[2])])

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "links of a POSIX disk")
    def test_a_link_in_the_place_of_a_copy_leads_nowhere(self):
        secret = os.path.join(self.dir, "secret.txt")
        with open(secret, "w") as f:
            f.write("forbidden")
        copy = self.sent("c1", "plan.md")
        os.remove(copy)
        os.symlink(secret, copy)                                             # out of the attachments
        self.assertEqual(self.reads("c1/plan.md"), [404] * 4)
        self.assertEqual(self.ask(f"/open?path=/gone&alt={quote(copy)}")[0], 404)
        os.remove(copy)
        os.symlink(self.attachment("c2", "upload.md"), copy)                 # to another attachment
        self.assertEqual(self.reads("c1/plan.md"), [404] * 4)
        self.assertEqual(self.ask(f"/open?path=/gone&alt={quote(copy)}")[0], 404)

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "links of a POSIX disk")
    def test_the_tile_and_the_link_agree_after_the_state_folder_moved(self):
        """The events name the copy by the old place, now a link: whatever the tile offers, the link opens."""
        from modules.web import library as weblib
        copy = self.attachment("c1", "plan.md")
        old = self.dir + "-old"
        os.symlink(self.dir, old)
        self.addCleanup(os.unlink, old)
        named = os.path.join(old, "attachments", "c1", "plan.md")
        self.journal.append("owner.file", None, {"path": named, "source": "/gone/plan.md", "channel": "session", "sender": "maps"})
        page = shown.Index(self.dir, background=False)
        web = mock.Mock(state_dir=self.dir, config=self.files.config, own_file=lambda p: p, shown_file=page.shown)
        tile = weblib.Gate(web, local=False).ways(named, named, "/gone/plan.md")
        self.assertEqual(tile["api"], named)
        self.assertEqual(bool(tile.get("files")), self.ask(f"/open?path=/gone/plan.md&alt={quote(named)}")[0] == 302)
        self.assertTrue(os.path.isfile(copy))

    def test_what_is_offered_as_shown_is_what_the_files_server_shows(self):
        """shows() against the server itself: a page by /render, a text by /api/read, each to its own limit."""
        for name, limit in (("report.html", "MAX_RENDER"), ("plan.md", "MAX_READ")):
            for size in (10, 11):
                with self.subTest(name=name, size=size), mock.patch.object(server, limit, 10):
                    path = self.sent(f"{name[:4]}{size}", name, text="x" * size)
                    at = f"{name[:4]}{size}/{name}"
                    if name == "plan.md":
                        seen = json.loads(self.ask(f"/api/read?root={ROOT}&path={at}")[2])["text"] is not None
                    else:
                        seen = self.ask(f"/render/{ROOT}/{at}")[0] == 200
                    self.assertEqual((shows.shows(path), seen), (size == 10, size == 10))
        self.assertFalse(shows.shows(os.path.join(self.dir, "gone.html")))

    @unittest.skipUnless(hasattr(os, "symlink") and os.name == "posix", "links of a POSIX disk")
    def test_a_link_is_judged_by_the_file_files_opens(self):
        with open(os.path.join(self.proj, "report-12"), "wb") as f:
            f.write(b"\0<h1>Report</h1>")
        link = os.path.join(self.proj, "latest.html")
        os.symlink("report-12", link)
        self.assertEqual(self.ask(f"/open?path={quote(link)}")[1]["location"], "/#/proj/report-12")
        self.assertFalse(shows.shows(link))

    def test_a_copy_is_only_read(self):
        copy = self.sent("c1", "plan.md")
        got = json.loads(self.ask(f"/api/read?root={ROOT}&path=c1/plan.md")[2])
        at = {"root": sentcopy.ROOT, "path": "c1/plan.md"}
        self.assertEqual(self.ask("/api/write", "POST", {**at, "text": "changed", "sha": got["sha"]})[0], 404)
        self.files.desktop = "files"
        self.files.reveal = mock.Mock()
        self.files.reveal_file(at, True)
        self.files.reveal.assert_not_called()
        self.assertEqual(self.files._comment({**at, "text": "x", "session": "maps"}, False, self.files.lang, {})[0], 400)
        self.assertEqual(self.files.resolve_thread(at, False)[0], 400)
        with open(copy) as f:
            self.assertEqual(f.read(), "# The plan\n")

    def test_a_page_a_session_sent_stays_in_its_sandbox(self):
        self.sent("c1", "report.html", text="<script>1</script>")
        self.attachment("c1", "style.css", text="body {}")
        for path in (f"/render/{ROOT}/c1/report.html", f"/raw?root={ROOT}&path=c1/report.html"):
            code, head, _ = self.ask(path)
            self.assertEqual(code, 200)
            self.assertRegex(head["content-security-policy"], r"(^|;)\s*sandbox")
            self.assertNotIn("allow-same-origin", head["content-security-policy"])
        self.assertEqual(self.ask(f"/render/{ROOT}/c1/style.css")[0], 404)

    def test_who_may_not_open_files_gets_no_copy(self):
        """Not signed in, or somebody else's account: the first step refuses, as for any address of "Files"."""
        copy = self.sent("c1", "plan.md")
        self.let_in = False
        self.assertEqual(self.reads("c1/plan.md"), [403] * 4)
        code, _, data = self.ask(f"/open?path=/gone&alt={quote(copy)}")
        self.assertEqual((code, b"The plan" in data), (403, False))
        self.let_in = True
        foreign = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "image"}
        self.assertEqual(self.ask(f"/raw?root={ROOT}&path=c1/plan.md", headers=foreign)[0], 403)

    def test_what_opens_is_what_the_page_serves(self):
        """The page's own index says the same of each file: a copy that was sent, not one that was not."""
        sent, other = self.sent("c1", "plan.md"), self.attachment("c1", "notes.md")
        page = shown.Index(self.dir, background=False)
        self.assertEqual([bool(page.shown(p)) for p in (sent, other)], [True, False])
        self.assertEqual([bool(sentcopy.locate(self.files, p)) for p in (sent, other)], [True, False])


if __name__ == "__main__":
    unittest.main()
