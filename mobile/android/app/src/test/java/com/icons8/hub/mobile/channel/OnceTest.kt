package com.icons8.hub.mobile.channel

import com.icons8.hub.mobile.channel.TwoServers.Mode
import java.io.IOException
import java.net.Socket
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import javax.net.SocketFactory
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** A change goes to the hub once, whatever breaks on its way (Once). OkHttp by itself writes a request again when the
 *  kept connection it went by breaks with no answer — the hub may have done it by then. */
class OnceTest {
    private val hub = TwoServers()

    @After
    fun stop() = hub.close()

    private fun OkHttpClient.ask(method: String, id: String? = null) = newCall(Request.Builder().url(hub.channel.webBase + "/api/act")
        .method(method, if (method == "GET") null else "{}".toRequestBody())
        .apply { id?.let { header("X-Hub-Client-Id", it) } }.build()).execute().use { it.code }

    /** How often the hub got the request whose answer is lost on a connection that served before. */
    private fun sent(method: String, id: String? = null): Int {
        val c = hub.client()
        assertEquals(200, c.ask("GET"))
        hub.seen.clear()
        hub.set(hub.s1, Mode.LOSE)
        val e = assertThrows(IOException::class.java) { c.ask(method, id) }
        if (method != "GET" && id == null) assertFalse("$e", HubPaths.unsent(e))
        return hub.lines().count { it == "$method /api/act" }
    }

    @Test
    fun `a change is written once`() {
        assertEquals(1, sent("POST"))
        hub.set(hub.s1, Mode.UP)
        assertEquals(1, sent("DELETE"))
    }

    @Test
    fun `a change right after the hub closed the kept connections goes by a new one, once`() {
        val c = hub.client()
        val open = (1..3).map { c.newCall(Request.Builder().url(hub.channel.webBase + "/$it").build()).execute() }
        open.forEach { it.close() }   // three of them kept
        hub.seen.clear()
        hub.drop()
        Thread.sleep(200)
        assertEquals(200, c.ask("POST"))
        assertEquals(listOf("POST /api/act"), hub.lines())
    }

    @Test
    fun `a read, and the owner's words with their number, are written again`() {
        // (how many times is OkHttp's own affair)
        assertTrue(sent("GET") > 1)
        hub.set(hub.s1, Mode.UP)
        assertTrue(sent("POST", "abcdefgh12") > 1)
    }

    @Test
    fun `the window closed while a connection opens - an end every caller knows`() {
        val opening = CountDownLatch(1)
        val never = CountDownLatch(1)
        val stuck = object : SocketFactory() {
            override fun createSocket(): Socket { opening.countDown(); never.await(); throw IOException("over") }
            override fun createSocket(h: String?, p: Int) = createSocket()
            override fun createSocket(h: String?, p: Int, l: java.net.InetAddress?, lp: Int) = createSocket()
            override fun createSocket(h: java.net.InetAddress?, p: Int) = createSocket()
            override fun createSocket(h: java.net.InetAddress?, p: Int, l: java.net.InetAddress?, lp: Int) = createSocket()
        }
        val c = hub.client().newBuilder().socketFactory(stuck).build()
        var end: Throwable? = null
        var told = false
        val t = Thread {
            try { c.ask("GET") } catch (e: Throwable) { end = e; told = Thread.currentThread().isInterrupted }
        }.apply { isDaemon = true; start() }
        try {
            assertTrue(opening.await(5, TimeUnit.SECONDS))
            t.interrupt()
            t.join(5000)
            assertTrue("$end", end is IOException)
            assertTrue("the thread still knows it is to end", told)
        } finally {
            never.countDown()
        }
    }
}
