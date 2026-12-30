"""What Settings ask and answer on a press: a question left without an answer goes with the screen it stood on, so a press after
a return asks anew instead of doing it; a sign-out the hub did not write is said, the person is still signed in."""
import os
import unittest
from unittest import mock

import tests  # noqa: F401 — hide the machine's settings
from core import i18n
from tests.fakes import cut
from tests.test_web_e2e import PageInChrome as Page
from tests.test_web_e2e import READY


def en(key):
    return i18n.tr("en", key)


@unittest.skipUnless(READY, "Google Chrome and node are needed")
class Asks(Page):
    def address(self, tail):
        return f"http://127.0.0.1:{self.port}/#/settings/{tail}"

    def left_and_back(self, control):
        """Another section and back, in the same page."""
        return ({"eval": "location.hash = '#/settings/general'; 1"}, {"until": f"!{control}", "ms": 8000},
                {"eval": "location.hash = '#/settings/accounts'; 1"}, {"until": f"!!{control}", "ms": 8000})

    def done(self, got):
        self.assertTrue(all(x["until"] for x in got if "until" in x), got)

    @cut.needs("gateway")
    def test_turning_the_gateway_off_asks_anew_after_a_return(self):
        cfg = self.web.config
        self.web.config = lambda: {**cfg(), "gateway": {"enabled": True}}
        from modules.gateway import gateway
        gateway.write(self.state, "status.json", {"ts": 1, "serving": False, "probe": {"ok": False, "why": "no search"}})
        sw = "document.querySelector('.acr-gw input')"
        kind = "((document.querySelector('.ac-gw-note') || {dataset: {}}).dataset.kind || '')"
        press = ({"eval": f"{sw}.click(); 1"}, {"until": f"{kind} === 'sure'", "ms": 5000})
        got = self.page({"go": self.address("accounts")}, {"until": f"!!{sw} && {sw}.checked", "ms": 8000}, *press,
                        *self.left_and_back(sw), {"eval": f"[{kind}, {sw}.checked]"}, *press, {"eval": f"{sw}.checked"})
        self.done(got)
        self.assertEqual([x["eval"] for x in got if "eval" in x][-3:], [["", True], 1, True], got)
        self.assertEqual([e for e in self.spooled() if e["type"] == "settings.changed"], [])

    @cut.needs("profile")
    def test_a_switch_of_the_account_asks_anew_after_a_return(self):
        from modules.accounts import accounts
        accounts.save({"accounts": [{"name": n, "token": f"sk-ant-oat01-{n}"} for n in ("alpha", "beta")], "switch_at": 0.95})
        self.addCleanup(os.remove, accounts.path())
        self.ev("account.switched", None, to="alpha", restart=False, why="test", channel="core")
        go = "document.querySelector('details.acr[data-account=beta] .ac-go')"
        press = ({"eval": f"{go}.click(); 1"}, {"until": f"{go}?.dataset.sure === '1'", "ms": 5000})
        with mock.patch.object(type(self.web), "act", side_effect=type(self.web).act, autospec=True) as asked:
            got = self.page({"go": self.address("accounts")}, {"until": f"!!{go}", "ms": 8000}, *press,
                            *self.left_and_back(go), {"eval": f"{go}.textContent"}, *press)
        self.done(got)
        self.assertEqual(got[-3]["eval"], en("web.accounts.go"), got)
        self.assertNotIn("/api/accounts/use", [c.args[1] for c in asked.call_args_list])

    def test_a_sign_out_that_was_not_written_is_said(self):
        from modules.connect import signedin
        from modules.web import plainget
        me = {"name": "", "title": "", "main": True, "me": True, "running": True, "port": self.port, "engine": "claude",
              "signin": "password", "password_ok": True}
        said = "document.getElementById('banner').textContent"
        out = f"[...document.querySelectorAll('.sp-menu-item')].find((b) => b.textContent.includes({en('web.pass.sign_out')!r}))"
        with mock.patch.dict(plainget.PLAIN, {"/api/instances": lambda web, h: {"hubs": [me], "open": []}}), \
                mock.patch.object(signedin, "forget", side_effect=OSError("disk")):
            got = self.page({"go": self.address("general")}, {"until": "!!document.querySelector('.inst-row .sp-menu-btn, .inst-row .inst-acts button:last-of-type')", "ms": 8000},
                            {"eval": "window.__same = 1"}, {"eval": f"(({out}) || [...document.querySelectorAll('.inst-acts button')].at(-1)).click(); 1"},
                            {"until": f"!!({out})", "ms": 5000}, {"eval": f"({out}).click(); 1"},
                            {"until": f"{said}.includes({en('files.not_saved')!r})", "ms": 5000}, {"eval": "window.__same"})
        self.done(got)
        self.assertEqual(got[-1]["eval"], 1, got)


def load_tests(loader, standard, pattern):
    """Only this file's: the class it stands on brings the whole suite of the page."""
    return unittest.TestSuite(Asks(n) for n in vars(Asks) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
