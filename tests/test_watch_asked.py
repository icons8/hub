"""A "waits for you" mark does not ask the owner a second time for what a to-do item or a card already asks (a live case:
the item "Restart the file service" and, a line below, the mark of the session that had only checked that item)."""
import tests  # noqa: F401 - ignore the machine's settings
import json
import os
import tempfile
import unittest

from core import modrun, reducer, spool
from modules.watch import watch
from tests.test_watch import OWNER, Fake, base, journal

try:
    from core import asked
    from modules.watch import covered
except ImportError:   # a watchdog without the comparison: the marks below fail on what they check, not on the import
    asked = covered = None

ITEM = {"id": "t:8", "kind": "action", "session": "hub", "since": 112, "title": "Restart the file service on the server",
        "need": "Why: the machine stops swapping. Open Terminal, paste the command, type your password."}
CHECKED = ("The item about restarting the file service on the server is complete: why, the ready command, why your password "
           "is needed and what happens after.")


class Watched(unittest.TestCase):
    cfg = {}

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="watch-asked-")
        self.seq = 5
        journal(self.state, base())
        self.w = watch.Watcher(self.state, self.cfg, ask=Fake(), needs=None, urgent=None, recap=lambda text: "")
        self.step(115)
        self.seen, self.compared, self.careful, self.doubt = [], [], [], False

    def step(self, now):
        self.w.step(now)
        return [ev for path, ev in spool.take(os.path.join(self.state, "spool")) if not os.unlink(path)]

    def put(self, ts, type, entity, **data):
        self.seq += 1
        journal(self.state, [(self.seq, ts, type, entity, data)])

    def run_file(self):
        return os.path.join(modrun.run_dir(self.state), "tasks.run.json")

    def items(self, ts, *rows, key="todo"):
        """The list a module publishes."""
        if not self.w.state.get("modules"):
            self.put(ts, "module.ready", "tasks", module="tasks", version="1", points=[], launch="l", channel="core")
            os.makedirs(modrun.run_dir(self.state), exist_ok=True)
            modrun._write(self.run_file(), {"pid": 1, "port": 1, "secret": "s", "launch": "l", "started": 1})
        self.put(ts, "mod.tasks.set", None, key=key, value=list(rows), launch="l", channel="plugin", owner=False)
        self.w.refresh(ts)
        self.assertEqual(self.w.state["mods"]["tasks"][key]["value"], list(rows))

    def model(self, ask, *asks):
        """The watchdog's model says the result waits with this ask; asked to compare it, it answers with the requests:
        (what, the id of a listed thing, the same thing or not)."""
        def needs_owner(text):
            self.seen.append(text)
            return {"needs": True, "ask": ask}

        def covers(text, careful=False):
            self.careful.append(text) if careful else self.compared.append(text)
            if not asks:
                raise ValueError("no answer")
            if careful and self.doubt:
                return {"asks": [{"what": w, "id": i, "line": "", "same": False} for w, i, same in asks]}
            return {"asks": [{"what": w, "id": i, "line": "", "same": same} for w, i, same in asks]}
        self.w.needs, self.w.covers = needs_owner, covers

    def result(self, ts, text):
        self.put(ts, "turn.result", "a", text=text)

    def marks(self, now):
        return [e for e in self.step(now) if e["type"] in ("watch.needs_owner", "session.attention_off")]


RESTART = "Restart the file service and type the password"
YES = "Say yes to the merge"


