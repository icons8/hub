"""The icon of a plugin installed from a marketplace is the one of its catalog entry (modules/web/catalogicon.py): a
catalog gives its plugins new icons at once, and the list of the installed shows them without a new version of each
plugin. No catalog, entry, icon or file — the icon of the plugin's own folder, as before."""
import tests  # noqa: F401 — keep the machine's settings out of the test
import http.client
import json
import os
import threading
import unittest
from unittest import mock

from core import codestore, marketplaces, pluginicon
from tests import test_web
from tests.test_marketplace import Catalog

OLD = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 8 8"><rect width="8" height="8"/></svg>'
GLYPH = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path d="M4 4h16v16H4z"/></svg>'
TILE = pluginicon.tile(GLYPH, 0, "forma-regular-filled/box")
OWN = "/api/plugins/icon?name=shop:owl"


def owl(**extra):
    return {"name": "owl", "source": {"github": "bob/owl", "sha": "a" * 40}, "version": "1.0.0", **extra}


class Installed(test_web.WebTest):
    def setUp(self):
        super().setUp()
        self.cfg_path = os.path.join(self.state, "hub.json")
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": self.cfg_path})
        env.start()
        self.addCleanup(env.stop)
        wait = mock.patch("modules.web.catalogicon.WAIT", 60)   # a busy machine: the read is waited for to its end
        wait.start()
        self.addCleanup(wait.stop)
        self.write({})
        self.src = Catalog(self, {"name": "shop", "plugins": [owl(icon="icons/owl.svg")]}, {"icons/owl.svg": TILE})
        marketplaces.add(self.state, self.cfg_path, self.src.bare)
        self.put("shop:owl")

    def write(self, cfg):
        with open(self.cfg_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def cfg(self):
        with open(self.cfg_path, encoding="utf-8") as f:
            return json.load(f)

    def put(self, key, man=None, svg=OLD, **rec):
        """An installed plugin: its folder with a manifest and an icon, and its record in hub.json."""
        path = os.path.join(self.state, "plugins", key.replace(":", "-"))
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "hub-plugin.json"), "w", encoding="utf-8") as f:
            json.dump({"name": "owl", "web": "main.js", "icon": "owl.svg", "version": "1.0.0", **(man or {})}, f)
        with open(os.path.join(path, "owl.svg"), "w", encoding="utf-8") as f:
            f.write(svg)
        cfg = self.cfg()
        rec = {"path": path, "web": "main.js", "source": "bob/owl", "market": "shop", "entry": "owl", "commit": "a" * 40, **rec}
        cfg.setdefault("extensions", {})[key] = {k: v for k, v in rec.items() if v is not None}
        self.write(cfg)

    def release(self, *entries, files=None):
        self.src.commit({"name": "shop", "plugins": list(entries)}, files or {})
        lines, ok = marketplaces.update(self.state, self.cfg_path, "shop")
        self.assertTrue(ok, lines)

    def row(self, key="shop:owl"):
        (p,) = [x for x in self.web.plugins() if x["name"] == key]
        return p

    def served(self, url):
        code, body = self.req("GET", url)
        return body.decode().replace("\r\n", "\n") if code == 200 else code   # the test repo writes text files

    def assertOwn(self, key="shop:owl", tile=False):
        p = self.row(key)
        self.assertEqual((p["icon"], p["tile"]), (f"/api/plugins/icon?name={key}", tile))
        self.assertNotIn("icon_own", p)

    def test_a_new_tile_of_the_catalog_replaces_the_old_picture_of_the_plugin(self):
        p = self.row()
        self.assertEqual((self.served(p["icon"]), p["tile"]), (TILE, True))
        self.assertEqual((p["icon_own"], p["tile_own"], self.served(p["icon_own"])), (OWN, False, OLD))

    def test_an_old_picture_of_the_catalog_is_no_tile_even_when_the_manifest_has_a_color(self):
        self.put("shop:owl", {"iconColor": 3})
        picture = OLD.replace("8 8", "9 9")
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": picture})
        p = self.row()
        self.assertEqual((self.served(p["icon"]), p["tile"], p["tile_own"]), (picture, False, True))

    def test_the_authors_new_version_with_the_old_icon_keeps_the_catalogs_one(self):
        self.row()
        self.put("shop:owl", {"version": "2.0.0"}, commit="b" * 40)
        p = self.row()
        self.assertEqual((p["version"], self.served(p["icon"]), p["tile"]), ("2.0.0", TILE, True))

    def test_a_catalog_commit_with_another_icon_is_another_address(self):
        before = self.row()["icon"]
        other = pluginicon.tile(GLYPH, 1, "forma-regular-filled/box")
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": other})
        after = self.row()["icon"]
        self.assertNotEqual(before, after)
        self.assertEqual(self.served(after), other)

    def test_no_entry_no_icon_no_file_or_no_catalog_leaves_the_plugins_own(self):
        self.release(owl(name="fox", icon="icons/owl.svg"))
        self.assertOwn()
        self.release(owl())
        self.assertOwn()
        self.release(owl(icon="icons/gone.svg"))
        self.assertOwn()
        self.release(owl(icon="icons/owl.svg"))
        self.assertIn("icon_own", self.row())
        cfg = self.cfg()
        cfg["marketplaces"] = {}
        self.write(cfg)
        self.assertOwn()

    def test_a_plugin_not_from_the_catalog_keeps_its_own(self):
        self.put("bob:owl", {"iconColor": 3}, market=None, entry=None)
        self.assertOwn("bob:owl", tile=True)

    def test_a_namesake_from_another_repo_does_not_get_the_icon(self):
        self.put("shop:owl", source="eve/owl")
        self.assertOwn()
        self.put("shop:owl", source="eve/owl", entry=None)
        self.assertOwn()

    def test_an_icon_over_the_limit_is_not_taken(self):
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": OLD + " " * marketplaces.ICON_MAX})
        self.assertOwn()

    def test_several_icons_each_go_to_their_own_plugin(self):
        fox, shared = pluginicon.tile(GLYPH, 2, "forma-regular-filled/fox"), "icons/copy.svg"
        self.release(owl(icon="icons/owl.svg"), owl(name="fox", source={"github": "bob/fox", "sha": "c" * 40}, icon="icons/fox.svg"),
                     owl(name="bat", source={"github": "bob/bat", "sha": "d" * 40}, icon=shared),
                     files={"icons/fox.svg": fox, shared: TILE})
        self.put("shop:fox", source="bob/fox", entry="fox")
        self.put("shop:bat", source="bob/bat", entry="bat")
        self.assertEqual([self.served(self.row(f"shop:{n}")["icon"]) for n in ("owl", "fox", "bat")], [TILE, fox, TILE])

    def test_git_is_read_once_per_catalog_commit_not_per_plugin_or_request(self):
        self.release(owl(icon="icons/owl.svg"), owl(name="fox", source={"github": "bob/fox", "sha": "c" * 40}, icon="icons/fox.svg"),
                     files={"icons/fox.svg": OLD})
        self.put("shop:fox", source="bob/fox", entry="fox")
        with mock.patch.object(codestore, "git", side_effect=codestore.git) as git:
            icons = [self.row(k)["icon"] for k in ("shop:owl", "shop:fox")]
            first = git.call_count
            for _ in range(5):
                self.web.plugins()
            [self.served(i) for i in icons]
        self.assertLessEqual(first, 6)
        self.assertEqual(git.call_count, first)

    def test_a_failed_read_is_tried_again_later_not_on_every_request(self):
        from modules.web import catalogicon
        with mock.patch.object(codestore, "git", side_effect=RuntimeError("git does not start")) as git:
            self.assertOwn()
            calls = git.call_count
            self.assertOwn()
            self.assertEqual(git.call_count, calls)
        with mock.patch.object(catalogicon, "RETRY", 0):
            self.assertIn("icon_own", self.row())

    def test_a_hung_git_holds_no_snapshot_and_the_icons_held_stay_meanwhile(self):
        from modules.web import catalogicon
        before, go, load = self.row()["icon"], threading.Event(), catalogicon._load
        self.addCleanup(go.set)
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": OLD.replace("8 8", "9 9")})

        def hung(*args):
            go.wait(60)
            return load(*args)
        with mock.patch.object(catalogicon, "_load", side_effect=hung) as read, mock.patch.object(catalogicon, "WAIT", 0.05):
            self.assertEqual([self.row()["icon"] for _ in range(3)], [before] * 3)
            self.assertEqual(read.call_count, 1)   # one read, however many snapshots came meanwhile
            self.assertEqual(self.served(before), TILE)   # the picture held, not the new one under the old address
            done = catalogicon._READING[self.state][0]
            go.set()
            self.assertTrue(done.wait(60))
            self.assertNotEqual(self.row()["icon"], before)

    def test_a_failed_read_of_a_new_commit_keeps_the_icons_held_but_not_for_another_repo(self):
        from modules.web import catalogicon
        before = self.row()["icon"]
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": OLD.replace("8 8", "9 9")})
        with mock.patch.object(catalogicon, "_git", side_effect=RuntimeError("git does not start")):
            self.assertEqual(self.row()["icon"], before)
            with mock.patch.object(codestore, "git", side_effect=RuntimeError("git does not start")):
                self.assertEqual(self.served(before), TILE)
            self.put("shop:owl", source="eve/owl")   # installed anew from elsewhere while git is down
            self.assertOwn()

    def test_no_thread_to_be_had_leaves_what_was_held_and_the_next_snapshot_reads(self):
        from modules.web import catalogicon
        with mock.patch.object(catalogicon.threading, "Thread", side_effect=RuntimeError("can't start new thread")):
            self.assertOwn()
        self.assertIn("icon_own", self.row())

    def test_a_late_read_reaches_an_open_page_without_an_event(self):
        def view(seen):
            got = self.web._stream_view(self.web.tail.snapshot, self.web.tail.records, "en", seen, None, rev=7)
            return got[0], got[1] is not None
        from modules.web import catalogicon
        self.web.plugins()
        seen, _ = view(None)
        self.assertEqual(seen[-1], 7)   # the stream's wait takes the reader's number from the end of the key
        self.assertEqual(view(seen), (seen, False))
        self.release(owl(icon="icons/owl.svg"), files={"icons/owl.svg": OLD.replace("8 8", "9 9")})
        load, go = catalogicon._load, threading.Event()
        self.addCleanup(go.set)
        with mock.patch.object(catalogicon, "_load", side_effect=lambda *a: (go.wait(60), load(*a))[1]), \
                mock.patch.object(catalogicon, "WAIT", 0.05):
            self.assertEqual(view(seen), (seen, False))   # the read goes on
            done = catalogicon._READING[self.state][0]
            go.set()
            self.assertTrue(done.wait(60))
        self.assertTrue(view(seen)[1])

    def test_a_read_that_broke_leaves_the_plugins_own_icon_and_ends(self):
        from modules.web import catalogicon
        with mock.patch.object(catalogicon, "_load", side_effect=KeyError("shape")), mock.patch.object(threading, "excepthook"):
            self.assertOwn()
        self.assertNotIn(self.state, catalogicon._READING)

    def test_the_icon_is_served_closed_as_before(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        self.addCleanup(c.close)
        heads = []
        for url in (self.row()["icon"], "/api/marketplaces/icon?catalog=shop&entry=owl"):   # the address of an older page
            c.request("GET", url, headers={"Host": f"127.0.0.1:{self.port}", "X-Hub": "1"})
            r = c.getresponse()
            self.assertEqual((r.status, r.read().decode().replace("\r\n", "\n")), (200, TILE))
            heads.append({k: r.getheader(k) for k in ("Content-Type", "Content-Security-Policy", "X-Content-Type-Options", "Cache-Control")})
        self.assertEqual(heads[0], heads[1])
        policy = heads[0].pop("Content-Security-Policy")   # the server adds its own part (frame-ancestors) after these
        self.assertTrue(policy.startswith("default-src 'none'; style-src 'unsafe-inline'; sandbox"), policy)
        self.assertEqual(heads[0], {"Content-Type": "image/svg+xml", "X-Content-Type-Options": "nosniff",
                                    "Cache-Control": "private, max-age=300"})


class Listed(Installed):
    """The rows of the catalog itself ("Available to install" and the rest): `tile` of each entry in /api/marketplaces."""

    def setUp(self):
        super().setUp()
        self.release(*self.mixed(), files={"icons/fox.svg": OLD, "icons/pic.png": "not a picture"})

    def mixed(self):
        """A new tile, an old picture, a raster one, a file that is not there, no icon at all."""
        icons = {"owl": "owl.svg", "fox": "fox.svg", "pic": "pic.png", "gone": "gone.svg", "bare": None}
        return [owl(name=n, source={"github": f"bob/{n}", "sha": "a" * 40}, **({"icon": f"icons/{i}"} if i else {}))
                for n, i in icons.items()]

    def listed(self):
        code, body = self.req("GET", "/api/marketplaces")
        self.assertEqual(code, 200, body)
        got = json.loads(body)
        self.assertNotIn("error", got)
        return {e["name"]: e for e in got["entries"]}

    def tiles(self):
        return {n: e["tile"] for n, e in self.listed().items()}

    def test_only_a_tile_of_the_hubs_make_is_a_tile_in_the_catalog(self):
        self.assertEqual(self.tiles(), {"owl": True, "fox": False, "pic": False, "gone": False, "bare": False})
        got = self.listed()
        self.assertEqual([self.served(got[n]["icon"]) for n in ("owl", "fox")], [TILE, OLD])
        self.assertIsNone(got["bare"]["icon"])

    def test_a_new_icon_of_the_same_version_is_a_new_address(self):
        # the page keeps the node of an icon by its address and version: with the same ones the old picture would stay
        before = self.listed()["fox"]
        self.release(*self.mixed(), files={"icons/fox.svg": TILE})
        after = self.listed()["fox"]
        self.assertEqual((before["version"], before["tile"], after["tile"]), (after["version"], False, True))
        self.assertNotEqual(before["icon"], after["icon"])
        self.assertEqual(self.served(after["icon"]), TILE)

    def test_an_unreadable_catalog_does_not_break_the_page_or_its_neighbour(self):
        cfg = self.cfg()
        cfg["marketplaces"]["lost"] = {**cfg["marketplaces"]["shop"], "source": "https://example.com/lost.git"}
        self.write(cfg)
        self.assertTrue(self.tiles()["owl"])

    def test_the_icons_are_read_once_per_catalog_commit(self):
        from modules.web import catalogicon
        with mock.patch.object(catalogicon, "_git", side_effect=catalogicon._git) as git:
            self.tiles()
            self.assertEqual([c.args[1] for c in git.call_args_list], ["ls-tree", "show"])
            self.tiles()
            self.assertEqual(git.call_count, 2)
            self.release(*self.mixed(), files={"icons/fox.svg": TILE})
            self.tiles()
            self.assertEqual(git.call_count, 4)

    def test_a_catalog_without_icons_is_not_read_for_them(self):
        from modules.web import catalogicon
        self.release(owl())
        with mock.patch.object(catalogicon, "_git") as git:
            self.assertEqual(self.tiles(), {"owl": False})
        git.assert_not_called()

    def test_icons_that_did_not_read_leave_the_rows_and_are_tried_later(self):
        from modules.web import catalogicon
        with mock.patch.object(catalogicon, "_git", side_effect=RuntimeError("git does not start")) as git:
            self.assertEqual(set(self.tiles().values()), {False})
            self.tiles()
            self.assertEqual(git.call_count, 1)
        self.assertFalse(self.tiles()["owl"])
        with mock.patch.object(catalogicon, "RETRY", 0):
            self.assertTrue(self.tiles()["owl"])


def load_tests(loader, standard, pattern):
    suite = unittest.TestSuite()
    for case in (Installed, Listed):
        suite.addTests(case(n) for n in case.__dict__ if n.startswith("test"))
    return suite
