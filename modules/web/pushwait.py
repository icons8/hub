"""The pushes the hub-connect server in use did not send (modules/connect), until it does.

Its silence is one for every push: the first that did not go stops the rest, and one of them, in turn, tries whether the
server sends again — after 3, 30, then every 300 s, and soon after the server speaks again on the control connection or
the owner switches to another (watch.way). One that goes lets the rest go. So an outage costs one try an interval however
many questions wait: the server's limits of pushes an hour are not spent, and the direct path to Apple is not held up.
A push asked of the server and left without an answer may have gone: after four such tries it waits for the server to come
back, or to send another. The push module (push.py) calls all of it under its lock.
"""
RETRY = (3, 30, 300)
EXPIRE = 24 * 3600   # a push waits no longer than its banner would be kept
GAP = 10             # the server came back, and the last try was this long ago at least; twice as long each time in vain:
#                      a control connection made anew every other second is no reason to ask as often
LATE = 10 * 60       # a push later than this comes when a reminder would: not in the night (push.py)
UNSENT, ASKED = "unsent", "no answer"   # what modules/connect/push.py says of a server that did not: surely, or perhaps


class Wait:
    def __init__(self, state_dir):
        self.state_dir = state_dir
        self.sent([])

    def sent(self, jobs):
        """the server sends: nothing waits"""
        self.way, self.n, self.at, self.tried, self.turns = None, 0, 0.0, 0.0, 0
        for j in jobs:
            j.pop("parked", None)

    def look(self, jobs, now):
        """the server in use spoke again, or is another one: the next try is soon"""
        if self.way is None:
            return
        from modules.connect import watch
        way = watch.way(self.state_dir)
        if way != self.way:
            self.way, self.at = way, max(now, self.tried + min(RETRY[-1], GAP * 2 ** min(self.turns, 9)))
            self.turns += 1
            for j in jobs:
                j.pop("parked", None)

    def ready(self, job, now):
        return (self.way is None or now >= self.at) and not job.get("parked")

    def failed(self, job, way, out, now):
        """The server did not send it. -> the job as it waits, or None: a silent push (another one comes), a day old"""
        self.way, self.tried, self.at = way, now, now + RETRY[min(self.n, len(RETRY) - 1)]
        self.n += 1
        first, asked = job.get("first", now), job.get("asked", 0) + (out == ASKED)
        if job["kind"] != "alert" or now - first >= EXPIRE:
            return None
        return {**job, "at": now, "first": first, "asked": asked, "parked": asked > len(RETRY)}
