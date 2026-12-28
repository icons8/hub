package com.icons8.hub.mobile.channel

import java.io.IOException
import java.net.SocketTimeoutException
import java.util.concurrent.Executors
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit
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
 * is asked about (`frozen`: does the hub answer by the other server?) and, if so, cut. Only the time somebody waits for a
 * byte of the hub counts — a video on pause is read by nobody — and only while the app runs (Limits.step).
 *
 * An event stream is silent for good reasons between its events: it is looked at only inside one (its last bytes are not
 * an empty line). The hub's own stream says something every 15 s and has its limit for that (Silence): past it `frozen` is
 * asked too, the stream ended already.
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

    fun over(r: Response, call: Call, frozen: (halfway: Boolean) -> Boolean): Response {
        val w = Watched(r.body, call, r.header("Content-Type")?.startsWith("text/event-stream", true) == true, frozen)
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
            if (w.silent >= limits.rest && !w.asked) { w.asked = true; ask(w, w.reads) }
        }
        looking = waiting.isNotEmpty() && next()
    }

    private fun ask(w: Watched, at: Long) {
        aside {
            val gone = w.frozen(true)
            synchronized(waiting) {
                w.asked = false
                w.silent = 0
                // it spoke meanwhile — then it is alive after all
                if (gone && w.reads == at && w in waiting) { w.cut = true; w.call.cancel() }
            }
        }
    }

    private fun aside(work: () -> Unit) {
        try {
            asks.execute { try { work() } catch (e: Exception) { /* closed meanwhile */ } }
        } catch (e: RejectedExecutionException) { /* closed */ }
    }

    private inner class Watched(private val body: ResponseBody, val call: Call, private val events: Boolean,
                                val frozen: (halfway: Boolean) -> Boolean) : ResponseBody() {
        var silent = 0L
        var reads = 0L
        var asked = false
        var cut = false
        private var inside = false   // an event has begun and is not over
        private var tail = 0         // the last two bytes

        private val source = object : ForwardingSource(body.source()) {
            override fun read(sink: Buffer, byteCount: Long): Long {
                val watched = !events || inside
                if (watched) begin(this@Watched)
                val n = try {
                    super.read(sink, byteCount)
                } catch (e: IOException) {
                    // the hub's stream past its own limit: over at once (the page says so), its server asked about beside
                    if (events && e is SocketTimeoutException) { val halfway = inside; aside { frozen(halfway) } }
                    throw HubCut(if (synchronized(waiting) { cut }) "its server went silent" else "cut: $e", e)
                } finally {
                    if (watched) end(this@Watched)
                }
                if (events && n > 0) ended(sink, n)
                return n
            }
        }.buffer()

        private fun ended(sink: Buffer, n: Long) {
            val one = sink[sink.size - 1].toInt()
            val two = if (n > 1) sink[sink.size - 2].toInt() else tail
            tail = one
            inside = !(one == '\n'.code && two == '\n'.code)
        }

        override fun contentType() = body.contentType()
        override fun contentLength() = body.contentLength()
        override fun source() = source
    }
}
