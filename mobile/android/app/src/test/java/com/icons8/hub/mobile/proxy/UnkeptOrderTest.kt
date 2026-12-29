package com.icons8.hub.mobile.proxy

import com.sun.net.httpserver.HttpServer
import java.io.File
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.URL
import java.nio.file.Files
import java.util.Collections
import java.util.concurrent.Executors
import javax.crypto.spec.SecretKeySpec
import kotlin.concurrent.thread
import okhttp3.OkHttpClient
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Test

/**
 * A message the outbox could not write (the disk is full, it is too big) keeps its place among the ones to the same session:
 * it does not overtake the one before it, nor is it overtaken by the one after it. Against a stand-in hub on this machine.
 */
class UnkeptOrderTest {
    private val dir: File = Files.createTempDirectory("hub-unkept").toFile()
    private val seen = Collections.synchronizedList(ArrayList<String>())
    private val pool = Executors.newCachedThreadPool()
    private val hub = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        executor = pool
        createContext("/api/send") { x ->
            val n = x.requestHeaders.getFirst("X-Hub-Order")
            x.requestBody.readBytes()
            seen.add("got $n")
            if (n != "3") Thread.sleep(700)
            seen.add("done $n")
            val b = "{\"ok\":true}".toByteArray()
            x.responseHeaders.add("Content-Type", "application/json")
            x.sendResponseHeaders(200, b.size.toLong())
            x.responseBody.write(b)
            x.close()
        }
        start()
    }
    private val hubUrl = "http://127.0.0.1:" + hub.address.port
    private val proxy = LoopbackProxy(OkHttpClient(), hubUrl, hubUrl, object : LoopbackProxy.Events {
        override fun failed(reason: String, asked: Long) {}
        override fun revoked() {}
    }, data = DataStore(dir, SecretKeySpec(ByteArray(32) { 7 }, "AES"))).also { it.start() }

    @After
    fun stop() {
        proxy.stop()
        hub.stop(0)
        pool.shutdownNow()
        dir.deleteRecursively()
    }

    /** the page's send of the message `number`, on a connection of its own; -> once it is on its way */
    private fun send(number: Int, text: String): Thread {
        val cid = "message-$number"
        val t = thread(isDaemon = true) {
            val c = URL("http://127.0.0.1:${proxy.webPort}/api/send").openConnection() as HttpURLConnection
            c.setRequestProperty("Cookie", "hub_launch=" + proxy.secret)
            c.setRequestProperty("Content-Type", "application/json")
            c.setRequestProperty("X-Hub", "1")
            c.setRequestProperty("X-Hub-Client-Id", cid)
            c.setRequestProperty("X-Hub-Order", "$number")
            if (number > 1) c.setRequestProperty("X-Hub-After", "${number - 1}")
            c.doOutput = true
            c.outputStream.use { it.write("""{"session":"maps","text":"$text","client_id":"$cid"}""".toByteArray()) }
            assertEquals(200, c.responseCode)
        }
        Thread.sleep(200)
        return t
    }

    @Test
    fun oneTheDiskDidNotTakeKeepsItsPlace() {
        val big = "x".repeat(3_500_000)   // sealed it is over DataStore.VALUE_MAX
        listOf(send(1, "one"), send(2, big), send(3, "three")).forEach { it.join(10_000) }
        assertEquals(listOf("got 1", "done 1", "got 2", "done 2", "got 3", "done 3"), seen.toList())
    }
}
