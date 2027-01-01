"""The host's facts of a session, in the order they happened when a session hook refused a prompt (Hub.collect).

Claude Code runs the hooks of one prompt side by side, and the core's own is often the slower: the refusal's turn.result
(turns 0) comes before the turn.started of the very prompt it refused (a live claude: every time). Folded so, the start was
taken for a turn and left the session "at work" for good, for a refused prompt has no Stop, and nothing more was typed to it.
The fold knows the other order: a turn that began, then its refusal ends it, fails its messages and tells whoever set its
task. So a refusal that comes to a session not in a turn waits for the start, and what the host says of that session after it
waits behind it. No start in WAIT seconds, or the process is gone - it is written as it came."""
from core import chain, reducer

WAIT = 15   # seconds: longer than the core's hook may run (hosts/common.py), it takes a fraction of one


class HostFacts:
    def __init__(self, hub):
        self.hub, self.held = hub, {}   # {session: [until, [(type, data), …]]}

    def merge(self, hooks, lines):
        """The inbox [(time, path, item)] and the host's facts [(time, type, name, data)] of one pass, each in its own
        order, by time; on a tie the inbox first."""
        i = 0
        for at, *fact in lines:
            while i < len(hooks) and hooks[i][0] <= at:
                self._spooled(hooks[i])
                i += 1
            self.take(*fact)
        for hook in hooks[i:]:
            self._spooled(hook)
        # only now: after a long pass the start may stand further down the inbox than somebody else's fact
        self.release(lambda name: self.hub.clock() >= self.held[name][0] or not self.hub.host.alive(name))

    def _spooled(self, hook):
        self.hub.spooled(*hook[1:])
        self.release()

    def take(self, type, name, data):
        if name in self.held and type == "turn.started":   # the host's own word for a core hook Claude Code cut (HookWatch)
            self.hub.host_fact(type, name, data)
            self.release()
        elif name in self.held:
            self.held[name][1].append((type, data))
        elif type == "turn.result" and reducer.hook_refused(data) and not self._in_turn(name):
            self.held[name] = [self.hub.clock() + WAIT, [(type, data)]]
        else:
            self.hub.host_fact(type, name, data)

    def release(self, late=lambda name: False):
        for name in list(self.held):
            if self._in_turn(name) or late(name):
                _, facts = self.held.pop(name)
                self.hub.host_fact(facts[0][0], name, facts[0][1])
                for type, data in facts[1:]:
                    self.take(type, name, data)   # one more refusal waits for a start of its own

    def flush(self):
        """hubd stops: what waits is only in memory."""
        while self.held:
            self.release(lambda name: True)

    def _in_turn(self, name):
        st = self.hub.state
        sess = st["sessions"].get(name) or st["sessions"].get(st["aliases"].get(f"was:{name}"))   # renamed: its process keeps the old name
        return not sess or sess["state"] in chain.BUSY
