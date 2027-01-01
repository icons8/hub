"""`hub session wake <executor>` by its raiser while a wake of it waits in the queue already: the refusal (reducer._raiser_terms).

It said only "already in the queue, wait or cancel". A colleague's case of 31.12: an executor that had handed in had a job
of its own set; it fired under the limit economy, and its wake took a place in the queue (reducer._job_wakes) with no word
to the raiser. The raiser's wake, on a task of the owner's word, which the economy lets through, was refused twice; the
work stood for two hours, and after a cancel the same wake went at once. So the refusal says why the queued wake waits,
that it is a job's firing and not a message, and that the new wake would go at once. Only the text: who waits and who goes
is as before."""
from core import coretext, executors
from core.coretext import T

QUEUED = T("core.reducer.wake_queued",
           "{name} is already in the queue, No. {n}, for {kind} — wait or cancel: hub task cancel {name}, then "
           "hub session wake {name} … again")
REWORK = T("core.reducer.kind_rework", "a rework")   # the kinds of a wake (minihub.wake_kind) in this sentence
WAKE = T("core.reducer.kind_wake", "a wake-up")
WHY = T("core.wakewait.why", ". It waits: {why}")
JOB = T("core.wakewait.job", ". What waits is a firing of the schedule job {id}, not a message")   # the executor's job or the raiser's
FREE = T("core.wakewait.free", ". Your wake does not have to wait now: cancel the queued one, and yours goes at once (the "
         "cancelled text is dropped: repeat what is still needed)")


def refusal(st, name, run, wait):
    """The phrase for the raiser of executor name; run — its wake in the queue, wait — why the new one would wait too
    (executors.waits), None when it would go."""
    wake = run.get("wake") or {}
    return coretext.join(
        QUEUED.format(name=name, n=executors.position(st, name), kind=REWORK if wake.get("about") else WAKE),
        WHY.format(why=coretext.got(run, "why")) if run.get("why") else "",
        JOB.format(id=wake["schedule"]) if wake.get("schedule") else "",
        "" if wait else FREE)
