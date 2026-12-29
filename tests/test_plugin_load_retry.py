"""A page plugin's file that did not come once (a 502 while the hub restarts, the phone app's proxy with no hub behind it) is
asked for again by the page. Before, the plugin was marked as loaded at the first try and was missing until a reload."""
import tests  # noqa: F401
import json
import os
import unittest
from unittest import mock
from urllib.parse import unquote

from tests.test_web_e2e import PageInChrome

HERE = "!!document.querySelector('[data-plugin=late]:not(link)')"
PROBLEMS = "import('/static/js/ext.js').then((m) => m.problems.get('late') || [])"
COLUMN = "getComputedStyle(document.documentElement).getPropertyValue('--column').trim()"
SLOT = "hub.addSlot('topbar', { id: 'x', render(root) { root.textContent = 'x'; } });"
# what the page saw, on window: import() of ext.js inside an eval is a promise, so the list is put there first
SEE = {"eval": f"{PROBLEMS}.then((p) => {{ window.__problems = p; }}), 1"}


class PluginRetry(PageInChrome):
    def setUp(self):
        super().setUp()
        self.fail, self.asked, self.names, self.older = {}, [], None, False
        self.dir = os.path.join(self.state, "plug-late")
        os.makedirs(self.dir)
        cls, web = self.server.RequestHandlerClass, self.web
        get, listed = cls.do_GET, web.extensions

        def do_GET(h):
            path = unquote(h.path.split("?")[0]).replace("/./", "/").replace("//", "/")   # /ext/.%2Flate/main.js too
            if self.older and h.path.startswith("/ext/.%2F"):   # a page server from before that address
                self.asked.append(("older", h.path.split("?")[0]))
                return h.send(404, b'{"error":"no file"}')
            if path.startswith("/ext/late/"):
                name = path[len("/ext/late/"):]
                self.asked.append((name, h.path))
                if self.fail.get(name, 0) > 0:
                    self.fail[name] -= 1
                    return h.send(502, b'{"error":"down"}')
            return get(h)
        for target, name, new in ((cls, "do_GET", do_GET),
                                  (web, "extensions", lambda: [e for e in listed() if e["name"] != self.names])):
            patch = mock.patch.object(target, name, new)
            patch.start()
            self.addCleanup(patch.stop)

    def plugin(self, main, css=None, **files):
        for name, text in {"main.js": main, **{k.replace("_", "."): v for k, v in files.items()}}.items():
            with open(os.path.join(self.dir, name), "w", encoding="utf-8") as f:
                f.write(text)
        cfg = os.path.join(self.state, "hub.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"extensions": {"late": {"path": self.dir, "web": "main.js", **({"css": css} if css else {})}}}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)

    def open(self, *steps):
        return self.page({"go": f"http://127.0.0.1:{self.port}/"}, *steps)

    def count(self, name):
        return sum(1 for n, _ in self.asked if n == name)

    def code(self, before=""):
        return f"{before}\nexport default function register(hub) {{ window.__reg = (window.__reg || 0) + 1; {SLOT} }}\n"

    def test_code_that_met_a_502_comes_back_by_itself_and_registers_once(self):
        self.plugin(self.code())
        self.fail = {"main.js": 5}
        got = self.open({"until": HERE, "ms": 20000}, {"sleep": 1500}, {"eval": "window.__reg"}, SEE,
                        {"until": "!!window.__problems", "ms": 3000}, {"eval": "window.__problems"})
        self.assertTrue(got[1]["until"], self.asked)
        self.assertEqual((got[3]["eval"], got[6]["eval"]), (1, []))

    def test_a_file_imported_by_main_comes_back_too(self):
        self.plugin(self.code("import { n } from './lib.js'; import { clock } from '../../static/js/clock.js'; window.__lib = [n, typeof clock];"),
                    lib_js="export const n = 7;\n")
        self.fail = {"lib.js": 5}
        got = self.open({"until": HERE, "ms": 20000}, {"eval": "[window.__lib, window.__reg]"})
        self.assertTrue(got[1]["until"], self.asked)
        self.assertEqual(got[2]["eval"], [[7, "function"], 1])
        # the plugin's own address, then another one for the whole folder, as deep as its own: a browser may remember the failed file
        self.assertIn(("lib.js", "/ext/.%2Flate/lib.js"), self.asked)

    def test_a_file_from_outside_the_folder_and_the_word_in_plugins_until_the_code_comes(self):
        self.plugin(self.code("import { clock } from '../../static/js/clock.js'; window.__clock = typeof clock;"))
        self.fail = {"main.js": 10**6}
        got = self.open({"sleep": 2500}, SEE, {"until": "!!window.__problems", "ms": 3000}, {"eval": "window.__problems.length"})
        self.assertEqual(got[4]["eval"], 1)
        self.fail = {}
        got = self.page({"until": HERE, "ms": 15000}, {"eval": "window.__problems = null, 1"}, SEE,
                        {"until": "!!window.__problems", "ms": 3000}, {"eval": "[window.__problems.length, window.__clock]"})
        self.assertTrue(got[0]["until"], self.asked)
        self.assertEqual(got[4]["eval"], [0, "function"])

    def test_a_page_server_from_before_the_other_address_still_gives_the_folder(self):
        self.older = True
        self.plugin(self.code("import { n } from './lib.js'; window.__lib = n;"), lib_js="export const n = 7;\n")
        self.fail = {"lib.js": 5}
        got = self.open({"until": HERE, "ms": 20000}, {"eval": "[window.__lib, window.__reg]"})
        self.assertTrue(got[1]["until"], self.asked)
        self.assertEqual(got[2]["eval"], [7, 1])
        self.assertEqual([raw for n, raw in self.asked if n == "older"], ["/ext/.%2Flate/main.js"])
        self.assertIn(("lib.js", "/ext/late/.%2F/lib.js"), self.asked)

    def test_a_sheet_of_a_running_plugin_comes_back_after_the_plugin_was_away(self):
        self.plugin(self.code(), css=["a.css"], a_css=":root { --column: 333px; }")
        self.fail = {"a.css": 10**6}
        self.assertTrue(self.open({"until": HERE, "ms": 15000})[1]["until"])
        self.names = "late"
        self.ev("session.requested", "a", session_id="s-a", cwd="/w", channel="cli", owner=True)
        self.page({"sleep": 4000})
        self.names, self.fail = None, {}
        self.ev("session.requested", "b", session_id="s-b", cwd="/w", channel="cli", owner=True)
        got = self.page({"until": f"{COLUMN} === '333px'", "ms": 15000}, {"eval": "window.__reg"})
        self.assertTrue(got[0]["until"], self.asked)
        self.assertEqual(got[1]["eval"], 1)

    def test_a_usual_load_asks_for_each_file_once(self):
        self.plugin(self.code("import './lib.js';"), css=["a.css", "empty.css"], lib_js="", a_css=":root { --column: 333px; }", empty_css="")
        got = self.open({"until": HERE, "ms": 20000}, {"sleep": 2500}, {"eval": COLUMN})
        self.assertTrue(got[1]["until"])
        self.assertEqual(got[3]["eval"], "333px")
        self.assertEqual(sorted(n for n, _ in self.asked), ["a.css", "empty.css", "lib.js", "main.js"])

    def test_a_missing_file_and_broken_code_stop_with_the_error_in_plugins(self):
        thrower = "export default () => { window.__reg = (window.__reg || 0) + 1; throw new TypeError('own'); }"
        for main, runs, most in ((None, 0, 4), (self.code("let let;"), 0, 1), (self.code("throw new TypeError('own');"), 0, 1), (thrower, 1, 1)):
            with self.subTest(main=main):
                self.asked.clear()
                self.plugin(main or "")
                if main is None:
                    os.unlink(os.path.join(self.dir, "main.js"))
                got = self.open({"sleep": 3000}, SEE, {"until": "!!window.__problems", "ms": 3000},
                                {"eval": "[window.__problems.length, window.__reg || 0]"})
                self.assertEqual(got[4]["eval"], [1, runs])
                self.assertLessEqual(self.count("main.js"), most, self.asked)

    def test_a_stylesheet_that_met_a_502_comes_back_and_a_missing_one_is_named(self):
        # the server's own <link> fails before the page's code runs; hub.addStyle's one after it
        self.plugin(self.code().replace("window.__reg =", "hub.addStyle('own.css'); hub.addStyle('gone.css'); window.__reg ="),
                    css=["a.css"], a_css=":root { --column: 333px; }", own_css=":root { --late: 5px; }")
        self.fail = {"a.css": 2, "own.css": 2}
        late = "getComputedStyle(document.documentElement).getPropertyValue('--late').trim()"
        got = self.open({"until": f"{COLUMN} === '333px' && {late} === '5px'", "ms": 20000}, {"sleep": 300},
                        {"eval": "[...document.querySelectorAll('link[data-plugin=late]')].map((l) => l.getAttribute('href'))"},
                        SEE, {"until": "!!window.__problems", "ms": 3000}, {"eval": "window.__problems"})
        self.assertTrue(got[1]["until"], self.asked)
        self.assertEqual(got[3]["eval"], ["/ext/late/a.css", "/ext/late/own.css", "/ext/late/gone.css"])
        self.assertEqual(len(got[6]["eval"]), 1)
        self.assertIn("gone.css (404)", got[6]["eval"][0])

    def test_a_plugin_removed_while_it_waits_is_not_started_and_comes_back_when_it_returns(self):
        self.plugin(self.code(), css=["a.css"], a_css=":root { --column: 333px; }")
        self.fail = {"main.js": 10**6, "a.css": 10**6}
        listed = "import('/static/js/state.js').then((m) => { window.__on = m.S.snap.extensions.some((e) => e.name === 'late'); }), 1"
        self.open({"sleep": 1500})
        self.names = "late"
        self.ev("session.requested", "a", session_id="s-a", cwd="/w", channel="cli", owner=True)   # a new snapshot
        self.page({"sleep": 1500}, {"eval": listed}, {"until": "window.__on === false", "ms": 3000})
        self.fail = {}
        got = self.page({"sleep": 4000}, {"eval": f"[{HERE}, window.__reg || 0, window.__on]"})
        self.assertEqual(got[1]["eval"], [False, 0, False])
        self.names = None
        self.ev("session.requested", "b", session_id="s-b", cwd="/w", channel="cli", owner=True)
        got = self.page({"until": f"{HERE} && {COLUMN} === '333px'", "ms": 15000}, {"eval": "window.__reg"})
        self.assertTrue(got[0]["until"], self.asked)
        self.assertEqual(got[1]["eval"], 1)


def load_tests(loader, standard, pattern):   # only its own tests, not the ones inherited from the page
    return unittest.TestSuite(PluginRetry(n) for n in PluginRetry.__dict__ if n.startswith("test_"))
