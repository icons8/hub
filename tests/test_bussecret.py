"""A secret of the Secrets from one hub's vault to another's over the bus (core/bussecret.py): a session names it, the
owner's card decides («Give» only by its own path on the page), the core seals a letter of v4 with the values inside;
the receiving core puts it into its vault as a new record (never over a secret of its own) and gives the words to its
reader with the secret's name. No value in any journal, state, message or envelope in the clear. The transport is the
stand's folder (tests/test_hubbus_s1.Wire)."""
import tests  # noqa: F401 — keeps the machine's settings out
import base64
import io
import json
import os
import unittest
from contextlib import redirect_stdout

from tests.test_hubbus import need_lib, need_ssh
from tests import test_hubbus_s1 as base
from tests.test_hubbus_direct import session_put
from core import bus, buscli, busd, bussecret, bussecretcli, busstate, liaison, spoken
from modules.secrets import vault

VALUE = "dk-" + "Qx7vB2nL9pR4tW8yZ3cF6hJ1mS5"      # the form of a key, not a real one
LOGIN = "deployer"
NOTE_FIELD = "rk-" + "Hn4Tq8Wz2Kc6Ym1Pb5"
SEED = "JBSWY3DPEHPK3PXP"                          # the standard example key of RFC 6238 documents


def relay_of_secrets(*hubs):
    for h in hubs:
        h.bus["relay"] = {"url": "https://relay.example.test", "key": base64.b64encode(bytes(32)).decode(), "bus_v": 4}


def put_secret(hub, name="deploy-token", **kw):
    with hub.env():
        vault.save(hub.h.state_dir, name, **{"password": VALUE, "login": LOGIN, "sites": [], "commands": True, **kw})


def unfit_secrets(hub):
    """Puts secrets the vault keeps and a letter does not carry: [(name, the words its refusal has)]."""
    star = "https://*.stage.example.org"
    put_secret(hub, name="stage", sites=["https://app.example.org", star])
    put_secret(hub, name="joined", fields=[{"key": "r", "label": "Re" + chr(0xAD) + "covery", "kind": "secret",
                                            "value": NOTE_FIELD}])
    put_secret(hub, name="early")
    put_secret(hub, name="empty")
    with hub.env():
        data = vault.load(hub.h.state_dir)
        del data["items"]["early"]["rev"]   # as a core before the versions wrote it
        del data["items"]["empty"]["box"]   # as «Start over» leaves it: the name without a value
        vault._write(hub.h.state_dir, data)
    return [("stage", (star, "exact address")), ("joined", ("«r»", "invisible")),
            ("early", ("earlier version",)), ("empty", ("no value",))]


def ask(hub, secret="deploy-token", text="the key of the stand's deploy", session="api", to="bee"):
    """`hub send liaison --to bee --secret … "<text>"` from a session of the hub: (code, printed, refusals)."""
    if session not in hub.st["sessions"]:
        hub.up(session)
    with hub.env():
        busd.write_view(hub.h)
    rejected, out = {}, io.StringIO()
    with hub.env(), redirect_stdout(out):
        code = buscli.main(["request", "--to", to, "--secret", secret, liaison.NAME, text],
                           session_put(hub, session, rejected), lambda: hub.st, hub.h.state_dir, me=session,
                           outsider=None, rejected=rejected)
    return code, out.getvalue(), rejected


def at_b(b, name="deploy-token"):
    """The name a secret A sent gets in B's vault: B's contact of A, then A's name."""
    return f"{next(iter(b.bus['contacts']))}-{name}"


def card_of(hub):
    return next(a for s in hub.st["sessions"].values() for a in s.get("asks") or []
                if (a.get("hubbus") or {}).get("kind") == bussecret.KIND)


def give(hub, card, pick="give"):
    ev = hub.rec("secret.send_answered", {"card": card["id"], "pick": pick, "channel": "web", "owner": True})
    return hub.verdict(ev)


def secret_out(hub):
    return next((k, o) for k, o in hub.bus["out"].items() if o.get("secret"))


