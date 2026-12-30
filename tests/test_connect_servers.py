"""Two hub-connect servers of one hub (modules/connect/servers.py, watch.py, spec d4690251): the main server names its
neighbour, the hub stands on both at once, the owner chooses which one the phones and the pushes go through.

- what a hub takes from a server's list, and the order the phones get;
- the stand: two servers (connect/server.py) and one Link on 127.0.0.1 — a phone comes by either, a revocation closes it on
  both, a rollback of the list drops the neighbour, one server's end leaves the other's phones alone;
- the server in use does not answer: one offer, nothing by itself; "Switch" for a while and the way back;
- a push goes through the server in use and no other."""
import tests  # noqa: F401 — keeps the machine's settings out
import asyncio
import json
import os
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

from tests.test_connect_link import Page, Seen, TestLink, x509
from tests.test_connect_service import DOMAIN, NO_SERVER, SERVER_HERE, server_module

BASE = "https://connect.example.test"
E1 = {"url": "https://e1.connect.example.test", "shard": "e1", "s": "e1.connect.example.test", "place": "EU"}


def two(**more):
    return {"enabled": True, "server": BASE, "shard": "s1", "shard_host": "s1.connect.example.test", "place": "US",
            "also": [dict(E1)], "devices": {}, **more}


class Conf(unittest.TestCase):
    """connect.json in a folder of the test's own"""

    def setUp(self):
        from modules.connect import keys, servers, watch
        self.keys, self.servers, self.watch = keys, servers, watch
        self.tmp = tempfile.mkdtemp(prefix="connect-servers-")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(os.path.join(self.tmp, "conf"))
        os.makedirs(self.state)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(self.tmp, "conf", "hub.json")})
        env.start()
        self.addCleanup(env.stop)

    def put(self, **more):
        self.keys.write(self.state, two(**more))

    def read(self):
        return self.keys.read(self.state)


