package com.icons8.hub.mobile.channel

import com.icons8.hub.mobile.channel.TwoServers.Mode
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okio.BufferedSink
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** One hub at two servers (hub spec d4690251 §2), each of them down, silent or stopping halfway, over real TLS. */
class ServerPathsTest {
    private val hub = TwoServers()
    private val s1 = hub.s1
    private val e1 = hub.e1
    private val limits = Servers.Limits(open = 500, hello = 500, first = 700, rest = 700, grace = 500, check = 3000, tick = 50, module = 4000, alone = 1500)
    @Volatile private var kept: Servers.Kept? = null
    private val moves = java.util.concurrent.ConcurrentLinkedQueue<Boolean>()
    private val made = ArrayList<ServerPaths>()

    @After
    fun stop() {
        made.forEach { it.close() }
        hub.close()
    }

    private fun paths(kept: Servers.Kept? = null, client: OkHttpClient = hub.client()) =
        ServerPaths(hub.channel, client, kept, limits, { this.kept = it }, { moves.add(it) }).also { made.add(it) }

    /** a phone that goes by Europe already */
    private fun moved() = paths(Servers.Kept(s1, listOf(e1, s1), e1, e1))

    private fun req(path: String, files: Boolean = false) =
        Request.Builder().url((if (files) hub.channel.filesBase else hub.channel.webBase) + path).header("X-Hub", "1")

    private fun ServerPaths.get(path: String, files: Boolean = false): String =
        execute(files, req(path, files).build()).use { it.body.string() }

    private fun ServerPaths.post(path: String = "/api/act", id: String? = null): Response =
        execute(false, req(path).post("{}".toRequestBody()).apply { id?.let { header("X-Hub-Client-Id", it) } }.build())

    private fun until(what: String, ms: Long = 8000, ok: () -> Boolean) {
        val end = System.currentTimeMillis() + ms
        while (!ok()) {
            if (System.currentTimeMillis() > end) throw AssertionError("timed out: $what; seen ${hub.seen}")
            Thread.sleep(20)
        }
    }

    private fun <T> took(work: () -> T): Pair<T, Long> {
        val t = System.nanoTime()
        return work() to (System.nanoTime() - t) / 1_000_000
    }

    // ---- which server leads

    @Test
    fun `the chosen server leads after a hello of its own, the page and Files each`() {
        val p = paths()
        assertEquals("ok", p.get("/a"))
        assertEquals(listOf("GET /a"), hub.lines(s1))
        p.learned(listOf(e1, s1))
        until("both by Europe") { p.at(false) == e1 && p.at(true) == e1 }
        assertEquals(setOf(false, true), hub.seen.filter { it.server == e1 && it.line == "GET /api/app/hello" }.map { it.files }.toSet())
        until("remembered") { kept == Servers.Kept(s1, listOf(e1, s1), e1, e1) }
        assertEquals(setOf(false, true), moves.toSet())
        p.get("/b")
        p.get("/c", files = true)
        val b = hub.seen.first { it.line == "GET /b" }
        // the address alone is another one: the Host and the cookies are the hub's own
        assertEquals(e1, b.server)
        assertEquals("${hub.route}.$s1:${hub.channel.dial!!.port}", b.host)
        assertEquals("by=$s1", b.cookie)
        assertEquals("${hub.route}-f.$s1:${hub.channel.dial!!.port}", hub.seen.first { it.line == "GET /c" }.host)
    }

    @Test
    fun `the list is kept at once, a server that does not answer leads nothing`() {
        hub.set(e1, Mode.DOWN)
        val p = paths()
        p.learned(listOf(e1, s1))
        assertEquals("the way back is known before any answer of it", Servers.Kept(s1, listOf(e1, s1), s1, s1), kept)
        until("tried") { hub.dialed.count { it == e1 } >= 2 }
        Thread.sleep(200)
        assertEquals(s1, p.at(false))
        hub.set(e1, Mode.UP)
        p.reset()
        p.learned(listOf(e1, s1))   // the hub shown again: it says so again
        until("by Europe") { p.at(false) == e1 }
    }

