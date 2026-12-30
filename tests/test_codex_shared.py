"""The ChatGPT sign-in shared with the Codex of this computer (core/codexshared.py): taken on a press, by a link; what
cannot be shared goes by a code; a sign-out, an uninstall, an export and another account leave the person's file as it is;
the person signs out or changes the account, and the hub asks to sign in. Codex is a fake (tests/fakes/codex_signin.py)
and so is every sign-in; the real programs - tests/test_codex_shared_real.py."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import glob
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

import platforms
from core import codexcli, codexshared, i18n, instance, perms, reducer, uninstall
from tests import winsafe
from tests.fakes import codex_signin

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKE = os.path.join(ROOT, "tests", "fakes", "codex_signin.py")




class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hubcxshared-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state, self.own = os.path.join(self.tmp, "state"), os.path.join(self.tmp, "home", ".codex")
        os.makedirs(self.state)
        os.makedirs(self.own)
        self.file, self.hub = os.path.join(self.own, "auth.json"), os.path.join(self.state, "codex-home", "auth.json")
        self.bin, self.log = os.path.join(self.tmp, "codex"), os.path.join(self.tmp, "calls.jsonl")
        if os.name == "nt":
            self.bin += ".cmd"
        with open(self.bin, "w") as f:
            f.write(f'@"{sys.executable}" "{FAKE}" %*\n' if os.name == "nt" else f'#!/bin/sh\nexec "{sys.executable}" "{FAKE}" "$@"\n')
        os.chmod(self.bin, 0o755)
        env = mock.patch.dict(os.environ, {"HOME": os.path.join(self.tmp, "home"), "USERPROFILE": os.path.join(self.tmp, "home"), "HUB_CODEX_BIN": self.bin,
                                           "FAKE_CODEX_CALLS": self.log, "HUB_CODEX_LOGIN_WAIT": "5"})
        env.start()
        self.addCleanup(env.stop)
        for name in ("CODEX_HOME", "FAKE_NO_CODE"):
            os.environ.pop(name, None)

    def person(self, email="a@example.com", **kw):
        """The person has signed in to Codex on this computer."""
        doc = codex_signin.sign_in(email, **kw)
        with open(self.file + ".new", "w") as f:
            json.dump(doc, f)
        os.replace(self.file + ".new", self.file)
        return doc

    def links(self):
        if not winsafe.can.symlink():
            self.skipTest(winsafe.NO_LINKS)

    def read(self, path):
        with open(path) as f:
            return json.load(f)

    def methods(self):
        if not os.path.exists(self.log):
            return []
        with open(self.log) as f:
            return [json.loads(line)["method"] for line in f]

    def login(self, **kw):
        self.codes = []
        return codexcli.login_flow(self.state, lambda url, code: self.codes.append(code), wait=5, **kw)

    def shared(self, **kw):
        self.links()
        doc = self.person(**kw)
        self.assertEqual(self.login()[0], True)
        self.assertTrue(os.path.islink(self.hub))
        return doc

    def facts(self, kind="codex.login"):
        got = []
        for p in sorted(glob.glob(os.path.join(self.state, "spool", "*.json"))):
            item = self.read(p)
            if item["type"] == kind:
                got.append(item["data"])
        return got


class Taken(Base):
    def setUp(self):
        super().setUp()
        self.links()

    def test_a_press_is_enough(self):
        doc = self.person()
        with open(os.path.join(self.own, "config.toml"), "w") as f:
            f.write('model = "personal"\n')
        before = sorted(os.listdir(self.own))
        self.assertEqual(self.login(), (True, "a@example.com", "pro", None))
        self.assertEqual(self.codes, [])
        self.assertNotIn("account/login/start", self.methods())
        self.assertEqual(os.readlink(self.hub), self.file)   # one sign-in: a copy would die at the first refresh
        self.assertEqual(self.read(self.hub), doc)
        self.assertEqual(sorted(os.listdir(self.own)), before)
        with open(os.path.join(self.state, "codex-home", "config.toml")) as f:
            self.assertNotIn("personal", f.read())
        self.assertEqual([n for n in os.listdir(os.path.dirname(self.hub)) if n.startswith(codexshared.ROOM)], [])

    def test_the_page_is_answered_without_a_code(self):
        self.person()
        got = codexcli.start_login(self.state)
        self.assertEqual(got, {"result": {"ok": True, "why": None}})
        end = time.time() + 10
        while not self.facts() and time.time() < end:
            time.sleep(0.05)
        (data,) = self.facts()
        self.assertEqual((data["email"], data["plan"], data["owner"], data["channel"]), ("a@example.com", "pro", True, "web"))
        self.assertTrue(os.path.islink(self.hub))

    def test_from_a_terminal(self):
        self.person()
        env = {k: v for k, v in os.environ.items() if k not in ("HUB_SESSION", "HUB_EXTENSION", "HUB_MODULE")}
        env.update(HUB_STATE_DIR=self.state, HUB_CLI_WAIT="0")

        def hub(*args):
            return subprocess.run([sys.executable, os.path.join(ROOT, "bin", "hub"), "codex", *args], capture_output=True, text=True,
                                  env=env, timeout=60)
        r = hub("login")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(i18n.tr("en", "cli.codex.shared"), r.stdout)
        self.assertIn(i18n.tr("en", "cli.codex.shared"), hub("status").stdout)
        r = hub("login", "--other")
        self.assertIn("ABCD-1234", r.stdout)
        self.assertIn("new@example.com", r.stdout)

    def test_the_persons_own_codex_folder(self):
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.makedirs(elsewhere)
        self.person()
        os.replace(self.file, os.path.join(elsewhere, "auth.json"))
        with mock.patch.dict(os.environ, {"CODEX_HOME": elsewhere}):
            self.assertTrue(self.login()[0])
        self.assertEqual(os.readlink(self.hub), os.path.join(elsewhere, "auth.json"))

    def test_a_hub_with_its_own_sign_in_stays_with_it(self):
        self.person()
        os.makedirs(os.path.dirname(self.hub))
        own = codex_signin.sign_in("own@example.com")
        with open(self.hub, "w") as f:
            json.dump(own, f)
        ok, email, _, _ = self.login()
        self.assertEqual((ok, email), (False, "own@example.com"))   # "already signed in", as before
        self.assertFalse(os.path.islink(self.hub))
        self.assertEqual(self.read(self.hub), own)

    def test_an_account_of_the_pool_signs_in_by_a_code(self):
        self.person()
        home = os.path.join(self.state, "moddata", "accounts", "codex", "codex-2")
        self.assertEqual(self.login(home=home)[1], "new@example.com")
        self.assertEqual(self.login(home=codexcli.home_of(self.state))[1], "new@example.com")   # the hub's row of it
        self.assertFalse(os.path.islink(self.hub))


class ByACode(Base):
    """What cannot be shared: the code comes at once, nothing is said of it, the person's folder is as it was."""

    def goes_by_a_code(self, what):
        before = open(self.file).read() if os.path.exists(self.file) else None
        got = self.login()
        self.assertEqual((got[:2], self.codes), ((True, "new@example.com"), ["ABCD-1234"]), what)
        self.assertFalse(os.path.islink(self.hub), what)
        self.assertEqual(open(self.file).read() if os.path.exists(self.file) else None, before, what)
        os.unlink(self.hub)

    def test_no_sign_in_there(self):
        self.goes_by_a_code("no file: signed out, or the sign-in is in the system's keychain")
        for what, doc in {"an API key": {"auth_mode": "apikey", "OPENAI_API_KEY": "sk-not-a-key", "tokens": None},
                          "an old file with a key": {"OPENAI_API_KEY": "sk-not-a-key", "tokens": codex_signin.sign_in("a@x")["tokens"]},
                          "several accounts": codex_signin.sign_in("a@example.com", other_sessions=[codex_signin.sign_in("b@example.com")]),
                          "no refresh token": codex_signin.sign_in("a@example.com", refresh=""),
                          "not an object": ["x"], "a dead one": codex_signin.sign_in("a@example.com", refresh="dead")}.items():
            with open(self.file, "w") as f:
                json.dump(doc, f)
            self.goes_by_a_code(what)
        with open(self.file, "w") as f:
            f.write('{"tokens": {')
        self.goes_by_a_code("a broken file")

    def test_a_link_that_cannot_be_made(self):   # Windows: most users have no right to
        self.person()
        with mock.patch("os.symlink", side_effect=OSError(1314, "A required privilege is not held by the client")):
            self.goes_by_a_code("no right to make a link")

    @unittest.skipIf(os.name == "nt" or os.geteuid() == 0, "modes: not on Windows, not for root")
    def test_a_file_that_cannot_be_read_or_written(self):
        self.person()
        for mode in (0o000, 0o400):
            os.chmod(self.file, mode)
            self.assertIsNone(codexshared.take(self.state), oct(mode))
        os.chmod(self.file, 0o600)

    def test_a_personal_folder_that_leads_into_the_hub(self):
        os.makedirs(os.path.dirname(self.hub))
        winsafe.symlink(self, self.hub, self.file)
        self.assertIsNone(codexshared.personal(self.state))


