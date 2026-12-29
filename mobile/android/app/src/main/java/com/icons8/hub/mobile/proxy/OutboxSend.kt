package com.icons8.hub.mobile.proxy

import java.io.IOException
import java.util.concurrent.atomic.AtomicBoolean
import okhttp3.MediaType.Companion.toMediaTypeOrNull
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response

/**
 * The outbox's words sent again (spec d3626933 §2.4): when the hub answers anything (the window's first request, any
 * later one) and something may wait, what waits goes now — the same bytes, the same client_id, one at a time in the
 * order written; a try the hub does not take (no answer, 5xx, 408, 429) ends the pass, and the next one comes by itself
 * after a pause growing from PAUSE_MS to MOST_PAUSE_MS (a quiet page, its stream kept by the app's keeper, asks the hub
 * nothing that would start one) — or sooner, at the hub's next answer once the pause is over. Nothing here reads a
 * body: the status decides (Outbox.settle).
 */
class OutboxSend(
    private val outbox: Outbox,
    private val hubWeb: String,
    /** a request to the hub over the window's channel (the service's way or the home one) */
    private val execute: (Request) -> Response,
    /** where a pass runs (the proxy's pool) */
    private val run: (Runnable) -> Unit,
    /** a kick later, after this many ms (the end of the pause) */
    private val after: (Long, Runnable) -> Unit,
    private val clock: () -> Long = System::currentTimeMillis,
) {
    private val busy = AtomicBoolean()
    private val planned = AtomicBoolean()   // a kick at the end of the pause is set
    @Volatile private var maybe = true   // something may wait (unknown at the start: the entries of an earlier run)
    @Volatile private var notBefore = 0L   // after a pass the hub did not take: the next one waits its pause (it answers
                                           // every request of the page meanwhile, each would start one)
    @Volatile private var fails = 0        // passes in a row the hub did not take

    /** An entry stays waiting after a try the hub did not take (no answer, 5xx, 408, 429): it goes after the pause, by
     *  itself — not at once, which would only double the try. */
    fun waiting() {
        later()
    }

    /** The person's "send again": it goes now (or at the end of a pause under way). */
    fun again() {
        maybe = true
        kick()
    }

    /** One more waits, behind an earlier one (Outbox.behind): it goes with it, by the pause that one has. */
    fun joined() {
        maybe = true
        kick()
    }

    /** The hub took a request of the page's (2xx, 4xx): it is there — the pause after the failures in a row starts
     *  over, and what may wait goes now. */
    fun heard() {
        fails = 0
        notBefore = 0
        planned.set(false)   // a kick set for a long pause's end: a later failure sets its own short one (that kick runs idle)
        kick()
    }

    /** The hub answered: what waits goes, unless nothing may wait or a pass is on its way. In the pause after a pass
     *  the hub did not take, it goes at the pause's end (a quiet page asks the hub nothing more that would start it). */
    fun kick() {
        if (!maybe) return
        val wait = notBefore - clock()
        if (wait > 0) {
            if (planned.compareAndSet(false, true)) after(wait, Runnable { planned.set(false); kick() })
            return
        }
        if (!busy.compareAndSet(false, true)) return
        run(Runnable {
            try { while (pass() && maybe) { /* one more came during the pass */ } } finally { busy.set(false) }
            if (maybe) kick()   // ... or at its very end: its own kick found the pass still on its way
        })
    }

    /** One pass: -> true when everything due went and the hub took it (tests). */
    fun pass(): Boolean {
        maybe = false
        val last = outbox.due().lastOrNull()
        val tried = HashSet<String>()
        while (last != null) {
            // read anew each time: one written earlier may have come during the try before. Not past the last one of the
            // start: those written since go by their own requests
            val e = outbox.due().firstOrNull { it.id !in tried && !last.before(it) } ?: break
            tried += e.id
            val (code, body) = try {
                execute(request(e)).use { r -> r.code to answerOf(r) }
            } catch (x: IOException) {
                return later()
            }
            outbox.settle(e.id, code, body)
            if (code >= 500 || code == 408 || code == 429) return later()   // the hub does not take it now: later, in order
        }
        fails = 0
        return true
    }

    /** The pass ends untaken: the next one after a pause growing with the failures in a row, set by itself. */
    private fun later(): Boolean {
        maybe = true
        val pause = pause(++fails)
        notBefore = clock() + pause
        if (planned.compareAndSet(false, true)) after(pause, Runnable { planned.set(false); kick() })
        return false
    }

    private fun request(e: Outbox.Entry): Request = Request.Builder().url(hubWeb + e.target)
        .header("Content-Type", e.type).header("X-Hub", "1").header(Outbox.HEADER, e.id.removePrefix(Outbox.PREFIX + "."))
        .post(e.body.toRequestBody(e.type.toMediaTypeOrNull())).build()

    companion object {
        /** What of an answer is kept for the page (a send's answer is a few hundred bytes). */
        const val ANSWER_MAX = 1 shl 20
        /** The pause after a pass the hub did not take: PAUSE_MS, doubled for each one in a row, at most MOST_PAUSE_MS. */
        const val PAUSE_MS = 3000L
        const val MOST_PAUSE_MS = 60_000L
        fun pause(fails: Int): Long = minOf(MOST_PAUSE_MS, PAUSE_MS shl minOf(maxOf(fails - 1, 0), 5))

        /** The answer's body when it fits ANSWER_MAX, else none. */
        fun answerOf(r: Response): ByteArray = r.body.source().let {
            it.request(ANSWER_MAX + 1L)
            if (it.buffer.size > ANSWER_MAX) ByteArray(0) else r.body.bytes()
        }
    }
}