    @Test
    fun `Files down at the chosen server - the page goes by it, Files stays`() {
        hub.set(e1, Mode.DOWN, files = true)
        val p = paths()
        p.learned(listOf(e1, s1))
        until("the page by Europe") { p.at(false) == e1 }
        assertEquals("ok", p.get("/f", files = true))
        assertEquals(s1, hub.seen.first { it.line == "GET /f" }.server)
        assertEquals(s1, p.at(true))
        until("remembered") { kept?.web == e1 && kept?.files == s1 }
    }

    @Test
    fun `hello with no servers - the list is forgotten, the server of the pairing alone`() {
        val p = moved()
        p.learned(null)
        assertNull(kept)
        assertEquals(s1, p.at(false))
        hub.set(s1, Mode.DOWN)
        assertThrows(IOException::class.java) { p.get("/a") }
        assertEquals(emptyList<String>(), hub.dialed.filter { it == e1 })
    }

    @Test
    fun `another choice does not wake a server that is down, while the chosen one is tried or after`() {
        hub.set(e1, Mode.HANG)
        val p = moved()
        assertEquals("ok", p.get("/a"))
        assertEquals(s1, p.at(false))
        hub.loaded = 700   // the hello of the chosen one takes a while
        p.learned(listOf(s1, e1))
        assertEquals("while it is tried", s1, p.at(false))
        until("the chosen one leads") { kept?.web == s1 }
        assertEquals(s1, p.at(false))
    }

    @Test
    fun `back to the first choice`() {
        val p = moved()
        p.learned(listOf(s1, e1))
        until("by the US") { p.at(false) == s1 && p.at(true) == s1 }
        until("remembered") { kept == Servers.Kept(s1, listOf(s1, e1), s1, s1) }
    }

    @Test
    fun `a server of another domain is never dialed`() {
        val p = paths()
        p.learned(listOf("e1.evil.test", s1))
        assertNull(kept)
        assertEquals("ok", p.get("/a"))
        assertEquals(s1, p.at(false))
    }

    // ---- a connection that does not open

    @Test
    fun `a server the hub is not at - a change goes once, by the other`() {
        hub.set(e1, Mode.DOWN)
        val p = moved()
        p.post().close()
        assertEquals(listOf("POST /api/act"), hub.lines())
        assertEquals(listOf("POST /api/act"), hub.lines(s1))
        assertEquals("the other one leads now", s1, p.at(false))
        assertEquals("the page alone", e1, p.at(true))
        p.reset()   // the hub shown again: it has its turn
        assertEquals(e1, p.at(false))
    }

    @Test
    fun `silence inside TLS - the other one opens beside, a change goes once`() {
        hub.set(e1, Mode.HANG)
        val p = moved()
        val (_, ms) = took { p.post().close() }
        assertTrue("$ms ms", ms in 450..3000)
        hub.set(e1, Mode.UP)     // the first connection opens after all: it was let go, nothing is written to it
        Thread.sleep(400)
        assertEquals(listOf("POST /api/act"), hub.lines())
        assertEquals(s1, p.at(false))
    }

    @Test
    fun `a slow opening is not given up, and changes nothing`() {
        hub.set(e1, Mode.HANG)
        hub.set(s1, Mode.HANG)
        val p = moved()
        val t = thread { Thread.sleep(1200); hub.set(e1, Mode.UP) }
        p.post().close()
        t.join()
        assertEquals("the first one, opened late", listOf("POST /api/act"), hub.lines(e1))
        hub.set(s1, Mode.UP)
        Thread.sleep(300)
        assertEquals(listOf("POST /api/act"), hub.lines())
        assertEquals(e1, p.at(false))
    }

    @Test
    fun `neither opens - the failure of the pairing's own server, the order as it was`() {
        hub.set(e1, Mode.DOWN)
        hub.set(s1, Mode.DOWN)
        val p = moved()
        assertThrows(IOException::class.java) { p.post() }
        assertEquals(emptyList<String>(), hub.lines())
        assertEquals(e1, p.at(false))
    }