class LeftAlone(Base):
    def test_a_sign_out_takes_the_link_alone(self):
        doc = self.shared()
        done = len(self.methods())
        codexcli.logout_home(self.state)
        self.assertFalse(os.path.lexists(self.hub))
        self.assertEqual(self.read(self.file), doc)
        self.assertEqual(self.methods()[done:], [])   # account/logout would revoke the person's token
        self.assertEqual(codexshared.note(self.state), {})

    def test_a_dead_sign_in_is_dropped_as_a_link(self):
        doc = self.shared()
        codexcli.drop_sign_in(self.state)
        self.assertFalse(os.path.lexists(self.hub))
        self.assertEqual(self.read(self.file), doc)

    def test_an_uninstall(self):
        doc = self.shared()
        self.assertEqual(uninstall.codex_homes(self.state), [])
        platforms.current.rmtree(self.state)
        self.assertFalse(os.path.exists(self.state))
        self.assertEqual(self.read(self.file), doc)

    @unittest.skipIf(os.name == "nt", "modes are POSIX's")
    def test_the_modes_of_the_persons_file(self):
        self.shared()
        os.chmod(self.file, 0o644)
        perms.tighten(self.state)
        self.assertEqual(os.stat(self.file).st_mode & 0o777, 0o644)

    def test_an_export_has_neither_the_link_nor_the_file(self):
        from core import hubexport
        self.shared()
        self.assertIn("codex-home", hubexport.SIGN_INS)
        self.assertEqual(os.path.dirname(codexshared._note_file(self.state)), os.path.dirname(self.hub))

    def test_another_account_by_a_code(self):
        doc = self.shared()
        got = self.login(other=True)
        self.assertEqual((got[:2], self.codes), ((True, "new@example.com"), ["ABCD-1234"]))
        self.assertFalse(os.path.islink(self.hub))
        self.assertEqual(self.read(self.hub)["tokens"]["refresh_token"], "rt-9")
        self.assertEqual(self.read(self.file), doc)   # not written through the link
        self.assertNotIn("account/logout", self.methods())
        self.assertEqual(codexshared.view(self.state), {})

    def test_a_code_nobody_entered_leaves_the_sign_in(self):
        doc = self.shared()
        os.environ["FAKE_NO_CODE"] = "1"
        os.environ["HUB_CODEX_LOGIN_WAIT"] = "0.5"
        got = codexcli.login_flow(self.state, lambda url, code: None, wait=0.5, other=True)
        self.assertFalse(got[0])
        self.assertTrue(os.path.islink(self.hub))
        self.assertEqual(self.read(self.hub), doc)

    def test_the_same_dead_sign_in_is_not_given_back(self):
        """Codex names whoever is in the file, the turns are refused: a renewal tells, and there is none."""
        doc = self.shared()
        os.environ["FAKE_NO_RENEWAL"] = "1"
        self.addCleanup(os.environ.pop, "FAKE_NO_RENEWAL", None)
        self.assertEqual((self.login()[:2], self.codes), ((True, "new@example.com"), ["ABCD-1234"]))
        self.assertEqual(self.read(self.file), doc)

    def test_a_press_on_one_that_lives_renews_it(self):
        self.shared()
        self.assertEqual((self.login()[:2], self.codes), ((True, "a@example.com"), []))
        self.assertTrue(os.path.islink(self.hub))
        self.assertEqual(self.read(self.file)["tokens"]["refresh_token"], "rt-1+")

    def test_a_link_that_comes_while_a_code_is_waited_for(self):
        """Two sign-ins at once, a terminal's and the page's: the code's is not written into the person's file."""
        self.links()
        doc = self.person()
        slow = []

        def show(url, code):
            slow.append(codexshared.take(self.state))
        got = codexcli.login_flow(self.state, show, wait=5, other=True)
        self.assertEqual((got[:2], slow), ((True, "new@example.com"), [("a@example.com", "pro")]))
        self.assertEqual(self.read(self.file), doc)
        self.assertEqual(self.read(self.hub)["tokens"]["refresh_token"], "rt-9")

    def test_the_same_with_a_dead_sign_in_of_its_own(self):
        self.links()
        doc = self.person()
        os.makedirs(os.path.dirname(self.hub))
        with open(self.hub, "w") as f:
            json.dump(codex_signin.sign_in("own@example.com", refresh="dead"), f)
        got = codexcli.login_flow(self.state, lambda url, code: codexshared.take(self.state), wait=5, other=True)
        self.assertEqual(got[:2], (True, "new@example.com"))
        self.assertEqual(self.read(self.file), doc)

    def test_a_lost_one_goes_by_a_code_on_the_next_press(self):
        self.shared()
        dead = self.person(refresh="dead")
        self.assertEqual((self.login()[:2], self.codes), ((True, "new@example.com"), ["ABCD-1234"]))
        self.assertEqual(self.read(self.file), dead)

    def test_two_hubs_on_one_sign_in_are_no_copy(self):
        self.shared()
        other = os.path.join(self.tmp, "other")
        os.makedirs(os.path.join(other, "codex-home"))
        winsafe.symlink(self, self.file, os.path.join(other, "codex-home", "auth.json"))
        rows = [{"name": "cx", "state": other, "gone": False}]
        with mock.patch.object(instance, "entries", lambda folder=None: rows):
            self.assertIsNone(instance.codex_copy_of(self.state, default_state=os.path.join(self.tmp, "main")))
            os.unlink(os.path.join(other, "codex-home", "auth.json"))
            with open(os.path.join(other, "codex-home", "auth.json"), "w") as f:
                json.dump(self.read(self.file), f)   # a copied folder: still said
            self.assertEqual(instance.codex_copy_of(self.state, default_state=os.path.join(self.tmp, "main")), "hub-cx")

    def test_a_critic_is_given_nothing_of_the_persons_folder(self):
        from hosts import codex_critic
        self.shared()
        said = json.dumps(codex_critic.thread({"cwd": self.tmp, "model": "m"}, [], self.state, [self.bin]))
        self.assertNotIn(self.own, said)