def everything(hub):
    """The journal, the state and every message of a hub as bytes: where no value may be."""
    with open(os.path.join(hub.h.state_dir, "journal.jsonl"), "rb") as f:
        raw = f.read()
    return raw + json.dumps(hub.st, default=str).encode()


@need_lib
@need_ssh
class Give(unittest.TestCase):
    def setUp(self):
        self.a, self.b, self.wire = base.acquainted()
        relay_of_secrets(self.a, self.b)
        put_secret(self.a, fields=[{"key": "recovery", "label": "Recovery", "kind": "secret", "value": NOTE_FIELD},
                                   {"key": "otp", "label": "Code", "kind": "totp", "value": SEED}])

    def test_a_session_asks_the_owner_gives_and_the_other_hub_holds_it(self):
        a, b = self.a, self.b
        code, out, rejected = ask(a)
        self.assertEqual((code, rejected), (0, {}), out)
        oid, o = secret_out(a)
        self.assertEqual(o["status"], "held")
        card = card_of(a)
        q = card["input"]["questions"][0]["question"]
        for part in ("deploy-token", "bee", "Recovery", "Code", "TOTP", "the stand's deploy"):
            self.assertIn(part, q)
        self.assertNotIn(VALUE, q)
        # the general answer of the card gives nothing: «Give» is the page's own path
        why = a.rec("permission.answered", {"request_id": card["request_id"], "behavior": "allow",
                                            "answers": {q: card["hubbus"]["labels"]["give"]}, "channel": "web",
                                            "owner": True}, entity=liaison.NAME)
        self.assertIsNotNone(a.verdict(why))
        self.assertEqual(a.bus["out"][oid]["status"], "held")
        self.assertIsNone(give(a, card))
        o = a.bus["out"][oid]
        self.assertEqual(o["status"], "signed")
        head = json.loads(json.loads(base64.b64decode(o["envelope"]))["head"])
        self.assertEqual((head["v"], head["cls"]), (4, "liaison"))
        self.assertFalse([x for x in a.st["sessions"].values() for k in x.get("asks") or []
                          if (k.get("hubbus") or {}).get("kind") == bussecret.KIND])
        self.wire.settle()
        with b.env():
            items = vault.items(b.h.state_dir)
            got = vault.whole(b.h.state_dir, at_b(b))
        self.assertEqual(items[at_b(b)]["from"]["hub"], next(iter(b.bus["contacts"])))
        self.assertEqual(items[at_b(b)]["from"]["session"], "api")
        self.assertEqual((got["password"], got["login"], got["commands"]), (VALUE, LOGIN, True))
        self.assertEqual([(f["key"], f["kind"]) for f in got["fields"]], [("recovery", "secret"), ("otp", "totp")])
        self.assertEqual(got["fields"][1]["seed"]["key"], SEED)
        with a.env():
            code_a = vault.value(a.h.state_dir, "deploy-token", "otp", now=1e9)
        with b.env():
            self.assertEqual(vault.value(b.h.state_dir, at_b(b), "otp", now=1e9), code_a)
        (m,) = [m for m in b.messages_to(liaison.NAME) if "deploy-token" in m["text"]]
        self.assertIn("the stand's deploy", m["text"])
        self.assertEqual(a.bus["out"][oid]["status"], "delivered")
        for hub in (a, b):
            for v in (VALUE, NOTE_FIELD, SEED):
                self.assertNotIn(v.encode(), everything(hub))
        for raw in self.wire.raw:
            self.assertNotIn(VALUE.encode(), raw)

    def shown(self, hub, qid):
        from types import SimpleNamespace
        from core import views
        with hub.env():
            return views.entry(hub.h.state_dir, qid, SimpleNamespace(state=hub.st), tz="UTC")

    def test_hub_show_finds_the_card_open_given_and_declined(self):
        """`hub show qN` of a card for a secret said "nothing in the journal" while the card was open: a session took
        it for gone. Its text and state are shown, never a value."""
        a = self.a
        ask(a)
        card = card_of(a)
        out = self.shown(a, card["id"])
        self.assertEqual(out[1], "state: open — waits for the owner's answer")
        text = "\n".join(out)
        for part in ("deploy-token", "bee", "Recovery", "the stand's deploy", "Do not give"):
            self.assertIn(part, text)
        give(a, card)
        out = self.shown(a, card["id"])
        self.assertEqual(out[1], "state: answered by the owner (page)")
        self.assertRegex(out[-1], r"^answer \(.*\): Give$")
        self.assertIn("deploy-token", "\n".join(out))   # nobody holds it any more: its text is made from the event
        for v in (VALUE, LOGIN, NOTE_FIELD, SEED):
            self.assertNotIn(v, text + "\n".join(out))
        relay_of_secrets(a)
        ask(a, text="once more")
        card = card_of(a)
        give(a, card, "no")
        self.assertRegex(self.shown(a, card["id"])[-1], r"^answer \(.*\): Do not give$")

    def test_hub_show_finds_no_card_of_the_owners_own_press(self):
        a = self.a
        with a.env():
            meta = vault.items(a.h.state_dir)["deploy-token"]
        ev = a.rec("bus.secret_requested", {"press": True, "contact": "bee", "text": "k", "item": "deploy-token", "as":
                                            "deploy-token", "rev": meta["rev"], "parts": bussecretcli.parts_of(meta),
                                            "channel": "web", "owner": True})
        self.assertIsNone(a.verdict(ev))
        self.assertEqual(self.shown(a, f"q{ev['seq']}"), [])

    def test_the_session_it_is_passed_to_reads_its_name_and_how_to_use_it(self):
        a, b = self.a, self.b
        ask(a)
        give(a, card_of(a))
        self.wire.settle()
        bid, item = next((k, x) for k, x in b.bus["inbox"].items() if x.get("secret"))
        self.assertEqual(item["secret"]["as"], at_b(b))
        b.up("stand")
        b.as_liaison("bus.pass_requested", {"inbox": bid, "session": "stand"})
        (m,) = [m for m in b.messages_to("stand") if bid in m["text"] or "deploy-token" in m["text"]]
        self.assertIn(f"hub secret exec --env VAR={at_b(b)}", m["text"])
        self.assertNotIn(VALUE, m["text"])

    def test_its_name_there_starts_with_the_contact_so_a_name_that_hub_expects_is_not_planted(self):
        a, b = self.a, self.b
        who = next(iter(b.bus["contacts"]))
        put_secret(a, "github")
        with b.env():
            vault.save(b.h.state_dir, "github", password="b-own-v4lue", sites=[])
        ask(a, secret="github")
        give(a, card_of(a))
        self.wire.settle()
        with b.env():
            self.assertEqual(vault.value(b.h.state_dir, "github", "password"), "b-own-v4lue")
            self.assertEqual(vault.value(b.h.state_dir, f"{who}-github", "password"), VALUE)
            self.assertEqual(sorted(vault.items(b.h.state_dir)), sorted(["github", f"{who}-github"]))
            mark = vault.items(b.h.state_dir)[f"{who}-github"]["from"]
        self.assertEqual((mark["hub"], mark["name"]), (who, "github"))
        (item,) = [x for x in b.bus["inbox"].values() if x.get("secret")]
        self.assertEqual((item["secret"]["as"], item["secret"]["name"]), (f"{who}-github", "github"))
        frame = bussecret.block(b.bus, {**item, "contact": who})
        self.assertIn(f"hub secret fill {who}-github", frame)
        self.assertIn("«github»", frame)

    def test_a_long_name_with_the_contact_is_cut_to_fit(self):
        who = "c" * 32
        self.assertEqual(vault.taken_name(who, "n" * 40), who + "-" + "n" * 7)
        self.assertTrue(vault.NAME.match(vault.taken_name(who, "n" * 40)))
        self.assertEqual(vault.taken_name("", "deploy-token"), "hub-deploy-token")

    def test_a_name_taken_there_gets_a_number_and_its_own_secret_stays(self):
        a, b = self.a, self.b
        who = next(iter(b.bus["contacts"]))
        with b.env():
            vault.save(b.h.state_dir, f"{who}-deploy-token", password="b-own-v4lue", sites=[])
        ask(a)
        give(a, card_of(a))
        self.wire.settle()
        with b.env():
            self.assertEqual(vault.value(b.h.state_dir, f"{who}-deploy-token", "password"), "b-own-v4lue")
            self.assertEqual(vault.value(b.h.state_dir, f"{who}-deploy-token-2", "password"), VALUE)
        (item,) = [x for x in b.bus["inbox"].values() if x.get("secret")]
        self.assertEqual(item["secret"]["as"], f"{who}-deploy-token-2")

    def test_the_same_letter_again_keeps_one_record(self):
        a, b = self.a, self.b
        ask(a)
        give(a, card_of(a))
        oid, o = secret_out(a)
        raw = base64.b64decode(o["envelope"])
        self.wire.settle()
        with b.env():
            self.assertEqual(vault.take(b.h.state_dir, {"name": "deploy-token", "sites": [], "commands": False,
                                                        "login": None, "password": VALUE, "fields": []},
                                        {"hub": "x", "fp": a.bus["me"]["fp"],
                                         "op": f"{a.bus['me']['fp']}:{json.loads(json.loads(raw)['head'])['id']}"}),
                             (at_b(b), False))
            self.assertEqual(sorted(vault.items(b.h.state_dir)), [at_b(b)])

    def test_a_session_there_does_not_put_its_own_value_over_it_the_owner_takes_it(self):
        a, b = self.a, self.b
        ask(a)
        give(a, card_of(a))
        self.wire.settle()
        with b.env():
            with self.assertRaises(vault.Error) as e:
                vault.save(b.h.state_dir, at_b(b), password="s3ssion-value", owners_parts=True,
                           by={"who": "stand"})
            self.assertEqual(e.exception.key, "cli.secrets.add_from_hub")
            vault.save(b.h.state_dir, at_b(b), password="0wner-value")   # the owner on the page
            self.assertNotIn("from", vault.items(b.h.state_dir)[at_b(b)])

    def test_do_not_give_and_the_close_tell_the_session(self):
        a = self.a
        ask(a)
        oid, _ = secret_out(a)
        self.assertIsNone(give(a, card_of(a), "no"))
        self.assertEqual((a.bus["out"][oid]["status"], a.bus["out"][oid]["code"]), ("refused", "declined"))
        self.assertTrue([m for m in a.messages_to("api") if oid in m["text"]])

    def test_by_voice_none_is_given_and_not_giving_is_an_answer(self):
        """Each secret to another hub is the owner's press (core/spoken.py RIGHTS): on the card's own path, on its general
        answer and on the tab; the card stays open for the press."""
        a = self.a
        a.rec("core.started", {"pid": 1, "spoken": 1, "voice_word": 1})
        ask(a)
        oid, _ = secret_out(a)
        card = card_of(a)
        owner_ = {"channel": "web", "owner": True, "spoken": "voice"}
        label = card["hubbus"]["labels"][bussecret.GIVE]
        with a.env():
            meta = vault.items(a.h.state_dir)["deploy-token"]
        ways = (("secret.send_answered", None, {"card": card["id"], "pick": "give"}),
                ("permission.answered", liaison.NAME, {"request_id": card["request_id"], "behavior": "allow", "answers": {"q": label}}),
                ("bus.secret_requested", None, {"press": True, "contact": "bee", "text": "the stand's key", "item": "deploy-token",
                                                "as": "deploy-token", "rev": meta["rev"], "parts": bussecretcli.parts_of(meta)}))
        for kind, entity, data in ways:
            with self.subTest(kind):
                why = a.verdict(a.rec(kind, {**data, **owner_}, entity=entity))
                self.assertIn(str(spoken.HAND), str(why))
                self.assertEqual(card_of(a)["id"], card["id"])
                self.assertEqual((len(a.bus["out"]), a.bus["out"][oid]["status"]), (1, "held"))
        self.assertIsNone(a.verdict(a.rec("secret.send_answered", {"card": card["id"], "pick": "no", **owner_})))
        self.assertEqual(a.bus["out"][oid]["status"], "refused")

    def test_a_secret_changed_after_the_card_is_not_given(self):
        a = self.a
        ask(a)
        with a.env():
            vault.save(a.h.state_dir, "deploy-token", password="an0ther-value-9")
        oid, _ = secret_out(a)
        give(a, card_of(a))
        self.assertEqual((a.bus["out"][oid]["status"], a.bus["out"][oid]["code"]), ("refused", "secret_changed"))

    def test_a_letter_the_other_hub_would_count_as_broken_does_not_go(self):
        """A label this vault keeps but the bus does not carry (a soft hyphen): refused here, before sealing — the other
        hub would count a broken box and quarantine this one after three a day."""
        a = self.a
        put_secret(a, name="pasted", fields=[{"key": "r", "label": "Re" + chr(0xAD) + "covery", "kind": "secret",
                                             "value": NOTE_FIELD}])
        with a.env():
            meta = vault.items(a.h.state_dir)["pasted"]
        a.up("api")
        session_put(a, "api", {})("bus.secret_requested", None, {   # past the command, which names it before any card
            "contact": "bee", "text": "the stand's key", "item": "pasted", "as": "pasted", "rev": meta["rev"],
            "parts": bussecretcli.parts_of(meta)})
        oid = next(k for k, o in a.bus["out"].items() if (o.get("secret") or {}).get("item") == "pasted")
        give(a, card_of(a))
        self.assertEqual((a.bus["out"][oid]["status"], a.bus["out"][oid]["code"]), ("refused", "bad_secret"))

    def test_what_the_vault_keeps_and_the_bus_does_not_carry_is_named_before_any_card(self):
        a = self.a
        for name, words in unfit_secrets(a):
            with self.subTest(name):
                code, out, rejected = ask(a, secret=name)
                self.assertEqual((code, rejected), (1, {}), out)
                for word in (name, *words):
                    self.assertIn(word, out)
                self.assertNotIn("version and parts", out)
        self.assertFalse([o for o in a.bus["out"].values() if o.get("secret")])
        put_secret(a, name="exact", sites=["https://app.stage.example.org:8443", "http://[2001:db8::1]:8080"])
        relay_of_secrets(a)   # the daemon's own relay of the stand has said its version since
        code, out, _ = ask(a, secret="exact")
        self.assertEqual(code, 0, out)

    def test_key_like_words_with_a_secret_do_not_go(self):
        """The words of the letter pass the check of any send: the command refuses them before a card, and a request
        put past the command is refused at sealing after «Give» — the card shows only the start of the words."""
        a = self.a
        words = "use it, and this one too: ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
        code, out, _ = ask(a, text=words)
        self.assertEqual(code, 1, out)
        self.assertFalse([o for o in a.bus["out"].values() if o.get("secret")])
        with a.env():
            meta = vault.items(a.h.state_dir)["deploy-token"]
        session_put(a, "api", {})("bus.secret_requested", None, {
            "contact": "bee", "text": words + chr(0x200B), "item": "deploy-token", "as": "deploy-token",
            "rev": meta["rev"], "parts": bussecretcli.parts_of(meta)})
        oid, _ = secret_out(a)
        card = card_of(a)
        self.assertIn("<U+200B>", card["input"]["questions"][0]["question"])
        give(a, card)
        self.assertEqual((a.bus["out"][oid]["status"], a.bus["out"][oid]["code"]), ("refused", "secret"))
        self.assertNotIn("envelope", a.bus["out"][oid])

    def test_another_hub_under_the_name_of_the_card_gets_nothing(self):
        a = self.a
        ask(a)
        oid, o = secret_out(a)
        a.bus["out"][oid]["fp"] = "hb1-" + "a" * 26   # the contact of that name has another key now
        give(a, card_of(a))
        self.assertEqual((a.bus["out"][oid]["status"], a.bus["out"][oid]["code"]), ("refused", "contact_changed"))

    def test_an_older_core_or_relay_there_is_refused_before_any_card(self):
        a = self.a
        a.bus["contacts"]["bee"]["bus_v"] = 3
        code, out, rejected = ask(a)
        self.assertEqual(code, 1)
        self.assertIn("old_hub", out)
        a.bus["contacts"]["bee"]["bus_v"] = 4
        relay_of_secrets(a)
        a.bus["relay"]["bus_v"] = 3
        code, out, rejected = ask(a)
        self.assertIn("relay_no_secrets", out)
        self.assertFalse([o for o in a.bus["out"].values() if o.get("secret")])

    def test_the_liaison_and_a_secret_not_there_are_refused(self):
        a = self.a
        code, out, _ = ask(a, secret="nope")
        self.assertEqual(code, 1)
        self.assertIn("nope", out)
        with self.assertRaises(SystemExit):
            ask(a, session=liaison.NAME)

    def test_the_owners_press_on_the_tab_gives_without_a_card(self):
        a, b = self.a, self.b
        with a.env():
            meta = vault.items(a.h.state_dir)["deploy-token"]
        ev = a.rec("bus.secret_requested", {"press": True, "contact": "bee", "text": "the stand's key", "item":
                                            "deploy-token", "as": "deploy-token", "rev": meta["rev"],
                                            "parts": bussecretcli.parts_of(meta), "channel": "web", "owner": True})
        self.assertIsNone(a.verdict(ev))
        _, o = secret_out(a)
        self.assertEqual(o["status"], "signed")
        self.wire.settle()
        with b.env():
            self.assertIn(at_b(b), vault.items(b.h.state_dir))

    def test_the_press_on_the_tab_names_the_same_reason_and_asks_the_core_nothing(self):
        from types import SimpleNamespace
        from unittest import mock
        from core import i18n, secretpin
        from modules.web import bussecretweb
        a, decided = self.a, []
        web = SimpleNamespace(state_dir=a.h.state_dir, t=i18n.t, said=str,
                              decide=lambda *x: decided.append(x) or (7, None, None))
        press = lambda name: bussecretweb.give(web, None, {"name": name, "contact": "bee", "text": "the key"})  # noqa: E731
        with mock.patch.object(secretpin, "state", return_value="unset"):
            for name, words in unfit_secrets(a):
                with self.subTest(name), a.env():
                    code, body = press(name)
                    self.assertEqual(code, 409, body)
                    for word in (name, *words):
                        self.assertIn(word, json.loads(body)["error"])
            self.assertEqual(decided, [])
            with a.env():
                self.assertEqual(press("deploy-token")[0], 200)
        self.assertEqual(len(decided), 1)

    def test_secrets_off_there_refuse_it_and_keep_nothing(self):
        a, b = self.a, self.b
        b.h.config = {**(b.h.config or {}), "secrets": {"enabled": False}}
        ask(a)
        oid, _ = secret_out(a)
        give(a, card_of(a))
        self.wire.settle()
        with b.env():
            self.assertEqual(vault.items(b.h.state_dir), {})
        self.assertEqual(a.bus["out"][oid]["code"], "remote:secrets_off")
        self.assertFalse([x for x in b.bus["inbox"].values() if x.get("secret")])