class TestList(Conf):
    def test_only_a_neighbour_under_the_main_servers_name(self):
        def got(*also):
            return [e["shard"] for e in self.servers.neighbours(list(also), BASE, "s1")]
        self.assertEqual(got(E1), ["e1"])
        self.assertEqual(got({**E1, "url": "https://e1.other.test"}), [])            # somebody else's domain
        self.assertEqual(got({**E1, "s": "e1.other.test"}), [])
        self.assertEqual(got({**E1, "s": "connect.example.test"}), [])               # not under it: the server itself
        self.assertEqual(got({**E1, "url": "http://e1.connect.example.test"}), [])
        self.assertEqual(got({**E1, "shard": "s1"}, {**E1, "shard": "E 1"}, "x", None), [])
        self.assertEqual(got(E1, {**E1, "place": "ZZ"}), ["e1"])                     # one shard once
        self.assertEqual(self.servers.neighbours("x", BASE, "s1"), [])
        self.assertIsNone(self.servers.neighbours([{**E1, "place": "Europe"}], BASE, "s1")[0]["place"])

    def test_the_order_for_the_phones(self):
        s1, e1 = "s1.connect.example.test", "e1.connect.example.test"
        self.assertEqual(self.servers.order(two()), [s1, e1])                        # the main one by default
        self.assertEqual(self.servers.order(two(use="e1")), [e1, s1])
        self.assertEqual(self.servers.order(two(use="e1", temp="s1")), [s1, e1])
        self.assertEqual(self.servers.order(two(use="gone")), [s1, e1])
        self.assertEqual(self.servers.order(two(also=[])), [])                       # one server: nothing to say
        self.assertEqual(self.servers.order({"devices": {}}), [])                    # never turned on

    def test_the_list_comes_and_goes_with_the_main_servers_word(self):
        self.put(also=[], place=None)
        self.servers.learned(self.state, {"t": "ready", "place": "US", "also": [E1]})
        self.assertEqual((self.read()["also"], self.read()["place"]), ([E1], "US"))
        self.assertEqual(self.servers.use(self.state, "eu")["shard"], "e1")
        with mock.patch.object(self.keys, "write", side_effect=AssertionError("nothing new: not written")):
            self.servers.learned(self.state, {"t": "ready", "place": "US", "also": [E1]})
        self.servers.learned(self.state, {"t": "ready"})                              # an operator's rollback, an older server
        s = self.read()
        self.assertEqual([k for k in ("also", "place", "use") if k in s], [])
        self.assertEqual(self.servers.current(s)["shard"], "s1")

    def test_the_choice_by_the_place_or_the_shard(self):
        self.put(temp="s1", down={"shard": "e1", "to": "s1"}, use="e1")
        self.assertIsNone(self.servers.use(self.state, "asia"))
        self.assertEqual(self.servers.use(self.state, "US")["shard"], "s1")
        s = self.read()
        self.assertEqual((s["use"], "temp" in s, "down" in s), ("s1", False, False))
        self.assertEqual(self.servers.use(self.state, "e1")["shard"], "e1")

    def test_cli_use_and_a_server_changed_under_paired_phones(self):
        from modules.connect import cli
        self.put(devices={"b" * 26: {"name": "Pixel"}})
        self.assertEqual(cli.set_use(self.state, "eu")[0], 0)
        self.assertEqual(cli.set_use(self.state, "asia")[0], 1)
        code, text = cli.set_server(self.state, "https://other.example.test")
        self.assertEqual(code, 1)
        self.assertIn("Pixel", text)
        self.assertEqual(self.read()["server"], BASE)
        self.assertEqual(cli.set_server(self.state, BASE)[0], 0)                      # the same one: nothing is lost
        self.assertEqual(self.read()["use"], "e1")
        with mock.patch("builtins.print"):
            self.assertEqual(cli.main(["server", "https://other.example.test", "--pair-again"], self.state), 0)
        s = self.read()
        self.assertEqual(s["server"], "https://other.example.test")
        self.assertEqual([k for k in ("shard", "shard_host", "also", "use", "place") if k in s], [])

    @unittest.skipIf(x509 is None, "no cryptography library")
    def test_cli_commands_take_their_words(self):
        from modules.connect import cli
        with mock.patch("builtins.print") as said:
            for argv in (["on", "x"], ["use"], ["revoke"], ["direct", "maybe"], ["nope"], ["status", "--pair-again"]):
                self.assertEqual(cli.main(argv, self.state), 2, argv)
            self.put()
            self.assertEqual(cli.main([], self.state), 0)
        self.assertIn("e1", said.call_args[0][0])


    def test_a_list_that_cannot_be_kept_is_no_reason_to_drop_the_phones(self):
        from modules.connect import link
        self.put(use="e1")
        held = link.Held(types.SimpleNamespace(state_dir=self.state), None, None)
        ready = json.dumps({"t": "ready"}).encode()
        said = mock.patch("sys.stderr")
        said.start()
        self.addCleanup(said.stop)
        with mock.patch.object(self.keys, "write", side_effect=OSError("no space")):
            self.assertIsNone(held.heard(None, 1, ready))
        with mock.patch.object(self.keys, "read", side_effect=OSError("too many open files")):
            self.assertIsNone(held.heard(None, 1, ready))
        self.assertEqual(self.read()["use"], "e1")                                   # the choice is where it was
        held.save()                                                                  # the next ping: it goes now
        self.assertEqual((self.read().get("also"), held.unsaved), (None, None))

    def test_no_server_has_a_name_too(self):
        self.assertEqual(self.servers.place_name(None), "none")
        self.assertEqual(self.watch.answer(self.state, True), (None, False))