    @Test
    fun `both silent inside TLS - the opening has one end for the two of them, and nothing was sent`() {
        val p = ServerPaths(hub.channel, hub.client(), Servers.Kept(s1, listOf(e1, s1), e1, e1),
            Servers.Limits(open = 500, opening = 1500, tick = 50)).also { made.add(it) }
        hub.set(s1, Mode.HANG)
        for (first in listOf(Mode.HANG, Mode.DOWN)) {   // the first refused: the second one has what is left
            hub.set(e1, first)
            val (e, ms) = took { assertThrows(IOException::class.java) { p.post() } }
            assertTrue("$first: $ms ms", ms in 1400..2500)
            assertTrue("$first: $e", HubPaths.unsent(e))
        }
        assertEquals(emptyList<String>(), hub.lines())
        assertEquals("neither is left behind", e1, p.at(false))
    }

    @Test
    fun `a server that opens as the opening ends - what is said to be unsent was not written`() {
        val p = ServerPaths(hub.channel, hub.client(), Servers.Kept(s1, listOf(e1, s1), e1, e1),
            Servers.Limits(open = 100, opening = 400, tick = 20)).also { made.add(it) }
        for (i in 0 until 12) {
            hub.set(e1, Mode.HANG)
            hub.set(s1, Mode.HANG)
            hub.drop()
            val t = thread { Thread.sleep(370L + 5 * i); hub.set(e1, Mode.UP); hub.set(s1, Mode.UP) }
            val unsent = try { p.post("/api/act$i").close(); false } catch (e: IOException) { HubPaths.unsent(e) }
            t.join()
            Thread.sleep(150)
            assertEquals("$i: unsent $unsent", if (unsent) 0 else 1, hub.lines().count { it == "POST /api/act$i" })
        }
    }

    @Test
    fun `the main server says the key is another one, the other is silent - the key is what is said`() {
        val other = Channel(hub.route, s1, "A".repeat(43), hub.channel.dial)
        hub.set(e1, Mode.HANG)
        val p = ServerPaths(other, HubClient.build(other, null, hub.jar), Servers.Kept(s1, listOf(e1, s1), e1, e1),
            Servers.Limits(open = 200, opening = 800, tick = 50)).also { made.add(it) }
        val e = assertThrows(IOException::class.java) { p.get("/a") }
        assertTrue("$e", generateSequence(e as Throwable) { it.cause }.any { it is PinMismatch })
    }

    @Test
    fun `the second one down later - back to the one left behind, though its turn has not come`() {
        hub.set(e1, Mode.DOWN)
        val p = moved()
        assertEquals("ok", p.get("/a"))
        hub.set(e1, Mode.UP)
        hub.set(s1, Mode.DOWN)
        hub.drop()
        assertEquals("ok", p.get("/b"))
        assertEquals(listOf("GET /b"), hub.lines(e1))
    }

    // ---- a request with no answer

    @Test
    fun `hello with no answer - the same by the second, the first answer is taken`() {
        hub.set(e1, Mode.MUTE)
        val p = moved()
        val (r, ms) = took { p.get("/api/app/hello") }
        assertTrue(r, r.contains("\"v\":1"))
        assertTrue("$ms ms", ms in 450..3000)
        assertEquals(s1, p.at(false))
    }

    @Test
    fun `a read with no answer waits, then goes by the second, once the hub is known to answer there`() {
        hub.set(e1, Mode.MUTE)
        val p = moved()
        assertEquals("ok", p.get("/a"))
        assertEquals(listOf("GET /a"), hub.lines(s1).filter { it != "GET /api/app/hello" })
        assertEquals(s1, p.at(false))
    }

    @Test
    fun `a change with no answer is never sent again`() {
        hub.set(e1, Mode.MUTE)
        val p = moved()
        val e = assertThrows(IOException::class.java) { p.post() }
        assertTrue("$e", e is AnswerLost || e is HubCut)
        assertFalse(HubPaths.unsent(e))
        Thread.sleep(300)
        assertEquals(1, hub.lines().count { it == "POST /api/act" })
        assertEquals("what comes next goes by the other", s1, p.at(false))
    }