class Marks(Watched):
    def test_a_result_that_retells_an_open_item_gets_no_mark(self):
        self.items(120, ITEM)
        self.model(RESTART, (RESTART, "t:8", True))
        self.result(130, CHECKED)
        self.assertEqual(self.marks(131), [])
        self.assertIn("- t:8 (session hub): Restart the file service on the server - Why:", self.compared[0])
        self.assertTrue(self.seen[0].endswith(CHECKED))
        self.items(140)                                    # the item is closed: the mark does not come for it
        self.assertEqual(self.marks(141 + 10 * watch.WINDOW_SECONDS), [])
        self.assertEqual((len(self.seen), len(self.compared)), (1, 1))

    def test_the_careful_answer_decides_and_is_asked_for_only_before_hiding(self):
        self.items(120, ITEM)
        self.doubt = True
        self.model(RESTART, (RESTART, "t:8", True))
        self.result(130, CHECKED)
        self.assertEqual([e["data"]["ask"] for e in self.marks(131)], [RESTART])
        self.assertEqual((len(self.compared), len(self.careful)), (1, 1))
        self.model(RESTART, (RESTART, "t:8", False))
        self.result(140, CHECKED)
        self.assertEqual(len(self.marks(141)), 1)
        self.assertEqual((len(self.compared), len(self.careful)), (2, 1))

    def test_an_item_put_off_counts_as_asked(self):
        self.items(120)
        self.items(121, ITEM, key="todo_later")
        self.model(RESTART, (RESTART, "t:8", True))
        self.result(130, CHECKED)
        self.assertEqual(self.marks(131), [])

    def test_an_item_that_appears_later_takes_the_mark_off(self):
        self.model(RESTART, (RESTART, "t:8", True))
        self.result(130, CHECKED)
        (ev,) = self.marks(131)
        self.put(132, "watch.needs_owner", "a", **ev["data"])
        self.assertEqual(self.marks(133), [])
        self.assertEqual(self.compared, [])                # nothing is asked yet: nothing to compare with
        self.items(140, {**ITEM, "since": 139})
        (off,) = self.marks(141)
        self.assertEqual((off["type"], off["entity"], off["data"]["since"]), ("session.attention_off", "a", 132))
        self.put(142, "session.attention_off", "a", **off["data"])
        self.assertEqual(self.marks(143), [])
        self.assertNotIn("attention", self.w.state["sessions"]["a"])
        self.assertEqual((len(self.seen), len(self.compared)), (1, 1))

    def test_a_later_item_about_something_else_leaves_the_mark_and_is_asked_about_once(self):
        self.model(RESTART, (RESTART, "t:9", False))
        self.result(130, CHECKED)
        (ev,) = self.marks(131)
        self.put(132, "watch.needs_owner", "a", **ev["data"])
        self.items(140, {**ITEM, "id": "t:9", "since": 139, "title": "Change the password of the file service", "need": ""})
        for now in (141, 150, 600):
            self.assertEqual(self.marks(now), [])
        self.assertEqual(len(self.compared), 1)
        self.items(610, {"id": "t:10", "kind": "action", "session": "hub", "since": 609, "title": "Buy a lamp"})
        self.assertEqual(self.marks(611), [])
        self.assertEqual(len(self.compared), 1)            # shares no words with the ask: no call
        self.assertIn("attention", self.w.state["sessions"]["a"])

    def test_an_item_older_than_the_mark_does_not_take_it_off(self):
        self.model(RESTART)                                # the model did not answer: the mark is set
        self.items(120, ITEM)
        self.result(130, CHECKED)
        (ev,) = self.marks(131)
        self.assertEqual((ev["type"], ev["data"]["ask"]), ("watch.needs_owner", RESTART))
        self.put(132, "watch.needs_owner", "a", **ev["data"])
        self.assertEqual(self.marks(133), [])
        self.assertEqual(len(self.compared), 1)

    def test_a_similar_request_of_another_matter_stays(self):
        self.items(120, ITEM)
        ask = "Choose the disk for the file service on the server"
        self.model(ask, (ask, "t:8", False))
        self.result(130, "The file service on the server runs out of space. Choose the disk: the old one or a new one? " * 2)
        (ev,) = self.marks(131)
        self.assertEqual(ev["data"]["ask"], ask)

    def test_of_two_requests_the_one_without_an_item_stays(self):
        self.items(120, ITEM)
        self.model(f"{RESTART}; {YES}", (RESTART, "t:8", True), (YES, "", False))
        self.result(130, CHECKED + " Your yes to the merge is needed too.")
        (ev,) = self.marks(131)
        self.assertEqual(ev["data"]["ask"], YES)
        self.assertNotIn("cards", ev["data"])              # it leaves neither with the item nor with a card

    def test_of_two_requests_one_a_card_named_by_its_id_the_other_stays(self):
        self.put(120, "permission.requested", "hub", request_id="r6", tool="AskUserQuestion", interactive=True,
                 input={"questions": [{"question": "Where to put the button?", "options": [{"label": "Left"}]}]})
        self.w.refresh(121)
        qid = self.w.state["sessions"]["hub"]["asks"][-1]["id"]
        put = "Say where to put the button"
        self.model(f"{put}; {YES}", (put, qid, True), (YES, "", False))
        self.result(130, f"The button waits for your answer in {qid}. Your yes to the merge is needed as well. " * 2)
        (ev,) = self.marks(131)
        self.assertEqual(ev["data"]["ask"], YES)
        self.put(132, "watch.needs_owner", "a", **ev["data"])
        self.w.refresh(133)
        self.assertEqual(self.w.state["sessions"]["a"]["attention"]["ask"], YES)

    def test_a_result_that_names_a_card_and_asks_something_else_keeps_its_mark(self):
        self.put(120, "permission.requested", "hub", request_id="r6", tool="AskUserQuestion", interactive=True,
                 input={"questions": [{"question": "Where to put the button of the merge page?", "options": [{"label": "Left"}]}]})
        self.w.refresh(121)
        qid = self.w.state["sessions"]["hub"]["asks"][-1]["id"]
        self.model(YES, (YES, "", False))
        self.result(130, f"The button waits for your answer in {qid}. Your yes to the merge is needed as well. " * 2)
        (ev,) = self.marks(131)
        self.put(132, "watch.needs_owner", "a", **ev["data"])
        self.w.refresh(133)
        self.assertEqual(self.w.state["sessions"]["a"]["attention"]["ask"], YES)

    def test_a_deed_is_not_covered_by_a_question(self):
        card = {"id": "q7", "question": True, "title": "Send the key to the guest?", "need": "", "refs": {"q7"}}
        item = {**card, "id": "t:7", "refs": {"t:7"}, "question": False}
        for thing, deed, left in ((card, True, 1), (card, False, 0), (item, True, 0), (card, None, 0)):
            op = {"asks": [{"what": "Send the key to the guest", "deed": deed, "id": thing["id"], "line": "", "same": True}]}
            self.assertEqual(len(covered.split(op, [thing])[1]), left, (thing["id"], deed))
        rows = {"value": [{"id": "q7", "kind": "question", "title": "x"}, {"id": "t:7", "kind": "action", "title": "x"}]}
        self.assertEqual([it["question"] for it in asked.items({"mods": {"m": {"todo": rows}}}).values()], [True, False])

    def test_a_wrong_id_of_the_model_hides_nothing(self):
        self.items(120, ITEM)
        ask = "Pay the invoice of the server"
        for i, same in enumerate(("t:8", "t:404")):        # a listed item with no word in common; no such item
            self.model(ask, ("Pay the invoice", same, True))
            self.result(130 + i * 10, CHECKED + " Pay the invoice.")
            (ev,) = self.marks(131 + i * 10)
            self.assertEqual(ev["data"]["ask"], ask)

    def test_a_closed_item_covers_nothing(self):
        self.items(120, ITEM)
        self.items(121)
        self.model(RESTART, (RESTART, "t:8", True))
        self.result(130, CHECKED)
        self.assertEqual(len(self.marks(131)), 1)
        self.assertEqual(self.compared, [])

    def test_the_list_of_a_module_that_does_not_run_covers_nothing(self):
        self.items(112, ITEM)
        self.assertEqual(list(asked.items(covered.seen(self.w))), ["t:8"])
        rec = self.w.state["modules"]["tasks"]
        for state, there in (("suspended", ["t:8"]), ("error", []), ("blocked", []), ("ok", ["t:8"])):   # a pause is short
            rec["state"] = state
            self.assertEqual(list(asked.items(covered.seen(self.w))), there, state)
        modrun._write(self.run_file(), {"pid": 1, "port": 1, "secret": "s", "launch": "next", "started": 2})
        self.assertEqual(asked.items(covered.seen(self.w)), {})
        os.unlink(self.run_file())   # switched off
        self.model(RESTART, (RESTART, "t:8", True))
        self.result(118, CHECKED)
        (mark,) = self.marks(150)
        self.assertEqual((mark["type"], mark["data"]["ask"], self.compared), ("watch.needs_owner", RESTART, []))

    def test_without_a_to_do_module_all_is_as_it_was(self):
        self.model(RESTART, (RESTART, "t:8", True))
        self.result(130, CHECKED)
        self.assertEqual([e["data"]["ask"] for e in self.marks(131)], [RESTART])
        self.assertEqual(self.compared, [])

    def test_an_item_made_of_a_mark_and_broken_rows_are_not_asks(self):
        rows = [{**ITEM, "id": "a:hub", "kind": "attention"}, None, 7, {"id": 5, "title": "x"}, {"id": "t:1"},
                {"id": "t:2", "title": ["x"], "since": "soon", "session": None}]
        st = {"sessions": {}, "mods": {"tasks": {"todo": {"value": rows}, "todo_later": {"value": "x"}}, "other": {}}}
        self.assertEqual([(i, it["since"], it["session"]) for i, it in asked.items(st).items()], [("t:2", 0, "")])
        self.assertEqual(asked.items({"sessions": {}}), {})

    def test_a_card_a_module_lists_too_is_there_once_in_its_own_words(self):
        self.put(120, "permission.requested", "hub", request_id="r6", tool="AskUserQuestion", interactive=True,
                 input={"questions": [{"question": "Give the guest access to the books? " + "x" * 300, "options": [{"label": "Yes"}]}]})
        self.w.refresh(121)
        qid = self.w.state["sessions"]["hub"]["asks"][-1]["id"]
        self.items(122, {"id": qid, "kind": "question", "session": "hub", "title": "Give the guest…", "since": 120})
        (it,) = asked.everything(self.w.state, "a", 123).values()
        self.assertEqual((it["id"], len(it["title"]), it["question"]), (qid, 336, True))
        self.assertEqual(asked.everything(self.w.state, "hub", 123)[qid]["title"], "Give the guest…")

    def test_an_older_mark_is_not_taken_off_for_a_newer_one(self):
        st = reducer.empty()
        rows = base() + [(6, 120, "turn.result", "a", {"text": "ok"}), (7, 130, "watch.needs_owner", "a", {"ask": "x", **OWNER})]
        for seq, ts, kind, name, d in rows:
            st, _, why = reducer.reduce(st, {"seq": seq, "ts": ts, "type": kind, "entity": name, "data": d})
            self.assertIsNone(why)
        off = {"type": "session.attention_off", "entity": "a"}
        st, _, _ = reducer.reduce(st, {"seq": 8, "ts": 131, "data": {"since": 90, **OWNER}, **off})
        self.assertIn("attention", st["sessions"]["a"])
        st, _, _ = reducer.reduce(st, {"seq": 9, "ts": 132, "data": {"since": 130, **OWNER}, **off})
        self.assertNotIn("attention", st["sessions"]["a"])


