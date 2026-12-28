"""Pushes through hub-connect (spec d3121692 §3.7, §4.6, §5.3): what the phone opens and what nobody else can.

- the hub seals the push for the phone's own X25519 key (HPKE, the bus's suite, `info` naming the route and the
  device): the phone's key opens it, another device's `info` does not; a long push is fitted into 2048 bytes;
- the push module sends a paired phone's token through the channel without an APNs key of the hub's own, with the
  banner's text inside the sealed block only; unpairing the phone drops its token;
- the server takes a signed push, keeps its limits (a route's, a token's), passes an `unregistered` back, refuses an
  unsigned one and a block that is not base64url; no sender for the platform — 503;
- FCM: a data message with the sealed block only, the access token asked once and kept, an unregistered token said."""
import tests  # noqa: F401 — keeps the machine's settings out
import asyncio
import base64
import http.client
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
from unittest import mock

from tests.test_connect_service import DOMAIN, NO_SERVER, SERVER_HERE, server_module
from tests.test_push import CFG, T0, snap

try:
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa, x25519
except ImportError:
    rsa = x25519 = None
try:
    from cryptography.hazmat.primitives import hpke  # noqa: F401 — cryptography >= 47, as the bus
except ImportError:
    hpke = None


def b64e(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def b64d(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


@unittest.skipIf(hpke is None, "no cryptography library with HPKE")
class Sealed(unittest.TestCase):
    def setUp(self):
        from modules.connect import keys, push
        self.keys, self.push = keys, push
        self.tmp = tempfile.mkdtemp(prefix="connect-push-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        os.makedirs(os.path.join(self.tmp, "conf"))
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        self.route = keys.ensure(self.state, "s1.example.test")
        self.phone = x25519.X25519PrivateKey.generate()
        self.pk = b64e(self.phone.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))

    def open(self, h, device):
        from core import bus
        lib = bus.crypto(self.state)
        info = f"hub-connect-v1 push|{self.route}|{device}".encode()
        return json.loads(lib.suite.decrypt(b64d(h), self.phone, info=info))

    def test_the_phone_opens_it_another_device_does_not(self):
        data = self.push.plain({"v": 1, "rev": 3, "key": "habc", "kind": "ask", "closed": []},
                               {"title": "maps: a format", "body": "CSV or JSON?", "session": "maps", "card": 12},
                               now=T0, name="maps hub")
        h = self.push.seal(self.state, self.pk, data, "d" * 26)
        got = self.open(h, "d" * 26)
        self.assertEqual((got["title"], got["body"], got["url"], got["name"], got["ts"]),
                         ("maps: a format", "CSV or JSON?", "#/s/maps/q12", "maps hub", int(T0)))
        self.assertEqual(got["hub"]["key"], "habc")
        self.assertTrue(got["id"])
        with self.assertRaises(Exception):
            self.open(h, "e" * 26)

    def test_a_long_push_fits(self):
        hub = {"v": 1, "rev": 1, "key": "h1", "kind": "ask", "closed": ["h%015d" % i for i in range(200)],
               "open": ["h%015d" % i for i in range(60)]}
        data = self.push.plain(hub, {"title": "t", "body": "β" * 3000}, now=T0)
        h = self.push.seal(self.state, self.pk, data, "d" * 26)
        self.assertLessEqual(len(h), 2732)
        got = self.open(h, "d" * 26)
        self.assertNotIn("open", got["hub"])


class Plain(unittest.TestCase):
    """§3.7: what goes inside the sealed block, with no cipher needed to check it"""
    HUB = {"v": 1, "rev": 1, "key": "h1", "kind": "ask", "closed": []}

    def setUp(self):
        from modules.connect import push
        self.push = push

    def test_the_id_is_16_random_bytes_in_hex(self):
        ids = {self.push.plain(self.HUB, None, now=T0)["id"] for _ in range(3)}
        self.assertEqual(len(ids), 3)
        for i in ids:
            self.assertRegex(i, r"^[0-9a-f]{32}$")

    def test_the_address_is_one_q_whatever_the_card(self):
        """the core's asks carry the card as "q474", a bare number may come too; the phone drops "#/s/maps/qq474\""""
        for card in ("q474", 474, "474"):
            data = self.push.plain(self.HUB, {"title": "t", "body": "b", "session": "maps-03", "card": card}, now=T0)
            self.assertEqual(data["url"], "#/s/maps-03/q474", card)
        self.assertEqual(self.push.plain(self.HUB, {"title": "t", "body": "b", "session": "maps"}, now=T0)["url"],
                         "#/s/maps")


@unittest.skipIf(x25519 is None, "no cryptography library")
class Module(unittest.TestCase):
    """the push module of the page with a phone paired through the channel and no APNs key of the hub's own"""

    def setUp(self):
        from modules.connect import keys
        from modules.web import push
        self.keys = keys
        self.tmp = tempfile.mkdtemp(prefix="connect-pushmod-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        os.makedirs(os.path.join(self.tmp, "conf"))
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)
        s = keys.read(self.state)
        s.update(enabled=True, server="https://connect.example.test", shard="s1", shard_host="s1.example.test")
        s["devices"]["d" * 26] = {"name": "Pixel", "push_key": "A" * 43}
        keys.write(self.state, s)
        self.snap = snap()
        self.sent = []
        self.apns = []
        self.p = push.Push(self.state, lambda: self.snap, lambda: {}, lambda *a: self.apns.append(a) or (200, ""))
        self.p.connect_sender = lambda st, meta, hub, kind, alert: self.sent.append((meta, hub, kind, alert)) or (200, "")

    def step(self, now):
        self.p.tick(now)
        return self.p.flush(now)

    def test_a_question_goes_through_the_channel(self):
        self.assertTrue(self.p.register("fcm-token:APA91b_x", via="connect", platform="fcm", device="d" * 26))
        self.assertFalse(self.p.register("fcm-token", via="connect", platform="sms", device="d" * 26))
        self.assertFalse(self.p.register("fcm-token", via="connect", platform="fcm", device=""))
        self.step(T0)
        self.snap = snap("r1")
        self.assertEqual(self.step(T0 + 3), 1)
        meta, hub, kind, alert = self.sent[0]
        self.assertEqual((meta["token"], meta["platform"], meta["device"], kind), ("fcm-token:APA91b_x", "fcm", "d" * 26,
                                                                                   "alert"))
        self.assertEqual(alert["title"], "Question r1?")
        self.assertIn("key", hub)
        self.assertEqual(self.apns, [])                  # nothing went the direct way

    def test_a_token_the_server_calls_bad_is_dropped(self):
        """an APNs token the app sent in another form than hex: the server refuses it (400 bad_token) on every push;
        kept, it would spend the route's hourly pushes for nothing"""
        self.p.register("AbC+/=", via="connect", platform="apns", device="d" * 26)
        self.p.connect_sender = lambda st, meta, hub, kind, alert: self.sent.append(meta) or (400, "bad_token")
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.p.data["tokens"], {})

    def test_a_refusal_of_the_server_is_not_an_apns_one(self):
        from modules.web import push
        logged = []
        self.p.log = lambda *a, **kw: logged.append(" ".join(map(str, a)))
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.p.connect_sender = lambda st, meta, hub, kind, alert: (403, "blocked")
        push._jwt["kept"] = ("a jwt of the direct path", T0)
        self.addCleanup(push._jwt.pop, "kept", None)
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.assertIn("kept", push._jwt)                 # the direct path's provider token is not thrown away
        self.assertFalse(any("APNs" in line for line in logged), logged)

    def test_unpairing_drops_the_token(self):
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.keys.revoke(self.state, "d" * 26)
        self.step(T0)
        self.assertEqual(self.p.data["tokens"], {})

    def test_the_direct_path_is_untouched_without_a_key(self):
        self.p.register("ab" * 32)                       # an APNs token of the direct path, no key in hub.json
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.assertEqual([m["token"] for m, *_ in self.sent], ["fcm-token:x"])
        self.assertEqual(self.apns, [])

    def failing(self, answers, platform="fcm"):
        """one question for a paired phone whose server answers with `answers`, one a try, then 200"""
        self.p.register("fcm-token:x" if platform == "fcm" else "ab" * 32, via="connect", platform=platform, device="d" * 26)
        left = list(answers)
        self.p.connect_sender = lambda st, meta, hub, kind, alert: self.sent.append(meta) or (left.pop(0) if left else (200, ""))
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)

    def back(self):
        """the server speaks on the control connection again"""
        from modules.connect import watch
        for kept in (watch._lost, watch._spoke, watch._back):
            self.addCleanup(kept.clear)
        watch.answered(self.state, "s1")

    def flushed(self, since, until, every=1):
        for at in range(since, until, every):
            self.p.flush(T0 + at)
        return len(self.sent)

    def test_a_push_is_tried_until_the_server_takes_it(self):
        """the server was out for longer than the three retries last (333 s): the push still goes, not the reminder of half
        an hour later"""
        self.failing([(0, "unsent")] * 6)
        self.assertEqual(self.flushed(4, 1300), 7)       # 0, 3, 33, 333 s, then every 300: 633, 933, 1233
        self.assertEqual(self.p.queue, [])

    def test_apple_s_and_google_s_refusal_is_tried_three_times(self):
        """their word on this push, not the server's silence: asked again for ever, it would only spend the limits. The
        tries an outage took before are not counted among the three"""
        self.failing([(0, "unsent")] * 5 + [(502, "fcm")] * 50)
        self.assertEqual(self.flushed(4, 6000, 3), 5 + 4)

    def test_an_outage_costs_one_try_an_interval_whatever_waits(self):
        """a try counts against the phone's sixty an hour on the server, and one to a dead address takes the sending thread
        for fifteen seconds"""
        self.failing([(0, "unsent")] * 14)
        self.p.config = lambda: CFG
        self.p.register("ab" * 32)                       # one more phone, the direct way
        self.snap = snap("r1", "r2", "r3")
        self.step(T0 + 4)
        self.assertEqual(len(self.apns), 2)              # it waits for nothing (two new reasons)
        self.assertEqual(self.flushed(5, 3400, 5), 14)
        self.assertEqual(len(self.p.queue), 3)
        self.flushed(3400, 3700, 5)
        self.assertEqual((len(self.sent), self.p.queue), (17, []))   # one went, and let the others go

    def test_a_push_closed_or_a_day_old_is_not_tried_any_more(self):
        self.failing([(0, "unsent")] * 500)
        for at in (6, 36, 336, 24 * 3600 + 60):
            self.p.flush(T0 + at)
        self.assertEqual((len(self.sent), self.p.queue), (5, []))   # a banner is kept for a day
        self.snap = snap("r1", "r2")
        self.step(T0 + 25 * 3600)
        self.assertEqual((len(self.sent), len(self.p.queue)), (6, 1))
        self.snap = snap("r1")                           # answered on the page
        for i in range(1, 4):
            self.step(T0 + 25 * 3600 + 400 * i)
        self.assertEqual((len(self.sent), self.p.queue), (6, []))

    def test_it_goes_at_once_when_the_server_is_back(self):
        self.failing([(0, "unsent")] * 3)
        self.assertEqual(self.flushed(4, 60), 3)         # the next one by itself: at 336 s
        self.back()
        self.assertEqual(self.p.flush(T0 + 60), 1)

    def test_a_connection_made_anew_every_other_second_does_not_hurry_it(self):
        self.failing([(0, "unsent")] * 500)
        for at in range(4, 604, 2):
            self.back()
            self.p.flush(T0 + at)
        self.assertLess(len(self.sent), 12)

    def test_it_goes_at_once_by_the_server_switched_to(self):
        s = self.keys.read(self.state)
        s["also"] = [{"url": "https://e1.connect.example.test", "shard": "e1", "s": "e1.connect.example.test", "place": "EU"}]
        s["use"] = "e1"
        self.keys.write(self.state, s)
        self.failing([(0, "unsent")] * 3)
        self.assertEqual(self.flushed(4, 60), 3)
        s["temp"] = "s1"                                 # the owner pressed "Switch"
        self.keys.write(self.state, s)
        self.assertEqual(self.p.flush(T0 + 60), 1)

    def test_the_server_switched_to_does_not_inherit_the_other_s_waits(self):
        s = self.keys.read(self.state)
        s["also"] = [{"url": "https://e1.connect.example.test", "shard": "e1", "s": "e1.connect.example.test", "place": "EU"}]
        self.keys.write(self.state, s)
        self.failing([(0, "unsent")] * 5)
        for at in range(10, 1000, 100):
            self.back()
            self.flushed(at, at + 100)
        self.assertEqual(self.p.queue, [])
        self.p.connect_sender = lambda st, meta, hub, kind, alert: self.sent.append(meta) or (0, "unsent")
        self.snap = snap("r1", "r2")
        self.step(T0 + 1000)
        self.flushed(1001, 1050)
        n = len(self.sent)
        s["use"] = "e1"
        self.keys.write(self.state, s)
        self.p.flush(T0 + 1050)
        self.assertEqual(len(self.sent), n + 1)

    def test_returns_in_a_row_do_not_put_the_next_try_off(self):
        self.failing([(0, "unsent")])
        for _ in range(8):
            self.back()
            self.p.flush(T0 + 4)
        self.assertEqual(self.p.flush(T0 + 6), 1)        # as it was due: 3 s after the first

    def test_a_push_that_may_have_gone_is_asked_four_times_and_then_twice_an_hour_or_when_the_server_is_back(self):
        """a frozen server takes what it was sent once it thaws: a banner every five minutes of the outage"""
        self.failing([(0, "no answer")] * 6)
        self.assertEqual(self.flushed(4, 2100, 3), 4)
        self.assertEqual(self.flushed(2100, 2400, 3), 5)
        self.back()
        self.assertEqual(self.flushed(2400, 2500, 3), 6)
        self.back()
        self.assertEqual(self.p.flush(T0 + 2600), 1)

    def test_a_late_push_comes_at_the_hours_of_a_reminder(self):
        """asked in the evening, the server back in the night: the phone rings in the morning; the urgent at once"""
        morning = T0 + 9 * 3600
        self.p.awake = lambda at, reason: max(at, morning)
        self.failing([(0, "unsent")] * 4)
        self.assertEqual(len(self.sent), 1)              # new: at any hour, as every push
        self.flushed(4, 500)
        self.assertEqual(len(self.sent), 4)
        self.back()
        self.p.flush(T0 + 3 * 3600)
        self.assertEqual((len(self.sent), [j["at"] for j in self.p.queue]), (4, [morning]))
        self.p.queue[0]["alert"]["urgent"] = True
        self.p.queue[0]["at"] = T0
        self.assertEqual(self.p.flush(T0 + 3 * 3600 + 1), 1)

    def test_one_that_only_stood_behind_the_others_is_late_too(self):
        self.p.awake = lambda at, reason: T0 + 9 * 3600
        self.failing([(0, "unsent")] * 4)
        self.snap = snap("r1", "r2")
        self.step(T0 + 4)
        self.flushed(5, 400)
        self.assertEqual(len(self.sent), 4)
        self.back()
        self.p.flush(T0 + 3 * 3600)
        self.assertEqual((len(self.sent), len(self.p.queue)), (4, 2))

    def test_the_night_holds_the_push_the_server_s_return_lets_go(self):
        """not due yet by itself when the server speaks: it is let go in that very pass"""
        for left in ("unsent", "no answer"):
            self.sent.clear()
            self.p.queue.clear()
            self.p.data["sent"].clear()
            self.snap = snap()
            self.p.awake = lambda at, reason: T0 + 9 * 3600
            self.failing([(0, left)] * 9)
            n = self.flushed(4, 1000)
            self.back()
            self.p.flush(T0 + 1300)
            self.assertEqual((len(self.sent), [j["at"] for j in self.p.queue]), (n if left == "no answer" else 4, [T0 + 9 * 3600]))

    def test_what_waited_is_forgotten_with_the_pushes_turned_off_and_in_a_day(self):
        from modules.web import push, pushwait
        self.failing([(0, "unsent")] * 3)
        self.p.flush(T0 + 4)
        self.assertEqual(len(self.p.data["left"]), 1)
        alerts, tokens = {"q:maps:r1": {"id": "q:maps:r1", "v": 0}}, self.p.data["tokens"]
        self.assertEqual(len(pushwait.again(self.p.data["left"], alerts, tokens, T0 + 3600)), 1)
        self.assertEqual(pushwait.again(self.p.data["left"], alerts, tokens, T0 + 3 * 24 * 3600), [])
        meta = tokens.pop("fcm-token:x")                 # hub-connect off: no phone to send to
        self.step(T0 + 5)
        p = push.Push(self.state, lambda: self.snap, lambda: {}, lambda *a: (200, ""))
        p.connect_sender, p.data["tokens"]["fcm-token:x"] = self.p.connect_sender, meta
        self.sent.clear()
        p.tick(T0 + 60)
        p.flush(T0 + 60)
        self.assertEqual(self.sent, [])

    def test_a_page_started_anew_sends_what_waited(self):
        """a reason once announced is not announced again: what waits is on the disk"""
        from modules.web import push
        self.failing([(0, "no answer")] * 3)
        self.snap = snap("r1", "r2")
        self.step(T0 + 4)
        self.flushed(5, 40)
        ids = {m["push_id"] for m in self.sent}
        self.snap = snap("r1", "r2", "r3")               # r3 is asked while the page is away
        self.snap["alerts"][-1]["since"] = T0 + 1000
        p = push.Push(self.state, lambda: self.snap, lambda: {}, lambda *a: (200, ""))
        p.connect_sender = self.p.connect_sender
        self.sent.clear()
        p.tick(T0 + 1100)
        p.flush(T0 + 1100)
        self.assertEqual(len(self.sent), 3)
        self.assertTrue(ids & {m["push_id"] for m in self.sent}, "a try of the same push, not a second one")
        p.flush(T0 + 1101)
        self.assertEqual(p.data["left"], [])

    def test_iphones_and_androids_wait_apart(self):
        """a server with no key of Apple's"""
        self.p.register("ab" * 32, via="connect", platform="apns", device="d" * 26)
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.p.connect_sender = lambda st, meta, hub, kind, alert: self.sent.append(meta["platform"]) or (
            (0, "unsent") if meta["platform"] == "apns" else (200, ""))
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.flushed(4, 400)
        self.snap = snap("r1", "r2")
        self.step(T0 + 401)
        self.assertEqual(self.sent.count("fcm"), 2)
        self.assertEqual(self.sent.count("apns"), 4)

    def test_a_push_left_before_the_phone_was_paused_waits_the_pause_too(self):
        self.failing([(0, "unsent"), (429, "rate"), (429, "rate")])
        self.snap = snap("r1", "r2")
        self.step(T0 + 7)
        self.back()
        ended = threading.Thread(target=self.p.flush, args=(T0 + 30,), daemon=True)
        ended.start()
        ended.join(10)
        self.assertFalse(ended.is_alive(), "it goes round the queue for ever")
        self.assertEqual((len(self.sent), len(self.p.queue)), (2, 2))

    def test_the_tries_of_one_push_are_one_to_an_android(self):
        """the answer was lost, the push was not: the phone drops the second by its id. An iPhone would take the banner on
        its screen away for a dropped one (the same collapse id), so there each try is a push of its own"""
        self.failing([(0, "no answer")])
        self.p.flush(T0 + 6)
        ids = [m.get("push_id") for m in self.sent]
        self.assertRegex(ids[0], r"^[0-9a-f]{32}$")
        self.assertEqual(ids[0], ids[1])
        self.snap = snap("r1", "r2")
        self.step(T0 + 9)
        self.assertNotEqual(self.sent[-1]["push_id"], ids[0])
        from modules.connect import push
        self.assertEqual(push.plain({"v": 1, "hub": "x", "rev": 1, "closed": []}, now=T0, pid=ids[0])["id"], ids[0])

    def test_each_try_is_a_push_of_its_own_to_an_iphone(self):
        self.failing([(0, "no answer")], platform="apns")
        self.p.flush(T0 + 6)
        self.assertEqual([m.get("push_id") for m in self.sent], [None, None])

    @unittest.skipIf(hpke is None, "no cryptography library with HPKE")
    def test_what_the_server_did_not_send_and_what_is_apple_s_word(self):
        from modules.connect import link, push
        phone = x25519.X25519PrivateKey.generate().public_key()
        s = self.keys.read(self.state)
        s["devices"]["d" * 26]["push_key"] = b64e(phone.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw))
        self.keys.write(self.state, s)
        self.keys.ensure(self.state, "s1.example.test")

        class Dial:
            shard = "s1"

            def __init__(self, answer):
                self.answer = answer

            def post(self, *a):
                if isinstance(self.answer, Exception):
                    raise self.answer
                return self.answer
        for answer, want in ((link.NotSent("refused"), (0, "unsent")), (TimeoutError("timed out"), (0, "no answer")),
                             (http.client.RemoteDisconnected("closed"), (0, "no answer")), ((503, {}), (0, "unsent")),
                             ((504, {}), (0, "no answer")), ((502, {"code": "network"}), (0, "unsent")),
                             ((503, {"code": "fcm_off"}), (0, "unsent")),
                             ((502, {"code": "apns_error", "reason": "InvalidProviderToken"}), (0, "unsent")),
                             ((502, {"code": "fcm"}), (502, "fcm")), ((429, {"code": "rate"}), (429, "rate")),
                             ((410, {"code": "unregistered"}), (410, "unregistered")), ((200, {"ok": True}), (200, ""))):
            got = push.send(self.state, {"token": "t", "platform": "fcm", "device": "d" * 26}, {"v": 1, "key": "h1"}, "alert",
                            {"title": "t", "body": "b"}, dial=Dial(answer))
            self.assertEqual(got, want, answer)
        self.assertEqual(push.send(self.state, {"token": "t", "platform": "apns", "device": "d" * 26}, {"v": 1, "key": "h1"},
                                   "alert", {"title": "t", "body": "b"}, dial=Dial((502, {"code": "network"}))), (0, "no answer"))
        gone = socket.create_server(("127.0.0.1", 0))
        port = gone.getsockname()[1]
        gone.close()
        with self.assertRaises(link.NotSent):
            link._post(http.client.HTTPConnection("127.0.0.1", port, timeout=5), None, "/", b"")

    def test_with_a_key_both_paths(self):
        self.p.config = lambda: CFG
        self.p.register("ab" * 32)
        self.p.register("fcm-token:x", via="connect", platform="fcm", device="d" * 26)
        self.step(T0)
        self.snap = snap("r1")
        self.step(T0 + 3)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.apns), 1)


