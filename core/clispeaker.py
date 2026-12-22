"""Who speaks in the facts a `hub` command puts into the spool (bin/hub): a session, a plugin or module process, or the
owner at his terminal. The spool checks it (core/admit.py), the core files it with the fact."""
import os
import sys

import platforms


def speaker(type, data, me=None, outsider=None, env=None, streams=None):
    """The fact data with who speaks (channel, owner, sender). me — the session this command runs in (HUB_SESSION);
    outsider — a plugin or module process (HUB_EXTENSION, mod:<name>); env and streams — this process's by default."""
    env = os.environ if env is None else env
    data = dict(data or {})
    if me:
        data.update(channel="session", owner=False, sender=me)
        if env.get("HUB_SCHEDULE_JOB"):   # a schedule script on behalf of a session (watchdog) is not its turn (core/chain.py)
            data["schedule_job"] = env["HUB_SCHEDULE_JOB"]
    elif outsider:  # a plugin (API 1.2) or module (sender mod:<name>) process: its word, not the owner's
        data.update(channel="plugin", owner=False, sender=outsider)
    else:
        data.update(channel="cli", owner=True)
        if env.get("HUB_SCHEDULE_JOB"):   # a schedule command job (modules/scheduler/clock.py)
            data["schedule_job"] = env["HUB_SCHEDULE_JOB"]
            if type == "message.received":
                # its message is not the owner's words: not an answer to a card or form, it does not clear "waiting for
                # you" (20.10: a monitor closed a session's question); its other commands are as from the owner's terminal
                data["owner"] = False
        elif type == "message.received" and not terminal(streams):
            # no terminal on any standard stream (launchd, systemd, cron, a program's script, `ssh host hub send` without
            # -t): his message, but nobody typed it here — the core delivers it and takes it neither for an answer to a
            # card or form nor for his presence (a daily report closed a card as "answered by the owner"); an answer from
            # there is `hub answer`
            data["no_tty"] = True
    return data


def terminal(streams=None):
    """This command has a terminal on its input, output or error stream: a person may be typing it."""
    for stream in (sys.stdin, sys.stdout, sys.stderr) if streams is None else streams:
        try:
            if stream is not None and platforms.current.is_terminal(stream):
                return True
        except (OSError, ValueError):   # a closed stream
            pass
    return False