class HereAsItIs(Base):
    def test_a_press_on_this_system(self):
        """No stand-in for the right to make a link: Windows gives most users none, and the press ends in a code."""
        doc = self.person()
        got = self.login()
        if winsafe.can.symlink():
            self.assertEqual((got[:2], self.codes), ((True, "a@example.com"), []))
        else:
            self.assertEqual((got[:2], self.codes), ((True, "new@example.com"), ["ABCD-1234"]))
        self.assertEqual(self.read(self.file), doc)


class NoPress(Base):
    def starts(self):
        """The hub's own start signs in: by a code alone or not."""
        from modules.setup.setup import Setup
        got = []
        with mock.patch("core.codexcli.start_login", lambda state, **kw: got.append(kw)):
            Setup(self.state, lambda: {}).codex_sign_in()
        return got[0]["other"]

    def test_the_hubs_own_start_takes_it_once_after_the_choice(self):
        # hub-up's steps begin the sign-in by themselves, at every start of a hub that is not signed in
        self.assertTrue(self.starts())
        codexshared.ask(self.state)
        self.assertFalse(self.starts())
        self.assertTrue(self.starts())   # the first code was not entered, the hub started again: only a press

    def test_the_choice_of_chatgpt_is_that_word(self):
        with open(os.path.join(ROOT, "modules", "web", "server.py"), encoding="utf-8") as f:
            self.assertIn("codexshared.ask(self.state_dir)", f.read())
        for engine, want in (("claude", False), ("codex", True)):
            self.assertEqual(instance.settings({}, {"name": "cx", "engine": engine, "ports": {"web": 1, "files": 2}}, self.state)["engines"]["default"], engine)
            self.assertEqual(codexshared.asked(self.state), want)

    def test_a_hub_with_its_own_claude_folder_takes_nothing_of_the_persons(self):
        self.person()
        with mock.patch("core.codexmodel.config", lambda state=None: {"claude_config_dir": "/x"}):
            self.assertIsNone(codexshared.take(self.state))

    def test_a_press_goes_ahead_of_a_code_the_hub_waits_for(self):
        os.environ["FAKE_NO_CODE"] = "1"
        self.assertEqual(codexcli.start_login(self.state, other=True)["code"], "ABCD-1234")
        self.addCleanup(codexcli.stop_login, self.state)
        self.links()
        self.assertEqual(codexcli.start_login(self.state)["code"], "ABCD-1234")   # nothing to share: the same code goes on
        self.person()
        self.assertEqual(codexcli.start_login(self.state), {"result": {"ok": True, "why": None}})
        self.assertTrue(os.path.islink(self.hub))