class Reviewers(Watched):
    """watch.json {"reviewers": [...]}: sessions that check what others ask."""
    cfg = {"reviewers": ["a", "critic-*", 5, ""]}

    def start(self, ts, **who):
        self.put(ts, "message.received", None, to="a", text="look at the items", **who)
        self.put(ts + 1, "turn.started", "a", marker=f"m{self.seq}", prompt_head="look")

    def test_the_result_of_a_check_sets_no_mark_the_answer_to_the_owner_does(self):
        self.model(RESTART)
        self.put(116, "turn.result", "a", text="ok")
        self.start(120, channel="session", owner=False, sender="hub")
        self.result(130, CHECKED)
        self.assertEqual(self.marks(131), [])
        self.assertEqual(self.seen, [])                    # no model either
        self.start(140, **OWNER)
        self.result(150, CHECKED)
        self.assertEqual(len(self.marks(151)), 1)

    def test_names_and_patterns(self):
        for name, is_one in (("a", True), ("critic-7", True), ("ab", False), ("critic", False)):
            self.assertIs(covered.reviewer(name, self.cfg), is_one, name)
        for bad in (None, "a", 7, {"a": 1}):
            self.assertFalse(covered.reviewer("a", {"reviewers": bad}))


if __name__ == "__main__":
    unittest.main()