class TestWatch(Conf):
    def setUp(self):
        super().setUp()
        self.now = 1000.0
        self.said = []
        self.link = types.SimpleNamespace(state_dir=self.state, stop=threading.Event(), state={})
        self.w = self.watch.Watch(self.link, clock=lambda: self.now, put=lambda k, d: self.said.append((k, d)))
        self.on(s1=True, e1=True)
        self.addCleanup(self.watch._lost.pop, self.state, None)

    def on(self, s1, e1):
        self.link.state = {"online": s1, "servers": {"e1": {"online": e1}}}

    def after(self, seconds):
        """the watch looks every five seconds, as it does"""
        until = self.now + seconds
        while self.now < until:
            self.now += 5
            self.w.look()

    def kinds(self):
        return [(k, d["id"]) for k, d in self.said]

    def test_one_offer_after_three_minutes_and_nothing_by_itself(self):
        self.put(use="e1")
        self.w.look()
        self.on(s1=True, e1=False)
        self.after(170)
        self.assertEqual(self.said, [])                      # a restart of the machine is shorter
        self.after(30)
        self.assertEqual(self.kinds(), [("owner.notify", "connect-down")])
        self.assertEqual(self.said[0][1]["connect"], {"kind": "down", "shard": "e1", "to": "s1"})
        self.assertIs(self.said[0][1]["push"], False)
        self.after(3600)
        self.assertEqual(len(self.said), 1)                  # one failure — one offer
        self.assertEqual(self.servers.current(self.read())["shard"], "e1")     # nobody pressed: nothing moved

    def test_no_offer_from_a_hub_without_a_network(self):
        self.put(use="e1")
        self.w.look()
        self.on(s1=False, e1=False)
        self.after(3600)
        self.assertEqual(self.said, [])
        self.on(s1=True, e1=False)                           # the network is back; the other server comes a little later
        self.after(30)
        self.assertEqual(self.said, [])
        self.after(170)                                      # it does not come
        self.assertEqual(self.kinds(), [("owner.notify", "connect-down")])

    def test_switched_for_a_while_and_back(self):
        self.put(use="e1")
        self.w.look()
        self.on(s1=True, e1=False)
        self.after(200)
        now, taken = self.watch.answer(self.state, True, now=self.now)
        self.assertEqual((now["shard"], taken), ("s1", True))
        self.assertEqual(self.servers.chosen(self.read())["shard"], "e1")      # the choice is kept
        self.assertEqual(self.watch.answer(self.state, True)[1], False)        # a second press: nothing is open
        self.after(60)
        self.on(s1=True, e1=True)
        self.after(590)
        self.assertEqual(self.servers.current(self.read())["shard"], "s1")
        self.on(s1=True, e1=False)                           # it held for less than ten minutes: the count starts again
        self.after(10)
        self.on(s1=True, e1=True)
        self.after(500)
        self.assertEqual(self.servers.current(self.read())["shard"], "s1")
        self.after(150)
        self.assertEqual(self.servers.current(self.read())["shard"], "e1")
        self.assertEqual(self.kinds(), [("owner.notify", "connect-down"), ("owner.notify_resolved", "connect-down"),
                                        ("owner.notify", "connect-down-back")])

    def test_not_now_lasts_until_the_server_is_back(self):
        self.put(use="e1")
        self.w.look()
        self.on(s1=True, e1=False)
        self.after(200)
        self.assertEqual(self.watch.answer(self.state, False)[1], True)
        self.assertIsNone(self.watch.offer(self.read()))
        self.after(3600)
        self.assertEqual(len(self.said), 1)
        self.on(s1=True, e1=True)
        self.after(10)
        self.assertNotIn("down", self.read())
        self.on(s1=True, e1=False)
        self.after(200)
        self.assertEqual(self.kinds()[-1], ("owner.notify", "connect-down"))   # another failure — another offer

    def test_two_pushes_in_a_row_that_did_not_go(self):
        self.put()                                            # the US by default: the same the other way round
        self.w.look()
        self.watch.pushed(self.state, "s1", False)
        self.after(10)
        self.assertEqual(self.said, [])
        self.watch.pushed(self.state, "s1", False)
        self.after(5)
        self.assertEqual(self.said[0][1]["connect"], {"kind": "down", "shard": "s1", "to": "e1"})
        self.watch.pushed(self.state, "s1", True)             # one went: the offer is over by itself
        self.after(5)
        self.assertEqual(self.kinds()[-1], ("owner.notify_resolved", "connect-down"))
        self.assertEqual(self.watch.answer(self.state, True)[1], False)

    def test_switched_for_the_pushes_it_does_not_bounce_back(self):
        """the control connection never broke: the ten minutes count from the switch"""
        self.put()
        self.after(3600)
        for _ in range(2):
            self.watch.pushed(self.state, "s1", False)
        self.after(5)
        self.watch.answer(self.state, True, now=self.now)
        self.after(590)
        self.assertEqual(self.servers.current(self.read())["shard"], "e1")
        self.after(20)
        self.assertEqual(self.servers.current(self.read())["shard"], "s1")
        self.assertNotIn("temp_at", self.read())

    def test_a_connection_that_blinks_does_not_forget_the_failed_pushes(self):
        self.put()
        self.w.look()
        for _ in range(2):
            self.watch.pushed(self.state, "s1", False)
        self.after(5)
        self.watch.answer(self.state, False)
        for up in (False, True, False, True):
            self.on(s1=up, e1=True)
            self.after(5)
        self.assertEqual(len(self.said), 1)                  # declined once — not offered again for a blink

    def test_pushes_that_failed_with_the_hubs_own_network_are_forgotten(self):
        self.put()
        self.w.look()
        self.on(s1=False, e1=False)
        self.watch.pushed(self.state, "s1", False)
        self.watch.pushed(self.state, "s1", False)
        self.after(10)
        self.on(s1=True, e1=True)
        self.after(600)
        self.assertEqual(self.said, [])

    def test_one_question_to_two_phones_is_one_failure(self):
        self.put(use="e1")
        self.w.look()
        for platform in ("fcm", "apns"):
            self.watch.pushed(self.state, "e1", False, platform)
        self.after(5)
        self.assertEqual(self.said, [])
        self.watch.pushed(self.state, "e1", False, "fcm")
        self.after(5)
        self.assertEqual(self.kinds(), [("owner.notify", "connect-down")])

    def test_the_server_back_on_line_ends_the_offer(self):
        """pushes had no answer; the server is there again — said at its word, not at the next push, which may be hours away"""
        self.put(use="e1")
        self.w.look()
        for _ in range(2):
            self.watch.pushed(self.state, "e1", False)
        self.after(5)
        self.assertEqual(self.kinds(), [("owner.notify", "connect-down")])
        with mock.patch.object(self.watch, "SETTLED", 0):
            self.watch.answered(self.state, "s1")             # the other server's word says nothing of this one
            self.after(5)
            self.assertEqual(len(self.said), 1)
            self.watch.answered(self.state, "e1")
            self.after(5)
        self.assertEqual(self.kinds()[-1], ("owner.notify_resolved", "connect-down"))
        self.servers.use(self.state, "e1")                    # chosen again: it answers, there is nothing to offer
        self.after(3600)
        self.assertEqual(len(self.said), 2)

    def test_chosen_again_right_as_it_came_back_it_is_not_offered(self):
        self.put(use="e1")
        self.w.look()
        for _ in range(2):
            self.watch.pushed(self.state, "e1", False)
        self.after(5)
        self.watch.answered(self.state, "e1")
        self.servers.use(self.state, "e1")
        self.after(30)
        self.assertEqual(self.kinds(), [("owner.notify", "connect-down")])

    def test_declined_it_is_not_offered_again_while_pushes_fail_and_the_connection_blinks(self):
        """its entrance takes the control connection and not the pushes"""
        self.put(use="e1")
        self.w.look()
        for _ in range(2):
            self.watch.pushed(self.state, "e1", False)
        self.after(5)
        self.watch.answer(self.state, False)
        for _ in range(5):
            self.on(s1=True, e1=False)
            self.after(5)
            self.on(s1=True, e1=True)
            self.watch.answered(self.state, "e1")
            self.after(20)
            with mock.patch.object(self.watch, "SETTLED", 0):   # the waiting one is not tried yet
                self.after(20)
            self.watch.pushed(self.state, "e1", False)
            self.after(300)
        self.assertEqual(len(self.said), 1)

    def test_a_server_that_answers_and_cannot_send_is_still_said(self):
        """its own word that it has no way to Apple or Google (or no key): a control connection does not make it better"""
        self.put(use="e1")
        self.w.look()
        for _ in range(2):
            self.watch.pushed(self.state, "e1", False)
            self.watch.refused(self.state, "e1")
        with mock.patch.object(self.watch, "SETTLED", 0):
            self.watch.answered(self.state, "e1")
            self.after(5)
        self.assertEqual(self.kinds(), [("owner.notify", "connect-down")])
        self.watch.pushed(self.state, "e1", True)
        self.after(5)
        self.assertEqual(self.kinds()[-1], ("owner.notify_resolved", "connect-down"))

    def test_a_choice_by_hand_ends_the_offer(self):
        self.put(use="e1")
        self.w.look()
        self.on(s1=True, e1=False)
        self.after(200)
        self.servers.use(self.state, "s1")
        self.assertIsNone(self.watch.offer(self.read()))
        self.after(5)
        self.assertEqual(self.servers.current(self.read())["shard"], "s1")

    def test_one_server_has_nothing_to_offer(self):
        self.put(also=[])
        self.on(s1=False, e1=False)
        self.after(1000)
        self.assertEqual(self.said, [])

    def test_the_mailbox_takes_the_notices(self):
        """A hub whose mailbox check refuses (admit.mode auto, after five clean days) dropped each of them."""
        from core import admit, reducer, spool
        from modules.connect.link import Link
        link = mock.Mock(state_dir=self.state)
        self.watch.Watch(link)._put("owner.notify", {"id": "connect-down", "text": "x"})
        link = Link(self.state, "page", None)
        link.paired("d" * 26)
        got = [item for _, item in spool.take(os.path.join(self.state, "spool"))]
        self.assertEqual([x["type"] for x in got], ["owner.notify"] * 2)
        for x in got:
            self.assertIsNone(admit.check(reducer.empty(), x["type"], x.get("entity"), x["data"], x["src"]))

    def test_the_notice_carries_its_mark_only_from_the_page(self):
        from core import owner
        data = {**self.watch.FROM, "connect": {"kind": "down", "shard": "e1", "to": "s1"}}
        self.assertEqual(owner.notice_marks(data), {"urgent": False, "connect": {"kind": "down"}})
        self.assertEqual(owner.notice_marks({**data, "channel": "core"}), owner.notice_marks(data))   # a page of before the update
        self.assertEqual(owner.notice_marks({**data, "channel": "plugin", "urgent": True}), {"urgent": True})