@unittest.skipIf(x25519 is None, "no cryptography library")
@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class Server(unittest.TestCase):
    def setUp(self):
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
        from modules.connect import link
        self.link = link
        S = server_module()
        self.srv = S.Server(domain=DOMAIN, shard="s1", limits={"pushes_route_hour": 3, "pushes_token_hour": 2})
        self.got = []
        self.answer = (200, None)
        self.srv.senders["fcm"] = lambda e: self.got.append(e) or self.answer
        self.loop = asyncio.new_event_loop()
        ready = threading.Event()

        def run():
            asyncio.set_event_loop(self.loop)
            self.loop.run_until_complete(self.srv.start("127.0.0.1", 0, 0, 0))
            ready.set()
            self.loop.run_forever()
        threading.Thread(target=run, daemon=True).start()
        ready.wait(5)
        self.addCleanup(lambda: self.loop.call_soon_threadsafe(self.loop.stop))
        self.key = Ed25519PrivateKey.generate()
        self.dial = link.DirectDial("127.0.0.1", self.srv.ports[0], self.srv.ports[2], "s1")

    def post(self, env, key=None):
        return self.dial.post(key or self.key, "/s1/v1/push", json.dumps(env).encode())

    def env(self, token="t1", **kw):
        return {"token": token, "platform": "fcm", "env": "production", "kind": "alert", "collapse": "c" * 16,
                "expires": int(time.time()) + 3600, "h": "A" * 100, **kw}

    def test_a_signed_push_goes_and_limits_hold(self):
        self.assertEqual(self.post(self.env()), (200, {"ok": True}))
        self.assertEqual(self.got[0]["h"], "A" * 100)
        self.assertEqual(self.post(self.env())[0], 200)
        self.assertEqual(self.post(self.env()), (429, {"code": "rate"}))          # the token's two an hour
        self.assertEqual(self.post(self.env("t2"))[0], 200)
        self.assertEqual(self.post(self.env("t3")), (429, {"code": "rate"}))      # the route's three an hour

    def test_unregistered_goes_back_to_the_hub(self):
        self.answer = (410, "unregistered")
        self.assertEqual(self.post(self.env()), (410, {"code": "unregistered"}))

    def test_apple_s_reason_goes_back_to_the_hub(self):
        self.srv.senders["apns"] = lambda e: (502, "apns_error", "DeviceTokenNotForTopic")
        self.assertEqual(self.post(self.env(platform="apns")),
                         (502, {"code": "apns_error", "reason": "DeviceTokenNotForTopic"}))

    def test_refusals(self):
        import http.client
        c = http.client.HTTPConnection("127.0.0.1", self.srv.ports[0], timeout=5)
        c.request("POST", "/s1/v1/push", json.dumps(self.env()), {"Content-Type": "application/json"})
        self.assertEqual(c.getresponse().status, 401)                             # unsigned
        c.close()
        self.assertEqual(self.post(self.env(h="not base64url!")), (400, {"code": "bad_request"}))
        self.assertEqual(self.post(self.env(h="A" * 2733)), (400, {"code": "bad_request"}))
        self.assertEqual(self.post(self.env(platform="apns")), (503, {"code": "apns_off"}))
        self.assertEqual(self.got, [])


