"""Double check the core's receipt, never suppress a free-text answer."""
from core import pairguard


def _receipt(st, sess, seq, text, now):
    if not (sess.get("last_out") == sess.get("owner_out") == sess.get("progress_result") == seq
            and sess.get("out_head") == text and sess.get("owner_reply") == seq):
        return None
    if sess.get("out_turn") != sess.get("turn_seq"):
        return None
    turn = [st["started_seq"], sess.get("session_id"), sess.get("turn_seq"),
            sess.get("recap_thread"), sess.get("input_turn")]
    if sess.get("pair_received") == turn:
        if route := pairguard.route(st, sess, now):
            return turn, *route


def result(st, sess, event):
    data = event["data"]
    if (not data.get("pair_receipt") or "model_recap" in data or data.get("is_error") is not False
            or type(data.get("turns")) is not int or not pairguard.choice(st, sess, data)):
        return None
    proof = _receipt(st, sess, event["seq"], data["text"], event["ts"])
    if proof and data["pair_receipt"] == pairguard.seal(st, sess, event["seq"], data["text"], proof[1:]):
        return proof


def repeated(st, event):
    """Same native receipt under another number. The fold already ignored it."""
    data = event["data"]
    sess = st["sessions"][event["entity"]]
    seq = sess.get("progress_result")
    return bool(seq and event["seq"] != seq and event.get("src") == "host" and pairguard.active(st)
                and data.get("pair_receipt") and sess.get("out_head") == data.get("text")
                and pairguard.choice(st, sess, data))


def confirmed(st, sess, res, now):
    old = res["pair_wait"]
    current = _receipt(st, sess, res["of"], res["text"], now)
    # A queued launch may progress to its first assignment. Never move
    # an already observed assignment to another worker, attempt or brief.
    if not current or current[:2] != old[:2]:
        return False
    before, after = old[2], current[2]
    if before is None or before == after:
        return True
    return bool(after and before[2] is None and before[:2] == after[:2] and before[3] == after[3])
