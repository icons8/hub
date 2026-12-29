package com.icons8.hub.mobile.channel

import java.io.IOException
import java.io.InterruptedIOException
import java.net.SocketTimeoutException
import java.util.concurrent.Callable
import java.util.concurrent.ExecutionException
import java.util.concurrent.Executors
import java.util.concurrent.Future
import java.util.concurrent.LinkedBlockingQueue
import java.util.concurrent.RejectedExecutionException
import java.util.concurrent.TimeUnit
import java.util.concurrent.TimeoutException
import okhttp3.Call
import okhttp3.ConnectionPool
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.Response
import okio.BufferedSink

/**
 * One hub through its servers (hub spec d4690251 §2, Servers): the way "through the service" of HubPaths. A hub of one
 * server — every request goes to it as ever. With two, the page and Files (Dest) each go by the one they were found to
 * reach the hub by, and the other one is there when it does not answer:
 *
 *   a connection not open in Limits.open (or refused) — another beside, by the second; the request is written once, to
 *       the one that opened first (Once.claim); neither open in Limits.opening — it ends, never sent
 *   hello with no answer in Limits.hello — the same by the second, the first answer is taken
 *   any other request with no answer in Limits.first — it waits on, a hello goes by both; the second answered and the
 *       first did not — a GET is asked anew by the second, a change ends with "the answer was lost" (never sent twice;
 *       the outbox repeats the owner's words under their own number)
 *   an answer that stopped halfway for Limits.rest — a hello by the second; answered — the answer is cut (HubCut), never
 *       pieced together. One whose connection closed there — the same: a page's at once, any other's the second time
 *
 * Only a server that was silent while the other answered goes behind it (`bad`), until reset(): the hub shown again, back
 * from the background, another network. Both silent — it is the hub or the network, and nothing changes. Any other server
 * than the first takes the lead only after a hello of its own over a new connection (probe).
 */