@unittest.skipIf(x25519 is None, "no cryptography library")
class Fcm(unittest.TestCase):
    def setUp(self):
        import importlib.util
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        spec = importlib.util.spec_from_file_location("connect_fcm", os.path.join(here, "connect", "fcm.py"))
        self.F = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.F)
        k = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = k.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                              serialization.NoEncryption()).decode()
        self.account = {"project_id": "maps-app", "client_email": "push@maps-app.iam.example.test",
                        "private_key": pem, "token_uri": "https://oauth2.example.test/token"}
        self.calls = []
        self.fail = None

    def opener(self, req, timeout=None):
        self.calls.append((req.full_url, req.data))
        if req.full_url.endswith("/token"):
            body = json.dumps({"access_token": "ya29.x", "expires_in": 3600}).encode()
        elif self.fail:
            raise urllib.error.HTTPError(req.full_url, self.fail[0], "", {},
                                         __import__("io").BytesIO(self.fail[1].encode()))
        else:
            body = b'{"name": "projects/maps-app/messages/1"}'
        r = mock.MagicMock()
        r.__enter__.return_value.read.return_value = body
        return r

    def test_a_data_message_and_one_access_token(self):
        f = self.F.Fcm(self.account, opener=self.opener, clock=lambda: 1000.0)
        e = {"token": "t1", "kind": "alert", "collapse": "c1", "expires": 1600, "h": "SEALED"}
        self.assertEqual(f(e), (200, None))
        self.assertEqual(f(dict(e, kind="clear")), (200, None))
        urls = [u for u, _ in self.calls]
        self.assertEqual(urls.count("https://oauth2.example.test/token"), 1)
        msg = json.loads(self.calls[1][1])["message"]
        self.assertEqual(msg["data"], {"h": "SEALED", "kind": "alert", "v": "1"})
        self.assertEqual(msg["android"], {"priority": "HIGH", "collapse_key": "c1", "ttl": "600s"})
        self.assertNotIn("notification", msg)          # nothing readable to Google
        self.assertEqual(json.loads(self.calls[2][1])["message"]["android"]["ttl"], "0s")

    def test_an_unregistered_token(self):
        f = self.F.Fcm(self.account, opener=self.opener, clock=lambda: 1000.0)
        self.fail = (404, '{"error": {"status": "NOT_FOUND", "details": [{"errorCode": "UNREGISTERED"}]}}')
        self.assertEqual(f({"token": "t1", "kind": "alert", "h": "X", "expires": 0}), (410, "unregistered"))
        self.fail = (429, "{}")
        self.assertEqual(f({"token": "t1", "kind": "alert", "h": "X", "expires": 0}), (429, "rate"))


if __name__ == "__main__":
    unittest.main()