class Watched(Base):
    def setUp(self):
        super().setUp()
        self.now, self.said = [100.0], []
        self.doc = self.shared()
        self.watch = codexshared.Watch(self.state, lambda: self.now[0])
        self.assertFalse(self.tick())

    def tick(self, after=0, st=None):
        self.now[0] += after
        cx = {"host": {"on": True}, **((st or {}).get("codex") or {})}
        said = self.watch.tick({"codex": cx})
        self.said += [said] if said else []
        return bool(said)

    def asks(self, key):
        if key == codexshared.GONE:   # not at the first look: a write in place is empty for a moment
            self.assertFalse(self.tick())
            self.assertFalse(self.tick(codexshared.HOLD - 1))
        self.assertFalse(codexshared.same(self.state) and os.path.exists(self.hub))   # no launch goes out on it meanwhile
        self.assertTrue(self.tick(2))
        self.assertEqual(self.said, [{"why": i18n.t(key), "renew": True, "channel": "core"}])
        self.assertFalse(os.path.lexists(self.hub))
        self.assertEqual(codexshared.view(self.state), {"lost": {"why": i18n.t(key)}})
        self.assertFalse(self.tick(60, {"codex": {"lost": {"why": "x"}}}))   # said once
        self.assertTrue(self.tick(60, {"codex": {"lost": None}}))   # a turn on the previous sign-in ended well and cleared it
        self.assertEqual(len(self.said), 2)
        codexcli.logout_home(self.state)   # the owner signed out: nothing is lost any more
        self.assertFalse(self.tick(60))

    def test_signed_out_of_codex(self):
        os.unlink(self.file)
        self.asks(codexshared.GONE)

    def test_another_account(self):
        doc = self.person("b@example.com", account="acc-2")
        self.asks(codexshared.CHANGED)
        self.assertEqual(self.read(self.file), doc)
        self.assertEqual(self.login()[:2], (True, "b@example.com"))   # a press takes the new one
        self.assertEqual(codexshared.view(self.state), {"shared": True})

    def test_another_person_of_the_same_account(self):
        self.person("b@example.com")
        self.asks(codexshared.CHANGED)

    def test_a_second_account_beside_it(self):
        self.person(other_sessions=[codex_signin.sign_in("b@example.com")])
        self.asks(codexshared.CHANGED)

    def test_a_refresh_is_nothing(self):
        self.person(refresh="rt-2")
        for _ in range(4):
            self.assertFalse(self.tick(10))
        self.assertEqual(self.said, [])

    def test_a_file_being_written(self):
        with open(self.file, "w"):
            pass
        self.assertFalse(self.tick())
        self.person(refresh="rt-2")
        self.assertFalse(self.tick(codexshared.HOLD + 1))
        self.assertEqual(self.said, [])

    def test_a_link_made_by_hand_is_not_watched(self):
        os.unlink(codexshared._note_file(self.state))
        os.unlink(self.file)
        self.assertFalse(self.tick(60))
        self.assertTrue(os.path.islink(self.hub))

    def test_a_sign_in_made_meanwhile_stays(self):
        self.person("b@example.com")
        self.assertEqual(self.watch.look(), codexshared.CHANGED)
        kept = self.hub + ".kept"
        os.rename(self.hub, kept)   # its number is not given out again
        self.login()   # the person pressed between the look and the unlink
        self.watch.drop("x")
        self.assertTrue(os.path.islink(self.hub))
        self.assertEqual(codexshared.view(self.state), {"shared": True})

    def test_a_hub_without_codex_is_told_nothing(self):   # its core takes a loss back at once: two facts a tick, for ever
        os.unlink(self.file)
        for _ in range(3):
            self.assertFalse(self.tick(codexshared.HOLD, {"codex": {"host": None}}))
        self.assertFalse(os.path.lexists(self.hub))
        self.assertTrue(self.tick())   # Codex is turned on: now it matters

    def test_one_look_decides(self):
        """Half of a write at the first read, the whole file at a second one: not somebody else's."""
        self.person(refresh="rt-2")
        real, reads = codexshared._document, []

        def torn(path):
            reads.append(path)
            return None if path.endswith("auth.json") and reads.count(path) == 1 else real(path)
        with mock.patch.object(codexshared, "_document", torn):
            self.assertIsNone(self.watch.look())
        with open(self.file, "w"):
            pass
        self.assertTrue(codexshared.same(self.state))   # being written: a launch is not turned away

    def test_a_disk_that_does_not_let_it_write(self):
        class HubStub:
            state_dir, state, said = self.state, {"codex": {"host": {"on": True}}}, []

            def clock(stub):
                return self.now[0]

            def record(stub, *a):
                stub.said.append(a)
        hub = HubStub()
        codexshared.tick(hub)
        self.person("b@example.com")
        with mock.patch.object(codexshared, "_put_note", side_effect=OSError(28, "No space left on device")), \
                mock.patch("sys.stderr"):
            for _ in range(3):
                codexshared.tick(hub)
        self.assertEqual(hub.said, [])   # nothing said that was not done
        codexshared.tick(hub)
        self.assertEqual(len(hub.said), 1)

    def test_with_a_pool_it_is_the_hubs_row(self):
        os.unlink(self.file)
        st = {"codex": {"account": {}, "pool": {"on": True, "profiles": [{"name": "codex-2", "home": "/x"}, {"name": "codex-1", "home": "/h", "hub": True}]}}}
        self.tick(0, st)
        self.tick(codexshared.HOLD + 1, st)
        self.assertEqual(self.said[0]["account"], "codex-1")
        st["codex"]["account"]["lost"] = {"codex-1": {"why": "x"}}
        self.assertFalse(self.tick(1, st))


