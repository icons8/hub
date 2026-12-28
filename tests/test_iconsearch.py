"""The icon of a direction (modules/web/iconsearch.py): the page may load pictures and fetch only from its own address, so the
search of the Forma Regular pack and the pictures go through the page server. What leaves the machine is the word a person typed and
the ids of the pictures, nothing else (no key, no cookie, no hub data); the picked picture is a file of the hub, drawn without the
network. Nobody is reached here: every request is a stub."""
import tests  # noqa: F401 — keep the machine's settings out
import base64
import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import platforms
from modules.web import iconsearch
from tests import test_web

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 40


def found(*icons):
    return 200, {}, json.dumps({"icons": list(icons)}).encode()


def icon(i, name, platform="forma-regular"):
    return {"id": i, "name": name.title(), "commonName": name, "platform": platform}


class Search(unittest.TestCase):
    def setUp(self):
        iconsearch._found.clear()

    def test_the_pack_is_asked_for_a_word_and_only_its_icons_are_kept(self):
        with mock.patch("core.nethttp.request", return_value=found(
                icon("aaaaaaaaaaaa", "rocket"), icon("bbbbbbbbbbbb", "rocket-3d", "color"), icon("../x", "bad"),
                icon("cccccccccccc", "launch"), {"id": 5}, "text")) as ask:
            status, body = iconsearch.search("  space   rocket ")
        self.assertEqual(status, 200)
        self.assertEqual(body["icons"], [{"id": "aaaaaaaaaaaa", "name": "rocket"}, {"id": "cccccccccccc", "name": "launch"}])
        url = ask.call_args.args[1]
        self.assertTrue(url.startswith(iconsearch.SEARCH + "?"), url)
        self.assertIn("term=space%20rocket", url)
        self.assertIn(f"platform={iconsearch.PACK}", url)
        self.assertEqual(ask.call_args.args[3], {"Accept": "application/json"}, "no key, no cookie: a bare request")
        self.assertEqual(ask.call_args.args[4:], (iconsearch.WAIT, iconsearch.LIST_MAX), "a limit of time and of size")

    def test_an_empty_word_asks_nobody_and_a_long_one_is_cut(self):
        with mock.patch("core.nethttp.request", return_value=found()) as ask:
            self.assertEqual(iconsearch.search("   "), (200, {"icons": []}))
            self.assertEqual(iconsearch.search(None), (200, {"icons": []}))
            ask.assert_not_called()
            iconsearch.search("x" * 500)
        self.assertEqual(ask.call_args.args[1].count("x"), 50, "the search answers 400 to a longer one, and the picker blamed the connection")

    def test_the_same_word_is_one_request_for_an_hour(self):
        with mock.patch("core.nethttp.request", return_value=found(icon("aaaaaaaaaaaa", "rocket"))) as ask:
            iconsearch.search("Rocket", now=0)
            iconsearch.search("rocket", now=iconsearch.KEEP - 1)
            self.assertEqual(ask.call_count, 1)
            iconsearch.search("rocket", now=iconsearch.KEEP + 1)
            self.assertEqual(ask.call_count, 2)

    def test_a_failure_is_a_502_and_is_not_remembered(self):
        for outcome in (OSError("down"), (500, {}, b"oops"), (200, {}, b"not json"), (200, {}, b'{"icons": 3}'), (200, {}, b"[1]")):
            with mock.patch("core.nethttp.request", **({"side_effect": outcome} if isinstance(outcome, OSError) else {"return_value": outcome})):
                self.assertEqual(iconsearch.search("rocket"), (502, {"error": "unavailable"}), repr(outcome))
        with mock.patch("core.nethttp.request", return_value=found(icon("aaaaaaaaaaaa", "rocket"))):
            self.assertEqual(iconsearch.search("rocket")[0], 200, "the next try asks again")


