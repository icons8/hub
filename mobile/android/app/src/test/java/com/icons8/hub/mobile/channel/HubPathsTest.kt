package com.icons8.hub.mobile.channel

import java.io.IOException
import java.net.InetAddress
import java.net.ServerSocket
import java.util.concurrent.ConcurrentLinkedQueue
import javax.net.SocketFactory
import okhttp3.CookieJar
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The two ways of one hub (HubPaths) against a stand-in hub on this machine: plain HTTP on the direct port (the TLS and
 * the pin are the channel's own tests), the service's address one that refuses.
 */
class HubPathsTest {
    private val seen = ConcurrentLinkedQueue<String>()   // "METHOD /path" of each request the hub got
    @Volatile private var silent = false
    private val hub = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
    private val gone = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1")).let { val p = it.localPort; it.close(); p }

    init {
        Thread({
            while (!hub.isClosed) {
                val s = try { hub.accept() } catch (e: Exception) { break }
                Thread({ answer(s) }, "stand-hub").apply { isDaemon = true }.start()
            }
        }, "stand-hub-accept").apply { isDaemon = true }.start()
    }

    private fun answer(s: java.net.Socket) = s.use {
        val inp = it.getInputStream().bufferedReader(Charsets.ISO_8859_1)
        val line = inp.readLine() ?: return
        var length = 0
        while (true) {
            val h = inp.readLine() ?: return
            if (h.isEmpty()) break
            if (h.lowercase().startsWith("content-length:")) length = h.substringAfter(":").trim().toInt()
        }
        repeat(length) { inp.read() }
        seen.add(line.split(" ").take(2).joinToString(" "))
        while (silent && !hub.isClosed) Thread.sleep(10)
        it.getOutputStream().write("HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok".toByteArray())
    }

    @After
    fun stop() = hub.close()

    private fun paths() = HubPaths(
        Channel("abcdefghijklmnopqrstuvwxyz", "s1.connect.example.test", "A".repeat(43)),
        client(), null, CookieJar.NO_COOKIES, { SocketFactory.getDefault() }, plain = client(),
    )

    /** with what the app's own clients have around a call (HubClient) */
    private fun client() = OkHttpClient.Builder().addInterceptor(Once.call).addNetworkInterceptor(Once.connection).build()

    @Test
    fun `the service out of reach at home - the page's request reaches the hub once whatever the addresses`() {
        // two addresses of one hub (its Wi-Fi and its cable): the way is found with hello, and only then the page's
        // message goes — once. It went to every address at once, and the hub got the message twice
        val p = paths()
        p.learned(Direct(listOf("127.0.0.1", "localhost"), hub.localPort, null))
        val req = Request.Builder().url("http://127.0.0.1:$gone/api/send").post("{\"text\":\"hi\"}".toRequestBody()).build()
        p.execute(false, req).use { assertEquals(200, it.code) }
        Thread.sleep(1500)   // the tries on the other address, had there been any, have landed
        assertEquals(listOf("POST /api/send"), seen.filter { it.startsWith("POST") })
        assertEquals(PathState.Way.DIRECT, p.web.way)
    }

    @Test
    fun `the window closed while the way home is looked for - an end every caller knows`() {
        silent = true
        val p = paths()
        p.learned(Direct(listOf("127.0.0.1"), hub.localPort, null))
        var end: Throwable? = null
        val t = Thread {
            try { p.execute(false, Request.Builder().url("http://127.0.0.1:$gone/api/send").post("{}".toRequestBody()).build()).close() }
            catch (e: Throwable) { end = e }
        }.apply { isDaemon = true; start() }
        val till = System.currentTimeMillis() + 5000
        while (seen.isEmpty() && System.currentTimeMillis() < till) Thread.sleep(10)
        t.interrupt()
        t.join(5000)
        assertTrue("$end", end is IOException)
    }
}
