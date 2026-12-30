"""Settings → General → Devices: the list of servers under the owner's finger. The section asks the hub for its state again on
its own; an answer that comes while the list is open, or after a newer choice, must not redraw what the owner is choosing."""
import tests  # noqa: F401 — keep the machine's settings out
import re
import unittest

from tests import test_phone_exits_e2e as P

# the hub's answers: two servers, the state as it was when it was asked for; `held` — answers kept back until let go
FAKE = """{ window.srv = { use: 's1', keep: false, held: [], asked: 0 };
  const f = window.fetch, state = () => ({ available: true, enabled: true, page: { online: true }, lib: !srv.nolib, direct: { on: false }, devices: [{ id: 'd1', name: 'Phone' }], use: srv.use, now: srv.use,
    servers: [{ shard: 's1', name: 'US' }, { shard: 'e1', name: 'Europe' }] });
  const say = (x) => { const r = () => new Response(JSON.stringify(x)); return srv.keep ? new Promise((ok) => srv.held.push(() => ok(r()))) : Promise.resolve(r()); };
  window.fetch = (u, o, ...a) => { u = String(u);
    if (u.endsWith('/api/connect')) { srv.asked++; return say(state()); }
    if (u.endsWith('/api/connect/use')) {   // drop: the choice does not reach the hub, or ('answer') only its answer is lost
      if (srv.drop !== true) srv.use = JSON.parse(o.body).server;
      return srv.drop ? Promise.reject(new TypeError('gone')) : say({ status: state() }); }
    if (u.endsWith('/api/connect/direct')) return say({ status: state() });
    if (u.endsWith('/api/connect/pair')) return say({ link: 'https://pair.example.test/#c', left: srv.left || 100, status: state() });
    if (u.endsWith('/api/connect/install')) return new Promise((ok) => { srv.installed = () => ok(new Response(JSON.stringify({ status: { ...state(), lib: true } }))); });
    return f(u, o, ...a); }; }"""
LIST = "document.querySelector('.phone-server select')"
# the page's own look at the state, as a snapshot more than ten seconds later makes it (an "eval" does not wait for a promise)
LOOK = ({"eval": "window.looked = false, (async () => { const now = Date.now; Date.now = () => now() + 11000 * (srv.asked + 1);"
                 " const m = performance.getEntriesByType('resource').find((e) => e.name.endsWith('/js/phone.js')).name;"
                 " const phone = await import(m); phone.refreshPhone(); Date.now = now; window.looked = true; })(), 0"},
        {"until": "window.looked", "ms": 3000})
KEEP = {"eval": "srv.keep = true, 0"}
CHOOSE = {"eval": f"(() => {{ const p = {LIST}; p.value = 'e1'; p.dispatchEvent(new Event('change', {{ bubbles: true }})); return 0; }})()"}


def let_go(n):
    """the n-th answer kept back arrives, and what it leads to is drawn"""
    return {"eval": f"srv.held[{n}](), 0"}, {"sleep": 150}