    @Test
    fun `a slow hub loses nothing and changes no server`() {
        hub.slow = 3500   // five times the limit
        val p = moved()
        p.post().use { assertEquals("ok", it.body.string()) }
        assertEquals(1, hub.lines().count { it == "POST /api/act" })
        assertEquals("ok", p.get("/a"))
        assertEquals(1, hub.lines().count { it == "GET /a" })
        assertEquals(e1, p.at(false))
        assertTrue(moves.isEmpty())
    }

    @Test
    fun `a hub with no processor time is slow by both - no server is changed`() {
        hub.loaded = 700   // every handshake and hello is later than the limits that open the second
        hub.slow = 1500
        val p = moved()
        repeat(3) { assertEquals("ok", p.get("/a$it")) }
        assertEquals(e1, p.at(false))
        assertEquals(listOf("GET /a0", "GET /a1", "GET /a2"), hub.lines().filter { it != "GET /api/app/hello" })
    }

    @Test
    fun `both silent - the request waits, nothing is changed, and the answer is taken when it comes`() {
        hub.set(e1, Mode.HANG)
        hub.set(s1, Mode.HANG)
        val p = moved()
        val t = thread { Thread.sleep(2500); hub.set(e1, Mode.UP); hub.set(s1, Mode.UP) }
        assertEquals("ok", p.get("/a"))
        t.join()
    }

    @Test
    fun `the answer lost on the way - a read is asked by the other, a change is not`() {
        hub.set(e1, Mode.LOSE)
        val p = moved()
        assertEquals("ok", p.get("/a"))
        assertEquals(listOf("GET /a"), hub.lines(s1))
        assertThrows(IOException::class.java) { p.post() }
        assertEquals(1, hub.lines().count { it == "POST /api/act" })
        assertEquals("one lost answer moves nothing", e1, p.at(false))
    }

    /** A body that takes a while to write: an upload over a thin line. */
    private class Slow(private val ms: Long) : RequestBody() {
        override fun contentType() = null
        override fun contentLength() = 4L
        override fun writeTo(sink: BufferedSink) { sink.writeUtf8("{}"); sink.flush(); Thread.sleep(ms); sink.writeUtf8("{}") }
    }

    @Test
    fun `a long upload is not a silent hub`() {
        val p = moved()
        p.execute(false, req("/api/upload").post(Slow(2000)).build()).use { assertEquals(200, it.code) }
        assertEquals("no hello was asked beside it", listOf("POST /api/upload"), hub.lines())
    }

    // ---- an answer that stops halfway

    @Test
    fun `an answer that stops halfway is cut, not pieced together, and the next one goes by the other`() {
        hub.set(e1, Mode.STALL)
        val p = moved()
        val r = p.execute(false, req("/big").build())
        val got = java.io.ByteArrayOutputStream()
        val e = assertThrows(IOException::class.java) { r.body.byteStream().copyTo(got) }
        assertTrue("$e", e is HubCut)
        assertTrue("${got.size()}", got.size() in 1..1000)
        assertEquals(1, hub.lines().count { it == "GET /big" })
        assertEquals(s1, p.at(false))
        assertEquals(TwoServers.BIG, p.get("/big"))
    }

    @Test
    fun `a module that thinks halfway is waited for as long as the hub waits for it`() {
        hub.thinks = 2200
        val p = moved()
        for (path in listOf("/api/mod/reports/file", "/mod/reports/view/", "/made")) assertEquals(path, "ok", p.get(path))
        assertEquals("its server leads on", e1, p.at(false))
    }

    @Test
    fun `a module's answer that stopped for good is cut all the same`() {
        hub.set(e1, Mode.STALL)
        val p = moved()
        val (e, ms) = took { assertThrows(IOException::class.java) { p.get("/api/mod/reports/big") } }
        assertTrue("$e", e is HubCut)
        assertTrue("$ms", ms in 3500..8000)
        assertEquals(s1, p.at(false))
    }

