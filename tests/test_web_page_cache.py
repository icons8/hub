"""The page opens without revalidating its files: index.html names a script or a stylesheet with the sum of its content
(/static/v/<assets>/js/x.js?v=<sum>), so an update asks for what changed only, and a file is cached for good only when the
bytes sent are the bytes its address names. Before, every open revalidated ~70 files
(304 each): over a phone's ~100 ms round trip that was most of the first screen."""
import tests  # noqa: F401
import hashlib
import http.client
import json
import os
import re
import shutil
import tempfile
from unittest import mock

import platforms

from modules.web import pagecache, server
from tests.test_web import WebTest
from tests.test_web_e2e import PageInChrome

IMMUTABLE = "immutable"


class PageCache(WebTest):
    def get(self, path, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        c.request("GET", path, headers={"Host": f"127.0.0.1:{self.port}", **(headers or {})})
        r = c.getresponse()
        out = r.status, r.read(), {k.lower(): v for k, v in r.getheaders()}
        c.close()
        return out

    def copy_static(self):
        static = tempfile.mkdtemp(prefix="page-cache-")
        self.addCleanup(platforms.current.rmtree, static)
        shutil.copytree(server.STATIC, static, dirs_exist_ok=True)
        patch = mock.patch.object(server, "STATIC", static)
        patch.start()
        self.addCleanup(patch.stop)
        return static

    def change(self, static, rel, tail=b"\n// changed\n"):
        with open(os.path.join(static, *rel.split("/")), "ab") as f:
            f.write(tail)

    def table(self, page):
        """{plain address: the address with a version} of the page's import map, its stylesheets and plain scripts."""
        got = json.loads(re.search(r'<script type="importmap">(.*?)</script>', page, re.S).group(1))["imports"]
        named = re.findall(r'<(?:link rel="stylesheet" href|script src)="(/static/v/[0-9a-f]{12}/([^"?]+)\?[^"]*)"', page)
        return {**{k: v for k, v in got.items() if not k.startswith("/static/v/")}, **{"/static/" + rel: at for at, rel in named}}

    def versioned(self):
        """The version of the whole folder, as an earlier page named its files, and the page."""
        code, page, _ = self.get("/")
        self.assertEqual(code, 200)
        page = page.decode()
        m = re.search(r'<meta name="hub-page-v" content="([0-9a-f]{12})">', page)
        self.assertTrue(m, "no version of the page")
        return m.group(1), page

    def test_the_heads_of_clean_are_kept_for_a_day_not_asked_about_on_every_open(self):
        # the page names a head by /static/clean/a/<file> in its inline styles, so it cannot be under a version; with no-cache each of
        # them cost a round trip on every open of the app and came in as a grey square after the text
        code, body, head = self.get("/static/clean/a/hub.png")
        self.assertEqual(code, 200)
        self.assertIn("max-age=86400", head["cache-control"])
        self.assertTrue(head["etag"])
        code, body304, head304 = self.get("/static/clean/a/hub.png", {"If-None-Match": head["etag"]})
        self.assertEqual((code, body304), (304, b""))
        self.assertIn("max-age=86400", head304["cache-control"])
        # the other files of Clean keep revalidating
        self.assertEqual(self.get("/static/clean/rest.js")[2]["cache-control"], "no-cache")
        # what counts is the file the address leads to, not how the address begins
        code, _, head = self.get("/static/clean/a/../rest.js")
        self.assertEqual((code, head["cache-control"]), (200, "no-cache"))

    def test_a_head_kept_for_a_day_is_never_changed_under_its_name(self):
        # the day's cache holds on "a new head is a new file name": a browser that has hub.png will not ask for it again for a day, so a
        # file of clean/a/ with other bytes under the same name stays the old picture there. tests/golden/clean_heads.json lists the
        # files and their hashes; a head that must look different goes under a new name (and into the list of faces, faces.js)
        heads = os.path.join(server.STATIC, "clean", "a")
        with open(os.path.join(os.path.dirname(__file__), "golden", "clean_heads.json")) as f:
            listed = json.load(f)
        have = {}
        for name in sorted(os.listdir(heads)):
            with open(os.path.join(heads, name), "rb") as f:
                have[name] = hashlib.sha256(f.read()).hexdigest()
        changed = sorted(n for n in listed if n in have and have[n] != listed[n])
        self.assertEqual(changed, [], "the bytes of a head changed under its name — browsers keep the old one for a day: give the "
                                      "new picture a new name, and keep the old file")
        self.assertEqual(sorted(set(have) - set(listed)), [], "a new head: add its sha256 to tests/golden/clean_heads.json")
        self.assertEqual(sorted(set(listed) - set(have)), [], "a head that was served is gone: an old page may still ask for it, "
                                                              "keep the file or take it off tests/golden/clean_heads.json knowingly")

    def test_the_page_names_every_file_by_its_own_sum_and_maps_both_ways_of_an_import(self):
        ver, page = self.versioned()
        self.assertEqual(ver, pagecache.walk(server.STATIC)[0])
        sums = pagecache.walk(server.STATIC)[1]
        prefix = f"/static/v/{pagecache.assets(sums)[0]}/"
        # the core's own sheets by the address; a plugin's (a bundled one's too: Flow names flow.css) comes from /ext/, a
        # module's from /mod/, each marked data-plugin
        tags = re.findall(r'<link rel="stylesheet" href="([^"]+)"([^>]*)>', page)
        links = [h for h, _ in tags if not h.startswith(("/ext/", "/mod/"))]
        self.assertGreater(len(links), 15)
        self.assertTrue(all("data-plugin=" in rest for h, rest in tags if h.startswith(("/ext/", "/mod/"))), tags)
        for at in links:
            rel = at[len(prefix):].split("?")[0]
            self.assertEqual(at, f"{prefix}{rel}?v={pagecache.own(sums, rel)}")
        self.assertNotIn('="/static/js/', page)
        self.assertNotIn('="/static/css/', page)
        # every script under both addresses an import comes by: the plain one (a plugin, a test) and the one a relative import
        # of a versioned module gives — one file, one address, whoever asks
        table = json.loads(re.search(r'<script type="importmap">(.*?)</script>', page, re.S).group(1))
        want = {}
        for rel in sums:
            if rel.endswith(".js"):
                want[f"/static/{rel}"] = want[prefix + rel] = f"{prefix}{rel}?v={pagecache.own(sums, rel)}"
        self.assertEqual(table, {"imports": want})
        # the entry goes through the map: a browser without import maps loads all modules by the plain addresses
        # (as before), never one module under two addresses — a plugin importing /static/js/dom.js shares its state
        self.assertIn('<script type="module">import "/static/js/main.js";</script>', page)
        self.assertEqual(page.count('type="module"'), 1)
        # an empty cache: the entry starts loading at once, not after the vendor scripts (the scanner does not read
        # an inline import)
        hinted = re.findall(r'<link rel="modulepreload" href="([^"]+)">', page)
        self.assertEqual(hinted[0], want["/static/js/main.js"])
        self.assertTrue(set(hinted) <= set(want.values()), "a hint of another address is a second request")
        self.assertLess(page.index('type="importmap"'), page.index('rel="modulepreload"'))
        plain = re.findall(r'<script src="([^"]+)"></script>', page)
        # first the chosen look, in <head> before the first paint (js/first-paint.js, not a module), then the vendor ones
        self.assertEqual(plain[0], want["/static/js/first-paint.js"], plain)
        self.assertLess(page.index("first-paint.js?v="), page.index("<body"))
        vendor = plain[1:]
        self.assertEqual(len(vendor), 3, vendor)
        self.assertTrue(all(re.fullmatch(r"/vendor/v/[0-9a-f]{12}/\w+\.min\.js", v) for v in vendor), vendor)
        # the home screen icon keeps its plain address: a new address on every update would update the installed app
        self.assertIn('<link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png">', page)
        # the map comes before anything that loads a module
        self.assertLess(page.index('type="importmap"'), page.index('type="module"'))
        self.assertLess(page.index('type="importmap"'), page.index('<link rel="stylesheet"'))

    def test_after_an_update_only_the_changed_files_have_new_addresses(self):
        static = self.copy_static()
        ver, page = self.versioned()
        before = self.table(page)
        self.change(static, "js/state.js")
        self.change(static, "css/dock.css", b"\n/* changed */\n")
        self.change(static, "clean/icons8.json", b"\n")   # no page file names it
        new, page = self.versioned()
        after = self.table(page)
        self.assertNotEqual(new, ver)   # the page is another version: the phone app's line "updated"
        self.assertEqual({k for k in before if before[k] != after[k]}, {"/static/js/state.js", "/static/css/dock.css"})
        self.assertEqual(set(before), set(after))
        # what was kept for the files that did not change is still good, and the changed one comes anew for everyone
        code, body, h = self.get(before["/static/js/feed.js"])
        self.assertEqual((code, IMMUTABLE in h["cache-control"]), (200, True))
        code, body, h = self.get(after["/static/js/state.js"])
        self.assertEqual((code, IMMUTABLE in h["cache-control"], body.endswith(b"// changed\n")), (200, True, True))

    def test_a_changed_font_or_picture_of_a_stylesheet_is_asked_for_anew(self):
        # a stylesheet names it by an address next to its own, without a sum: the folder in the address is another one then
        static = self.copy_static()
        before = self.table(self.versioned()[1])
        self.change(static, "clean/now.svg", b"<!-- changed -->")
        after = self.table(self.versioned()[1])
        self.assertEqual([k for k in before if before[k] == after[k]], [])
        at = after["/static/clean/clean.css"].rsplit("/", 1)[0] + "/now.svg"
        code, body, h = self.get(at)
        self.assertEqual((code, IMMUTABLE in h["cache-control"], body.endswith(b"changed -->")), (200, True, True))
        # the address of the page before it gets the picture of today for this load only
        old = before["/static/clean/clean.css"].rsplit("/", 1)[0] + "/now.svg"
        self.assertEqual(self.get(old)[2]["cache-control"], "no-cache")

    def test_whatever_a_page_file_names_next_to_itself_is_cached_for_good(self):
        sums = pagecache.walk(server.STATIC)[1]
        beside, files = pagecache.assets(sums)
        for rel in ("clean/f/GeistVariable.woff2", "clean/lora-700-latin.woff2", "fonts/onest-latin.woff2", "clean/faces.json",
                    "clean/i/clock.svg", "emoji/en.json", "js/mictap-worklet.js", "clean/dir-icons/home.png"):
            self.assertIn(rel, files)
            self.assertIn(IMMUTABLE, self.get(f"/static/v/{beside}/{rel}")[2]["cache-control"], rel)
        # every address made of import.meta.url is of a shape the list understands: another one is asked about on every open
        for rel in sums:
            if rel.endswith(".js"):
                with open(os.path.join(server.STATIC, *rel.split("/")), encoding="utf-8") as f:
                    text = f.read()
                made = len(re.findall(r"new URL\([^;\n]*?, import\.meta\.url\)", text))
                self.assertEqual(len(pagecache._names(rel, text.encode())), made, rel)
        # not among them: a file no page file names so; it goes revalidated
        self.assertNotIn("clean/icons8.json", files)
        self.assertEqual(self.get(f"/static/v/{beside}/clean/icons8.json")[2]["cache-control"], "no-cache")

    def test_the_document_of_an_earlier_version_gets_the_right_files_or_marked_ones(self):
        # the phone app starts the document it kept; what its cache lost comes from the hub of today: a file that did not
        # change is that document's own, a changed one says that the page is made of two versions (js/api.js loads it anew)
        static = self.copy_static()
        kept = self.table(self.versioned()[1])
        self.change(static, "js/state.js")
        self.versioned()
        _, body, h = self.get(kept["/static/js/dom.js"])
        self.assertEqual((IMMUTABLE in h["cache-control"], server.pagecache.MIXED in body), (True, False))
        _, body, h = self.get(kept["/static/js/state.js"])
        self.assertEqual(h["cache-control"], "no-cache")
        self.assertTrue(body.endswith(b"// changed\n" + server.pagecache.MIXED))
        # back at that version: the same address is for good again, and a 304 does not promote the marked bytes
        shutil.copy(os.path.join(os.path.dirname(server.__file__), "static", "js", "state.js"), os.path.join(static, "js", "state.js"))
        code, body, h2 = self.get(kept["/static/js/state.js"], {"If-None-Match": h["etag"]})
        self.assertEqual((code, IMMUTABLE in h2["cache-control"], server.pagecache.MIXED in body), (200, True, False))

    def test_a_file_of_the_current_version_is_cached_for_good(self):
        ver, _ = self.versioned()
        code, body, h = self.get(f"/static/v/{ver}/js/main.js")
        self.assertEqual(code, 200)
        with open(os.path.join(server.STATIC, "js", "main.js"), "rb") as f:
            self.assertEqual(body, f.read())
        self.assertIn(IMMUTABLE, h["cache-control"])
        self.assertIn("max-age=31536000", h["cache-control"])
        self.assertTrue(h["content-type"].startswith("text/javascript"))
        # a font behind a relative url(../fonts/…) of a versioned stylesheet is under the same version
        fonts = sorted(f for f in os.listdir(os.path.join(server.STATIC, "fonts")) if f.endswith(".woff2"))
        code, _, h = self.get(f"/static/v/{ver}/fonts/{fonts[0]}")
        self.assertEqual((code, IMMUTABLE in h["cache-control"]), (200, True))
        # a revalidation (a hard reload) of the same bytes: 304, still for good
        code, body, h2 = self.get(f"/static/v/{ver}/js/main.js", {"If-None-Match": self.get(f"/static/v/{ver}/js/main.js")[2]["etag"]})
        self.assertEqual((code, body), (304, b""))
        self.assertIn(IMMUTABLE, h2["cache-control"])

    def test_the_old_addresses_stay_revalidated(self):
        for path in ("/static/js/main.js", "/vendor/marked.min.js"):
            code, _, h = self.get(path)
            self.assertEqual(code, 200)
            self.assertEqual(h["cache-control"], "no-cache")

    def test_vendor_scripts_of_the_current_version_are_cached_for_good(self):
        _, page = self.versioned()
        src = re.search(r'<script src="(/vendor/v/[0-9a-f]{12}/marked\.min\.js)"', page).group(1)
        code, body, h = self.get(src)
        self.assertEqual(code, 200)
        self.assertIn(IMMUTABLE, h["cache-control"])
        with open(os.path.join(server.VENDOR_DIR, "marked.min.js"), "rb") as f:
            self.assertEqual(body, f.read())
        ver = src.split("/")[3]
        for path in (f"/vendor/v/{ver}/nope.min.js", f"/vendor/v/{ver}/../server.py", "/vendor/v/zz/marked.min.js"):
            self.assertEqual(self.get(path)[0], 404, path)
        self.assertEqual(self.get(src + "?x=1")[0], 200)

    def test_an_entry_of_another_shape_leaves_the_page_as_it_was(self):
        # rather than the entry under a versioned src and plugins importing the plain address: two copies of a
        # module in a browser without import maps
        static = self.copy_static()
        path = os.path.join(static, "index.html")
        with open(path, encoding="utf-8") as f:
            page = f.read()
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(page.replace('<script type="module" src="/static/js/main.js">', '<script type="module" defer src="/static/js/main.js">'))
        code, got, _ = self.get("/")
        self.assertEqual(code, 200)
        self.assertNotIn(b"/static/v/", got)
        self.assertNotIn(b"importmap", got)
        self.assertIn(b'src="/static/js/main.js"', got)

    def test_another_version_gets_the_disk_file_without_long_caching(self):
        ver, _ = self.versioned()
        other = "0" * 12 if ver != "0" * 12 else "1" * 12
        code, body, h = self.get(f"/static/v/{other}/js/main.js")
        self.assertEqual(code, 200)
        self.assertEqual(h["cache-control"], "no-cache")
        # a script says that it is another version's (the phone app's earlier copy of the page asks for what its cache lost)
        with open(os.path.join(server.STATIC, "js", "main.js"), "rb") as f:
            self.assertEqual(body, f.read() + server.pagecache.MIXED)
        # its tag is its own: the marked bytes are not made good for ever by a 304 once the hub is at that version
        self.assertNotEqual(h["etag"], self.get(f"/static/v/{ver}/js/main.js")[2]["etag"])
        self.assertEqual(self.get(f"/static/v/{other}/js/main.js", {"If-None-Match": h["etag"]})[0], 304)
        with open(os.path.join(server.STATIC, "css", "dock.css"), "rb") as f:
            self.assertEqual(self.get(f"/static/v/{other}/css/dock.css")[1], f.read())

    def test_a_file_changed_after_the_page_was_served_is_not_cached_for_good(self):
        # an update lands between the page and its modules: the old version's address gets the new bytes, but only
        # for this load — otherwise the old version's address keeps the new bytes for a year (a rollback to it would
        # run a mix)
        static = self.copy_static()
        ver, _ = self.versioned()
        path = os.path.join(static, "js", "main.js")
        with open(path, "ab") as f:
            f.write(b"\n// changed\n")
        code, body, h = self.get(f"/static/v/{ver}/js/main.js")
        self.assertEqual(code, 200)
        self.assertTrue(body.endswith(b"// changed\n" + server.pagecache.MIXED))
        self.assertEqual(h["cache-control"], "no-cache")
        # the next page points at the new version, and that one is cached for good
        new, _ = self.versioned()
        self.assertNotEqual(new, ver)
        code, body, h = self.get(f"/static/v/{new}/js/main.js")
        self.assertEqual((code, IMMUTABLE in h["cache-control"]), (200, True))
        self.assertTrue(body.endswith(b"// changed\n"))

    def test_a_file_changed_within_the_walk_cache_is_not_cached_for_good(self):
        # the walk is cached for a moment: a file replaced inside that moment must not go out for good under the
        # version the walk still names
        static = self.copy_static()
        ver, _ = self.versioned()
        with mock.patch("time.time", return_value=__import__("time").time()):
            path = os.path.join(static, "js", "state.js")
            with open(path, "ab") as f:
                f.write(b"\n// changed\n")
            code, body, h = self.get(f"/static/v/{ver}/js/state.js")
        self.assertEqual(code, 200)
        self.assertEqual(h["cache-control"], "no-cache")

    def test_a_walk_that_began_earlier_does_not_overwrite_a_newer_one(self):
        # walk A has read the files before an update; the update lands and walk B (a page open) finishes first with
        # the new version; A finishing later must not put the old version back (the new files would go out
        # revalidated for the next seconds)
        from modules.web import pagecache
        static = self.copy_static()
        old, _ = pagecache.walk(static)
        real_walk, newer = os.walk, []

        def slow(top, *a, **k):
            yield from real_walk(top, *a, **k)
            if not newer:   # A has read every file: now the update and B
                newer.append(None)
                with open(os.path.join(static, "js", "feed.js"), "ab") as f:
                    f.write(b"\n// changed\n")
                newer[0] = pagecache.walk(static)[0]

        with mock.patch.object(pagecache.os, "walk", slow):
            self.assertEqual(pagecache.walk(static)[0], old)
        self.assertNotEqual(newer[0], old)
        self.assertEqual(pagecache.walk(static, pagecache.FRESH)[0], newer[0])

    def test_the_page_tag_follows_the_version(self):
        # index.html itself does not change when a module does: its tag must, or a 304 would keep the old version's
        # addresses (and their year-long copies) in the browser
        static = self.copy_static()
        _, _, h = self.get("/")
        tag = h["etag"]
        self.assertEqual(self.get("/", {"If-None-Match": tag})[0], 304)
        with open(os.path.join(static, "js", "feed.js"), "ab") as f:
            f.write(b"\n// changed\n")
        code, _, h = self.get("/", {"If-None-Match": tag})
        self.assertEqual(code, 200)
        self.assertNotEqual(h["etag"], tag)

    def test_versioned_addresses_stay_inside_static(self):
        ver, _ = self.versioned()
        for path in (f"/static/v/{ver}/../server.py", f"/static/v/{ver}/%2e%2e/server.py", f"/static/v/{ver}/",
                     f"/static/v/{ver}/js/nope.js", "/static/v/zz/js/main.js"):
            self.assertEqual(self.get(path)[0], 404, path)

    def test_the_version_is_the_content_of_static(self):
        static = self.copy_static()
        ver, _ = self.versioned()
        main = os.path.join(static, "js", "main.js")
        st = os.stat(main)
        os.utime(main, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))   # portable: sets the time itself; the version is the content
        self.assertEqual(self.versioned()[0], ver)
        with open(os.path.join(static, "js", ".DS_Store"), "wb") as f:   # Finder, editors: not a served file
            f.write(b"x")
        self.assertEqual(self.versioned()[0], ver)
        with open(os.path.join(static, "css", "base.css"), "ab") as f:
            f.write(b"\n")
        with mock.patch("time.time", return_value=__import__("time").time() + 10):
            self.assertNotEqual(self.versioned()[0], ver)

    def test_index_file_alone_keeps_plain_addresses(self):
        # a page server started before the update serves the new index.html as it is: no versions, no map — the files
        # must load from the plain addresses
        with open(os.path.join(server.STATIC, "index.html"), encoding="utf-8") as f:
            page = f.read()
        self.assertNotIn("/static/v/", page)
        self.assertNotIn("importmap", page)
        self.assertIn('<script type="module" src="/static/js/main.js">', page)

    def test_sha_of_served_bytes_is_the_tag(self):
        ver, _ = self.versioned()
        _, body, h = self.get(f"/static/v/{ver}/js/api.js")
        self.assertEqual(h["etag"], 'W/"%s"' % hashlib.sha1(body).hexdigest()[:20])