class Picture(unittest.TestCase):
    def setUp(self):
        iconsearch._seen.clear()
        self.state = tempfile.mkdtemp(prefix="hub-icons-")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.kept = os.path.join(self.state, "icons8")

    def test_a_preview_is_fetched_with_limits_and_leaves_no_file(self):
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(200, PNG)) as ask:
            self.assertEqual(iconsearch.picture(self.state, "aaaaaaaaaaaa"), PNG)
        self.assertTrue(ask.call_args.args[0].startswith("/?id=aaaaaaaaaaaa&format=png"))
        self.assertEqual(ask.call_args.args[1:], (iconsearch.WAIT, iconsearch.PICTURE_MAX))
        self.assertEqual((iconsearch.PICTURES.host, iconsearch.PICTURES.port), (iconsearch.PREVIEW, 443))
        self.assertFalse(os.path.exists(self.kept))

    def test_the_picked_one_is_kept_once_and_drawn_without_the_network(self):
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(200, PNG)) as ask:
            self.assertTrue(iconsearch.keep(self.state, "aaaaaaaaaaaa"))
            self.assertTrue(iconsearch.keep(self.state, "aaaaaaaaaaaa"))
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(os.listdir(self.kept), ["aaaaaaaaaaaa.png"], "no half-written file left")
        with mock.patch("modules.web.iconpool.Pool.get", side_effect=OSError("down")) as ask:
            self.assertEqual(iconsearch.picture(self.state, "aaaaaaaaaaaa"), PNG)
            ask.assert_not_called()

    def test_a_popular_icon_needs_neither_the_network_nor_a_file(self):
        with mock.patch("modules.web.iconpool.Pool.get", side_effect=OSError("down")) as ask:
            for i in iconsearch.bundled():
                self.assertTrue(iconsearch.keep(self.state, i))
                self.assertTrue(iconsearch.picture(self.state, i).startswith(iconsearch.PNG), i)
            ask.assert_not_called()
        self.assertFalse(os.path.exists(self.kept))

    def test_what_is_not_an_id_or_not_a_picture_is_not_served_or_kept(self):
        with mock.patch("modules.web.iconpool.Pool.get") as ask:
            for bad in ("../x", "a/b", "aaaaaa/aaaaa", "../aaaaaaaaa", "..aaaaaaaaaa", "aaaaaaaa.png", "aaaaaa\\aaaaa", "short", "", None, "x" * 40, "aaaa aaaaaaaa", "aaaaaaaaaaaa\n"):
                self.assertIsNone(iconsearch.picture(self.state, bad), repr(bad))
                self.assertFalse(iconsearch.keep(self.state, bad), repr(bad))
            ask.assert_not_called()
        for answer in ((200, b"<html>"), (200, b""), (200, PNG + b"\0" * iconsearch.PICTURE_MAX), (403, PNG), (404, b""), (500, b"")):
            with mock.patch("modules.web.iconpool.Pool.get", return_value=answer):
                self.assertIsNone(iconsearch.picture(self.state, "aaaaaaaaaaaa"), repr(answer[0]))
                self.assertFalse(iconsearch.keep(self.state, "aaaaaaaaaaaa"), repr(answer[0]))
        self.assertFalse(os.path.exists(self.kept))

    def test_a_kept_file_that_is_not_a_picture_is_fetched_again(self):
        os.makedirs(self.kept)
        with open(os.path.join(self.kept, "aaaaaaaaaaaa.png"), "wb") as f:
            f.write(b"garbage")
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(200, PNG)):
            self.assertTrue(iconsearch.keep(self.state, "aaaaaaaaaaaa"))
        with open(os.path.join(self.kept, "aaaaaaaaaaaa.png"), "rb") as f:
            self.assertEqual(f.read(), PNG)

    def test_a_preview_seen_a_moment_ago_is_picked_without_a_second_request(self):
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(200, PNG)) as ask:
            iconsearch.picture(self.state, "aaaaaaaaaaaa")
            self.assertTrue(iconsearch.keep(self.state, "aaaaaaaaaaaa"))
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(os.listdir(self.kept), ["aaaaaaaaaaaa.png"])

    def test_two_picks_of_one_icon_at_the_same_moment_are_both_kept(self):
        both, names, move = threading.Barrier(2), [], os.replace

        def replace(tmp, path):
            names.append(tmp)
            both.wait(10)
            move(tmp, path)
        got = []
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(200, PNG)), mock.patch("modules.web.iconsearch.os.replace", replace):
            picks = [threading.Thread(target=lambda: got.append(iconsearch.keep(self.state, "aaaaaaaaaaaa"))) for _ in range(2)]
            for t in picks:
                t.start()
            for t in picks:
                t.join(20)
        self.assertEqual((got, len(set(names))), ([True, True], 2), "a half-written file of its own for each")
        self.assertEqual(os.listdir(self.kept), ["aaaaaaaaaaaa.png"])

    def test_a_preview_waits_less_than_a_pick(self):
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(404, b"")) as ask:
            list(iconsearch.pictures(self.state, ["aaaaaaaaaaaa"]))
            iconsearch.keep(self.state, "aaaaaaaaaaaa")
        self.assertEqual([c.args[1] for c in ask.call_args_list], [iconsearch.PREVIEW_WAIT, iconsearch.WAIT])

    def test_one_picture_that_fails_or_hangs_holds_up_no_other(self):
        free = threading.Event()
        self.addCleanup(free.set)

        def get(pool, target, *_):
            if "slowslow" in target:
                free.wait(20)
            if "deaddead" in target:
                raise OSError("down")
            return 200, PNG
        good = [f"good{n:08d}" for n in range(20)]
        with mock.patch("modules.web.iconpool.Pool.get", get):
            got = iconsearch.pictures(self.state, ["slowslow0000", "deaddead0000", *good])
            first = [next(got) for _ in range(21)]
            self.assertEqual({i for i, png in first if png}, set(good), "all of them before the slow one")
            self.assertIn(("deaddead0000", None), first)
            free.set()
            self.assertEqual(list(got), [("slowslow0000", PNG)])

    def test_a_host_that_does_not_answer_is_not_asked_for_the_whole_list(self):
        with mock.patch("modules.web.iconpool.Pool.get", side_effect=OSError("silent")):
            got = list(iconsearch.pictures(self.state, [f"dead{n:08d}" for n in range(48)]))
        self.assertEqual([png for _, png in got], [None] * iconsearch.CONNECTIONS, "the page says so after one wait, not eight")

    def test_nobody_waits_any_more_so_no_new_picture_is_asked_for(self):
        asked, free = [], threading.Event()
        self.addCleanup(free.set)

        def get(pool, target, *_):
            asked.append(target)
            free.wait(20)
            return 200, PNG
        with mock.patch("modules.web.iconpool.Pool.get", get):
            self.assertEqual(list(iconsearch.pictures(self.state, [f"good{n:08d}" for n in range(48)], lambda: len(asked) >= iconsearch.CONNECTIONS)), [])
        self.assertEqual(len(asked), iconsearch.CONNECTIONS)