    @Test
    fun `a file of a module's plugin is the hub's own answer`() {
        hub.set(e1, Mode.STALL)
        val p = moved()
        val (_, ms) = took { assertThrows(IOException::class.java) { p.get("/mod/todo/web/big") } }
        assertTrue("$ms", ms < 3000)
    }

    @Test
    fun `the first server lost the answer, the second one takes the read and is silent - it ends`() {
        for (m in listOf(Mode.MUTE, Mode.HANG)) {
            hub.set(e1, Mode.LOSE)
            hub.set(s1, m)
            val p = moved()
            val (e, ms) = took { assertThrows(IOException::class.java) { p.get("/a") } }
            assertTrue("$m $e", e is HubCut)
            assertTrue("$m $ms", ms in 1200..6000)
        }
    }

    /** What came of an answer before it broke off. */
    private fun broken(p: ServerPaths, path: String, dest: String = if (path == "/page") "document" else "empty"): String {
        val got = java.io.ByteArrayOutputStream()
        val r = req(path).header("Sec-Fetch-Dest", dest).build()
        val e = assertThrows(IOException::class.java) { p.execute(false, r).use { it.body.byteStream().copyTo(got) } }
        assertTrue("$e", e is HubCut)
        assertFalse("written, and half answered", HubPaths.unsent(e))
        return got.toString()
    }

    @Test
    fun `a page its server broke off holds nothing of the server's own, and is asked for by the other at once`() {
        for (how in listOf(Mode.BREAK, Mode.REFUSE)) {
            hub.set(e1, how)
            val p = moved()
            val half = broken(p, "/page")
            assertEquals("$how: ${half.length} of the page's own", "", half.replace("x", ""))
            assertTrue("$how: ${half.length}", half.length <= 1000)
            // by the time its window hears of it: it loads the page anew there and then
            assertEquals("$how", s1, p.at(false))
            assertEquals("$how", TwoServers.BIG, p.get("/page"))
        }
    }

    @Test
    fun `any other answer broken off is over at once, and one break moves nothing`() {
        hub.set(e1, Mode.BREAK)
        val p = moved()
        broken(p, "/page", dest = "empty")   // a piece of HTML the page got by itself
        Thread.sleep(300)
        assertEquals("nobody asks for it but the page itself", listOf("GET /page"), hub.lines())
        assertEquals(e1, p.at(false))
        broken(p, "/big")
        until("the second break: the other one leads") { p.at(false) == s1 }
        assertEquals(TwoServers.BIG, p.get("/big"))
    }

    @Test
    fun `answers that went down together are one break`() {
        hub.set(e1, Mode.STALL)
        val p = moved()
        val under = List(3) { p.execute(false, req("/big").build()) }
        hub.set(e1, Mode.UP)   // each of them closed there, one after another
        for (r in under) assertThrows(IOException::class.java) { r.body.bytes() }
        Thread.sleep(300)
        assertEquals(e1, p.at(false))
        assertEquals("nothing was asked of the other server", emptyList<String>(), hub.lines(s1))
    }

    @Test
    fun `a stream let go by the app itself, or a module's with nothing to say, is no break`() {
        val p = moved()
        repeat(3) {
            val r = p.execute(false, req("/events").build())
            val t = thread { try { r.body.bytes() } catch (e: Exception) { /* closed below */ } }
            Thread.sleep(150)
            r.close()
            hub.say.put("")   // (the stand's end of it goes too)
            t.join(3000)
        }
        repeat(3) { ended(p, "") }
        hub.say.clear()
        Thread.sleep(300)
        assertEquals("nothing was asked of the other server", emptyList<String>(), hub.lines(s1))
        assertEquals(e1, p.at(false))
    }

    @Test
    fun `a break before the hub was shown again does not count with one after it`() {
        hub.set(e1, Mode.BREAK)
        val p = moved()
        broken(p, "/big")
        p.reset()
        broken(p, "/big")
        Thread.sleep(300)
        assertEquals(e1, p.at(false))
    }

