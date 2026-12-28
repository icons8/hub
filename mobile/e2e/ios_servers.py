"""The steps of the iPhone e2e (ios_sim.py) with a hub on two hub-connect servers (hub spec d4690251 §2, ServersE2E.swift):
what the UI tests cannot do themselves — a push to the app in the background, the hub's password, the words counted."""
import json
import os
import re
import threading
import time

ALSO = "e1.example.test"
MARKS = [f"{w}-{s}" for w in ("down", "hang", "mute", "stall", "break", "lose") for s in ("s1", "e1", "e1-f", "e1-w")]
OPENS = ("test60GoesOverWithTheWindowAlive", "test61BackFromTheBackground", "test62TheChosenOneIsDown",
         "test63TheChosenOneIsSilentInTls", "test64TheChosenOneAnswersNothing", "test65TheChosenOneStallsInTheMiddle",
         "test65bTheChosenOneBreaksOff", "test66TheFirstOneIsDown", "test66bTheFirstOneIsChosenAndSilent",
         "test67OnlyFilesIsRefused", "test67bOnlyFilesBreaksOff", "test68AChangeGoesOnce", "test69WordsThroughBothServers",
         "test69bWordsWhoseAnswerBroke", "test72WordsInTheOrderWritten", "test73AsLastSeenWithBothSilent",
         "test74ChosenBeforeTheNetworkCame", "test75NeitherAnswers")


def clear(run, *more):
    for n in [*MARKS, "whole-page", *more]:
        if os.path.exists(os.path.join(run.tmp, n)):
            os.remove(os.path.join(run.tmp, n))


def put(run, name, text=""):
    with open(os.path.join(run.tmp, name), "w") as f:
        f.write(text)


def lines(run, start=0):
    return run.read("requests.log").splitlines()[start:]


def numbers(run, text):
    """The client_id of every send of these words the page server took: the core takes a number once (`duplicate`), and
    there is no core on this stand — one number is one message."""
    box, seen = os.path.join(run.tmp, "state", "spool"), []
    for n in os.listdir(box):
        with open(os.path.join(box, n), errors="replace") as f:
            said = f.read()
        if text in said:
            seen.append(re.findall(r'"client_id":\s*"([^"]+)"', said))
    return seen


def in_order(run):
    """The words of test72 as they reached the page server, each number once (the spool's names begin with the time)."""
    box, came = os.path.join(run.tmp, "state", "spool"), {}
    for n in sorted(os.listdir(box)):
        with open(os.path.join(box, n), errors="replace") as f:
            said = f.read()
        for words in re.findall(r"in order \d", said):
            came.setdefault((re.findall(r'"client_id":\s*"([^"]+)"', said) or [n])[0], words)
    got = list(came.values())
    run.check("servers: words in the order written, each once", got == [f"in order {i}" for i in range(1, 6)], str(got))


def push_over(run):
    """The owner chooses the second server while the app is away; a push's tap brings the app up: its window goes over."""
    put(run, "servers", json.dumps(["s1.example.test", ALSO]))
    h, at = run.seal("question", "q14", "Which server?"), []

    def on_mark():
        mark = os.path.join(run.tmp, "push-now")
        for _ in range(600):
            if os.path.exists(mark):
                os.remove(mark)
                at.append(len(lines(run)))
                put(run, "servers", json.dumps([ALSO, "s1.example.test"]))
                return run.push(h)
            time.sleep(0.25)
    th = threading.Thread(target=on_mark, daemon=True)
    th.start()
    run.ui("test4cPushAfterTheBackground")
    th.join(1)
    after = lines(run, at[0]) if at else []
    run.check("servers: over by a push's tap", any(l.startswith("200 GET /api/stream") and l.endswith(" e1") for l in after),
              "; ".join(after[-6:]))


def signin(run):
    """The password typed on one server, the page asked for on the other. A password of its own: an earlier step may have left
    the phone signed in with the usual one."""
    put(run, "servers", json.dumps([ALSO, "s1.example.test"]))
    put(run, "password", "correct horse 2")
    run.env_extra = {"TEST_RUNNER_HUB_E2E_PASSWORD": "correct horse 2"}
    try:
        n = len(lines(run))
        run.ui("test5bSignIn")
        put(run, "down-e1")
        run.ui("test71SignedInOnBoth")
        run.check("servers: the password was taken once", sum(l.startswith("303 POST /signin") for l in lines(run, n)) == 1)
    finally:
        run.env_extra = {}
        clear(run, "password")


def steps(run, only=None):
    try:
        for t in only or OPENS:
            clear(run)
            run.ui(t)
            if t == "test72WordsInTheOrderWritten":
                in_order(run)
        if not only:
            for words in ("words by two ways", "words cut short"):
                sent = numbers(run, words)
                # twice, or once more when the mark that loses the answer was still there for the next try: the number is what counts
                run.check(f"servers: {words}: again under one number", len(sent) > 1 and sent[0] and all(n == sent[0] for n in sent), str(sent))
            clear(run)
            push_over(run)
            clear(run)
            signin(run)
            clear(run)
            run.ui("test70TheHubWentBack")
    finally:
        clear(run, "servers")


def alone(run):
    """Paired, then these steps only (conf "servers")."""
    for step in (run.stand, run.build, run.simulator):
        step()
    run.ui("test1PairingAsksFirstThenPairs")
    steps(run)
