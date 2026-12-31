"""GET /api/library (modules/web/library.py): the section "Files" and a chat's panel — which files a client sees (only
the ways its feed row has), groups by agent, tabs with counts, search, sorts, and pages of one snapshot that neither
repeat nor lose a tile while the library grows."""
import tests  # noqa: F401 — do not see the machine's settings
import http.client
import json
import os
import tempfile
import threading
import unittest
from unittest import mock

import platforms
from core import library
from core.daemon import Hub
from modules.files import shows
from modules.web import library as weblib
from tests.test_snapshot import NullHost

OWNER = {"channel": "web", "owner": True}


def in_process(lib):
    """The background reads, here and at once (no separate processes in a test)."""
    library.build_live(lib.state_dir, lib.token)
    lib.live = library.read_live(lib.state_dir, lib.token)
    lib.gen += 1


class Api(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="library-web-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.work = os.path.join(self.dir, "work")
        os.makedirs(self.work)
        self.hub = Hub(self.dir, NullHost(), registry_dir=self.dir)
        self.hub.record("session.requested", "maps", {"session_id": "s-m", "cwd": self.work, **OWNER})
        self.hub.record("session.started", "maps", {})
        patcher = mock.patch.object(library.Library, "_start", in_process)
        patcher.start()
        self.addCleanup(patcher.stop)

    def file(self, rel, text="x"):
        path = os.path.join(self.work, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def send(self, path, caption, who="maps"):
        self.hub.record("owner.file", None, {"path": path, "caption": caption, "channel": "session", "sender": who,
                                             "owner": False})

    def say(self, text, who="maps"):
        self.hub.record("session.said", who, {"text": text})

    def serve(self):
        from modules.web.server import Web
        self.web = Web(self.dir)
        server = self.web.serve(port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.addCleanup(self.web.stop.set)
        self.web.tail.poll()
        port = server.server_address[1]

        def get(path):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
            c.request("GET", path, headers={"Host": f"127.0.0.1:{port}", "X-Hub": "1"})
            r = c.getresponse()
            body = r.read()
            c.close()
            return r.status, json.loads(body)
        return get

    def names(self, got):
        return [t["name"] for t in got["items"]]

    def test_the_section_lists_what_the_feeds_show(self):
        report = self.file("report.pdf")
        self.send(report, "Prices for the week")
        plan = self.file("notes/plan.md")
        self.say(f"The plan: {plan}")
        self.say(f"Gone already: {os.path.join(self.work, 'gone.md')}")
        get = self.serve()
        code, got = get("/api/library")
        self.assertEqual(code, 200)
        self.assertEqual(sorted(self.names(got)), ["plan.md", "report.pdf"])
        pdf = next(t for t in got["items"] if t["name"] == "report.pdf")
        self.assertEqual((pdf["how"], pdf["caption"], pdf["kind"], pdf["agent"]), ("sent", "Prices for the week", "doc",
                                                                                  "maps"))
        self.assertEqual(got["counts"]["all"], 2)
        self.assertEqual(got["counts"]["doc"], 2)

    def test_a_picture_tile_says_its_pixels_so_the_page_keeps_its_box(self):
        """The tiles stand in columns of their own height: a preview that arrives and grows its tile moves the ones below.
        A picture's tile carries its width and height, as the feed's rows do; a document's has none."""
        from tests.test_imgthumb import png
        wide = png(os.path.join(self.work, "wide.png"), 400, 100, noise=False)
        self.send(wide, "Wide")
        self.send(self.file("report.pdf"), "Report")
        get = self.serve()
        _, got = get("/api/library")
        tiles = {t["name"]: t for t in got["items"]}
        self.assertEqual((tiles["wide.png"]["w"], tiles["wide.png"]["h"]), (400, 100))
        self.assertNotIn("w", tiles["report.pdf"])

    def test_written_code_of_a_branch_is_not_listed(self):
        os.makedirs(os.path.join(self.work, "repo", ".git"))
        code_file = self.file("repo/src/app.py")
        loose = self.file("sandbox/load.csv")
        other = self.file("repo/src/other.py")
        self.say(f"Tile cache: {code_file}")   # named in words: listed
        get = self.serve()
        get("/api/library")   # asked once: the reader's rows are kept from now on
        self.web.library.rows([   # what the page's reader hands over for finished Write steps
            ("maps", {"seq": 90, "ts": 90, "kind": "tool", "id": "w1", "name": "Write", "status": "done",
                      "input": {"file_path": loose}}),
            ("maps", {"seq": 91, "ts": 91, "kind": "tool", "id": "w2", "name": "Write", "status": "done",
                      "input": {"file_path": other}})])
        _, got = get("/api/library")
        self.assertEqual(sorted(self.names(got)), ["app.py", "load.csv"])

    def test_an_executors_file_is_its_agents(self):
        self.hub.record("session.requested", "maps-fix", {"session_id": "s-f", "cwd": self.work, "raised_by": "maps",
                                                          "role": "executor", "executor": True, **OWNER})
        self.hub.record("session.started", "maps-fix", {})
        shot = self.file("cmp.png")
        self.send(shot, "Before and after", who="maps-fix")
        get = self.serve()
        _, got = get("/api/library")
        (t,) = got["items"]
        self.assertEqual(t["agent"], "maps")
        maps = next(a for a in got["groups"]["agents"] if a["name"] == "maps")
        self.assertEqual((maps["n"], maps["executors"]), (1, 1))
        _, only = get("/api/library?group=executors:maps")
        self.assertEqual(self.names(only), ["cmp.png"])

    def test_tabs_search_and_sort(self):
        for name, cap in (("b.png", "the dark map"), ("a.csv", "load times"), ("c.md", "the plan")):
            self.send(self.file(name), cap)
        get = self.serve()
        _, imgs = get("/api/library?type=image")
        self.assertEqual(self.names(imgs), ["b.png"])
        self.assertEqual(imgs["counts"]["all"], 3)   # counts are before the tab
        _, found = get("/api/library?q=DARK")
        self.assertEqual(self.names(found), ["b.png"])
        _, by_name = get("/api/library?sort=name")
        self.assertEqual(self.names(by_name), ["a.csv", "b.png", "c.md"])
        _, newest = get("/api/library")
        self.assertEqual(self.names(newest), ["c.md", "a.csv", "b.png"])

    def test_a_chats_panel_has_only_that_chat(self):
        self.hub.record("session.requested", "notes", {"session_id": "s-n", "cwd": self.work, **OWNER})
        self.hub.record("session.started", "notes", {})
        self.send(self.file("m.png"), "maps' file")
        self.send(self.file("n.png"), "notes' file", who="notes")
        get = self.serve()
        _, got = get("/api/library?session=notes")
        self.assertEqual(self.names(got), ["n.png"])
        self.assertIsNone(got["groups"])

    def test_pages_of_one_snapshot_neither_repeat_nor_lose(self):
        for i in range(weblib.PAGE + 5):
            self.send(self.file(f"f{i:03}.png"), f"file {i}")
        get = self.serve()
        _, first = get("/api/library")
        self.assertTrue(first["more"])
        self.send(self.file("late.png"), "came while paging")
        self.web.tail.poll()
        with mock.patch.object(weblib, "CHANGED_EVERY", 0):
            _, second = get(f"/api/library?snap={first['snap']}&page=1")
        names = self.names(first) + self.names(second)
        self.assertEqual(len(names), weblib.PAGE + 5)
        self.assertEqual(len(set(names)), len(names))
        self.assertNotIn("late.png", names)
        self.assertEqual(second["changed"], 1)

    def test_other_filters_make_a_new_snapshot(self):
        self.send(self.file("a.png"), "a picture")
        self.send(self.file("b.md"), "a note")
        get = self.serve()
        _, first = get("/api/library")
        _, imgs = get(f"/api/library?snap={first['snap']}&type=image")
        self.assertEqual(self.names(imgs), ["a.png"])
        self.assertNotEqual(imgs["snap"], first["snap"])

    def test_counting_new_files_keeps_other_snapshots(self):
        self.send(self.file("a.png"), "a picture")
        get = self.serve()
        snaps = [get(f"/api/library?q={q}")[1]["snap"] for q in ("a", "pic", "png", "x")]
        self.send(self.file("b.png"), "another")
        self.web.tail.poll()
        with mock.patch.object(weblib, "CHANGED_EVERY", 0):
            get(f"/api/library?snap={snaps[3]}&q=x")
        self.assertLessEqual(set(snaps), set(weblib._snaps))   # the count's own snapshot is not kept

    def test_a_page_of_a_gone_snapshot_says_expired(self):
        self.send(self.file("a.png"), "a picture")
        get = self.serve()
        _, got = get("/api/library?snap=nosuch&page=2")
        self.assertTrue(got["expired"])
        self.assertEqual((got["page"], self.names(got)), (0, ["a.png"]))
        self.assertNotIn(got["snap"], weblib._snaps)   # the page asks again without it: nothing is pushed out for it

    def test_home_and_full_path_are_one_file(self):
        plan = self.file("plan.md")
        home = os.path.expanduser("~")
        with mock.patch.dict(os.environ, {"HOME": self.work}):
            self.say("The plan: ~/plan.md")
            get = self.serve()
            get("/api/library")
            self.web.library.rows([("maps", {"seq": 99, "ts": 99, "kind": "tool", "id": "w", "name": "Write",
                                             "status": "done", "input": {"file_path": plan}})])
            _, got = get("/api/library")
        self.assertNotEqual(home, self.work)
        self.assertEqual(self.names(got), ["plan.md"])

    def test_a_sent_copy_outlives_its_source_named_later(self):
        src = self.file("r.md")
        copy = os.path.join(self.dir, "attachments", "cd", "r.md")
        os.makedirs(os.path.dirname(copy))
        with open(copy, "w", encoding="utf-8") as f:
            f.write("x")
        self.hub.record("owner.file", None, {"path": copy, "source": src, "caption": "the report", "channel": "session",
                                             "sender": "maps", "owner": False})
        self.say(f"Still at {src}")
        os.remove(src)
        get = self.serve()
        _, got = get("/api/library")
        (t,) = got["items"]
        self.assertEqual((t["name"], t.get("api")), ("r.md", copy))

    def test_a_repeated_request_of_an_unchanged_library_is_not_built_again(self):
        """A tab, a search, another order: the tiles of an unchanged library are made once, the disk is not asked again
        (a hub with 7 thousand files took seconds for each); a new file in the feed makes them again, with it."""
        self.send(self.file("a.png"), "a picture")
        self.say(f"The plan: {self.file('plan.md')}")
        get = self.serve()
        get("/api/library")
        from modules.web import library as weblib
        with mock.patch.object(self.web.library, "all", wraps=self.web.library.all) as read, \
                mock.patch.object(weblib.Gate, "ways", autospec=True, side_effect=weblib.Gate.ways) as disk:
            for q in ("", "?type=image", "?q=plan", "?sort=name"):
                code, got = get("/api/library" + q)
                self.assertEqual(code, 200)
            self.assertEqual((read.call_count, disk.call_count), (0, 0))
            self.assertEqual(self.names(got), ["a.png", "plan.md"])
            self.web.library.rows([("maps", {"seq": 99, "ts": 99, "kind": "out", "text": f"Notes: {self.file('n.md')}"})])
            _, got = get("/api/library?sort=name")
            self.assertEqual(self.names(got), ["a.png", "n.md", "plan.md"])
            self.assertEqual((read.call_count, disk.call_count), (1, 1))   # only the new file is looked up

    def test_a_file_named_before_it_is_written_comes_with_its_write(self):
        """"I'll put the report in X", then the Write of X: the first answer said "not listed" (no file yet); the Write
        is listed at once, not after the cache of that answer runs out."""
        report = os.path.join(self.work, "out", "report.md")
        self.say(f"I'll put the report in {report}")
        get = self.serve()
        self.assertEqual(self.names(get("/api/library")[1]), [])
        self.file("out/report.md")
        row = {"seq": 99, "ts": 99, "kind": "tool", "id": "w1", "name": "Write", "status": "running",
               "input": {"file_path": report}}
        self.web.library.rows([("maps", row)])
        row["status"] = "done"   # ends in place: no new row tells the library
        self.assertEqual(self.names(get("/api/library")[1]), ["report.md"])

    def test_an_odd_page_number_is_page_zero(self):
        self.send(self.file("a.png"), "a picture")
        get = self.serve()
        code, got = get("/api/library?page=%C2%B2")
        self.assertEqual((code, got["page"]), (200, 0))

    def test_a_live_read_ending_while_a_snapshot_is_made_is_not_said_gathered(self):
        # the background read of the live journal came in between the snapshot's tiles and the answer (a slow machine):
        # the answer's progress is of what its tiles hold — "all gathered" with none of them stopped the page asking
        plan = self.file("plan.md")
        self.say(f"The plan: {plan}")
        get = self.serve()
        tiles = weblib._tiles

        def mid(web, *a):
            made = tiles(web, *a)
            if web.library.live is None:
                in_process(web.library)
            return made
        with mock.patch.object(library.Library, "_start", lambda lib: None), mock.patch.object(weblib, "_tiles", mid):
            code, got = get("/api/library")
        self.assertEqual((code, self.names(got), got["progress"]["live"]), (200, [], False))
        code, got = get("/api/library")
        self.assertEqual((self.names(got), got["progress"]["live"]), (["plan.md"], True))

    def test_no_tiles_while_the_live_part_is_on_its_way(self):
        """The newest files are in the live journal, which is read last of all by a separate process: tiles made from
        the archives alone have the newest missing, and the live part came in on top of them — the list changed under
        the owner's eyes and the counts jumped. The answer says "gathering" (as before the page's first read) and holds
        no tiles until the live part is in; when its read has failed, what is known is shown (waiting forever helps no one)."""
        plan = self.file("plan.md")
        self.say(f"The plan: {plan}")
        get = self.serve()
        with mock.patch.object(library.Library, "_start", lambda lib: None):
            code, got = get("/api/library")
            self.assertEqual((code, got["building"], got["items"], got["progress"]["live"]), (200, True, [], False))
            self.web.library.failed["live"] = weblib.time.time()   # its read failed: not waited for until it is tried again
            code, got = get("/api/library")
        self.assertEqual((code, got.get("building"), got["progress"]["live"]), (200, None, False))
        in_process(self.web.library)
        code, got = get("/api/library")
        self.assertEqual((self.names(got), got["progress"]["live"]), (["plan.md"], True))

    def test_off_by_the_setting(self):
        get = self.serve()
        with mock.patch.object(self.web, "config", return_value={"files": {"library": False}}):
            code, got = get("/api/library")
        self.assertEqual((code, got), (404, {"off": True}))

    def test_other_routes_of_the_table_still_answer(self):
        get = self.serve()
        self.assertEqual(get("/api/instances")[0], 200)
        self.assertEqual(get("/api/secrets")[0], 200)


class Gate(unittest.TestCase):
    """What a client off the machine sees: only what /api/file serves or "Files" opens in its project folders."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="library-gate-")
        self.addCleanup(platforms.current.rmtree, self.dir)

    def make(self, *parts):
        path = os.path.join(self.dir, *parts)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
        return path

    def gate(self, shown=(), projects=None, local=False):
        web = mock.Mock(state_dir=self.dir)
        web.config.return_value = {"projects": {"p": {"path": os.path.join(self.dir, "proj")}}} if projects is None else projects
        web.own_file.side_effect = lambda p: p if p.startswith(os.path.join(self.dir, "attachments") + os.sep) else None
        web.shown_file.side_effect = lambda p, fresh=True: p if p in shown else None
        return weblib.Gate(web, local=local)

    def test_an_attachment_is_served_by_the_page(self):
        p = self.make("attachments", "ab", "shot.png")
        self.assertEqual(self.gate().ways(p), {"api": p})

    def test_a_file_in_a_project_opens_in_files(self):
        p = self.make("proj", "docs", "plan.md")
        self.assertEqual(self.gate().ways(p), {"files": True})

    def test_a_file_outside_the_projects_and_not_shown_is_not_listed(self):
        p = self.make("tmp", "notes.md")
        self.assertEqual(self.gate().ways(p), {})

    def test_a_shown_picture_outside_the_projects(self):
        p = self.make("tmp", "x.png")
        self.assertEqual(self.gate(shown={p}).ways(p), {"api": p})

    def test_a_sent_copy_when_the_source_is_gone(self):
        copy = self.make("attachments", "cd", "r.md")
        self.assertEqual(self.gate().ways(os.path.join(self.dir, "proj", "r.md"), copy), {"api": copy})

    def sent(self, *source, text=b"# Plan\n"):
        """A file a session sent (hub send-file): its source and the copy kept in the attachments."""
        src, copy = self.make(*source), self.make("attachments", "ef", source[-1])
        for p in (src, copy):
            with open(p, "wb") as f:
                f.write(text)
        return src, copy

    def test_a_sent_document_opens_in_files_by_its_source_as_from_the_feed(self):
        src, copy = self.sent("proj", "docs", "plan.md")
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy, "files": True, "source": src})
        letter = "\u03bb".encode()                                       # cut in two at the end of what is read
        src, copy = self.sent("proj", "docs", "long.md", text=b"x" + letter * shows.HEAD)
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy, "files": True, "source": src})

    def test_a_sent_file_files_cannot_show_is_downloaded(self):
        src, copy = self.sent("proj", "tiles.zip", text=b"PK\3\4\0\0\xff\xfe")
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy})
        src, copy = self.sent("proj", "map.psd", text=b"8BPS\0\1")       # a picture by its type, no browser draws it
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy})

    def test_a_sent_documents_source_opens_nothing_this_client_could_not_open(self):
        src, copy = self.sent("tmp", "plan.md")                          # outside the project folders
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy})
        src, copy = self.sent("proj", ".git", "plan.md")                 # a folder "Files" never opens
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy})
        src, copy = self.sent("proj", "gone.md")                         # only the copy is left
        os.remove(src)
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy})

    def test_a_sent_document_with_only_its_copy_left_opens_by_the_copy(self):
        src, copy = self.sent("tmp", "plan.md")                          # outside the project folders, then gone
        self.assertEqual(self.gate(shown={copy}).ways(copy, copy, src), {"api": copy, "files": True})
        os.remove(src)
        self.assertEqual(self.gate(shown={copy}).ways(copy, copy, src), {"api": copy, "files": True})
        self.assertEqual(self.gate(shown={copy}).ways(copy), {"api": copy, "files": True})   # sent from the attachments
        self.assertEqual(self.gate().ways(copy), {"api": copy})                              # uploaded, not sent
        src, copy = self.sent("tmp", "tiles.zip", text=b"PK\3\4\0\0\xff\xfe")
        self.assertEqual(self.gate(shown={copy}).ways(copy, copy, src), {"api": copy})

    def test_a_source_that_outgrew_files_leaves_the_download_of_the_copy(self):
        """/open leads to the source while it is there: "too big" in place of what was sent."""
        src, copy = self.sent("proj", "run.log")
        with open(src, "wb") as f:
            f.write(b"line\n" * 500_000)
        self.assertEqual(self.gate(shown={copy}).ways(copy, copy, src), {"api": copy})
        os.remove(src)
        os.makedirs(src)                                                 # a folder in its place
        self.assertEqual(self.gate(shown={copy}).ways(copy, copy, src), {"api": copy})

    def test_a_report_opens_as_far_as_files_draws_it_not_as_far_as_it_reads_a_text(self):
        """An html file is shown as a page (/render), whatever its size as a text or its encoding: the tile of a report over
        2 MB was a download, while the chat's link opened it."""
        big = b"<h1>Report</h1>" + b"<p>row</p>" * 300_000
        for name, body in (("report.html", big), ("REPORT.HTM", big), ("latin.html", b"<p>caf\xe9</p>")):
            with self.subTest(name=name):
                src, copy = self.sent("proj", name, text=body)
                self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy, "files": True, "source": src})
                os.remove(src)
                self.assertEqual(self.gate(shown={copy}).ways(copy, copy, src), {"api": copy, "files": True})
                self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy})       # not sent: nothing new opens
        src, copy = self.sent("proj", "notes.md", text=big)                             # a text of that size is not read
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy})

    def test_a_vector_picture_opens_and_an_office_document_is_downloaded(self):
        src, copy = self.sent("proj", "map.svg", text=b"<svg>" + b"<g/>" * 600_000 + b"</svg>")
        self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy, "files": True, "source": src})
        for name in ("plan.docx", "costs.xlsx", "talk.pptx"):
            src, copy = self.sent("proj", name, text=b"PK\3\4\0\0\xff\xfe")
            self.assertEqual(self.gate().ways(copy, copy, src), {"api": copy}, name)

    def test_a_path_no_disk_takes_is_not_listed(self):
        odd = os.path.join(self.dir, "a\0b.md")
        self.assertEqual(self.gate().ways(odd), {})
        self.assertEqual(self.gate().ways(odd, odd, odd), {})

    def tile_of(self, src, copy, gate):
        row = {"kind": "file", "seq": 5, "ts": 5, "path": copy, "source": src, "name": os.path.basename(src)}
        (f,) = weblib.files_of(library.appearances("maps", row)).values()
        t = weblib.tile(f, gate, {"sessions": {"maps": {}}})
        return {k: t.get(k) for k in ("path", "source", "copy", "api", "files")}

    def test_a_sent_tile_leads_to_its_source_and_names_the_copy(self):
        """path stays the kept copy, as plugins read it since API 1.48; the source has a field of its own."""
        src, copy = self.sent("proj", "docs", "plan.md")
        self.assertEqual(self.tile_of(src, copy, self.gate()),
                         {"path": copy, "source": src, "copy": copy, "api": copy, "files": True})
        os.remove(src)
        self.assertEqual(self.tile_of(src, copy, self.gate(shown={copy}, projects={"projects": {}})),
                         {"path": copy, "source": None, "copy": copy, "api": copy, "files": True})

    def test_on_the_hubs_machine_the_copy_opens_when_the_source_cannot_be_shown(self):
        """Every path opens there: the link led to a source that said "too big" in place of the text that was sent."""
        here = {"path": None, "source": None, "copy": None, "api": None, "files": True}
        for how in ("shown", "outgrown", "a folder", "gone"):
            with self.subTest(how=how):
                src, copy = self.sent("proj", how, "run.log")
                if how != "shown":
                    os.remove(src)
                if how == "outgrown":
                    with open(src, "wb") as f:
                        f.write(b"line\n" * 500_000)
                if how == "a folder":
                    os.makedirs(src)
                self.assertEqual(self.tile_of(src, copy, self.gate(shown={copy}, local=True)),
                                 {**here, "path": copy, "copy": copy, "api": copy, "source": src if how == "shown" else None})

    def test_a_folder_is_not_a_file(self):
        os.makedirs(os.path.join(self.dir, "proj", "box.d"))
        self.assertEqual(self.gate().ways(os.path.join(self.dir, "proj", "box.d")), {})


if __name__ == "__main__":
    unittest.main()