class TestPushWay(Conf):
    def sent(self, **more):
        from modules.connect import link, push
        self.put(**more)
        calls = []

        class Dial:
            def __init__(self, url, shard):
                self.url, self.shard = url, shard

            def post(self, key, path, body):
                calls.append((self.url, path))
                if "e1" in self.url:
                    raise OSError("no route")
                return more.get("answer") or (200, {})
        with mock.patch.object(link, "Dial", Dial), mock.patch.object(self.keys, "identity", lambda s: (None, b"")):
            try:
                push.post(self.state, {})
            except OSError:
                pass
        return calls

    def test_through_the_server_in_use_and_no_other(self):
        self.addCleanup(self.watch._lost.pop, self.state, None)
        self.assertEqual(self.sent(), [(BASE, "/s1/v1/push")])
        self.assertEqual(self.watch.lost(self.state, "s1"), 0)
        self.assertEqual(self.sent(use="e1"), [(E1["url"], "/e1/v1/push")])          # it failed: no second way by itself
        self.assertEqual(self.sent(use="e1"), [(E1["url"], "/e1/v1/push")])
        self.assertEqual(self.watch.lost(self.state, "e1"), 2)
        self.assertEqual(self.sent(use="e1", temp="s1"), [(BASE, "/s1/v1/push")])
        for answer, lost in (((502, {"code": "apns_error"}), 0), ((503, {}), 1), ((503, {"code": "fcm_off"}), 2),
                             ((502, {"code": "network"}), 3), ((502, {"code": "apns_error", "reason": "InvalidProviderToken"}), 4),
                             ((410, {"code": "unregistered"}), 0)):      # Apple's word is not the server's silence
            self.sent(answer=answer)
            self.assertEqual(self.watch.lost(self.state, "s1"), lost, answer)