class ServerPick(P.PhoneExits):
    def pick(self, *steps):
        """The values of the "eval" steps that tell something (not 0), in their order."""
        got = self.page_until(*self.phone(), self.go("#/settings/general", init=FAKE), {"until": f"!!{LIST}", "ms": 9000}, *steps, {"errors": 100})
        self.assertEqual(got[-1]["errors"], [], got)
        return [g["eval"] for g in got if g.get("eval", 0) != 0]

    def test_the_list_open_under_the_finger_is_not_redrawn(self):
        got = self.pick(KEEP, *LOOK, {"eval": f"window.mine = {LIST}, mine.focus(), [srv.held.length, document.activeElement === mine]"}, *let_go(0),
                        {"eval": f"[mine.isConnected, mine === {LIST}]"}, {"eval": "srv.keep = false, 0"}, CHOOSE,
                        {"until": f"{LIST}.value === 'e1' && !{LIST}.disabled", "ms": 4000}, {"eval": "srv.use"})
        self.assertEqual(got[0], [1, True], "the state was not asked for again, or the list has no focus")
        self.assertEqual(got[1], [True, True], "the list was taken away while it was open")
        self.assertEqual(got[2], "e1")

    def test_an_answer_from_before_the_choice_does_not_bring_the_old_server_back(self):
        got = self.pick(KEEP, *LOOK, CHOOSE, {"eval": "[srv.held.length]"}, *let_go(1), {"eval": f"[{LIST}.value]"}, *let_go(0),
                        {"eval": f"[{LIST}.value, {LIST}.disabled]"})
        self.assertEqual(got[:2], [[2], ["e1"]])
        self.assertEqual(got[2], ["e1", False], "the state asked for before the choice was drawn over it")

    def test_nothing_is_drawn_over_a_choice_on_its_way(self):
        got = self.pick(KEEP, CHOOSE, *LOOK, {"eval": f"[{LIST}.value, {LIST}.disabled, srv.held.length]"}, *let_go(0),
                        {"eval": f"[{LIST}.value, {LIST}.disabled]"})
        self.assertEqual(got[0], ["e1", True, 1], "the state was asked for, or drawn, under the choice")
        self.assertEqual(got[1], ["e1", False])

    def test_the_answer_to_another_press_does_not_take_the_list_away(self):
        press = {"eval": "document.querySelector('.phone-direct input').click(), 0"}
        with self.subTest("the list is open when it comes"):
            got = self.pick(KEEP, press, {"eval": f"window.mine = {LIST}, mine.focus(), 0"}, *let_go(0), {"eval": "[mine.isConnected]"})
            self.assertEqual(got, [[True]])
        with self.subTest("a server is chosen when it comes"):
            got = self.pick(KEEP, press, CHOOSE, *let_go(0), {"eval": f"[{LIST}.value, {LIST}.disabled]"}, *let_go(1), {"eval": f"[{LIST}.value, {LIST}.disabled]"})
            self.assertEqual(got, [["e1", True], ["e1", False]])

    def test_a_code_that_comes_or_ends_does_not_take_the_list_away(self):
        got = self.pick(KEEP, {"eval": "srv.left = 1.5, document.querySelector('.phone-state .btn').click(), 0"}, {"eval": f"window.mine = {LIST}, mine.focus(), 0"},
                        *let_go(0), {"eval": "[mine.isConnected]"}, {"eval": "mine.blur(), 0"}, *LOOK, {"eval": "srv.held.at(-1)(), 0"},
                        {"until": "!!document.querySelector('.phone-qr')", "ms": 3000}, {"eval": f"window.mine = {LIST}, mine.focus(), 0"},
                        {"until": "!document.querySelector('.phone-qr')", "ms": 5000}, {"eval": "[mine.isConnected]"})
        self.assertEqual(got, [[True], [True]])

    def test_an_install_that_ends_leaves_the_refusal_of_a_newer_choice(self):
        got = self.pick({"eval": "srv.nolib = true, 0"}, *LOOK, {"until": "!!document.querySelector('.phone .sp-alert .btn')", "ms": 3000},
                        {"eval": "document.querySelector('.phone .sp-alert .btn').click(), document.activeElement.blur(), srv.drop = true, 0"}, CHOOSE,
                        {"until": "!!document.querySelector('.phone-server .warn')", "ms": 4000}, {"eval": "srv.nolib = false, srv.installed(), 0"}, {"sleep": 150},
                        *LOOK, {"until": "!document.querySelector('.phone .sp-alert')", "ms": 3000}, {"eval": "[!!document.querySelector('.phone-server .warn')]"})
        self.assertEqual(got, [[True]])

    def test_an_install_does_not_stop_the_looks(self):
        got = self.pick({"eval": "srv.nolib = true, 0"}, *LOOK, {"until": "!!document.querySelector('.phone .sp-alert .btn')", "ms": 3000},
                        {"eval": "document.querySelector('.phone .sp-alert .btn').click(), document.activeElement.blur(), 0"}, {"eval": "[srv.asked]"}, *LOOK, {"eval": "[srv.asked]"})
        self.assertEqual(got[1][0], got[0][0] + 1)

    def test_a_choice_whose_answer_was_lost_is_no_refusal_once_seen(self):
        got = self.pick({"eval": "srv.drop = 'answer', 0"}, CHOOSE, {"until": "!!document.querySelector('.phone-server .warn')", "ms": 4000}, *LOOK,
                        {"until": f"{LIST}.value === 'e1'", "ms": 3000}, {"eval": "[!!document.querySelector('.phone-server .warn')]"})
        self.assertEqual(got, [[False]])

    def test_a_choice_the_hub_did_not_get_is_said_beside_the_list(self):
        got = self.pick({"eval": "srv.drop = true, 0"}, CHOOSE, {"until": "!!document.querySelector('.phone-server .warn')", "ms": 4000},
                        {"eval": f"[{LIST}.value, {LIST}.disabled, document.querySelector('.phone-server .warn')?.textContent.length > 0,"
                                 " document.querySelector('.phone-server .warn')?.getAttribute('role')]"},
                        {"eval": "window.warn = document.querySelector('.phone-server .warn'), 0"},
                        *LOOK, {"sleep": 150}, {"eval": "[warn.isConnected && warn === document.querySelector('.phone-server .warn')]"})
        self.assertEqual([x for x in got if x], [["s1", False, True, "alert"], [True]])   # read out once: a look that brings nothing new leaves the very node


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(ServerPick(n) for n in ServerPick.__dict__ if re.match("test", n))


if __name__ == "__main__":
    unittest.main()
