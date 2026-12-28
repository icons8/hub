"""The pushes the hub-connect server in use did not send (modules/connect), until it does.

Its silence is one for every push of a platform: the first that did not go stops the rest, and one of them, in turn, tries
whether the server sends again — after 3, 30, then every 300 s, and soon after the server speaks again on the control
connection; at once when the owner switches to another (watch.way). One that goes lets the rest go. So an outage costs one
try an interval however many questions wait: the server's limits of pushes an hour are not spent, and the direct path to
Apple is not held up. iPhones and Androids wait apart: a server without a way to Apple may well have one to Google.
A push asked of the server and left without an answer may have gone: after four such tries it rests for half an hour each
time, or until the server comes back or sends another. The push module (push.py) calls all of it under its lock.
"""
RETRY = (3, 30, 300)
EXPIRE = 24 * 3600   # a push waits no longer than its banner would be kept
GAP = 10             # the server came back, and the last try was this long ago at least; twice as long after each try in
#                      vain: a control connection made anew every other second is no reason to ask as often
REST = 30 * 60       # between the tries of a push that may have gone already, after the first four
LATE = 10 * 60       # a push later than this comes when a reminder would: not in the night (push.py)
UNSENT, ASKED = "unsent", "no answer"   # what modules/connect/push.py says of a server that did not: surely, or perhaps


class Wait:
    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.sent([])

    def sent(self, jobs):
        """the server sends: nothing waits"""
        self.way, self.n, self.at, self.tried = None, 0, 0.0, 0.0
        self.turns, self.hurried = 0, False      # tries in vain right after a return, and whether the next one is such
        for j in jobs:
            j.pop("rest", None)

    def look(self, jobs, now):
        """the server in use spoke again: the next try is soon; or it is another one: now"""
        if self.way is None:
            return
        from modules.connect import watch
        way = watch.way(self.state_dir)
        if way == self.way:
            return
        if way[0] != self.way[0]:
            self.n, self.at, self.turns, self.hurried = 0, now, 0, False
        else:
            self.hurried = True
            self.at = min(self.at, max(now, self.tried + min(RETRY[-1], GAP * 2 ** self.turns)))
        self.way = way
        for j in jobs:
            j.pop("rest", None)

    def ready(self, job, now):
        return (self.way is None or now >= self.at) and now >= job.get("rest", 0)

    def failed(self, job, out, now):
        """The server did not send it. -> the job as it waits, or None: a silent push (another one comes), a day old"""
        self.turns, self.hurried = min(self.turns + self.hurried, 9), False
        self.way, self.tried, self.at = job["way"], now, now + RETRY[min(self.n, len(RETRY) - 1)]
        self.n += 1
        asked = job.get("asked", 0) + (out == ASKED)
        if job["kind"] != "alert" or now - job["born"] >= EXPIRE:
            return None
        return {**job, "at": now, "asked": asked, **({"rest": now + REST} if asked > len(RETRY) else {})}


def left(queue, tokens):
    """The banners that wait for their server, or for the morning, as push.json keeps them for a page started anew: a
    reason once announced is not announced again, so they would be gone with the process"""
    return [{"alert": j["alert"]["id"], "v": j["alert"]["v"], **{k: j[k] for k in ("token", "born", "id", "asked") if k in j}}
            for j in queue if j["kind"] == "alert" and "born" in j and (tokens.get(j["token"]) or {}).get("via") == "connect"]


def kept(value):
    """`left` as read from push.json"""
    return [e for e in value or [] if isinstance(e, dict) and {"alert", "v", "token", "born"} <= set(e)]


def again(kept, alerts, tokens, now, last=0.0):
    """the queue of what `left` kept: the reasons still open with the same text, for phones still paired, no older than a day;
    none when pushes were off meanwhile (`last`, the time of the last pass, is None)"""
    if last is None:
        return []
    return [{**{k: v for k, v in e.items() if k not in ("alert", "v")}, "at": now, "kind": "alert", "attempt": 0,
             "alert": alerts[e["alert"]]}
            for e in kept if e["token"] in tokens and now - e["born"] < EXPIRE and (alerts.get(e["alert"]) or {}).get("v") == e["v"]]