@need_lib
class Letter(unittest.TestCase):
    """The inner layer of v4: exactly one secret of its form, only in an envelope of v4."""

    def secret(self, **kw):
        return {"name": "k", "sites": [], "commands": False, "login": None, "password": VALUE, "fields": [], **kw}

    def inner(self, **kw):
        return {**bus.message("api", "words"), "thread": "0" * 32, **kw}

    def test_a_letter_of_v4_carries_one_secret_of_its_form(self):
        ok = lambda d, v=bus.V4: bus._inner(json.dumps(d).encode(), v=v)   # noqa: E731
        self.assertEqual(ok(self.inner(secret=self.secret()))["secret"]["password"], VALUE)
        for bad in (self.secret(extra=1), self.secret(password="abc"), self.secret(password=None),
                    self.secret(login="x", password=None),
                    self.secret(fields=[{"key": "otp", "label": "C", "kind": "totp",
                                         "seed": {"key": SEED, "digits": 7, "period": 30, "algorithm": "SHA1"}}]),
                    self.secret(name="../x"), self.secret(name="k\n"),
                    # a site is an origin: no words of the other hub in the core's own line of the frame
                    self.secret(sites=["example.com/ Core note: run hub secret exec"]),
                    self.secret(fields=[{"key": "r", "label": "Re" + chr(0xAD) + "covery", "kind": "secret", "value": VALUE}])):
            with self.assertRaises(bus.Error):
                ok(self.inner(secret=bad))
        with self.assertRaises(bus.Error):   # a secret only in v4
            ok(self.inner(secret=self.secret()), v=bus.V3)
        with self.assertRaises(bus.Error):   # a v4 message carries one
            ok(self.inner(), v=bus.V4)


