"""A secret another hub sent, and the owner ticking "into commands" in its window: the page's real path, Chrome to the
vault. What keeps the tick from being saved says so where the owner looks, and no outcome looks like a saved one. The same
for "Remove" and "Return" whose answer comes when the window is closed."""
import tests  # noqa: F401 — keep the machine's settings out
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import platforms

from core import i18n, pagepass, secretpin
from modules.secrets import vault
from modules.web import refusallog
from tests import test_web_e2e as E
from tests.test_secrets import VALUE, Tab, fake_keychain, needs_lib

FP = "hb1-" + "a" * 26
NAME = "bee-registry"
PIN = "135790"
SHOTS = os.environ.get("HUB_TEST_SHOTS")
SIZE = {"size": [390, 844]}
SAVE = {"eval": "(document.querySelector('.sec-dlg button[type=submit]').click(), 1)"}
TICK = {"eval": "(document.querySelector('.sec-dlg .opt input').click(), 1)"}
TICKED = "document.querySelector('.sec-dlg .opt input').checked"
SLOW = ("(() => { const f = window.fetch; window.fetch = async (u, o) => { const r = await f(u, o);"   # the save's answer
        " if (String(u) === '/api/secrets/save') { window.__sent = true; await new Promise((ok) => setTimeout(ok, 2500)); }"
        " return r; }; return 1; })()")
OTHER = "maps-key"
# the answer of an action waits for window.__go(): "answer" — the hub's own; "drop" — the request never leaves, the line
# is cut; "502" — a proxy's page in place of the hub's answer
HELD = ("(() => { const f = window.fetch, go = new Promise((ok) => { window.__go = ok; }); window.fetch = async (u, o) => {"
        " if (String(u) !== '/api/secrets/%s') return f(u, o); const how = '%s', r = how === 'answer' ? await f(u, o) : null;"
        " window.__sent = true; await go; if (how === 'drop') throw new TypeError('cut');"
        " return r || new Response('<html>', {status: 502}); }; window.__errors = [];"
        " addEventListener('unhandledrejection', (e) => window.__errors.push(String(e.reason))); return 1; })()")
SENT = {"until": "window.__sent === true", "ms": 8000}
GO = {"eval": "(window.__go(), 1)"}
CROSS = [{"eval": "(document.querySelector('.sec-dlg-close').click(), 1)"},
         {"until": "!document.querySelector('.sec-dlg')", "ms": 8000}]
YES = [{"until": "document.getElementById('confirm-dlg').open", "ms": 8000},
       {"eval": "(document.getElementById('confirm-ok').click(), 1)"}]
REMOVE = [{"eval": "(document.querySelector('.sec-dlg-foot .btn.danger').click(), 1)"}, *YES]
RETURN = [{"eval": "(document.querySelector('.sec-prev .btn').click(), 1)"}, *YES]
SEEN = {"eval": "[[...document.querySelectorAll('.sec-card')].map((c) => c.dataset.name),"
                " [...document.querySelectorAll('.secrets .hint.warn:not(.sec-pin-said)')].map((p) => p.textContent), window.__errors]"}