class Page(unittest.TestCase):
    PICTURE = {"id": "aaaaaaaaaaaa", "name": "rocket"}

    def setUp(self):
        iconsearch._found.clear()
        iconsearch._seen.clear()
        warm = mock.patch("modules.web.iconpool.Pool.warm")
        self.warm = warm.start()
        self.addCleanup(warm.stop)
        self.h = test_web.WebTest("test_page_and_snapshot")
        self.h.setUp()
        self.addCleanup(self.h.tearDown)

    def test_search_and_picture_are_served_to_the_page(self):
        with mock.patch("core.nethttp.request", return_value=found(icon("aaaaaaaaaaaa", "rocket"))):
            code, body = self.h.req("GET", "/api/icons/search?q=rocket")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body), {"icons": [self.PICTURE]})
        self.assertEqual(self.h.req("GET", "/api/icons/search")[0], 200, "no word: an empty list")
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(200, PNG)):
            code, head = self.h.head("/api/icons/picture?id=aaaaaaaaaaaa")
            self.assertEqual((code, head["Content-Type"]), (200, "image/png"))
            self.assertIn("immutable", head["Cache-Control"])
            self.assertEqual(self.h.req("GET", "/api/icons/picture?id=aaaaaaaaaaaa")[1], PNG)

    def test_a_dead_network_is_a_502_with_a_plain_error(self):
        with mock.patch("core.nethttp.request", side_effect=OSError("down")), mock.patch("modules.web.iconpool.Pool.get", side_effect=OSError("down")):
            for path in ("/api/icons/search?q=moon", "/api/icons/picture?id=bbbbbbbbbbbb", "/api/icons/picture?id=../x"):
                code, body = self.h.req("GET", path)
                self.assertEqual((code, json.loads(body)), (502, {"error": "unavailable"}), path)

    def test_a_foreign_site_cannot_use_the_hub_as_a_search_proxy(self):
        with mock.patch("core.nethttp.request") as ask, mock.patch("modules.web.iconpool.Pool.get") as get:
            for path in ("/api/icons/search?q=x", "/api/icons/picture?id=aaaaaaaaaaaa", "/api/icons/pictures?ids=aaaaaaaaaaaa"):
                code, _ = self.h.head(path, {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "no-cors"})
                self.assertEqual(code, 403, path)
            ask.assert_not_called()
            get.assert_not_called()
            self.warm.assert_not_called()

    def test_a_pick_goes_to_the_core_with_the_emoji_as_it_is_and_its_picture_kept(self):
        self.h.seed()
        self.h.j.append("session.iconed", "a", {"icon": "🗺", "channel": "web", "owner": True})
        self.h.settle()
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(200, PNG)):
            # `icon` of the page is for a server from before the update: this one takes the emoji from the state
            self.assertEqual(self.h.req("POST", "/api/session/icon", {"session": "a", "picture": self.PICTURE, "icon": "🦊"})[0], 202)
        (ev,) = self.h.spooled()
        self.assertEqual((ev["type"], ev["data"]["icon"], ev["data"]["picture"]), ("session.iconed", "🗺", self.PICTURE))
        iconsearch._seen.clear()
        with mock.patch("modules.web.iconpool.Pool.get", side_effect=OSError("down")):
            self.assertEqual(self.h.req("GET", "/api/icons/picture?id=aaaaaaaaaaaa")[1], PNG)
            self.assertEqual(self.h.req("POST", "/api/session/icon", {"session": "a", "picture": None})[0], 202)
        (ev,) = self.h.spooled()   # "Pick automatically": the picture goes, the emoji stays
        self.assertEqual((ev["data"]["icon"], ev["data"]["picture"]), ("🗺", None))

    def test_a_pick_whose_picture_did_not_come_is_refused_in_words(self):
        self.h.seed()
        with mock.patch("modules.web.iconpool.Pool.get", return_value=(200, b"<html>")):
            code, body = self.h.req("POST", "/api/session/icon", {"session": "a", "picture": self.PICTURE})
        self.assertEqual(code, 502)
        self.assertIn("did not load", json.loads(body)["error"])
        self.assertEqual(self.h.req("POST", "/api/session/icon", {"session": "a", "picture": {"id": "../aaaaaaaaa"}})[0], 400)
        self.assertEqual(self.h.spooled(), [])

    def test_the_pictures_of_a_list_come_as_one_answer_a_line_each(self):
        def get(pool, target, *_):
            if "bbbb" in target:
                raise OSError("down")
            return 200, PNG
        with mock.patch("modules.web.iconpool.Pool.get", get):
            code, body = self.h.req("GET", "/api/icons/pictures?ids=aaaaaaaaaaaa,bbbbbbbbbbbb,../x,aaaaaaaaaaaa,cccccccccccc")
        lines = {x["id"]: x["png"] for x in map(json.loads, body.splitlines())}
        self.assertEqual((code, len(body.splitlines())), (200, 3), "each once, and nothing that is no id")
        self.assertEqual(lines, {"aaaaaaaaaaaa": base64.b64encode(PNG).decode(), "bbbbbbbbbbbb": None, "cccccccccccc": base64.b64encode(PNG).decode()})
        self.assertEqual(self.h.req("GET", "/api/icons/pictures?ids=")[:2], (200, b""))

    def test_the_connections_for_the_pictures_are_opened_while_the_search_goes_on_and_not_for_a_known_word(self):
        with mock.patch("core.nethttp.request", return_value=found(icon("aaaaaaaaaaaa", "rocket"))):
            self.h.req("GET", "/api/icons/search?q=")
            self.assertEqual(self.warm.call_count, 0, "nothing leaves the machine before a word is typed")
            self.h.req("GET", "/api/icons/search?q=rocket")
            self.h.req("GET", "/api/icons/search?q=rocket")
        self.assertEqual(self.warm.call_count, 1)

    def places(self, free):
        """Waits until so many requests more would be let in."""
        end = time.monotonic() + 20
        while iconsearch._busy._value != free:
            self.assertLess(time.monotonic(), end, f"{iconsearch._busy._value} free, not {free}")
            time.sleep(0.01)

    def test_searches_the_page_gave_up_leave_the_places_to_the_last_one(self):
        # typed slowly, a word is a search for every pause, and the page gives up all but the last
        silent = threading.Event()
        self.addCleanup(silent.set)

        def answer(method, url, *_):
            if "term=last" not in url:
                silent.wait(60)
            return found(icon("aaaaaaaaaaaa", "rocket"))
        with mock.patch("core.nethttp.request", side_effect=answer):
            for n in range(iconsearch.BUSY * 2):
                c = http.client.HTTPConnection("127.0.0.1", self.h.port, timeout=60)
                c.request("GET", f"/api/icons/search?q=word{n}", headers={"Host": f"127.0.0.1:{self.h.port}", "X-Hub": "1"})
                self.places(iconsearch.BUSY - 1)
                c.close()
                self.places(iconsearch.BUSY)   # its search is still on its way
            self.assertEqual(self.h.req("GET", "/api/icons/search?q=last")[0], 200)

    def test_while_icons8_is_silent_the_rest_of_the_page_is_answered_at_once(self):
        # the page server has a limited number of connections, a thread each (core/httpd.py): the pictures take a few of them at most
        self.h.seed()
        silent, held = threading.Event(), []
        self.addCleanup(silent.set)

        def hang(*_, **__):
            silent.wait(60)
            raise OSError("down")

        def ask(path):
            c = http.client.HTTPConnection("127.0.0.1", self.h.port, timeout=60)
            self.addCleanup(c.close)
            c.request("GET", path, headers={"Host": f"127.0.0.1:{self.h.port}", "X-Hub": "1"})
            held.append(c)
        with mock.patch("modules.web.iconpool.Pool.get", hang), mock.patch("core.nethttp.request", hang):
            for n in range(iconsearch.BUSY):
                ask(("/api/icons/pictures?ids=", "/api/icons/picture?id=", "/api/icons/search?q=")[n % 3] + f"good{n:08d}")
            self.places(0)   # every one of them is in
            for path in ("/api/icons/pictures?ids=aaaaaaaaaaaa", "/api/icons/picture?id=aaaaaaaaaaaa", "/api/icons/search?q=moon"):
                self.assertIn(self.h.req("GET", path)[0], (502, 503), "one more is refused at once, it takes no thread")
            # req() gives up after 5 s: these do not wait for the pictures
            self.assertEqual(self.h.req("GET", "/api/snapshot")[0], 200)
            self.assertEqual(self.h.req("POST", "/api/send", {"session": "a", "text": "hello"})[0], 202)
            self.assertEqual(self.h.req("GET", "/api/health")[0], 200)
            silent.set()
            for c in held:
                c.getresponse().read()
        self.places(iconsearch.BUSY)   # every place is given back


if __name__ == "__main__":
    unittest.main()