    /** A stream that said `what`, then its server closed it. */
    private fun ended(p: ServerPaths, what: String) {
        hub.say.put(what)
        hub.say.put("")
        try { p.execute(false, req("/events").build()).use { it.body.bytes() } } catch (e: IOException) { /* or as its end */ }
    }

    @Test
    fun `a state its server breaks off time after time comes by the other, a stream that ends between its events stays`() {
        val p = moved()
        repeat(3) { ended(p, "data: 1\n\n") }
        Thread.sleep(300)
        assertEquals(e1, p.at(false))
        assertEquals("nothing was asked of the other server", emptyList<String>(), hub.lines(s1))
        ended(p, "event: snapshot\ndata: {\"half")
        Thread.sleep(300)
        assertEquals(e1, p.at(false))
        ended(p, "event: snapshot\ndata: {\"half")
        until("the other one leads") { p.at(false) == s1 }
    }

    @Test
    fun `the other server's answer after the page went to be loaded anew moves nothing`() {
        val p = moved()
        p.get("/a")          // (its connection is kept: only the other one's handshake is slow)
        hub.set(e1, Mode.BREAK)
        hub.loaded = 500     // its hello is there in 1 s, the page waits for 0.5 s
        broken(p, "/page")
        until("it answered") { hub.lines(s1).contains("GET /api/app/hello") }
        Thread.sleep(800)
        assertEquals(e1, p.at(false))
        assertTrue(moves.isEmpty())
    }

    @Test
    fun `a page broken off with the other server silent waits for it no longer than a hello does`() {
        hub.set(e1, Mode.BREAK)
        hub.set(s1, Mode.HANG)
        val p = moved()
        val (_, ms) = took { broken(p, "/page") }
        assertTrue("$ms ms", ms in 450..2000)   // (a hello that decides something has 3 s here)
        assertEquals(e1, p.at(false))
    }

    @Test
    fun `broken off by both, or with nobody to go by - no to and fro`() {
        hub.set(e1, Mode.BREAK)
        hub.set(s1, Mode.BREAK)
        val p = moved()
        broken(p, "/page")
        assertEquals(s1, p.at(false))
        broken(p, "/page")
        assertEquals("the one that broke off is no relief", s1, p.at(false))
        hub.set(s1, Mode.DOWN)
        val alone = moved()
        broken(alone, "/page")
        assertEquals("the hub does not answer by the other", e1, alone.at(false))
    }

    @Test
    fun `an answer that goes on while the other server is asked is not cut, and its server leads on`() {
        val p = moved()
        val r = p.execute(false, req("/events").build())
        val i = r.body.byteStream()
        hub.say.put("event: a\ndata: ")
        hub.loaded = 700   // the other server's hello takes 1.4 s: from 0.7 s to 2.1 s
        thread { Thread.sleep(1300); hub.say.put("1\n\n") }
        val got = StringBuilder()
        while (!got.endsWith("\n\n")) got.append(i.read().toChar())
        Thread.sleep(1500)
        assertTrue("the other one was asked", hub.lines(s1).contains("GET /api/app/hello"))
        assertEquals(e1, p.at(false))
        assertTrue(moves.isEmpty())
        r.close()
    }

    @Test
    fun `a stream whose lines end with CR LF is silent between its events too`() {
        val p = moved()
        val r = p.execute(false, req("/events").build())
        val i = r.body.byteStream()
        hub.say.put("data: 1\r\n\r")
        hub.say.put("\n")
        thread { Thread.sleep(2000); hub.say.put("data: 2\r\n\r\n") }
        assertEquals("data: 1\r\n\r\ndata: 2\r\n\r\n", String(ByteArray(22) { i.read().toByte() }))
        assertEquals("nothing was asked of the other server", emptyList<String>(), hub.lines(s1))
        r.close()
    }

    @Test
    fun `an answer nobody reads is not a stopped one - a video on pause`() {
        val p = moved()
        val r = p.execute(false, req("/big").build())
        val i = r.body.byteStream()
        i.read()
        Thread.sleep(2000)
        assertEquals(TwoServers.BIG.length - 1, i.readBytes().size)
        assertEquals(listOf("GET /big"), hub.lines())
        assertEquals(e1, p.at(false))
    }