class ServerPaths(
    private val channel: Channel,
    private val client: OkHttpClient,
    kept: Servers.Kept? = null,
    private val limits: Servers.Limits = Servers.Limits(),
    /** what is to be remembered between the app's runs; null — nothing (a hub of one server) */
    private val save: (Servers.Kept?) -> Unit = {},
    /** the page or Files goes by another server from now on */
    private val moved: (files: Boolean) -> Unit = {},
) {
    private val main = channel.s
    @Volatile private var two: List<String>? = kept?.pair

    /** The page or Files: each is a connection of its own for the hub, one may be down at a server where the other is up. */
    private inner class Dest(val files: Boolean, @Volatile var at: String) {
        var bad: String? = null            // the one that goes second for now
        val froze = HashSet<String>()      // stopped halfway through an answer since the last reset: its hello says nothing
        var epoch = 0
        var probing = false
        private var broke = "" to 0L       // the server that broke an answer off, in which epoch; when
        /** `server` closed a connection in the middle of an answer to a request of `began`: not the first time since the last
         *  reset? What was on its way when it broke before went down with it: that is one break. */
        fun brokeAgain(server: String, at: Int, began: Long): Boolean = synchronized(this) {
            val (who, last) = broke
            if (who == "$at $server") return began - last > 0
            broke = "$at $server" to System.nanoTime()
            false
        }
        fun order(): List<String> = synchronized(this) {
            val t = two ?: return listOf(main)
            val lead = if (bad == at) t.first { it != at } else at
            return listOf(lead, t.first { it != lead })
        }
    }

    private val page = Dest(false, kept?.web ?: main)
    private val docs = Dest(true, kept?.files ?: main)
    private fun dest(files: Boolean) = if (files) docs else page

    // a hello that decides something never goes over a connection of before: it may be gone without a word
    private val fresh by lazy {
        client.newBuilder().connectionPool(ConnectionPool(0, 1, TimeUnit.SECONDS))
            .callTimeout(limits.check, TimeUnit.MILLISECONDS).build()
    }
    private val pool = Executors.newCachedThreadPool { r -> Thread(r, "hub-server").apply { isDaemon = true } }
    @Volatile private var over = false

    /** The server the page (Files) goes by now. */
    fun at(files: Boolean): String = dest(files).order()[0]

    /** What a hello of the hub said (its `servers`, null when it named none): remembered at once, the chosen one tried. */
    fun learned(names: List<String>?) {
        val now = Servers.pair(main, names)
        val was = two
        if (now == null) {
            if (was == null) return
            two = null
            for (d in listOf(page, docs)) synchronized(d) { d.at = main; d.bad = null; d.froze.clear(); d.epoch++ }
            save(null)
            return
        }
        two = now
        for (d in listOf(page, docs)) synchronized(d) {
            if (d.at !in now) d.at = main
            if (d.bad !in now) d.bad = null
        }
        if (now != was) keep()
        for (d in listOf(page, docs)) if (d.at != now[0]) probe(d, now[0])
    }

    private fun keep() = synchronized(this) { two?.let { save(Servers.Kept(main, it, page.at, docs.at)) } }

    /** The chosen server leads once the hub answered by it — the page's and Files' each by its own. */
    private fun probe(d: Dest, chosen: String) {
        synchronized(d) { if (d.probing) return; d.probing = true }
        launch({ synchronized(d) { d.probing = false } }) {
            val code = answerOf(alive(d, chosen), limits.check)
            val took = synchronized(d) {
                d.probing = false
                (code != null && code < 500 && two?.get(0) == chosen && d.at != chosen).also { if (it) { d.at = chosen; if (d.bad == chosen) d.bad = null } }
            }
            if (took) { keep(); moved(d.files) }
        }
    }

    /** The hub is shown again, back from the background, another network: a server left behind has its turn again, and no
     *  idle connection of before is used. */
    fun reset() {
        if (two == null) return
        for (d in listOf(page, docs)) synchronized(d) { d.bad = null; d.froze.clear(); d.epoch++ }
        stale = true
    }
    // the idle connections are closed by the next request, on its own thread: closing one writes to the network
    @Volatile private var stale = false

    fun close() {
        over = true
        watch.close()
        pool.shutdownNow()
    }

    /** `server` did not answer while the other one did, in the time `epoch` began. `halfway` — it stopped in the middle of an
     *  answer: a short one passes by it, so its hello does not make it the other one's relief (no to and fro). */
    private fun left(d: Dest, server: String, epoch: Int, halfway: Boolean) {
        val changed = synchronized(d) {
            if (epoch != d.epoch || two?.contains(server) != true) return
            if (halfway) d.froze.add(server)
            (d.bad != server).also { d.bad = server }
        }
        if (changed) moved(d.files)
    }

    // ---- a hello by one server, over a connection of its own

    private val asking = HashMap<String, Future<Int?>>()

    /** The status of the hub's answer to a hello by this server, null — none. Asked once by all who want to know at once. */
    private fun alive(d: Dest, server: String): Future<Int?> = synchronized(asking) {
        val key = "${d.files} $server"
        asking[key] ?: pool.submit(Callable {
            try {
                val r = Request.Builder().url((if (d.files) channel.filesBase else channel.webBase) + "/api/app/hello").header("X-Hub", "1").build()
                fresh.newCall(by(server, r)).execute().use { it.code }
            } catch (e: IOException) {
                null
            } finally {
                synchronized(asking) { asking.remove(key) }   // (after it was put: the lock is held until then)
            }
        }).also { asking[key] = it }
    }

    private fun answerOf(f: Future<Int?>, ms: Long): Int? =
        try { f.get(ms, TimeUnit.MILLISECONDS) } catch (e: TimeoutException) { null } catch (e: ExecutionException) { null }

    /** The other server than `server`, when it may say how the hub is: not one that stopped halfway itself. */
    private fun judge(d: Dest, server: String): String? = synchronized(d) { two?.firstOrNull { it != server && it !in d.froze } }

    /** Whether the hub answers by the other server and not by this one. */
    private fun silentAlone(d: Dest, server: String): Boolean {
        val other = judge(d, server) ?: return false
        val first = alive(d, server)
        if (answerOf(alive(d, other), limits.check) == null) return false
        return answerOf(first, limits.grace) == null
    }

    private fun launch(refused: () -> Unit = {}, work: () -> Unit) {
        try {
            pool.execute { try { work() } catch (e: Exception) { /* closed meanwhile */ } }
        } catch (e: RejectedExecutionException) {
            refused()
        }
    }

    // ---- a request

    /** `req` (made for the main server's address) by `server`: the address alone changes, the Host names the hub as ever. */
    private fun by(server: String, req: Request): Request {
        if (server == main) return req
        val was = req.url
        val host = was.host.removeSuffix(main) + server
        return req.newBuilder().url(was.newBuilder().host(host).build())
            .header("Host", was.host + (channel.dial?.let { ":${it.port}" } ?: "")).build()
    }

    fun execute(files: Boolean, req: Request): Response {
        if (two == null) return client.newCall(req).execute()
        val d = dest(files)
        val order = d.order()
        if (order.size < 2) return client.newCall(req).execute()
        if (stale) { stale = false; client.connectionPool.evictAll() }
        val trip = Trip(d, order, req)
        return try { trip.run() } catch (e: RejectedExecutionException) {
            throw IOException("closed")
        } catch (e: InterruptedException) {
            // the window closed: said as OkHttp says it of a call of its own — a thread that waits only for that would end the app
            Thread.currentThread().interrupt()
            throw InterruptedIOException("closed")
        } finally { trip.end() }
    }

    /** One request on its way by one or both servers: every try runs on its own thread and says here what came of it. */
    private inner class Trip(val d: Dest, val order: List<String>, val req: Request) {
        inner class Try(val server: String, val free: Boolean) {
            @Volatile var opened = false
            @Volatile var written = false      // its body too: from here on the hub is waited for
            var error: IOException? = null
            val call: Call = client.newCall(by(server, req).newBuilder()
                .tag(Once::class.java, Once(repeat) { mine(this) })
                .apply { req.body?.let { method(req.method, Told(it) { written = true }) } }.build())
        }

        private val epoch = synchronized(d) { d.epoch }
        private val began = System.nanoTime()
        private val repeat = Once.repeatable(req)
        private val reads = Once.reads(req)
        private val hello = reads && req.url.encodedPath == HELLO
        private val news = LinkedBlockingQueue<Pair<Try, Any>>()   // OPEN, a Response, an IOException, a verdict (Boolean)
        private val tries = ArrayList<Try>()
        private var owner: Try? = null
        private var ended = false
        private var taken: Try? = null     // the one whose answer is handed on
        private var waited = 0L
        private var judging = false

        /** The connection of `t` is open: may it write the request? The first one alone may, but for one asked beside on
         *  purpose (a read). */
        private fun mine(t: Try): Boolean {
            synchronized(this) {
                if (ended) return false
                if (!t.free) {
                    if (owner == null) owner = t
                    if (owner !== t) return false
                }
            }
            if (!t.opened) {
                t.opened = true
                if (req.body == null) t.written = true
                news.offer(t to OPEN)
            }
            return true
        }

        private fun start(server: String, free: Boolean): Try {
            val t = Try(server, free)
            synchronized(this) { tries.add(t) }
            pool.execute {
                // (whatever it is: a throw on this thread would end the app — `put` throws once the window closed, `offer` never)
                val got: Any = try { t.call.execute() } catch (e: Exception) { e as? IOException ?: IOException(e) }
                val late = synchronized(this) { ended.also { if (!it) news.offer(t to got) } }
                if (late) (got as? Response)?.close()
            }
            return t
        }

        private fun second() = tries.getOrNull(1)

        fun run(): Response {
            start(order[0], false)
            var at = System.nanoTime()
            while (true) {
                val (t, what) = news.poll(limits.tick, TimeUnit.MILLISECONDS) ?: (tries[0] to LOOK)
                if (over) { (what as? Response)?.close(); throw IOException("closed") }   // (nobody looks at the hub any more)
                val now = System.nanoTime()
                waited += limits.step((now - at) / 1_000_000)
                at = now
                when (what) {
                    OPEN -> opened(t)
                    // (one let go a moment ago is cut already: the other one is asked)
                    is Response -> if (t.error == null) return answered(t, what) else what.close()
                    is IOException -> failed(t, what)
                    is Boolean -> { judging = false; waited = 0; if (what) silent(t) }
                    else -> {}
                }
                look()
            }
        }

        private fun opened(t: Try) {
            if (t.free) return
            waited = 0
            for (o in tries) if (o !== t && !o.free) o.call.cancel()
            if (t !== tries[0]) left(d, tries[0].server, epoch, halfway = false)
        }

        private fun answered(t: Try, r: Response): Response {
            // the second one's answer to a hello the first one took and kept silent about
            val o = owner
            if (t.free && hello && o != null && o.error == null) left(d, o.server, epoch, halfway = false)
            taken = t
            return watch.over(r, t.call, { frozen(d, t.server) }, { d.brokeAgain(t.server, epoch, began) }) { halfway ->
                left(d, t.server, epoch, halfway)
            }
        }

        private fun failed(t: Try, e: IOException) {
            if (t.error != null) return
            t.error = e
            if (owner == null) {
                if (second() == null) { start(order[1], false); return }
                if (tries.any { it.error == null }) return
                // neither opened: what the main one says (a changed key is told by it alone), and nothing changes
                throw tries.first { it.server == main }.error!!
            }
            if (!t.free && owner !== t) return   // the one that opened later, or was let go
            // written, and the connection broke before an answer: a read is asked once more, by the other one
            if (reads && tries.none { it.free }) { waited = 0; start(order.first { it != t.server }, true); return }
            if (tries.any { it.error == null && (it.free || it === owner) }) return   // the other one is still asked
            throw owner!!.error ?: e
        }

        /** Neither server opened in Limits.opening (one silent inside TLS would hold it for good: a handshake has no end of its
         *  own). It ends as never sent, so no connection may write it from here on — unless one opened at this very moment. */
        private fun unopened() {
            synchronized(this) { if (owner != null) return; ended = true }
            // (a changed key is told by the main one alone)
            throw tries.firstOrNull { it.server == main }?.error ?: SocketTimeoutException("connect: neither server opened")
        }

        /** What a wait has come to. */
        private fun look() {
            val o = owner
            if (o == null) {
                if (waited >= limits.opening) unopened()
                if (waited >= limits.open && second() == null) start(order[1], false)
                return
            }
            if (o.error != null) {   // the second one alone is asked now: a read has no end of its own, nor has a handshake
                if (waited >= limits.alone) throw HubCut("no answer by either server")
                return
            }
            if (!o.written) { waited = 0; return }
            if (tries.any { it.free }) return
            val other = order.first { it != o.server }
            if (hello) {
                if (waited >= limits.hello) start(other, true)
            } else if (waited >= limits.first && !judging) {
                judging = true
                launch { news.offer(o to silentAlone(d, o.server)) }
            }
        }

        /** The hub answers by the other server and not by this one: the request will not come back. */
        private fun silent(t: Try) {
            if (owner !== t || t.error != null) return
            left(d, t.server, epoch, halfway = false)
            val e = HubCut("no answer by its server")
            if (!reads) { t.call.cancel(); throw e }
            t.error = e
            t.call.cancel()
            waited = 0
            start(order.first { it != t.server }, true)
        }

        /** Whatever is still on its way has nobody to wait for it. */
        fun end() {
            val left = synchronized(this) { ended = true; news.toList() to tries.toList() }
            for ((_, w) in left.first) (w as? Response)?.close()
            for (t in left.second) if (t !== taken) t.call.cancel()
        }
    }

    // ---- an answer on its way

    private val watch = AnswerWatch(limits)

    /** An answer by this server stopped: whether the hub answers by the other one (then it is this server's doing). */
    private fun frozen(d: Dest, server: String): Boolean {
        val other = judge(d, server) ?: return false
        // (a hub whose page is out says 502 by both: nobody's relief)
        return !over && (answerOf(alive(d, other), limits.check) ?: 500) < 500
    }

    /** The request's body, saying when it is all written: a long upload is not a hub that keeps silent. */
    private class Told(private val body: RequestBody, private val done: () -> Unit) : RequestBody() {
        override fun contentType() = body.contentType()
        override fun contentLength() = body.contentLength()
        override fun isOneShot() = body.isOneShot()
        override fun writeTo(sink: BufferedSink) {
            body.writeTo(sink)
            done()
        }
    }

    companion object {
        const val HELLO = "/api/app/hello"
        private val OPEN = Any()   // news of a Trip: a connection is open
        private val LOOK = Any()   // ... nothing came in Limits.tick
    }
}