class InTheHub(Base):
    def test_the_sessions_wait_until_the_person_signs_in(self):
        from core.daemon import Hub
        from hosts.codex import CodexHost
        conf = os.path.join(self.tmp, "hub.json")
        with open(conf, "w") as f:
            json.dump({"host": "codex"}, f)
        self.shared()
        now = [1_000_000.0]
        with mock.patch.dict(os.environ, {"HUB_CONFIG": conf}):
            host = CodexHost(self.state, codex=(sys.executable, os.path.join(ROOT, "tests", "fakes", "fake_codex.py")), all_sessions=True,
                             default_model="gpt-test")
            self.addCleanup(host.kill_server)
            hub = Hub(self.state, host, registry_dir=os.path.join(self.tmp, "reg"), clock=lambda: now[0])
            self.addCleanup(hub.release) if hasattr(hub, "release") else None
            hub.record("codex.login", None, {"email": "a@example.com", "plan": "pro", "channel": "cli", "owner": True})
            hub.codex_mark()
            self.assertTrue(hub.codex_signed())
            os.unlink(self.file)
            self.assertFalse(hub.codex_signed())   # a link to nowhere: no launch goes out on it
            self.person("b@example.com")
            self.assertFalse(hub.codex_signed())   # nor on somebody else's, before the watch has looked
            os.unlink(self.file)
            for _ in range(3):
                codexshared.tick(hub)
                now[0] += codexshared.HOLD
            self.assertEqual(hub.state["codex"]["lost"]["why"], i18n.t(codexshared.GONE))
            self.assertFalse(os.path.lexists(self.hub))
            self.person("b@example.com")
            self.assertFalse(hub.codex_signed())   # not by itself: the person presses

    def test_the_tick_of_the_hub_looks(self):
        with open(os.path.join(ROOT, "core", "daemon.py"), encoding="utf-8") as f:
            self.assertIn("lambda: codexshared.tick(self), self.run_delayed", f.read())   # before a held launch goes

    OWNER = {"channel": "cli", "owner": True}

    def fold(self, kind, before=lambda st: None, **data):
        """maps, running on Codex, after the fact."""
        st, seq = reducer.empty(), 0
        for k, entity, d in (("codex.host", None, {"on": True, "whole": True, "channel": "core", "owner": False}),
                             ("session.requested", "maps", {"cwd": "/m", "session_id": "s-m", **self.OWNER}),
                             ("session.started", "maps", {}), (kind, None, data)):
            seq += 1
            if k == kind:
                before(st)
            st, _, why = reducer.reduce(st, {"seq": seq, "ts": 1_791_160_000 + seq, "type": k, "entity": entity, "data": d})
            self.assertIsNone(why)
        return st["sessions"]["maps"]

    def anew(self, sess):
        return bool(sess.get("respawn_now") or sess["state"] != "idle")

    def test_the_running_sessions_let_the_previous_sign_in_go(self):
        login = {"email": "a@example.com", "plan": "pro", **self.OWNER}
        lost = {"why": "x", "channel": "core"}
        for kind, data in (("codex.login", login), ("codex.logout", self.OWNER), ("codex.auth_lost", lost)):
            self.assertTrue(self.anew(self.fold(kind, renew=True, **data)), kind)
            self.assertFalse(self.anew(self.fold(kind, **data)), kind)   # not a shared one: as it was
        other = {**login, "account": "codex-2", "renew": True}   # an account folder of the pool, not the hub's
        self.assertFalse(self.anew(self.fold("codex.account_login", **other)))

    def test_another_account_of_the_pool_is_not_touched(self):
        def on(name):
            def put(st):
                st["codex"]["pool"] = {"on": True, "profiles": [{"name": "codex-1", "home": "/h", "hub": True}, {"name": "codex-2", "home": "/x"}]}
                st["sessions"]["maps"]["account"] = name
            return put
        login = {"email": "a@example.com", "plan": "pro", "renew": True, "account": "codex-1", **self.OWNER}
        self.assertFalse(self.fold("codex.login", on("codex-2"), **login).get("respawn_now"))

    def test_the_fact_says_it_only_of_a_shared_one(self):
        had = codexshared.note(self.state)
        self.assertEqual(codexshared.fact(self.state, had), {})
        self.shared()
        self.assertEqual(codexshared.fact(self.state, had), {"renew": True})
        had = codexshared.note(self.state)
        self.login(other=True)
        self.assertEqual(codexshared.fact(self.state, had), {"renew": True})


if __name__ == "__main__":
    unittest.main()
