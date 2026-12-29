"""Files in a real browser (a report: opening a video showed nothing and there was no download button;
images were not shown either): headless Chrome, Files on a temporary folder, steps over CDP (tests/e2e/cdp.mjs).
A video plays and seeks, images show — in a markdown document too, a file has Download, closing works with Esc and the
cross, neighbouring files with the arrows, and the browser's Back returns the file."""
import tests  # noqa: F401 — ignore this machine's settings
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import unittest
import zlib
from urllib.parse import quote

from core import i18n
from modules.files.server import Files
from modules.testchrome import chrome as testchrome
from tests import waiting

CHROME = testchrome.find()
HERE = os.path.dirname(os.path.abspath(__file__))
CDP = os.path.join(HERE, "e2e", "cdp.mjs")
CLIP = os.path.join(HERE, "e2e", "media", "clip.webm")  # 3 s, 64×36, VP9 — under a kilobyte
NODE, NODE_WHY = testchrome.node()   # Node 22+ (global WebSocket, navigator); an older one: skipped with the reason
READY = bool(CHROME) and bool(NODE)
CDP_WAIT = 60


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def png(path, w=40, h=30):
    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    rows = b"".join(b"\x00" + b"\x30\x80\xe0" * w for _ in range(h))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


@unittest.skipUnless(READY, testchrome.missing(CHROME, NODE_WHY))
class FilesInChrome(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="files-e2e-")
        self.root = os.path.join(self.dir, "demo")
        os.makedirs(os.path.join(self.root, "φάκελος βίντεο"))
        os.makedirs(os.path.join(self.root, "img"))
        os.makedirs(os.path.join(self.root, "docs"))
        shutil.copy(CLIP, os.path.join(self.root, "φάκελος βίντεο", "το βίντεό μου.webm"))
        for name in ("a.png", "b.png", "c.png"):
            png(os.path.join(self.root, "img", name))
        with open(os.path.join(self.root, "docs", "report.md"), "w") as f:
            f.write("# Report\n\n![shot](../img/a.png)\n\n![foreign](https://example.com/x.png)\n")
        self.files = Files(config=lambda: {"files": {"roots": {"demo": self.root}}}, state_dir=self.dir)
        self.server = self.files.serve(port=0)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.stop_server)
        self.cdp = free_port()
        self.profile = tempfile.mkdtemp(prefix="files-e2e-chrome-")
        root = ["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []
        self.chrome = subprocess.Popen([CHROME, "--headless=new", *testchrome.NO_AUDIO, *root, f"--remote-debugging-port={self.cdp}",
                                        f"--user-data-dir={self.profile}", "--window-size=1300,900",
                                        # the browser language is Russian: page texts are checked in Russian in the tests
                                        # (core/i18n.py human: a new hub with no setting takes the browser language)
                                        "--lang=ru", "--accept-lang=ru",
                                        "--disable-component-update", "--disable-background-networking",
                                        "--autoplay-policy=no-user-gesture-required",
                                        "--no-first-run", "--no-default-browser-check", "about:blank"],
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        self.addCleanup(self.stop_chrome)
        end = time.time() + CDP_WAIT
        while True:
            try:
                socket.create_connection(("127.0.0.1", self.cdp), 0.2).close()
                break
            except OSError:
                if self.chrome.poll() is not None:
                    self.skipTest(f"Chrome exited (code {self.chrome.returncode}) without opening CDP")
                if time.time() >= end:
                    self.skipTest(f"Chrome did not come up within {CDP_WAIT} s — is the machine overloaded?")
                time.sleep(0.1)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def stop_chrome(self):
        testchrome.stop(self.chrome, profile=self.profile)  # asked to close, else its own tree: only this Chrome
        from modules.testchrome import litter
        litter.own(self.profile)
        shutil.rmtree(self.profile, ignore_errors=True)

    def page(self, *steps):
        r = subprocess.run([NODE, CDP, str(self.cdp), json.dumps(list(steps))], capture_output=True, text=True,
                           **waiting.steps_helper())
        self.assertEqual(r.returncode, 0, f"the step failed: {r.stdout}\nscreen:\n{r.stderr[:1500]}")
        return json.loads(r.stdout)

    def url(self, rel):
        return f"http://127.0.0.1:{self.port}/#/demo/" + "/".join(quote(p) for p in rel.split("/"))

    @staticmethod
    def key(name):
        return {"eval": f"document.body.dispatchEvent(new KeyboardEvent('keydown', {{key: '{name}', bubbles: true}}))"}

    def test_the_reveal_button_is_named_after_the_hub_machines_file_manager_and_absent_without_a_desktop(self):
        """Owner 2026-11-10: "Finder" on a hub server was odd. The server says (data-reveal) whether its machine has a
        desktop and what it shows folders in: the button carries that name, an unknown manager is "Folder", no desktop
        - no button (the browser here is on the same machine)."""
        shots = os.environ.get("HUB_TEST_SHOTS")
        read = ("(b => b ? [b.textContent, b.title] : null)([...document.querySelectorAll('#acts button')]"
                ".find(b => !b.classList.contains('icon-only') && !/Edit|Save/.test(b.textContent)"
                " && b.title && /Finder|folder|Folder/i.test(b.title)))")
        for desktop, want in (("finder", "Finder"), ("files", "Files"), ("dolphin", "Dolphin"),
                              ("explorer", "Explorer"), ("folder", "Folder"), (None, None)):
            with self.subTest(desktop):
                self.files.desktop = desktop
                got = self.page({"go": "about:blank"},   # the same address would only change the hash: no new page
                                {"go": self.url("docs/report.md")},
                                {"until": "!!document.querySelector('#acts a.download')", "ms": 10000},
                                {"eval": read},
                                *([{"shot": os.path.join(shots, f"reveal-{desktop}.png"), "width": 1100, "height": 360}]
                                  if shots and desktop in ("dolphin", None) else []))
                self.assertTrue(got[2]["until"])
                self.assertEqual(got[3]["eval"] and got[3]["eval"][0], want)

    # the hub's phone app marks the User-Agent "AgentsHub/<version> (iOS)" (added before the page's scripts)
    IN_APP = ("{ const u = navigator.userAgent + ' AgentsHub/0.1.0 (iOS)';"
              " Object.defineProperty(Navigator.prototype, 'userAgent', { get: () => u }); }")
    # a folder's window: the "Back" strip, the title, the rows, the theme picker, the safe-area class
    FOLDER = ("(() => { const q = (s) => document.querySelector(s), box = (e) => { const b = e.getBoundingClientRect(); return [Math.round(b.width), Math.round(b.height)]; },"
              " shown = (e) => !!e && e.getClientRects().length > 0, back = q('.fback'), title = q('.ftitle');"
              " return { app: document.documentElement.classList.contains('in-app'), clean: document.documentElement.classList.contains('th-clean'),"
              " vp: q('meta[name=viewport]').content, back: back && shown(back) && box(back), backHref: back && back.getAttribute('href'),"
              " title: shown(title) && title.textContent, home: q('#crumbs a') && q('#crumbs a').textContent, font: title && getComputedStyle(title).fontFamily.split(',')[0].trim(),"
              " rows: [...document.querySelectorAll('#list a')].filter(shown).map((a) => [a.querySelector('.n').textContent, box(a)[1], shown(a.querySelector('.go'))]),"
              " titleX: title && shown(title) && Math.round(title.getBoundingClientRect().left + parseFloat(getComputedStyle(title).paddingLeft)),"
              " rowX: (() => { const a = q('#list a'); return a && Math.round(a.getBoundingClientRect().left + parseFloat(getComputedStyle(a).paddingLeft)); })(),"
              " picker: shown(q('.theme-pick')), crumbs: shown(q('#crumbs')), acts: [...q('#acts').children].filter(shown).length, listTop: Math.round(q('#list').getBoundingClientRect().top), over: document.documentElement.scrollWidth - innerWidth }; })()")

    def check_a_phone_folder_has_a_back_strip_a_title_and_rows_of_52(self, clean):
        """The owner's phone review (09.12, Figma "Mobile app · List & tap targets" 8b): the folder was a small grey
        path "Files / Hub", a theme picker and rows of 36. In the phone app (390 wide) the window is a "Back" strip (a 44
        target, one level up; from the list of folders — to the hub), the folder's name as the title, no picker (a link of
        the hub page carries its theme), rows of 52 with an arrow on a folder. In the phone app (html.in-app) the sheet
        or layer of the app has the title and the way back to the hub, so there is no strip: one level up is the first
        row, "..", and the safe area is kept (viewport-fit=cover). A computer's window is as it was."""
        look = {"look": None} if clean else {}
        shots = os.environ.get("HUB_TEST_SHOTS")
        blank = {"go": "about:blank", **look}   # a go script stays for the pages after it: its "look" is the theme of all of them

        def phone(where, app=False):
            return self.page({"size": [390, 741]}, {"touch": True}, blank,
                             {"go": f"http://127.0.0.1:{self.port}/#/{where}", **({"init": self.IN_APP} if app else {}), **look},
                             {"until": "document.querySelectorAll('#list a').length > 0 && !!document.querySelector('.fback')", "ms": 10000},
                             {"eval": self.FOLDER})[-1]["eval"]
        top = phone("")   # a phone's browser, the list of folders: "Files", Back goes to the hub
        self.assertEqual((top["app"], top["clean"], top["title"]), (False, clean, top["home"]), top)   # "Files": the name of the window
        self.assertGreaterEqual(min(top["back"]), 44, top)
        self.assertRegex(top["backHref"], r"^https?://[^/]+/$")   # the hub's page: another address, not a place of this one
        self.assertIn("demo/", [r[0] for r in top["rows"]], top)
        self.assertTrue(all(r[1] >= 52 and r[2] for r in top["rows"]), top)   # a row 52 with the arrow of a folder
        self.assertEqual((top["picker"], top["crumbs"], top["acts"], top["over"]), (False, False, False, 0), top)
        if clean:
            self.assertEqual(top["font"], '"Clean Lora"', top)
        inner = phone("demo/docs")   # a folder: its own name; the way up is one step, the file has no arrow
        self.assertEqual((inner["title"], inner["backHref"]), ("docs", "#/demo"), inner)
        self.assertEqual([(r[0], r[2]) for r in inner["rows"]], [("report.md", False)], inner)   # no ".." row: Back is the way up
        self.assertTrue(all(r[1] >= 52 for r in inner["rows"]), inner)
        # Back is a real tap: one level up, then to the list of folders
        got = self.page({"size": [390, 741]}, {"touch": True}, blank, {"go": f"http://127.0.0.1:{self.port}/#/demo/docs", **look},
                        {"until": "!!document.querySelector('.fback')", "ms": 10000},
                        {"tap": ".fback"}, {"sleep": 400}, {"eval": "[location.hash, document.querySelector('.ftitle').textContent]"},
                        {"tap": ".fback"}, {"sleep": 400}, {"eval": "[location.hash, document.querySelector('.ftitle').textContent]"})
        self.assertEqual([got[-4]["eval"], got[-1]["eval"]], [["#/demo", "demo"], ["#/", top["title"]]])
        # the phone app: no strip, no title over the list of folders, a folder keeps its name from the rows' left edge; the
        # safe area; ".." is the first row of a folder and a real tap goes one level up
        app = phone("", app=True)   # the list of folders: nothing above it (the sheet's close button returns to the hub)
        self.assertEqual((app["app"], app["back"], app["title"], app["picker"], app["crumbs"], app["over"]), (True, False, False, False, False, 0), app)
        self.assertIn("viewport-fit=cover", app["vp"])
        self.assertIn("demo/", [r[0] for r in app["rows"]], app)
        self.assertNotIn("..", [r[0] for r in app["rows"]], app)
        inner = phone("demo/docs", app=True)
        self.assertEqual([r[0] for r in inner["rows"]], ["..", "report.md"], inner)
        self.assertEqual((inner["back"], inner["title"], inner["over"]), (False, "docs", 0), inner)   # no "Back", the name stays
        self.assertEqual(inner["titleX"], inner["rowX"], inner)   # from the rows' left edge
        self.assertEqual(inner["titleX"], 16, inner)
        self.assertGreater(inner["listTop"], 30, inner)           # the title is above the list...
        self.assertLess(inner["listTop"], 80, inner)              # ...and no band of the strip's height on top of it
        self.assertTrue(all(r[1] >= 52 for r in inner["rows"]), inner)
        root = phone("demo", app=True)   # the top of a root: ".." goes to the list of folders
        self.assertEqual((root["rows"][0][0], root["title"]), ("..", "demo"), root)
        self.assertGreaterEqual(root["rows"][0][1], 52, root)
        if shots:
            self.page({"size": [390, 741]}, {"touch": True}, blank,
                      {"go": f"http://127.0.0.1:{self.port}/#/demo/docs", "init": self.IN_APP, **look}, {"sleep": 800},
                      {"shot": os.path.join(shots, f"files-phone-{'clean' if clean else 'classic'}.png"), "width": 390, "height": 741})
        got = self.page({"size": [390, 741]}, {"touch": True}, blank,
                        {"go": f"http://127.0.0.1:{self.port}/#/demo/docs", "init": self.IN_APP, **look},
                        {"until": "!!document.querySelector('#list a.up')", "ms": 10000},
                        {"tap": "#list a.up"}, {"sleep": 400}, {"eval": "location.hash"},
                        {"tap": "#list a.up"}, {"sleep": 400}, {"eval": "location.hash"})
        self.assertEqual([got[-4]["eval"], got[-1]["eval"]], ["#/demo", "#/"])
        wide = self.page({"size": [1300, 900]}, {"touch": False}, blank,
                         {"go": f"http://127.0.0.1:{self.port}/#/demo", "init": self.IN_APP, **look},
                         {"until": "document.querySelectorAll('#list a').length > 0", "ms": 10000}, {"eval": self.FOLDER})[-1]["eval"]
        self.assertEqual((wide["back"], wide["title"], wide["picker"], wide["crumbs"]), (False, False, True, True), wide)   # as it was
        self.assertTrue(all(r[1] < 44 and not r[2] for r in wide["rows"]), wide)
        self.assertNotIn("..", [r[0] for r in wide["rows"]], wide)   # the top of a root has no ".." on a computer, as before

    def test_a_link_of_the_hub_page_opens_files_in_the_pages_theme(self):
        """The page's link into "Files" carries `theme=<id>` (hub page origin.js): "Files" opens in that theme, remembers it
        and does not keep the parameter in the address; the phone has no picker to choose it again."""
        from urllib.parse import quote
        look = ("[[...document.documentElement.classList].filter((c) => c.startsWith('th-clean')).join(' '), location.hash,"
                " localStorage.getItem('files.theme')]")
        target = quote(os.path.join(self.root, "docs", "report.md"))
        for theme, want in (("core:classic", ["", '{"id":"core:classic"}']), ("core:clean-dark", ["th-clean th-clean-dark", '{"id":"core:clean-dark"}'])):
            with self.subTest(theme):
                link = f"http://127.0.0.1:{self.port}/open?path={target}&theme={quote(theme, safe='')}"
                got = self.page({"size": [390, 741]}, {"touch": True}, {"go": "about:blank", "look": None}, {"go": link, "look": None},
                                {"until": "!!document.querySelector('#view .md')", "ms": 10000}, {"eval": look})
                classes, hash_, saved = got[-1]["eval"]
                self.assertEqual([classes, saved], want)
                self.assertNotIn("theme=", hash_)
                self.assertTrue(hash_.startswith("#/demo/docs/report.md"), hash_)

    def test_a_link_of_the_hub_page_with_no_theme_chosen_clears_an_earlier_choice_in_files(self):
        """The page with nothing chosen sends `theme=system`: a choice made in "Files" before (the picker it had) goes, and
        "Files" follows the system as the page does (Clean)."""
        look = ("[[...document.documentElement.classList].filter((c) => c.startsWith('th-clean')).join(' '), location.hash,"
                " localStorage.getItem('files.theme')]")
        target = os.path.join(self.root, "docs", "report.md").replace(" ", "%20")
        link = f"http://127.0.0.1:{self.port}/open?path={target}&theme=system"
        got = self.page({"size": [390, 741]}, {"touch": True}, {"go": "about:blank", "look": None},
                        {"local": {"files.theme": '{"id":"core:classic"}'}}, {"go": link, "look": None},
                        {"until": "!!document.querySelector('#view .md')", "ms": 10000}, {"eval": look})
        classes, hash_, saved = got[-1]["eval"]
        self.assertEqual((classes, saved), ("th-clean", None))
        self.assertNotIn("theme=", hash_)

    def test_a_phone_folder_has_a_back_strip_a_title_and_rows_of_52(self):
        self.check_a_phone_folder_has_a_back_strip_a_title_and_rows_of_52(clean=False)

    def test_a_phone_folder_has_a_back_strip_a_title_and_rows_of_52_in_clean(self):
        self.check_a_phone_folder_has_a_back_strip_a_title_and_rows_of_52(clean=True)

    def test_an_error_banner_is_the_error_colour_on_the_same_plate_without_a_warning_stripe(self):
        """A theme carries only values for Files (no CSS): the error banner is told by the token, so that a theme's colours
        reach it, and not by a stripe of its own colour on the left."""
        show = ("(cls) => { const b = document.getElementById('banner'); b.textContent = 'x'; b.className = cls; const c = getComputedStyle(b); "
                "return [c.color, c.boxShadow]; }")
        probe = ("(() => { const d = document.createElement('i'); d.style.color = 'var(--destructive)'; document.body.append(d); "
                 "const c = getComputedStyle(d).color; d.remove(); return c; })()")
        got = self.page({"go": self.url("docs/report.md")}, {"until": "!!document.getElementById('banner')", "ms": 10000},
                        {"eval": f"({show})('fbanner on')"}, {"eval": f"({show})('fbanner on err')"}, {"eval": probe})
        (plain_color, plain_shadow), (err_color, err_shadow) = got[2]["eval"], got[3]["eval"]
        self.assertEqual(err_color, got[4]["eval"])
        self.assertNotEqual(err_color, plain_color)
        self.assertEqual(err_shadow, plain_shadow)   # the plate is the same: no stripe

    def test_a_spec_has_its_strip_with_accept_and_drop(self):
        """An executor's spec (core/specmode.py) opens under the "specs" root with a strip: who writes it, "Accept" and
        "Drop"; "Accept" takes the file as it is at the press (the browser is Russian here)."""
        from core import journal, spool
        from tests.test_spec_surfaces import spec_journal
        did = spec_journal(journal.Journal(os.path.join(self.dir, "journal.jsonl")), state=self.dir)
        self.files.spec_wait = 0
        shots = os.environ.get("HUB_TEST_SHOTS")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/specs/{did}/spec.md"},
                        {"until": "!!document.querySelector('#view .specbar button')"},
                        {"eval": "document.querySelector('#view .specbar').textContent"},
                        *([{"shot": os.path.join(shots, "files-spec-strip.png"), "width": 1300, "height": 700}] if shots else []),
                        {"eval": "document.querySelector('#view .specbar button.primary').click(), 1"},
                        {"sleep": 800})
        self.assertTrue(got[1]["until"])
        self.assertIn(did, got[2]["eval"])
        self.assertIn("maps-1", got[2]["eval"])
        (ev,) = [e for _, e in spool.take(os.path.join(self.dir, "spool"))]
        self.assertEqual((ev["type"], ev["entity"]), ("delegation.spec_accepted", did))

    def test_the_specs_strip_has_no_buttons_while_its_executor_discusses_it(self):
        """Owner decision 2026-11-09 (core/specmode.awaiting): the executor is in a turn — the strip says it is writing,
        with no "Accept" / "Drop"; its result brings the buttons back without reloading the page (the 4 s poll)."""
        from core import journal
        from tests.test_spec_surfaces import spec_journal
        j = journal.Journal(os.path.join(self.dir, "journal.jsonl"))
        did = spec_journal(j, state=self.dir)
        j.append("message.received", None, {"to": "maps-1", "text": "why two slices?", "channel": "web", "owner": True})
        j.append("turn.started", "maps-1", {"marker": "m9999"})
        self.files.spec_wait = 0
        shots = os.environ.get("HUB_TEST_SHOTS")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/specs/{did}/spec.md"},
                        {"until": "!!document.querySelector('#view .specbar')"},
                        {"eval": "document.querySelectorAll('#view .specbar button').length"},
                        *([{"shot": os.path.join(shots, "files-spec-strip-discussion.png"), "width": 1300, "height": 700}] if shots else []))
        self.assertEqual(got[2]["eval"], 0)
        j.append("turn.result", "maps-1", {"text": "Because of the migration."})
        j.append("turn.stopped", "maps-1", {})
        got = self.page({"until": "document.querySelectorAll('#view .specbar button').length === 2", "ms": 12000})
        self.assertTrue(got[0]["until"])

    def test_video_plays_seeks_and_downloads(self):
        """A clip with a space and non-Latin letters in its name opens in the player, seeking (Range) works; Download is an attachment."""
        got = self.page({"go": self.url("φάκελος βίντεο/το βίντεό μου.webm")},
                        {"until": "(v => v && v.readyState >= 1 && v.duration > 2)(document.querySelector('#view video'))",
                         "ms": 10000},
                        {"eval": "(v => { v.currentTime = 2; return 1; })(document.querySelector('#view video'))"},
                        {"until": "(v => !v.seeking && Math.abs(v.currentTime - 2) < 0.3)(document.querySelector('#view video'))",
                         "ms": 10000},
                        {"eval": "(a => a && [a.textContent, a.getAttribute('href'), a.download])"
                                 "(document.querySelector('#acts a.download'))"},
                        # a short window: the player fits wholly in the file window, its buttons are not cut off (a grid without rows used to stretch it)
                        {"shot": os.path.join(self.dir, "low.png"), "width": 1100, "height": 560},
                        {"eval": "(v => v.getBoundingClientRect().bottom <= document.querySelector('#view')"
                                 ".getBoundingClientRect().bottom + 1)(document.querySelector('#view video'))"})
        self.assertTrue(got[1]["until"], "the clip did not load")
        self.assertTrue(got[3]["until"], "the clip did not seek")
        label, link, name = got[4]["eval"]
        self.assertTrue(got[6]["eval"], "the player is taller than the file window")
        self.assertEqual((label, name), ("Download", "το βίντεό μου.webm"))
        self.assertIn("download=1", link)
        got = self.page({"eval": f"fetch({json.dumps(link)}).then(r => window.__dl = [r.status, r.headers.get('content-disposition')]), 1"},
                        {"until": "window.__dl"})
        code, cd = got[1]["until"]
        self.assertEqual(code, 200)
        self.assertTrue(cd.startswith("attachment;"), cd)

    def test_images_and_pictures_inside_markdown(self):
        """An image shows as an image; in a markdown report its own image by a relative path is visible, a foreign one is not."""
        shown = "(i => i && i.complete && i.naturalWidth)(document.querySelector('#view img'))"
        got = self.page({"go": self.url("img/b.png")}, {"until": shown, "ms": 8000},
                        {"go": self.url("docs/report.md")}, {"errors": 1500},
                        {"until": shown, "ms": 8000},
                        {"eval": "[...document.querySelectorAll('#view img')].map(i => i.getAttribute('src'))"})
        self.assertEqual(got[1]["until"], 40)
        self.assertEqual(got[4]["until"], 40, "the document image was not shown")
        self.assertEqual(len(got[5]["eval"]), 1, got[5]["eval"])  # https://example.com — removed
        self.assertIn("/raw?root=demo&path=img%2Fa.png", got[5]["eval"][0])

    def test_diagram_and_own_clip_inside_markdown(self):
        """A mermaid diagram in a document is drawn (its SVG is sanitized once more), the document's own clip stays a
        clip — media are removed only from the feed."""
        shutil.copy(CLIP, os.path.join(self.root, "docs", "clip.webm"))
        with open(os.path.join(self.root, "docs", "plan.md"), "w") as f:
            f.write("# Plan\n\n```mermaid\nflowchart LR\n  A[Hub] --> B[Specialist]\n```\n\n"
                    "<video src=\"clip.webm\" controls></video>\n")
        got = self.page({"go": self.url("docs/plan.md")},
                        {"until": "[...document.querySelectorAll('.mermaid-box svg')].some(s => s.textContent.includes('Specialist'))",
                         "ms": 15000},
                        {"eval": "[...document.querySelectorAll('#view video')].map(v => v.getAttribute('src'))"})
        self.assertTrue(got[1]["until"], "the diagram in the document is not drawn")
        self.assertEqual(len(got[2]["eval"]), 1, got[2]["eval"])
        self.assertIn("/raw?root=demo&path=docs%2Fclip.webm", got[2]["eval"][0])

    def test_a_report_in_its_sandbox_gets_its_own_files(self):
        """An html report is in a sandbox (an opaque origin, its requests are marked cross-site by the browser): refusing
        foreign sites does not affect its css and images."""
        import http.server
        from unittest import mock
        from urllib.parse import urlparse
        with open(os.path.join(self.root, "docs", "page.html"), "w") as f:
            f.write('<link rel="stylesheet" href="look.css"><img src="../img/c.png"><p>report</p>')
        with open(os.path.join(self.root, "docs", "look.css"), "w") as f:
            f.write("p { color: rgb(1, 2, 3) }")
        seen = []
        real = http.server.BaseHTTPRequestHandler.send_response

        def answered(handler, code, message=None):
            seen.append((urlparse(handler.path).path, code, handler.headers.get("Sec-Fetch-Site")))
            return real(handler, code, message)
        with mock.patch.object(http.server.BaseHTTPRequestHandler, "send_response", answered):
            self.page({"go": self.url("docs/page.html")}, {"until": "document.querySelector('#view iframe')"},
                      {"sleep": 1500})
        loaded = {p: (code, site) for p, code, site in seen if p.startswith("/render/")}
        self.assertEqual(loaded.get("/render/demo/docs/page.html", (0,))[0], 200, seen)
        self.assertEqual(loaded.get("/render/demo/docs/look.css"), (200, "cross-site"), seen)
        self.assertEqual(loaded.get("/render/demo/img/c.png"), (200, "cross-site"), seen)
        self.assertFalse([x for x in seen if x[1] == 403], seen)   # nobody was refused

    def test_a_link_of_a_report_opens_a_site_in_an_ordinary_tab(self):
        """A link with target="_blank" in an html report: the tab it opens is not in the report's sandbox. A tab that inherits it
        has an opaque origin ("null"), and the site's modules, sign-in and storage do not work there."""
        import http.server
        origins, came = [], threading.Event()

        class Site(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                if self.path.startswith("/origin?"):
                    origins.append(self.path.partition("?")[2])
                    came.set()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(b"<script>new Image().src = '/origin?' + self.origin</script>")

            def log_message(self, *args):
                pass
        site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.addCleanup(site.server_close)
        self.addCleanup(site.shutdown)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        address = f"http://127.0.0.1:{site.server_address[1]}"
        with open(os.path.join(self.root, "docs", "links.html"), "w") as f:   # the link fills the report: a click anywhere is on it
            f.write(f'<a target="_blank" href="{address}/" style="position: fixed; inset: 0">site</a>')
        self.page({"go": self.url("docs/links.html")}, {"until": "!!document.querySelector('#view iframe')", "ms": 8000},
                  {"sleep": 500}, {"drag": "#view iframe", "to": "#view iframe"})
        self.assertTrue(came.wait(CDP_WAIT), "the link opened no tab")
        self.assertEqual(origins, [address])

    def test_a_file_link_of_a_report_opens_the_file_in_files(self):
        """A browser does not follow a file: link from an http page: a click in the report did nothing."""
        import http.server
        import pathlib
        from unittest import mock
        picture = os.path.join(self.root, "img", "φωτό my pic!.png")
        png(picture)
        with open(os.path.join(self.root, "docs", "files.html"), "w", encoding="utf-8") as f:
            f.write(f'<a href="{pathlib.Path(picture).as_uri()}" style="position: fixed; inset: 0">picture</a>')
        seen, shown = [], threading.Event()
        real = http.server.BaseHTTPRequestHandler.send_response

        def answered(handler, code, message=None):
            seen.append((handler.path, code))
            if handler.path.startswith("/raw?root=demo&path=img%2F") and code == 200:
                shown.set()
            return real(handler, code, message)
        with mock.patch.object(http.server.BaseHTTPRequestHandler, "send_response", answered):
            self.page({"go": self.url("docs/files.html")}, {"until": "!!document.querySelector('#view iframe')", "ms": 8000},
                      {"sleep": 500}, {"drag": "#view iframe", "to": "#view iframe"})
            self.assertTrue(shown.wait(CDP_WAIT), seen)
        self.assertIn(302, [code for path, code in seen if path.startswith("/open?path=")], seen)

    def test_table_with_a_long_unbroken_string_still_fits_its_columns(self):
        """A long string without spaces in a cell wraps instead of inflating the column: the second column does not run off the edge."""
        with open(os.path.join(self.root, "docs", "hosts.md"), "w") as f:
            f.write("| Host | Systems |\n|---|---|\n| `billing.example.com, api.example.com/" + "auth\\|user\\|siteApi/auth\\|api/auth\\|siteApi/users/user-info" * 4 + "` "
                    "| billing-service; paths /api/v2/billing, /api/v2/plans |\n")
        got = self.page({"go": self.url("docs/hosts.md")}, {"until": "!!document.querySelector('#view .md table')", "ms": 8000},
                        {"sleep": 300}, {"eval": "(t => [t.clientWidth, t.scrollWidth])(document.querySelector('#view .tbl'))"})
        client, scroll = got[-1]["eval"]
        self.assertGreater(client, 300, "the table is not drawn")
        self.assertLessEqual(scroll, client, "the table is wider than the window: the second column runs off the edge")

    def test_a_theme_can_set_the_width_of_the_text_column(self):
        """A theme's "measure" (e.g. "80ch") is the width of the line in the rendered text: a wide monospace font made the default
        68ch column a narrow strip with empty sides. No field or a value out of range (not "<number>ch", below 40, above 200) —
        the column as before."""
        with open(os.path.join(self.root, "docs", "long.md"), "w") as f:
            f.write("# Long\n\n" + "word " * 400 + "\n")
        colors = {"background": "#101010", "foreground": "#eeeeee", "primary": "#88aaff"}
        width = ("[document.documentElement.style.getPropertyValue('--measure'),"
                 " document.querySelector('#view .md.doc > p').getBoundingClientRect().width]")

        def column(theme):
            steps = []
            if theme is not None:
                # about:blank first: the same address again is a move inside the document, the seed would not run
                saved = json.dumps({"id": "own:t.json", "theme": {"name": "T", "colors": colors, **theme}})
                steps = [{"go": "about:blank"}, {"local": {"files.theme": saved}}]
            got = self.page(*steps, {"go": self.url("docs/long.md")},
                            {"until": "!!document.querySelector('#view .md.doc > p')", "ms": 8000}, {"eval": width})
            return got[-1]["eval"]
        default_var, default_px = column(None)
        self.assertEqual(default_var, "")
        self.assertGreater(default_px, 300)
        var, px = column({"measure": "80ch"})   # more than 80ch does not fit the 1300px window
        self.assertEqual(var, "80ch")
        self.assertGreater(px, default_px * 1.1, "the column did not widen")
        for bad in ("9999ch", "10ch", "wide", 110, "110px", "110ch; color: red", ""):
            var, px = column({"measure": bad})
            self.assertEqual((var, px), (default_var, default_px), bad)

    def test_the_hub_pages_text_size_reaches_files_through_the_cookie(self):
        """Owner complaint: "Text size" of the hub page did not work "across the whole hub". Files is another origin (its port): the
        page's localStorage is invisible to it, so the page leaves the choice in a cookie of the host (the ports share it; named by this Files port, so two hubs on
        one host do not clash) and Files takes it before the first paint — in the default look and in Classic. No cookie — the default step."""
        with open(os.path.join(self.root, "docs", "plain.md"), "w") as f:
            f.write("# Plain\n\nText\n")
        sizes = ("[...['#view .md.doc > p', '.fhome', '.crumbs'].map((q) => document.querySelector(q)).map((e) => e && parseFloat(getComputedStyle(e).fontSize)),"
                 " document.documentElement.style.getPropertyValue('--ui-scale')]")
        mine, other = "hub.textScale.%d" % self.port, "hub.textScale.%d" % (self.port + 1)
        ready = {"until": "!!document.querySelector('#view .md.doc > p')", "ms": 8000}
        for look, seed in (("default", []), ("Classic", [{"local": {"files.theme": '{"id":"core:classic"}'}}])):
            got = self.page({"go": "about:blank", "look": None}, *seed, {"go": self.url("docs/plain.md"), "look": None}, ready,
                            {"eval": sizes},
                            # the choice of another hub on this host (another "Files" port) is not ours
                            {"eval": f"document.cookie = '{other}=1.3333; path=/'; location.reload(); 1"}, {"sleep": 1000}, ready,
                            {"eval": sizes},
                            {"eval": f"document.cookie = '{mine}=1.3333; path=/'; location.reload(); 1"},
                            {"until": "document.documentElement.style.getPropertyValue('--ui-scale') === '1.3333'", "ms": 8000}, ready,
                            {"eval": sizes},
                            {"eval": f"document.cookie = '{mine}=; path=/; max-age=0'; document.cookie = '{other}=; path=/; max-age=0'; document.cookie"})
            evals = [g["eval"] for g in got if "eval" in g]   # sizes, the other hub's cookie set, sizes, ours set, sizes, both removed
            normal, foreign, large, left = evals[0], evals[2], evals[4], evals[5]
            self.assertEqual(normal[3], "", look)
            self.assertEqual(foreign, normal, look)
            self.assertEqual(large[3], "1.3333", look)
            for i, what in enumerate(("document text", "header", "breadcrumbs")):
                self.assertTrue(normal[i] and large[i] > normal[i] * 1.2, f"{look}: {what} {normal[i]} -> {large[i]}")
            self.assertEqual(left, "", look)

    def test_a_fresh_browser_gets_clean_and_classic_is_in_the_picker(self):
        """Clean, the core's default look, in "Files" too (every go of this test as in a fresh browser: a go script stays for
        the next pages of the run): its colors and font when this browser chose nothing; "Classic" in the
        picker at the top brings the earlier look at once and is remembered; the Clean plugin's choice moves to the core's."""
        with open(os.path.join(self.root, "docs", "plain.md"), "w") as f:
            f.write("# Plain\n\nText\n")
        look = ("[[...document.documentElement.classList].filter((c) => c.startsWith('th-clean')).join(' '),"
                " getComputedStyle(document.body).fontFamily.includes('Clean Geist'), document.querySelector('#themes select')?.value,"
                " localStorage.getItem('files.theme')]")
        pick = ("(() => { const s = document.querySelector('#themes select'); s.value = 'core:classic';"
                " s.dispatchEvent(new Event('change')); return 1; })()")
        got = self.page({"go": "about:blank", "look": None}, {"go": self.url("docs/plain.md"), "look": None},
                        {"until": "!!document.querySelector('#themes select')", "ms": 8000}, {"eval": look},
                        {"eval": pick}, {"until": "!document.documentElement.classList.contains('th-clean')"}, {"eval": look},
                        {"go": "about:blank", "look": None}, {"go": self.url("docs/plain.md"), "look": None},
                        {"until": "!!document.querySelector('#themes select')", "ms": 8000}, {"eval": look})
        self.assertEqual(got[3]["eval"], ["th-clean", True, "core:clean", None])
        self.assertEqual(got[6]["eval"], ["", False, "core:classic", '{"id":"core:classic"}'])
        self.assertEqual(got[-1]["eval"], ["", False, "core:classic", '{"id":"core:classic"}'])   # remembered
        # a link to a built-in theme is applied before the first paint, not after the list of themes comes
        early = ("new MutationObserver((_, o) => { if (!document.body) return; o.disconnect(); window.__early ="
                 " [...document.documentElement.classList].filter((c) => c.startsWith('th-clean')).join(' '); })"
                 ".observe(document, { childList: true, subtree: true })")   # when <body> begins: the first paint
        got = self.page({"go": "about:blank", "look": None},
                        {"go": self.url("docs/plain.md").replace("#", "?theme=core%3Aclean-dark#", 1), "look": None, "init": early},
                        {"until": "window.__early !== undefined"}, {"eval": "[window.__early, localStorage.getItem('files.theme')]"})
        self.assertEqual(got[-1]["eval"], ["th-clean th-clean-dark", '{"id":"core:clean-dark"}'])
        moved = json.dumps({"id": "kalimullin:clean:clean-dark.json", "theme": {"name": "Clean Dark", "colors": {
            "background": "#1c1c1f", "foreground": "#ececee", "primary": "#7d93ff"}}})
        got = self.page({"go": "about:blank", "look": None}, {"local": {"files.theme": moved}}, {"go": self.url("docs/plain.md"), "look": None},
                        {"until": "!!document.querySelector('#themes select')", "ms": 8000}, {"eval": look})
        self.assertEqual(got[-1]["eval"], ["th-clean th-clean-dark", True, "core:clean-dark", '{"id":"core:clean-dark"}'])

    def test_embedded_window_has_no_folder_column(self):
        """embed=1 (the embedded window of the hub page): a wide window has no folder column — the file starts at the left edge."""
        got = self.page({"go": self.url("docs/report.md") + "?embed=1"},
                        {"until": "!!document.querySelector('#view .md')", "ms": 8000},
                        {"eval": "[document.querySelector('.fside').getBoundingClientRect().width,"
                                 " document.querySelector('.fwin').getBoundingClientRect().left, innerWidth]"})
        side, left, width = got[-1]["eval"]
        # wider than the 1100px rule of files.css (on Windows the window frame takes ~16px of --window-size=1300)
        self.assertGreater(width, 1100)
        self.assertEqual(side, 0, "the folder column is visible")
        self.assertLess(left, 40, "an empty column on the left")

    def test_a_folder_from_the_embedded_window_shows_its_list(self):
        """In the embedded window the path above a file is clickable: a folder is no longer "just the file" but the whole
        Files view with the folder list (embed hid the list, and the folder opened as an empty panel)."""
        got = self.page({"go": self.url("docs/report.md") + "?embed=1"},
                        {"until": "!!document.querySelector('#view .md')", "ms": 8000},
                        {"eval": "[...document.querySelectorAll('#crumbs a')].find((a) => a.textContent === 'docs').click(), 1"},
                        {"until": "document.querySelector('#app').dataset.view === 'list'"
                                  " && document.querySelector('#list').innerText.includes('report.md')", "ms": 8000},
                        {"eval": "[document.querySelector('#list').getBoundingClientRect().width,"
                                 " document.querySelector('#app').dataset.embed || null]"})
        self.assertTrue(got[3]["until"], got)
        width, embed = got[-1]["eval"]
        self.assertGreater(width, 100, "the folder list is not visible")
        self.assertIsNone(embed)

    def test_only_the_hub_page_embeds_files(self):
        """The hub page (its port is HUB_WEB_PORT) embeds a file in its panel; a foreign site with the same markup does not."""
        import http.server
        from unittest import mock
        src = f"http://127.0.0.1:{self.port}/open?path=" + quote(os.path.join(self.root, "docs", "report.md")) + "&embed=1"

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                body = f'<iframe src="{src}" width="800" height="500"></iframe>'.encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        pages = []
        for _ in range(2):   # the hub page and a foreign site
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
            pages.append(srv.server_address[1])
        hub, foreign = pages
        with mock.patch.dict(os.environ, {"HUB_WEB_PORT": str(hub)}):
            got = self.page({"go": f"http://127.0.0.1:{hub}/"}, {"sleep": 1500}, {"frames": 1},
                            {"go": f"http://127.0.0.1:{foreign}/"}, {"sleep": 1500}, {"frames": 1})
        self.assertTrue(got[2]["frames"] and all(u.startswith(f"http://127.0.0.1:{self.port}/") for u in got[2]["frames"]),
                        got[2])
        self.assertTrue(got[5]["frames"] and all(u.startswith("chrome-error:") for u in got[5]["frames"]), got[5])

    def hub_page(self, query, sibling=False):
        """The hub page (its port is HUB_WEB_PORT) with report.md embedded the way md-panel does it (/open?…&embed=1 plus
        `query`); window.got keeps what the frame tells the page: [origin, data]. Returns the page port."""
        import http.server
        src = (f"http://127.0.0.1:{self.port}/open?path=" + quote(os.path.join(self.root, "docs", "report.md"))
               + "&embed=1" + query)
        body = (f'<iframe id="f" src="{src}" width="800" height="500"></iframe>'
                + ('<iframe id="s" srcdoc="<p>side</p>"></iframe>' if sibling else '') + '<script>window.got = [];'
                ' addEventListener("message", (e) => { if (e.source === f.contentWindow) got.push([e.origin, e.data]); });'
                '</script>').encode()

        class Page(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *a):
                pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1]

    def to_frame(self, data):
        """A message from the hub page to the embedded window, addressed to the Files origin."""
        return {"eval": f"f.contentWindow.postMessage({json.dumps(data)}, 'http://127.0.0.1:{self.port}'), 1"}

    # the last thing the window told the page about itself
    STATE = "got.filter((m) => m[1].type === 'files:state').map((m) => m[1]).at(-1)"

    def test_the_hub_page_draws_the_header_of_the_embedded_window(self):
        """embed=1&chrome=hub (one header for every panel): the window hides its own header and tells the hub page the file,
        the path and the actions; the page runs an action by its id — a neighbour, the edit mode, Esc."""
        from unittest import mock
        with open(os.path.join(self.root, "docs", "notes.md"), "w") as f:
            f.write("# Notes\n")
        hub = self.hub_page("&chrome=hub")
        state = self.STATE
        with mock.patch.dict(os.environ, {"HUB_WEB_PORT": str(hub)}):
            got = self.page({"go": f"http://127.0.0.1:{hub}/"},
                            {"until": f"{state}?.title === 'report.md'", "ms": 8000},
                            {"eval": "[got.at(-1)[0], " + state + "]"},
                            self.to_frame({"type": "files:do", "id": "prev"}),
                            {"until": f"{state}?.title === 'notes.md'", "ms": 5000},
                            {"eval": "f.focus(), f.contentWindow.focus(), 1"},
                            {"key": "Escape"},
                            {"until": "got.some((m) => m[1].type === 'files:close')", "ms": 5000},
                            self.to_frame({"type": "files:do", "id": "edit"}),
                            {"until": f"{state}?.editing === true", "ms": 5000},
                            {"eval": f"{state}.actions.map((a) => a.id)"})
        self.assertTrue(all(g["until"] for g in got if "until" in g), got)
        origin, first = got[2]["eval"]
        self.assertEqual(origin, f"http://127.0.0.1:{self.port}")
        self.assertEqual([c["label"] for c in first["crumbs"]], [i18n.tr("en", "files.home"), "demo", "docs"])
        ids = [a["id"] for a in first["actions"]]
        for want in ("edit", "prev", "next", "download"):
            self.assertIn(want, ids)
        self.assertNotIn("close", ids)   # the panel has its own cross
        download = next(a for a in first["actions"] if a["id"] == "download")
        self.assertTrue(download["href"].startswith(f"http://127.0.0.1:{self.port}/raw?"), download)
        self.assertIn("download=1", download["href"])
        self.assertTrue(first["info"]["path"].endswith("report.md"), first["info"])
        # the list is navigation and reading: nothing that writes a file or starts a program can be asked for by id
        for banned in ("save", "cancel", "reveal"):
            self.assertNotIn(banned, ids)
            self.assertNotIn(banned, got[10]["eval"])
        self.assertNotIn("edit", got[10]["eval"])

    def test_only_the_hub_page_commands_the_embedded_window(self):
        """A page inside the window (an html report in its sandbox) cannot run the window's actions, an id that is not in
        the list does nothing; the hub page itself can."""
        from unittest import mock
        with open(os.path.join(self.root, "docs", "page.html"), "w") as f:
            f.write("<p>report</p><script>for (const w of [parent, top]) w.postMessage({type: 'files:do', id: 'edit'}, '*');"
                    "</script>")
        hub = self.hub_page("&chrome=hub")
        state = self.STATE
        with mock.patch.dict(os.environ, {"HUB_WEB_PORT": str(hub)}):
            got = self.page({"go": f"http://127.0.0.1:{hub}/"},
                            {"until": f"{state}?.title === 'report.md'", "ms": 8000},
                            self.to_frame({"type": "files:do", "id": "prev"}),
                            {"until": f"{state}?.title === 'page.html'", "ms": 5000},
                            {"sleep": 1500},
                            self.to_frame({"type": "files:do", "id": "nope"}),
                            self.to_frame({"type": "files:do", "id": "save", "path": "/etc/hosts"}),
                            self.to_frame({"type": "files:do", "id": "reveal"}),
                            {"sleep": 800},
                            {"eval": f"[{state}.editing, got.length]"},
                            self.to_frame({"type": "files:do", "id": "edit"}),
                            {"until": f"{state}?.editing === true", "ms": 5000})
        self.assertTrue(all(g["until"] for g in got if "until" in g), got)
        editing, _ = got[9]["eval"]
        self.assertFalse(editing, "a page inside the window switched on editing")

    def test_another_frame_of_the_hub_page_does_not_command_the_window(self):
        """A message from the hub page's own origin that does not come from the parent (another frame of the same page,
        which a plugin or a rendered message could hold) is not obeyed: the window takes only its parent's word."""
        from unittest import mock
        hub = self.hub_page("&chrome=hub", sibling=True)
        state = self.STATE
        side = ("document.getElementById('s').contentWindow.eval("
                "\"parent.document.getElementById('f').contentWindow.postMessage({type: 'files:do', id: 'edit'}, '*')\"), 1")
        with mock.patch.dict(os.environ, {"HUB_WEB_PORT": str(hub)}):
            got = self.page({"go": f"http://127.0.0.1:{hub}/"},
                            {"until": f"{state}?.title === 'report.md'", "ms": 8000},
                            {"eval": side},
                            {"sleep": 1500},
                            {"eval": f"{state}.editing"},
                            self.to_frame({"type": "files:do", "id": "edit"}),
                            {"until": f"{state}?.editing === true", "ms": 5000})
        self.assertTrue(got[1]["until"] and got[2]["eval"] == 1, got)
        self.assertFalse(got[4]["eval"], "another frame of the hub page switched on editing")
        self.assertTrue(got[6]["until"], got)   # the parent's own word still works

    def test_a_page_of_another_origin_is_told_nothing(self):
        """The window talks only to the hub page's exact origin (host and port of HUB_WEB_PORT), never to "*": the same
        frame embedded by a page of another origin (here: the hub page's port, opened as localhost, not as 127.0.0.1; the
        frame-ancestors of the window allow it, so only the window's own target origin stands) is told nothing: the same
        window on the hub page's own origin does tell it (the test above). Obeying only that origin: the check in the
        message handler, and a page inside the window cannot command it (the test below)."""
        from unittest import mock
        hub = self.hub_page("&chrome=hub")
        with mock.patch.dict(os.environ, {"HUB_WEB_PORT": str(hub)}):
            got = self.page({"go": f"http://localhost:{hub}/"},
                            {"sleep": 2500},
                            self.to_frame({"type": "files:do", "id": "prev"}),
                            {"sleep": 1500},
                            {"eval": "got.length"},
                            {"frames": 1})
        # no check that the frame is listed: localhost and 127.0.0.1 are different sites, and Chrome lists such a frame
        # (an out-of-process one) or not by its build; the window loads there — with "*" as the target the page gets 1
        self.assertEqual(got[4]["eval"], 0, "the window wrote to a page of another origin")

    def test_embedded_window_without_the_hub_header_stays_as_it_was(self):
        """embed=1 alone (an older md-panel): the window keeps its own header and tells the page nothing."""
        from unittest import mock
        hub = self.hub_page("")
        with mock.patch.dict(os.environ, {"HUB_WEB_PORT": str(hub)}):
            got = self.page({"go": f"http://127.0.0.1:{hub}/"}, {"sleep": 2500}, {"eval": "got.length"},
                            {"frames": 1})
        self.assertEqual(got[2]["eval"], 0)
        self.assertTrue(got[3]["frames"] and got[3]["frames"][0].startswith(f"http://127.0.0.1:{self.port}/"), got[3])

    def test_the_tab_title_names_what_is_open_the_file_first(self):
        """Owner 2026-12-07: every "Files" tab was titled the same and could not be told apart. The title says what is
        open - the file name first (a narrow tab shows only the start), then its folder, then the section - and follows
        every move: a folder, the project root, the browser's Back."""
        home = i18n.tr("en", "files.home")
        file_title = i18n.tr("en", "files.title_file", name="report.md", folder="docs", section=home)
        dir_title = i18n.tr("en", "files.title_dir", folder="docs", section=home)
        root_title = i18n.tr("en", "files.title_dir", folder="demo", section=home)
        self.assertTrue(file_title.startswith("report.md"), file_title)
        title = {"eval": "document.title"}

        def is_(want):
            return {"until": f"document.title === {json.dumps(want)}", "ms": 8000}
        got = self.page({"go": self.url("docs/report.md")}, is_(file_title), title,
                        {"eval": "[...document.querySelectorAll('#crumbs a')].find((a) => a.textContent === 'docs').click(), 1"},
                        is_(dir_title),
                        {"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/demo"}, is_(root_title),
                        # the folder is up before the next move: under load a hash set right after "go" met the move to the
                        # folder still on its way, and Back then led past it
                        {"go": self.url("docs")}, is_(dir_title), {"eval": "location.hash = '#/demo/docs/report.md', 1"}, is_(file_title),
                        {"eval": "history.back(), 1"}, is_(dir_title))
        self.assertTrue(all(g["until"] for g in got if "until" in g), got)
        self.assertEqual(got[2]["eval"], file_title)

    def test_a_relative_link_of_a_document_opens_that_file(self):
        """[next](second.md) led to /second.md of the server — "no such page"."""
        with open(os.path.join(self.root, "docs", "links.md"), "w") as f:
            f.write("[a](second.md) [b](../img/a.png) [c](./sub%20dir/x.md#L3) [d](../../../etc/passwd) [e](https://example.com/x.md)"
                    " [f](/home/x/y.md) [g](mailto:a@example.com) [h](#part) [i](second.md?x=1#part)\n")
        with open(os.path.join(self.root, "docs", "second.md"), "w") as f:
            f.write("# Second\n")
        got = self.page({"go": self.url("docs/links.md")}, {"until": "!!document.querySelector('#view .md a')", "ms": 8000},
                        {"eval": "[...document.querySelectorAll('#view .md a')].map((a) => a.getAttribute('href'))"},
                        {"eval": "(document.querySelector('#view .md a').click(), 1)"},
                        {"until": "document.querySelector('#view .md h1')?.textContent === 'Second'", "ms": 8000})
        self.assertEqual(got[2]["eval"], ["#/demo/docs/second.md", "#/demo/img/a.png", "#/demo/docs/sub%20dir/x.md?line=3",
                                          "#/demo/etc/passwd",   # above the root folder there is no way: a path inside it, not there
                                          "https://example.com/x.md", "/home/x/y.md", "mailto:a@example.com", "#part", "#/demo/docs/second.md"])
        self.assertTrue(got[-1]["until"], got)

    def test_close_and_neighbours(self):
        """← → — neighbouring files of the folder, Esc and the cross — back to the folder, the browser's Back — the file again."""
        def on(name):  # the file is open: its path is in the line above it (before that the keys would go to the previous file)
            return {"until": f"(document.querySelector('#view .meta .path')?.textContent || '').replace(/\\\\/g, '/').endsWith('/{name}')"}
        got = self.page({"go": self.url("img/b.png")}, on("b.png"),
                        self.key("ArrowRight"), on("c.png"),
                        self.key("ArrowRight"), {"sleep": 300}, on("c.png"),  # the last one — nowhere further
                        self.key("ArrowLeft"), on("b.png"),
                        self.key("Escape"), {"until": "decodeURIComponent(location.hash) === '#/demo/img'"},
                        {"until": "document.querySelector('#app').dataset.view === 'list' && !document.querySelector('#acts .close')"},
                        {"eval": "history.back(), 1"}, on("b.png"),
                        {"eval": "document.querySelector('#acts .close').getAttribute('href')"})
        self.assertTrue(all(g["until"] for g in got if "until" in g), got)
        self.assertEqual(got[-1]["eval"], "#/demo/img")


if __name__ == "__main__":
    unittest.main()
