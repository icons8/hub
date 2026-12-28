package com.icons8.hub.mobile.channel

import java.io.IOException
import java.net.SocketTimeoutException
import java.util.concurrent.CountDownLatch
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicBoolean
import okhttp3.Call
import okhttp3.Response
import okhttp3.ResponseBody
import okio.Buffer
import okio.ForwardingSource
import okio.buffer

/** An answer of the hub that ended before its end: what came of it is not the whole, and nothing is put after it. */
class HubCut(message: String, cause: IOException? = null) : IOException(message, cause)

/**
 * The answers of a hub of two servers on their way (hub spec d4690251 §2): one that says nothing for Limits.rest halfway
 * is asked about (`frozen`: does the hub answer by the other server?) and, if so and it is silent still, cut: `left` puts
 * its server behind. Only the time somebody waits for a byte of the hub counts — a video on pause is read by nobody — and
 * only while the app runs (Limits.step).
 *
 * An event stream is silent for good reasons between its events: it is looked at only inside one (its last bytes are not
 * an empty line). The hub's own stream says something every 15 s and has its limit for that (Silence): past it `frozen` is
 * asked too, the stream ended already.
 *
 * An answer whose connection broke halfway is over as it is, and one break moves nothing: a network has them. The second
 * one by the same server (`again`; the page asks for its state anew every second) is asked about beside. A window's page is
 * asked about at once: the window loads it anew only once, so the hub is asked by the other server first (Limits.hello at
 * most) — answered there, the page goes there.
 */
internal class AnswerWatch(private val limits: Servers.Limits) {
    private val waiting = HashSet<Watched>()
    private var looking = false
    private var last = 0L
    private val clock = Executors.newScheduledThreadPool(1) { r -> Thread(r, "hub-answers").apply { isDaemon = true } }
    private val asks = Executors.newCachedThreadPool { r -> Thread(r, "hub-frozen").apply { isDaemon = true } }

    fun close() {
        clock.shutdownNow()
        asks.shutdownNow()
    }

    /** An answer of the hub's module, not of the hub: it may stop to think halfway (a report being made), and the hub waits for
     *  it for a minute (modules/web/modproxy.py). The hub says so itself; one before it — by the module's own paths. */
    private fun quiet(r: Response): Boolean =
        r.header(QUIET) != null || MODULE.containsMatchIn(r.request.url.encodedPath)

    fun over(r: Response, call: Call, frozen: () -> Boolean, again: () -> Boolean, left: (halfway: Boolean) -> Unit): Response {
        val w = Watched(r.body, call, r.header("Content-Type") ?: "", if (quiet(r)) limits.module else limits.rest, frozen, again, left)
        return r.newBuilder().body(w).build()
    }

    /** Somebody waits for a byte of `w`: looked at every tick while anybody does. */
    private fun begin(w: Watched) = synchronized(waiting) {
        w.silent = 0
        waiting.add(w)
        if (!looking) { last = System.nanoTime(); looking = next() }
    }

    private fun end(w: Watched) = synchronized(waiting) { w.reads++; waiting.remove(w) }

    private fun next(): Boolean = try {
        clock.schedule({ look() }, limits.tick, TimeUnit.MILLISECONDS)
        true
    } catch (e: RejectedExecutionException) {
        false   // closed
    }

    private fun look() = synchronized(waiting) {
        val now = System.nanoTime()
        val step = limits.step((now - last) / 1_000_000)
        last = now
        for (w in waiting) {
            w.silent += step
            if (w.silent >= w.rest && !w.asked) { w.asked = true; ask(w, w.reads) }
        }
        looking = waiting.isNotEmpty() && next()
    }

    private fun ask(w: Watched, at: Long) {
        aside {
            val gone = w.frozen()
            val cut = synchronized(waiting) {
                w.asked = false
                w.silent = 0
                // it spoke meanwhile — then it is alive after all, and its server leads on
                (gone && w.reads == at && w in waiting).also { if (it) w.cut = true }
            }
            // its server first: what is asked anew after the cut goes by the other one already
            if (cut) { w.left(true); w.call.cancel() }
        }
    }

    private fun aside(work: () -> Unit) {
        try {
            asks.execute { try { work() } catch (e: Exception) { /* closed meanwhile */ } }
        } catch (e: RejectedExecutionException) { /* closed */ }
    }

    private inner class Watched(private val body: ResponseBody, val call: Call, type: String, val rest: Long,
                                val frozen: () -> Boolean, val again: () -> Boolean,
                                val left: (halfway: Boolean) -> Unit) : ResponseBody() {
        var silent = 0L
        var reads = 0L
        var asked = false
        var cut = false
        private val events = type.startsWith("text/event-stream", true)
        /** a window's own document, not a piece of a page got by it */
        private val page = type.startsWith("text/html", true) && call.request().header("Sec-Fetch-Dest") == "document"
        @Volatile private var letGo = false   // closed here, by any thread
        private var inside = false   // an event has begun and is not over
        private var tail = 0         // its last byte (but for \r)

        private val source = object : ForwardingSource(body.source()) {
            override fun read(sink: Buffer, byteCount: Long): Long {
                val watched = !events || inside
                if (watched) begin(this@Watched)
                val n = try {
                    try { super.read(sink, byteCount) } finally { if (watched) end(this@Watched) }
                } catch (e: IOException) {
                    if (synchronized(waiting) { cut }) throw HubCut("its server went silent", e)
                    broke(e)
                    throw HubCut("cut: $e", e)
                }
                if (events && n > 0) ended(sink, n)
                if (inside && n < 0) broke(null)   // (a stream has no length: one cut off may look like its end)
                return n
            }

            override fun close() {
                letGo = true
                super.close()
            }
        }.buffer()

        /** Its connection ended before it did, and nobody here let it go. */
        private fun broke(e: IOException?) {
            if (letGo || call.isCanceled()) return
            when {
                // the hub's stream past its own limit: over at once (the page says so), its server asked about beside
                events && e is SocketTimeoutException -> { val halfway = inside; aside { if (frozen()) left(halfway) } }
                // between its events a stream ends whole; one that said nothing yet did not
                events && !inside && tail != 0 -> {}
                page -> {
                    val known = CountDownLatch(1)
                    val waits = AtomicBoolean(true)
                    aside { try { if (frozen() && waits.getAndSet(false)) left(true) } finally { known.countDown() } }
                    // no longer: by the same server is better than half a page, and what is known later moves nothing
                    try { known.await(limits.hello, TimeUnit.MILLISECONDS) } catch (e: InterruptedException) { Thread.currentThread().interrupt() }
                    waits.set(false)
                }
                else -> if (again()) aside { if (frozen()) left(true) }
            }
        }

        private fun ended(sink: Buffer, n: Long) {
            // the last four are enough for an empty line, a module's stream may end its lines with \r\n
            for (i in maxOf(sink.size - n, sink.size - 4) until sink.size) {
                val c = sink[i].toInt()
                if (c != '\r'.code) { inside = !(c == '\n'.code && tail == '\n'.code); tail = c }
            }
        }

        override fun contentType() = body.contentType()
        override fun contentLength() = body.contentLength()
        override fun source() = source
    }

    companion object {
        /** the hub's mark of a module's answer (modules/web/modproxy.py) */
        const val QUIET = "X-Hub-Module"
        private val MODULE = Regex("^/(api/mod/|mod/[^/]+/view(/|$))")   // (not /mod/<name>/web/: files the hub gives itself)
    }
}