@needs_lib
@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class SecretSave(E.PageInChrome):
    def setUp(self):
        conf = tempfile.mkdtemp(prefix="secrets-conf-")
        self.addCleanup(platforms.current.rmtree, conf)
        for p in (mock.patch.dict(os.environ, {"HUB_CONFIG_DIR": conf}), mock.patch.object(pagepass, "ROUNDS", 1000)):
            p.start()
            self.addCleanup(p.stop)
        fake_keychain(self)
        secretpin._open.clear()
        self.addCleanup(secretpin._open.clear)
        super().setUp()
        vault.take(self.state, {"name": "registry", "password": "v4lue-probe", "commands": False, "sites": []},
                   {"hub": "bee", "fp": FP, "session": "maps", "op": f"{FP}:{'0' * 32}"})
        self.assertEqual(list(vault.items(self.state)), [NAME])

    def page(self, *steps):   # a phone's width in every call: the size lasts one
        return super().page(SIZE, *steps)[1:]

    def allowed(self):
        return vault.items(self.state)[NAME]["commands"]

    def window(self, *steps, pin=False, theme="core:classic"):
        """The secret's window open on the phone's width, then steps."""
        opened = [{"eval": "fetch('/api/secrets/pin', {method: 'POST', headers: {'X-Hub': '1', 'Content-Type': 'application/json'},"
                           " body: JSON.stringify({op: 'set', new: '%s'})}).then((r) => r.status)" % PIN},
                  {"eval": "location.reload(), 1"}, {"sleep": 1000}] if pin else []
        return self.page({"local": {"hub.settingsTab": "secrets", "hub.theme": json.dumps({"id": theme})}},
                         {"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/settings/secrets"},
                         {"until": "document.documentElement.dataset.snap === '1'", "ms": 8000}, *opened,
                         {"until": "!!document.querySelector('.sec-card')", "ms": 8000},
                         {"eval": "(document.querySelector('.sec-card .sec-line').click(), 1)"},
                         {"until": "!!document.querySelector('.sec-dlg[open]')", "ms": 8000}, *steps)

    def shot(self, name):
        return [{"sleep": 400}, {"shot": os.path.join(SHOTS, name + ".png")}] if SHOTS else []

    def test_one_tick_is_saved_with_a_pin_and_without(self):
        for pin in (False, True):
            with self.subTest(pin=pin):
                vault.save(self.state, NAME, commands=False)
                self.window(TICK, SAVE, {"until": "!document.querySelector('.sec-dlg')", "ms": 8000},
                            {"until": "!!document.querySelector('.sec-card .sec-chip')", "ms": 8000}, pin=pin)
                self.assertTrue(self.allowed())

    def test_a_window_older_than_the_secret_says_so_beside_save_and_keeps_the_tick(self):
        line = ("(() => { const p = document.querySelector('.sec-dlg-line'), r = p.getBoundingClientRect(),"
                " s = document.querySelector('.sec-dlg button[type=submit]').getBoundingClientRect();"
                " return [p.textContent, r.height > 0 && r.top >= 0 && r.bottom <= innerHeight && s.top - r.bottom < 60, %s]; })()" % TICKED)
        self.window(TICK)
        vault.save(self.state, NAME, note="for the registry")   # written while the window is open
        got = self.page(SAVE, {"until": "!document.querySelector('.sec-dlg-line').hidden", "ms": 8000}, {"eval": line},
                        *self.shot("409"))
        self.assertEqual(got[2]["eval"], [i18n.tr("en", "cli.secrets.changed_meanwhile", name=NAME), True, True])
        self.assertFalse(self.allowed())
        self.page(SAVE, {"until": "!document.querySelector('.sec-dlg')", "ms": 8000})
        self.assertTrue(self.allowed())

    def test_the_pin_s_time_ending_before_save_says_the_change_is_not_saved(self):
        # the window closed the same way as after a save, and only the PIN's form was there: "done", thought the owner
        said = "[document.querySelector('.sec-pin-said')?.textContent || '', !!document.querySelector('.sec-dlg')]"
        want = i18n.tr("en", "web.secrets.pin_not_saved")
        for theme in ("core:classic", "core:clean"):
            for how in ("save", "clock"):
                with self.subTest(theme=theme, how=how):
                    if os.path.exists(secretpin.path()):   # the pass before set one
                        os.unlink(secretpin.path())
                    self.window(TICK, pin=True, theme=theme)
                    secretpin._open.clear()   # the server's time is over
                    ends = SAVE if how == "save" else {"eval": "(new BroadcastChannel('hub-secrets').postMessage('lock'), 1)"}
                    got = self.page(ends, {"until": "!!document.querySelector('.sec-pin-locked')", "ms": 8000},
                                    {"sleep": 300}, {"eval": said}, *self.shot(f"pin-{theme[5:]}-{how}"))
                    self.assertEqual(got[3]["eval"], [want, False])
                    self.assertFalse(self.allowed())

    def locked(self, *steps):
        """The PIN's form after steps: what it says over itself."""
        return self.page(*steps, {"until": "!!document.querySelector('.sec-pin-locked')", "ms": 8000}, {"sleep": 1500},
                         {"eval": "[document.querySelector('.sec-pin-said')?.textContent || '', window.__old === true]"})[-1]["eval"]

    def test_the_words_about_the_loss_stay_through_an_update_and_go_with_the_pin(self):
        want = i18n.tr("en", "web.secrets.pin_not_saved")
        self.window({"eval": "(window.__old = true, 1)"}, TICK, pin=True)
        self.web.version = lambda: "another"
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w")
        secretpin._open.clear()   # the restart forgot who had opened it
        self.assertEqual(self.locked(SAVE), [want, True])
        self.ev("session.started", "maps", session_id="s-maps")   # one more snapshot: the page still does not reload
        self.assertEqual(self.locked({"sleep": 1500}), [want, True])

    def test_a_later_lock_with_nothing_lost_says_nothing(self):
        lock = {"eval": "(new BroadcastChannel('hub-secrets').postMessage('lock'), 1)"}
        self.window({"eval": "(window.__old = true, 1)"}, TICK, pin=True)
        kept = dict(secretpin._open)
        secretpin._open.clear()
        self.assertTrue(self.locked(lock)[0])
        secretpin._open.update(kept)   # the PIN entered in another tab of this browser
        self.page({"eval": "(new BroadcastChannel('hub-secrets').postMessage('open'), 1)"},
                  {"until": "!!document.querySelector('.sec-card')", "ms": 8000})
        secretpin._open.clear()
        self.assertEqual(self.locked(lock), ["", True])

    def test_a_window_the_owner_closed_during_the_save_is_not_called_locked(self):
        shut = {"eval": "(document.querySelector('.sec-dlg').close(), 1)"}
        sent = {"until": "window.__sent === true", "ms": 8000}
        self.window({"eval": SLOW}, TICK, SAVE, sent, shut,
                    {"until": "!!document.querySelector('.sec-said') && !!document.querySelector('.sec-card .sec-chip')", "ms": 8000})
        self.assertTrue(self.allowed())
        vault.save(self.state, NAME, commands=False)
        self.window({"eval": SLOW}, TICK)
        vault.save(self.state, NAME, note="for the registry")   # the save is refused: 409
        got = self.page(SAVE, sent, shut, {"until": "!!document.querySelector('.hint.warn')", "ms": 8000},
                        {"eval": "[[...document.querySelectorAll('.hint.warn')].map((p) => p.textContent),"
                                 " !!document.querySelector('.sec-pin-said')]"})
        self.assertEqual(got[4]["eval"], [[i18n.tr("en", "cli.secrets.changed_meanwhile", name=NAME)], False])

    def test_a_window_closed_during_a_save_that_the_pin_refused_says_it_is_not_saved(self):
        self.window({"eval": SLOW}, TICK, pin=True)
        secretpin._open.clear()
        got = self.locked(SAVE, {"until": "window.__sent === true", "ms": 8000},
                          {"eval": "(document.querySelector('.sec-dlg').close(), 1)"})
        self.assertEqual(got[0], i18n.tr("en", "web.secrets.pin_not_saved"))
        self.assertFalse(self.allowed())

    def test_a_save_on_its_way_when_the_tab_locks_is_not_called_lost(self):
        self.window({"eval": "(window.__old = true, 1)"}, {"eval": SLOW}, TICK, SAVE, {"until": "window.__sent === true", "ms": 8000}, pin=True)
        self.assertTrue(self.allowed())
        secretpin._open.clear()
        self.assertEqual(self.locked({"eval": "(new BroadcastChannel('hub-secrets').postMessage('lock'), 1)"}, {"sleep": 2000}), ["", True])

    def test_a_removal_that_failed_after_its_window_was_closed_is_said_over_the_list(self):
        for how, why in (("drop", "web.api.no_answer"), ("502", "web.api.rejected")):
            with self.subTest(how=how):
                self.window({"eval": HELD % ("remove", how)}, *REMOVE, SENT, *CROSS)
                got = self.page(GO, {"until": "!!document.querySelector('.secrets .hint.warn')", "ms": 8000}, SEEN)
                self.assertEqual(got[-1]["eval"], [[NAME], [f"{NAME}: {i18n.tr('en', why)}"], []])

    def test_a_removal_answered_after_its_window_was_closed_takes_the_row_away(self):
        self.window({"eval": HELD % ("remove", "answer")}, *REMOVE, SENT, *CROSS)
        got = self.page(GO, {"until": "!document.querySelector('.sec-card')", "ms": 8000}, SEEN)
        self.assertEqual(got[-1]["eval"], [[], [], []])
        self.assertEqual(list(vault.items(self.state)), [])

    def another(self, action, press):
        """The action's window closed, another secret's open with a note typed: what is there once the answer came."""
        vault.save(self.state, OTHER, password="v4lue-other")
        typed = ("(() => { const n = [...document.querySelectorAll('.sec-dlg input')].at(-1); n.value = 'typed';"
                 " n.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        row = f".sec-card[data-name=\"{NAME}\"]"
        self.window({"eval": "(document.querySelector('.sec-dlg-close').click(), 1)"},
                    {"until": "!document.querySelector('.sec-dlg')", "ms": 8000},
                    {"eval": f"(document.querySelector('{row} .sec-line').click(), 1)"},
                    {"until": "!!document.querySelector('.sec-dlg[open]')", "ms": 8000},
                    {"eval": HELD % (action, "answer")}, *press, SENT, *CROSS,
                    {"eval": f"(document.querySelector('.sec-card[data-name=\"{OTHER}\"] .sec-line').click(), 1)"},
                    {"until": "!!document.querySelector('.sec-dlg[open]')", "ms": 8000}, {"eval": typed})
        return self.page({"eval": "(window.__list = document.querySelector('.secrets'), window.__go(), 1)"},
                         {"until": "document.querySelector('.secrets') !== window.__list", "ms": 8000},
                         {"eval": "[document.querySelector('.sec-dlg[open] h2')?.textContent,"
                                  " [...document.querySelectorAll('.sec-dlg input')].at(-1)?.value]"}, SEEN)

    def test_a_late_removal_leaves_the_window_of_another_secret_open(self):
        got = self.another("remove", REMOVE)
        self.assertEqual(got[-2]["eval"], [OTHER, "typed"])
        self.assertEqual(got[-1]["eval"], [[OTHER], [], []])

    def test_a_late_return_leaves_the_window_of_another_secret_open(self):
        vault.save(self.state, NAME, password="v4lue-second")
        got = self.another("restore", RETURN)
        self.assertEqual(got[-2]["eval"], [OTHER, "typed"])
        self.assertEqual(got[-1]["eval"], [[NAME, OTHER], [], []])

    def test_a_secret_removed_elsewhere_meanwhile_is_no_error(self):
        self.window({"eval": "(window.__errors = [], 1)"})
        vault.remove(self.state, NAME)
        got = self.page(*REMOVE, {"until": "!document.querySelector('.sec-dlg') && !document.querySelector('.sec-card')", "ms": 8000}, SEEN)
        self.assertEqual(got[-1]["eval"], [[], [], []])

    def test_a_removal_the_pin_refused_says_it_was_not_done(self):
        self.window(pin=True)
        secretpin._open.clear()
        self.assertEqual(self.locked(*REMOVE)[0], i18n.tr("en", "web.secrets.pin_not_saved"))
        self.assertEqual(list(vault.items(self.state)), [NAME])

    def test_a_removal_failed_after_a_lock_and_the_pin_entered_again_is_said_over_the_list(self):
        self.window({"eval": HELD % ("remove", "drop")}, *REMOVE, SENT, pin=True)
        kept = dict(secretpin._open)
        secretpin._open.clear()
        self.locked({"eval": "(new BroadcastChannel('hub-secrets').postMessage('lock'), 1)"})
        secretpin._open.update(kept)
        got = self.page({"eval": "(new BroadcastChannel('hub-secrets').postMessage('open'), 1)"},
                        {"until": "!!document.querySelector('.sec-card')", "ms": 8000}, GO,
                        {"until": "!!document.querySelector('.secrets .hint.warn')", "ms": 8000}, SEEN)
        self.assertEqual(got[-1]["eval"], [[NAME], [f"{NAME}: {i18n.tr('en', 'web.api.no_answer')}"], []])

    def test_a_tick_lost_to_a_lock_during_a_return_is_said(self):
        vault.save(self.state, NAME, password="v4lue-second")
        self.window({"eval": HELD % ("restore", "answer")}, TICK, *RETURN, SENT, pin=True)
        secretpin._open.clear()
        self.assertEqual(self.locked({"eval": "(new BroadcastChannel('hub-secrets').postMessage('lock'), 1)"}, GO)[0],
                         i18n.tr("en", "web.secrets.pin_not_saved"))

    def test_the_list_stays_without_the_removed_row_when_it_cannot_be_read_again(self):
        vault.save(self.state, OTHER, password="v4lue-other")
        down = ("(() => { const f = window.fetch; window.fetch = (u, o) => (String(u) === '/api/secrets'"
                " ? Promise.reject(new TypeError('cut')) : f(u, o)); return 1; })()")
        got = self.window({"eval": HELD % ("remove", "answer")}, *REMOVE, SENT, *CROSS, {"eval": down}, GO,
                          {"until": "document.querySelectorAll('.sec-card').length < 2", "ms": 8000}, SEEN)
        self.assertEqual(got[-1]["eval"], [[OTHER], [], []])   # the window was the first row's

    def test_the_name_typed_for_a_new_secret_is_not_drawn_over_the_list(self):
        new = ("(() => { const n = document.querySelector('.sec-dlg-name'); n.value = 'pasted-here';"
               " n.dispatchEvent(new Event('input', {bubbles: true})); return 1; })()")
        self.window(*CROSS, {"eval": "(document.querySelector('.sec-add').click(), 1)"},
                    {"until": "!!document.querySelector('.sec-dlg-name')", "ms": 8000}, {"eval": HELD % ("save", "drop")},
                    {"eval": new}, SAVE, SENT, {"eval": "(document.querySelector('.sec-dlg').close(), 1)"},
                    {"until": "!document.querySelector('.sec-dlg')", "ms": 8000})
        got = self.page(GO, {"until": "!!document.querySelector('.secrets .hint.warn')", "ms": 8000}, SEEN)
        self.assertEqual(got[-1]["eval"], [[NAME], [i18n.tr("en", "web.api.no_answer")], []])

    def test_the_button_is_off_until_the_answer_and_the_window_says_the_error(self):
        off = {"eval": "document.querySelector('.sec-dlg-foot .btn.danger').disabled"}
        got = self.window({"eval": HELD % ("remove", "502")}, *REMOVE, SENT, off, GO,
                          {"until": "!document.querySelector('.sec-dlg-line').hidden", "ms": 8000}, off,
                          {"eval": "document.querySelector('.sec-dlg-line').textContent"})
        self.assertEqual([got[-5]["eval"], got[-2]["eval"], got[-1]["eval"]], [True, False, i18n.tr("en", "web.api.rejected")])

    def test_an_updated_page_does_not_reload_away_a_tick_not_saved(self):
        # a tick is no text: with no sites and no words typed the tab reloaded on the hub's update, the window was gone
        self.window({"eval": "(window.__old = true, 1)"}, TICK)
        self.web.version = lambda: "another"
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w")
        got = self.page({"sleep": 3000}, {"eval": f"[window.__old === true, !!document.querySelector('.sec-dlg[open]') && {TICKED}]"},
                        SAVE, {"until": "!document.querySelector('.sec-dlg')", "ms": 8000})
        self.assertEqual(got[1]["eval"], [True, True])
        self.assertTrue(self.allowed())


@needs_lib
class RefusedSaveInTheLog(unittest.TestCase):
    """A refused "Save" (400, 409) left nothing in the hub's log: why the owner's change did not go in was not to be
    found afterwards. Now a line with the reason's code and the secret's name, no value and no note."""

    def setUp(self):
        Tab.setUp(self)
        self.assertEqual(Tab.add(self)[0], 200)
        self.err = io.StringIO()
        for p in (mock.patch("sys.stderr", self.err), mock.patch.object(refusallog, "LOG", refusallog.Log())):
            p.start()
            self.addCleanup(p.stop)

    def save(self, **body):
        return self.h.req("POST", "/api/secrets/save", {"name": "npm", **body})[0]

    def test_the_reason_and_the_name_are_there_and_nothing_else_of_the_request(self):
        self.assertEqual(self.save(commands=True, rev="0badc0de", note="n0te-probe"), 409)
        self.assertEqual(self.save(commands=True, sites=["ftp://x-probe"]), 400)
        self.assertEqual(self.save(password="abc"), 400)
        self.assertEqual(self.save(new=True, password=VALUE), 409)
        self.assertEqual(self.save(name="typed-1nto-the-name", new=True), 400)   # maybe a value in the wrong field
        self.assertEqual(self.save(commands=True), 200)
        got = [x for x in self.err.getvalue().splitlines() if x.startswith("web refused:")]
        path = "POST /api/secrets/save why="
        for line, want in zip(got, (f" 409 {path}cli.secrets.changed_meanwhile secret=npm ",
                                    f" 400 {path}cli.secrets.bad_site secret=npm ",
                                    f" 400 {path}cli.secrets.bad_value secret=npm ",
                                    f" 409 {path}web.secrets.exists secret=npm ",
                                    f" 400 {path}cli.secrets.bad_value secret=? ")):
            self.assertIn(want, line)
        self.assertEqual(len(got), 5, got)
        for gone in ("probe", "abc", VALUE, "typed-1nto"):
            self.assertNotIn(gone, self.err.getvalue())

    def test_the_reason_is_of_one_answer_on_a_kept_connection(self):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.h.port, timeout=5)
        self.addCleanup(c.close)
        head = {"X-Hub": "1", "Content-Type": "application/json"}
        for path, body in (("save", {"name": "npm", "password": "abc"}), ("copy", {"name": "nothing"})):
            c.request("POST", "/api/secrets/" + path, json.dumps(body), head)
            r = c.getresponse()
            r.read()
            self.assertGreaterEqual(r.status, 400)
        self.assertEqual(self.err.getvalue().count("web refused:"), 1)


def load_tests(loader, standard, pattern):
    """Only its own tests: SecretSave inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite([*loader.loadTestsFromTestCase(RefusedSaveInTheLog),
                               *(SecretSave(n) for n in SecretSave.__dict__ if n.startswith("test"))])


if __name__ == "__main__":
    unittest.main()