    @Test
    fun `an answer that stops at both is not cut from the only one there is`() {
        hub.set(e1, Mode.STALL)
        hub.set(s1, Mode.HANG)
        val p = moved()
        val r = p.execute(false, req("/big").build())
        val t = thread { try { r.body.bytes() } catch (e: IOException) { /* closed below */ } }
        Thread.sleep(2500)
        assertTrue("it waits on", t.isAlive)
        assertEquals(e1, p.at(false))
        r.close()
    }

    @Test
    fun `a server that stopped halfway is no judge of the other one`() {
        hub.set(e1, Mode.STALL)
        hub.set(s1, Mode.STALL)
        val p = moved()
        assertThrows(IOException::class.java) { p.get("/big") }
        assertEquals(s1, p.at(false))
        val r = p.execute(false, req("/big").build())
        val t = thread { try { r.body.bytes() } catch (e: IOException) { /* closed below */ } }
        Thread.sleep(2000)
        assertTrue("no to and fro between the two", t.isAlive)
        assertEquals(s1, p.at(false))
        r.close()
    }

    @Test
    fun `a server that did not answer a hello is the other one's relief once it answers one`() {
        hub.set(e1, Mode.MUTE)
        val p = moved()
        p.get("/api/app/hello")
        assertEquals(s1, p.at(false))
        hub.set(s1, Mode.STALL)
        val still = p.execute(false, req("/big").build())
        val t = thread { try { still.body.bytes() } catch (e: IOException) { /* closed below */ } }
        Thread.sleep(2000)
        assertTrue("silent to a hello, it is no relief", t.isAlive)
        still.close()
        hub.set(e1, Mode.UP)
        assertThrows(HubCut::class.java) { p.get("/big") }
        assertEquals(e1, p.at(false))
    }

    @Test
    fun `the page's stream past its limit ends at once, its server is asked about beside`() {
        val p = moved()
        val r = p.execute(false, req("/events").tag(Silence::class.java, Silence(1)).build())
        hub.say.put(": ping\n\n")
        hub.loaded = 1000   // the other server takes a second or two to say how the hub is
        val (_, ms) = took { assertThrows(IOException::class.java) { r.body.bytes() } }
        assertTrue("$ms ms", ms in 900..2800)   // (waited for that answer too, it would be 3 s and more)
        assertEquals("not known yet", e1, p.at(false))
        until("known") { p.at(false) == s1 }
    }

    @Test
    fun `an event stream may be silent between its events, not inside one`() {
        val p = moved()
        val r = p.execute(false, req("/events").build())
        val i = r.body.byteStream()
        hub.say.put("event: a\ndata: 1\n\n")
        val room = ByteArray(100)
        assertEquals("event: a\ndata: 1\n\n", String(room, 0, i.read(room)))
        thread { Thread.sleep(2000); hub.say.put(": ping\n\n"); hub.say.put("event: b\nda") }
        assertEquals(": ping\n\n", String(room, 0, i.read(room, 0, 8)))
        assertEquals(e1, p.at(false))
        assertThrows(IOException::class.java) { while (i.read(room) >= 0) { /* the half */ } }
        assertEquals(s1, p.at(false))
    }

    @Test
    fun `a big first state over a slow network comes to its end - silence is counted, not the time it takes`() {
        val p = moved()
        val r = p.execute(false, req("/events").build())
        val parts = 12
        thread {
            hub.say.put("event: snapshot\ndata: ")
            repeat(parts) { Thread.sleep(250); hub.say.put("part$it ") }   // 3 s: over four times the limit of a silence
            hub.say.put("\n\n")
            hub.say.put("")
        }
        assertEquals("event: snapshot\ndata: " + (0 until parts).joinToString("") { "part$it " } + "\n\n", r.body.string())
        assertEquals(listOf("GET /events"), hub.lines())
        assertEquals(e1, p.at(false))
    }