PLAIN = "performance.getEntriesByType('resource').map((e) => e.name).filter((n) => /\\/static\\/.*\\.js$/.test(n.split('?')[0]))"


class PageCacheInChrome(PageInChrome):
    def setUp(self):
        super().setUp()
        self.asked = []
        handler = self.server.RequestHandlerClass
        get = handler.do_GET

        def note(request):
            self.asked.append(request.path)
            return get(request)

        self.enterContext(mock.patch.object(handler, "do_GET", note))
        self.url = f"http://127.0.0.1:{self.port}/"

    def files(self):
        """The page's files asked for since the last call. Icons (manifest, the home screen) keep plain, revalidated addresses."""
        got = [p for p in self.asked if p.startswith(("/static/js/", "/static/css/", "/static/fonts/", "/static/ui/", "/static/v/", "/vendor/"))]
        del self.asked[:]
        return got

    def copy_static(self):
        static = tempfile.mkdtemp(prefix="page-cache-")
        self.addCleanup(platforms.current.rmtree, static)
        shutil.copytree(server.STATIC, static, dirs_exist_ok=True)
        self.enterContext(mock.patch.object(server, "STATIC", static))
        return static

    def test_a_second_open_asks_the_server_for_no_page_file_and_plain_imports_share_the_modules(self):
        self.seed()
        # a module imported by its plain address (plugins, tests) is the page's own: the state it reads is filled. So is one under
        # ui/ (the bundled "components" names /static/ui/stories.js): before, it came with a second copy of all it imports
        same = ("(async () => { const m = await import('/static/js/state.js'); await import('/static/ui/stories.js'); const all = " + PLAIN + ";"
                " window.__same = { snap: !!(m.S.snap && m.S.snap.sessions), plain: all.filter((n) => !n.includes('?v=')),"
                " all: all.length, files: new Set(all.map((n) => n.split('?')[0].replace(/\\/v\\/[0-9a-f]{12}/, ''))).size }; })(), 1")
        first = self.page({"go": self.url}, {"until": "!!document.querySelector('#list li')"},
                          {"eval": same}, {"until": "!!window.__same"}, {"eval": "window.__same"})
        self.assertTrue(first[1]["until"] and first[3]["until"], first)
        got = first[4]["eval"]
        self.assertEqual((got["snap"], got["plain"]), (True, []))
        self.assertGreater(got["all"], 40)
        self.assertEqual(got["all"], got["files"], "a module under two addresses")
        asked = self.files()
        self.assertTrue(any(p.startswith("/static/v/") for p in asked), asked)
        self.assertTrue(any(p.startswith("/vendor/v/") for p in asked), asked)
        self.assertEqual(sorted(set(asked)), sorted(asked), "asked for twice")   # a hint, a font of first-paint.js: the address the page uses
        again = self.page({"go": "about:blank"}, {"go": self.url}, {"until": "!!document.querySelector('#list li')"})
        self.assertTrue(again[2]["until"], again)
        self.assertEqual(self.files(), [])

    def test_after_an_update_the_page_asks_for_the_changed_files_only(self):
        static = self.copy_static()
        self.seed()
        drawn = {"until": "!!document.querySelector('#list li')"}
        self.assertTrue(self.page({"go": self.url}, drawn)[1]["until"])
        self.assertGreater(len(self.files()), 100)
        with open(os.path.join(static, "js", "who.js"), "ab") as f:
            f.write(b"\nexport const fresh = 'of the update';\n")
        with open(os.path.join(static, "css", "dock.css"), "ab") as f:
            f.write(b"\n:root { --fresh: 1; }\n")
        got = self.page({"go": "about:blank"}, {"go": self.url}, drawn,
                        {"eval": "import('/static/js/who.js').then((m) => { window.__fresh = [m.fresh, getComputedStyle(document.documentElement).getPropertyValue('--fresh')]; }), 1"},
                        {"until": "!!window.__fresh"}, {"eval": "window.__fresh"})
        self.assertEqual([got[2]["until"], got[5]["eval"]], [True, ["of the update", "1"]])
        self.assertEqual(sorted(re.sub(r"^/static/v/\w+/|\?v=\w+$", "", p) for p in self.files()), ["css/dock.css", "js/who.js"])

    def test_a_page_loaded_while_the_hub_was_updated_is_loaded_anew_once(self):
        # its document is of before the update and a file that came later is of after it: in a browser such a page stayed as it was
        static = self.copy_static()
        self.seed()
        real = pagecache.page

        def update(*a, **k):
            html = real(*a, **k)
            if not self.updated:
                self.updated = True
                with open(os.path.join(static, "js", "who.js"), "ab") as f:
                    f.write(b"\nexport const fresh = 1;\n")
            return html

        self.updated = False
        nav = "performance.getEntriesByType('navigation')[0].type"
        with mock.patch.object(pagecache, "page", update):
            got = self.page({"go": self.url}, {"until": f"{nav} === 'reload' && !!document.querySelector('#list li')", "ms": 15000},
                            {"sleep": 1500}, {"eval": "[performance.timeOrigin < Date.now() - 1400, !!globalThis.hubMixedFiles]"})
        self.assertTrue(got[1]["until"], "left as it is, half old and half new")
        self.assertEqual(got[3]["eval"], [True, False])


def load_tests(loader, standard, pattern):
    import unittest
    return unittest.TestSuite(cls(n) for cls in (PageCache, PageCacheInChrome) for n in cls.__dict__ if n.startswith("test_"))