@unittest.skipIf(x509 is None, "no cryptography library")
@unittest.skipUnless(SERVER_HERE, NO_SERVER)
class TestTwoServers(TestLink):
    """The stand of test_connect_link with a second server: the main one (s1) names it, the hub comes to it by itself"""

    def setUp(self):
        S = server_module()
        self.other = S.Server(domain=DOMAIN, shard="e1")
        self.loop2, ready = asyncio.new_event_loop(), threading.Event()

        def run():
            asyncio.set_event_loop(self.loop2)
            self.loop2.run_until_complete(self.other.start("127.0.0.1", 0, 0, 0))
            ready.set()
            self.loop2.run_forever()
        threading.Thread(target=run, daemon=True).start()
        ready.wait(5)
        self.addCleanup(lambda: self.loop2.call_soon_threadsafe(self.loop2.stop))
        from modules.connect import link
        near = {"place": "US", "also": [{"url": "https://e1.hub-connect.test", "shard": "e1", "s": f"e1.{DOMAIN}", "place": "EU"}]}
        real = S.Server
        to = mock.patch.object(link.Link, "dial_to", lambda lk, e: link.DirectDial("127.0.0.1", self.other.ports[0],
                                                                                   self.other.ports[2], e["shard"]))
        to.start()
        self.addCleanup(to.stop)
        if "without_a_word" in self._testMethodName:
            quick = mock.patch.object(link, "PING", 0.5)      # before the first wait for a frame begins
            quick.start()
            self.addCleanup(quick.stop)
        with mock.patch.object(S, "Server", lambda **kw: real(near=near, **kw)), \
                mock.patch("tests.test_connect_link.server_module", lambda: S):
            super().setUp()
        from modules.connect import servers
        servers.Neighbours(self.lk).start()
        self.until(lambda: self.lk.state.get("servers", {}).get("e1", {}).get("online"), "the neighbour is not on line")

    def until(self, cond, why, timeout=10):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return
            time.sleep(0.05)
        self.fail(f"{why}: {self.lk.state}")

    def by(self, shard, cert):
        """a phone's connection through that server"""
        if shard == "s1":
            return self.tls(cert)
        with mock.patch.object(self, "srv", self.other), mock.patch.object(self, "route", self.route):
            import socket
            import ssl
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.minimum_version, ctx.check_hostname, ctx.verify_mode = ssl.TLSVersion.TLSv1_3, False, ssl.CERT_NONE
            ctx.load_cert_chain(cert, self.kp)
            raw = socket.create_connection(("127.0.0.1", self.other.ports[1]), timeout=10)
            return ctx.wrap_socket(raw, server_hostname=f"{self.route}.e1.{DOMAIN}")

    def test_a_phone_comes_by_either_and_a_revocation_closes_both(self):
        ans, cert = self.paired()                                  # paired by the main server, as every phone
        for shard in ("e1", "s1"):
            status, got = self.request(self.by(shard, cert), "GET", "/x")
            self.assertEqual((status, got["peer"]), (200, "connect:" + ans["device"]))
            self.assertEqual(self.lk.where[ans["device"]], shard)
        held = [self.by(s, cert) for s in ("e1", "s1")]
        for t in held:
            t.sendall(f"GET /slow HTTP/1.1\r\nHost: {self.route}\r\n\r\n".encode())
            self.assertTrue(t.recv(10))
        self.keys.revoke(self.state, ans["device"])
        for t in held:
            t.settimeout(5)
            with self.assertRaises((OSError, ConnectionError, StopIteration)):
                while True:
                    if not t.recv(65536):
                        raise StopIteration

    def left_by(self, shard):
        """two pushes the server gave no answer to -> is the hub still counting them against it"""
        from modules.connect import watch
        self.addCleanup(watch._lost.pop, self.state, None)
        for _ in range(2):
            watch.pushed(self.state, shard, False)
        return lambda: watch.spoke(self.state, shard) is None

    def test_a_server_come_back_is_said_to_the_watch(self):
        for shard, srv, loop in (("e1", self.other, self.loop2), ("s1", self.srv, self.loop)):
            counted = self.left_by(shard)
            self.assertTrue(counted(), "the connection stands as it stood: nothing new is known")
            loop.call_soon_threadsafe(lambda s=srv: [c.bye("test") for r in s.routes.values() for c in list(r.controls.values())])
            self.until(lambda: not counted(), f"{shard} came back, and its pushes are held against it")

    def test_a_server_that_was_silent_without_a_word_and_speaks_again(self):
        """frozen for a while, its connections whole: it answers late, and no new connection says so"""
        from modules.connect import link
        pongs, heard = [], link.Held.heard
        with mock.patch.object(link, "LATE", 0.2), \
                mock.patch.object(link.Held, "heard", lambda h, d, op, data: pongs.append(d.shard) or heard(h, d, op, data)):
            counted = self.left_by("e1")
            self.until(lambda: pongs.count("e1") >= 2, "no answers to its pings")
            self.assertTrue(counted(), "answers to pings in time are not a return")
            before = self.lk.state["servers"]["e1"]["since"]
            self.loop2.call_soon_threadsafe(time.sleep, 1.0)   # (a ping every 0.5 s: one waits for half a second at least)
            self.until(lambda: not counted(), "it spoke, and its pushes are held against it")
            self.assertEqual(self.lk.state["servers"]["e1"], {"online": True, "error": None, "since": before})

    def test_the_list_gone_drops_the_neighbour_and_keeps_the_main_one(self):
        from modules.connect import servers
        servers.learned(self.state, {"t": "ready"})
        self.until(lambda: "e1" not in self.lk.state.get("servers", {}), "the neighbour stays")
        self.until(lambda: not self.other.stats()["controls"], "its connection stays")
        self.assertTrue(self.lk.state["online"])

    def test_the_end_of_one_server_leaves_the_other(self):
        _, cert = self.paired()
        self.loop.call_soon_threadsafe(lambda: [c.bye("test") for r in self.srv.routes.values() for c in list(r.controls.values())])
        self.until(lambda: not self.lk.state["online"], "the main connection stands")
        self.assertEqual(self.request(self.by("e1", cert), "GET", "/x")[0], 200)

    def test_a_server_gone_without_a_word_is_noticed(self):
        self.loop2.call_soon_threadsafe(time.sleep, 5)          # it answers nothing, its sockets stay open
        self.until(lambda: not self.lk.state["servers"]["e1"]["online"], "taken for alive", 5)
        self.assertEqual(self.lk.state["servers"]["e1"]["error"], "silent")
        self.until(lambda: self.lk.state["servers"]["e1"]["online"], "it does not come back", 20)


# the cases of the one-server stand run in test_connect_link already
for _name in [n for n in dir(TestLink) if n.startswith("test_")]:
    if _name not in TestTwoServers.__dict__:
        setattr(TestTwoServers, _name, None)
del _name, TestLink

if __name__ == "__main__":
    unittest.main()