    // ---- the hub's own server alone

    @Test
    fun `a hub of one server is asked as ever - by nobody else, with no limits of these`() {
        hub.slow = 1500
        val p = paths()
        assertEquals("ok", p.get("/a"))
        assertEquals(listOf("GET /a"), hub.lines())
        hub.slow = 0
        hub.set(s1, Mode.DOWN)
        hub.drop()
        assertThrows(IOException::class.java) { p.get("/b") }
        assertFalse(hub.dialed.contains(e1))
    }

    /** What `work`, on a thread interrupted while it waits (the window's pool is shut down), ends with. */
    private fun interrupted(ready: () -> Boolean, work: () -> Unit): Throwable? {
        var end: Throwable? = null
        val t = thread { try { work() } catch (e: Throwable) { end = e } }
        until("waits", ok = ready)
        t.interrupt()
        t.join(TimeUnit.SECONDS.toMillis(5))
        assertFalse(t.isAlive)
        return end
    }

    @Test
    fun `the window closed while a request waits - an end every caller knows, nothing that ends the app`() {
        hub.set(e1, Mode.MUTE)
        hub.set(s1, Mode.MUTE)
        val p = moved()
        val end = interrupted({ hub.lines().contains("POST /api/act") }) { p.post(id = "1").close() }
        assertTrue("$end", end is IOException)
        assertEquals(1, hub.lines().count { it == "POST /api/act" })
    }

    @Test
    fun `the window closed while a broken page waits for word of the other server - the same`() {
        val slow = Servers.Limits(open = 500, hello = 60_000, first = 700, rest = 700, grace = 500, check = 60_000, tick = 50, module = 4000, alone = 1500)
        hub.set(e1, Mode.BREAK)
        hub.set(s1, Mode.MUTE)
        val p = ServerPaths(hub.channel, hub.client(), Servers.Kept(s1, listOf(e1, s1), e1, e1), slow, { kept = it }, { moves.add(it) }).also { made.add(it) }
        val end = interrupted({ hub.lines(s1).contains("GET /api/app/hello") }) {
            p.execute(false, req("/page").header("Sec-Fetch-Dest", "document").build()).use { it.body.string() }
        }
        assertTrue("$end", end is IOException)
    }

    @Test
    fun `closed - a request under way ends`() {
        hub.set(e1, Mode.MUTE)
        hub.set(s1, Mode.MUTE)
        val p = moved()
        var end: Throwable? = null
        val t = thread { try { p.get("/a") } catch (e: Throwable) { end = e } }
        until("asked") { hub.lines().contains("GET /a") }
        p.close()
        t.join(TimeUnit.SECONDS.toMillis(5))
        assertFalse(t.isAlive)
        assertTrue("$end", end is IOException)
    }

    @Test
    fun `closed while a request waits - nothing is thrown on a thread nobody watches, which ends the app`() {
        hub.set(e1, Mode.MUTE)
        hub.set(s1, Mode.MUTE)
        val thrown = java.util.concurrent.ConcurrentLinkedQueue<String>()
        val was = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e -> thrown.add("${t.name}: $e") }
        try {
            val client = hub.client()
            val p = paths(Servers.Kept(s1, listOf(e1, s1), e1, e1), client)
            val t = thread { try { p.post(id = "1").close() } catch (e: Throwable) { /* its end is the tests' above */ } }
            until("asked") { hub.lines().contains("POST /api/act") }
            Thread.sleep(200)
            p.close()                          // its threads are interrupted …
            client.dispatcher.cancelAll()      // … and the call on its way ends: what came of it is still said
            t.join(TimeUnit.SECONDS.toMillis(5))
            until("its threads ended") { Thread.getAllStackTraces().keys.none { it.name == "hub-server" && it.isAlive && it.stackTrace.any { f -> f.className.contains("ServerPaths") } } }
            assertEquals(emptyList<String>(), thrown.toList())
        } finally {
            Thread.setDefaultUncaughtExceptionHandler(was)
        }
    }
}
