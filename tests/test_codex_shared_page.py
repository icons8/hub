"""«Settings → Accounts» with a ChatGPT sign-in shared with the Codex of this computer (core/codexshared.py): it says so
under Codex, «Another account» asks for a code, a press with nothing to enter is done at once, and what the watch found is
said with «Sign in» - in Classic and in Clean."""
import tests  # noqa: F401 — do not see the machine's settings
import json
import os
import unittest
from unittest import mock

from core import codexshared, i18n
from tests import test_web, winsafe
from tests.fakes import codex_signin
from tests.test_web_e2e import TwoEngines


def ru(key, **kw):
    return i18n.tr("ru", key, **kw)


class Ready(test_web.ReadySetup):
    def item_claude(self):
        return {"id": "claude", "state": "ok", "version": "2.1.309", "need": "2.1.218", "job": None}

    def item_login(self, cfg, claude_ok, working=False, full=True):
        return {"id": "login", "state": "ok", "via": "own", "account": {"email": "me@example.test"}, "job": None}

    def item_codex(self):
        return {"id": "codex", "state": "ok", "version": "0.177.3", "need": "0.162.1", "own": True, "found": True, "job": None}

    def item_codex_login(self, codex_ok, working=False, full=True):
        return {"id": "codex_login", "state": "todo", "job": None}


class SharedSignIn(TwoEngines):
    BOX = "document.querySelector('.eng-block[data-engine=codex]')"
    SEEN = {"until": "!!document.querySelector('.eng-block[data-engine=codex] .cx .eng-signin')", "ms": 8000}

    def stand(self, linked=True):
        self.hub()
        self.web._setup = Ready()
        self.file = os.path.join(self.state, "..", os.path.basename(self.state) + "-personal.json")
        self.addCleanup(lambda: os.path.exists(self.file) and os.unlink(self.file))
        with open(self.file, "w") as f:
            json.dump(codex_signin.sign_in("someone.with.a.long.name@example.test"), f)
        self.link = os.path.join(self.state, "codex-home", "auth.json")
        os.makedirs(os.path.dirname(self.link), exist_ok=True)
        if linked:
            winsafe.symlink(self, os.path.abspath(self.file), self.link)
            self.ev("codex.login", None, email="someone.with.a.long.name@example.test", plan="pro", **self.OWN)
            self.settle()
        self.asked = []
        p = mock.patch("core.codexcli.start_login", self.start_login)
        p.start()
        self.addCleanup(p.stop)

    def start_login(self, state_dir, **kw):
        self.asked.append(kw)
        return {"url": "https://auth.example.test/codex/device", "code": "AB12-CD34"} if kw.get("other") else {"result": {"ok": True, "why": None}}

    def buttons(self):
        return {"eval": f"[...{self.BOX}.querySelectorAll('.cx .sp-row button')].map((b) => b.textContent)"}

    def press(self, key):
        return {"eval": f"([...{self.BOX}.querySelectorAll('.cx .sp-row button')].find((b) => b.textContent === {json.dumps(ru(key))}).click(), 1)"}

    def shots(self, what):
        """The changed place, at both widths and in both tones, with HUB_TEST_SHOTS."""
        folder = os.environ.get("HUB_TEST_SHOTS")
        if not folder:
            return
        for width in (1300, 390):
            for tone in ("light", "dark"):
                self.page({"size": [width, 900]}, {"eval": f"({self.BOX}.querySelector('.cx').scrollIntoView({{block: 'center'}}), 1)"}, {"sleep": 300},
                          {"shot": os.path.join(folder, f"{what}-{width}-{tone}.png"), "theme": tone, "clip": [0, 0, width, 900]})

    def test_it_says_whose_sign_in_it_is_and_offers_another(self):
        self.stand()
        for name, look in self.LOOKS:
            with self.subTest(look=name):
                got = self.open(look, "#/settings/accounts", self.SEEN, self.buttons(), {"eval": f"{self.BOX}.innerText"},
                                {"eval": f"(() => {{ const r = {self.BOX}.querySelector('.eng-signin'); return r.scrollWidth <= r.clientWidth + 1; }})()"})
                self.assertTrue(got[0]["until"])
                self.assertEqual([got[1]["eval"][0], got[1]["eval"][-1]], [ru("web.codex.logout"), ru("web.codex.other")])
                self.assertIn(ru("web.codex.shared"), got[2]["eval"])
                self.assertIn(ru("web.codex.shared_hint"), got[2]["eval"])
                self.assertIn("someone.with.a.long.name@example.test", got[2]["eval"])
                self.assertTrue(got[3]["eval"], "the row is wider than its place")
                self.shots(f"shared-{name}")
                self.asked.clear()
                got = self.page(self.press("web.codex.other"), {"until": f"{self.BOX}.innerText.includes('AB12-CD34')", "ms": 5000},
                                {"eval": f"{self.BOX}.innerText"})
                self.assertTrue(got[1]["until"])
                self.assertEqual(self.asked, [{"other": True}])
                self.assertIn("someone.with.a.long.name@example.test", got[2]["eval"])   # the hub stays signed in meanwhile
                self.shots(f"other-{name}")

    def test_a_press_that_needs_no_code(self):
        self.stand(linked=False)
        for name, look in self.LOOKS:
            with self.subTest(look=name):
                got = self.open(look, "#/settings/accounts", self.SEEN, {"eval": f"{self.BOX}.innerText"})
                self.assertIn(ru("web.codex.how_in"), got[1]["eval"])
                self.assertNotIn(ru("web.codex.other"), got[1]["eval"])
                self.shots(f"signed-out-{name}")
                self.asked.clear()
                got = self.page(self.press("web.codex.login"), {"until": f"{self.BOX}.innerText.includes({json.dumps(ru('web.codex.done'))})", "ms": 5000},
                                {"eval": f"!!{self.BOX}.querySelector('.cx-code')"})
                self.assertTrue(got[1]["until"])
                self.assertFalse(got[2]["eval"])
                self.assertEqual(self.asked, [{"other": False}])

    def test_what_the_watch_found_stays_said(self):
        self.stand()
        why = ru("core.codex.shared_gone")
        os.unlink(self.link)
        codexshared._put_note(self.state, {"left": why})
        self.ev("codex.auth_lost", None, why=why, **self.CORE)
        # a session that still had the old sign-in ends its turn well: the core forgets the loss, the hub is signed out all the same
        self.ev("turn.result", "maps", text="done", turns=1, engine="codex")
        self.settle()
        for name, look in self.LOOKS:
            with self.subTest(look=name):
                got = self.open(look, "#/settings/accounts", self.SEEN, self.buttons(), {"eval": f"{self.BOX}.innerText"})
                self.assertEqual(got[1]["eval"][0], ru("web.codex.login"))
                self.assertIn(ru("web.codex.lost", why=why), got[2]["eval"])
                self.shots(f"lost-{name}")


def load_tests(loader, standard, pattern):
    """Only our own: TwoEngines' run in test_web_e2e."""
    return unittest.TestSuite(SharedSignIn(n) for n in SharedSignIn.__dict__ if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