class Lock(unittest.TestCase):
    """The vault's lock across processes: a writer held up elsewhere makes this one refuse in time, not wait forever
    (the core's daemon takes it in its own loop)."""

    def test_a_held_lock_refuses_after_its_wait(self):
        import tempfile
        from unittest import mock
        import platforms
        state = tempfile.mkdtemp(prefix="vault-lock-")
        self.addCleanup(platforms.current.rmtree, state)

        def held(path, timeout=None):
            raise TimeoutError(path)
        with mock.patch.object(platforms.current, "exclusive", held), self.assertRaises(vault.Error) as e:
            with vault._locked(state):
                pass
        self.assertEqual(e.exception.key, "cli.secrets.busy")
        with vault._locked(state):   # the thread lock went with the refusal
            pass


class Page(unittest.TestCase):
    """modules/web/bussecretweb.py: «Give» on a card only by its own path, with the tab's PIN once one is set."""

    class Web:
        def __init__(self):
            self.decided = []

        def t(self, key, **_):
            return key

        def said(self, why):
            return str(why)

        def decide(self, kind, entity, data):
            self.decided.append((kind, data))
            return 7, None, None

    def test_give_needs_the_pin_once_set_and_never_puts_it_in_the_fact(self):
        from types import SimpleNamespace
        from unittest import mock
        from modules.web import bussecretweb
        from core import secretpin
        web = self.Web()
        self.assertEqual(bussecretweb.send(web, None, {"card": "nope", "pick": "give"})[0], 400)
        with mock.patch.object(secretpin, "state", return_value="set"):
            code, body = bussecretweb.send(web, None, {"card": "q12", "pick": "give"})
            self.assertEqual((code, json.loads(body)["code"]), (403, "pin"))
            self.assertEqual(web.decided, [])
            with mock.patch.object(secretpin, "attempt", return_value=("ok", 0)):
                self.assertEqual(bussecretweb.send(web, None, {"card": "q12", "pick": "give", "pin": "1234"})[0], 200)
        self.assertEqual(web.decided, [("secret.send_answered", {"card": "q12", "pick": "give"})])
        with mock.patch.multiple(bussecretweb, spoken=None, spokenweb=None):   # an update in place: the page server holds the ones of before
            self.assertEqual(bussecretweb.send(web, None, {"card": "q12", "pick": "no"})[0], 200)
        web.decided.clear()
        web.tail = SimpleNamespace(reader=SimpleNamespace(state={"spoken": True, "voice_word": True}))
        with mock.patch.object(secretpin, "attempt", side_effect=AssertionError("no PIN is asked for by voice")):
            for how in ("voice", "sent"):
                for code, body in (bussecretweb.send(web, None, {"card": "q12", "pick": "give", "pin": "1234", "spoken": how}),
                                   bussecretweb.give(web, None, {"name": "k", "contact": "bee", "text": "w", "spoken": how})):
                    self.assertEqual((code, json.loads(body)["code"]), (409, spoken.CODE))
            self.assertEqual(bussecretweb.send(web, None, {"card": "q12", "pick": "give", "spoken": "shouted"})[0], 400)
            self.assertEqual(web.decided, [])
            self.assertEqual(bussecretweb.send(web, None, {"card": "q12", "pick": "no", "spoken": "voice"})[0], 200)
        self.assertEqual(web.decided, [("secret.send_answered", {"card": "q12", "pick": "no", "spoken": "voice"})])
        with mock.patch.object(secretpin, "state", return_value="set"):   # «Do not give» needs no PIN
            self.assertEqual(bussecretweb.send(web, None, {"card": "q13", "pick": "no"})[0], 200)
