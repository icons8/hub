"""Incremental text only on confirmed, current coverage."""
from core import notices, taskrec
from tests import test_coord_guard as guard


class Delta(guard.GuardFixture):
    def test_incomplete_card_never_borrows_a_read_receipt(self):
        q, _ = self.question()
        card = self.command("desk", "task", "show", self.did)
        self.assertIn("unchanged since " + q, card)
        self.assertNotIn("full history via", card)
        self.assertIn("request #", card)
        self.assertIn("attempt #", card)
        taskrec.note(self.dir, self.st, self.did, "guest", "Unverified change.")
        changed = self.command("desk", "task", "show", self.did)
        self.assertIn("Unverified change.", changed)
        self.assertNotIn("unchanged since", changed)
        full = self.command("desk", "task", "show", self.did, "--full")
        self.assertTrue(full.startswith(changed))
        self.assertIn(f"--answer {q} --if ", full[len(changed):])

    def test_terminal_card_keeps_the_receipts_and_changes_without_the_repeated_proof(self):
        q, _ = self.question()
        self.decide(q, "--record")
        self.input(self.msg(q)["answer"])
        self.ev("turn.result", "desk", text="Awaiting the check.")
        mid = self.ev("turn.result", "job", src="host", text="Verified. No release.") + "x1"
        self.trail()
        text = self.input(mid)
        self.assertIn("Verified. No release.", text)
        self.assertIn("report #" + mid[1:-2], text)
        self.assertIn("changed since " + q, text)
        self.assertIn("No repeat check needed", text)
        self.assertIn("Verify required sources", text)
        self.assertNotIn("all changes accounted for", text)

    def test_pending_launch_carries_no_false_assignment(self):
        self.ev("turn.started", "desk")
        seq = self.launch("second")
        text = notices.dispatch_receipt(self.st, "desk", seq)
        self.assertIn("no assignment confirmed", text)
        self.assertIn("card after assignment", text)
        self.assertIn("end this turn", text)
        self.assertNotIn("read at", text)
