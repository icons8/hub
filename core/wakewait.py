"""`hub session wake <executor>` by its raiser while a wake of it waits in the queue already: the refusal (reducer._raiser_terms).

It said only "already in the queue, wait or cancel". A colleague's case of 31.12: an executor that had handed in had a job
of its own set; it fired under the limit economy, and its wake took a place in the queue (reducer._job_wakes) with no word
to the raiser. The raiser's wake, on a task of the owner's word, which the economy lets through, was refused twice; the
work stood for two hours, and after a cancel the same wake went at once. So the refusal says why the queued wake waits
now, and, when the new one would go at once, that it would and what a cancel drops: the queued text may be a job's firing
or the core's continuation of a cut turn, which the raiser has not seen. Only the text: who waits and who goes is as
before."""
from core import coretext, executors, forms
from core.coretext import T

QUEUED = T("core.reducer.wake_queued",
           "{name} is already in the queue, No. {n}, for {kind} — wait or cancel: hub task cancel {name}, then "
           "hub session wake {name} … again")
REWORK = T("core.reducer.kind_rework", "a rework")   # the kinds of a wake (minihub.wake_kind) in this sentence
WAKE = T("core.reducer.kind_wake", "a wake-up")
WHY = T("core.wakewait.why", ". It waits: {why}")
FREE = T("core.wakewait.free", ". Your wake does not have to wait now: cancel the queued one, and yours goes at once. The "
         "cancelled text is dropped, repeat what is still needed of it: «{text}»")
SHOWN = 1000   # characters of the queued text in the refusal


def _still(st, name, run, now):
    """Why the queued wake waits at this moment (the reason it keeps is of when it was queued), None when it is about to go.
    The kept one — a module's hold, and the room that came free is an earlier request's."""
    if name in executors.promotable(st, now):
        return None
    return not run.get("held") and executors.waits(
        st, run.get("by"), run.get("owner_ok"), run.get("force"), now=now, live=run.get("live"), model=run.get("model"),
        engine=run.get("engine")) or coretext.got(run, "why")


def _text(wake):
    text = coretext.restore(str(wake.get("text") or ""), wake.get("l10n"))
    return text if len(text) <= SHOWN else coretext.join(coretext.cut(text, SHOWN), "…")


def refusal(st, name, run, wait, now):
    """The phrase for the raiser of executor name; run — its wake in the queue, wait — why the new one would wait too
    (executors.waits), None when it would go."""
    wake = run.get("wake") or {}
    still = _still(st, name, run, now)
    return coretext.join(
        QUEUED.format(name=name, n=executors.position(st, name), kind=REWORK if wake.get("about") else WAKE),
        WHY.format(why=still or forms.READY_TO_RISE),
        FREE.format(text=_text(wake)) if still and not wait else "")
