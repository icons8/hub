package com.icons8.hub.mobile.channel

import java.io.File
import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.KeyStore
import java.security.cert.X509Certificate
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.ConcurrentLinkedQueue
import javax.net.ssl.KeyManagerFactory
import javax.net.ssl.SNIMatcher
import javax.net.ssl.SNIServerName
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import okhttp3.CookieJar
import okhttp3.OkHttpClient

/**
 * One hub at two servers on this machine, over the channel's real TLS (its key pinned, TLS 1.3): one address and port, the
 * server is told by the name in the handshake. What a server does to the page or to Files is a mode of its own, changed
 * as a test goes.
 */
class TwoServers : AutoCloseable {
    enum class Mode {
        UP,
        /** closed before TLS is done, as a server the hub is not at */
        DOWN,
        /** silent inside TLS */
        HANG,
        /** TLS done, the request taken, never an answer — hello neither */
        MUTE,
        /** a long answer stops halfway, the connection stays; hello passes */
        STALL,
        /** a long answer stops halfway, the connection closed there; hello passes */
        BREAK,
        /** the same, with a refusal of the server's own put after the half of it */
        REFUSE,
        /** the request is done, its answer cut off before the first byte; hello passes */
        LOSE,
    }

    data class Seen(val server: String, val files: Boolean, val line: String, val host: String, val cookie: String, val connection: Int)

    val route = "abcdefghijklmnopqrstuvwxyz"
    val s1 = "s1.connect.example.test"
    val e1 = "e1.connect.example.test"
    private val modes = ConcurrentHashMap<String, Mode>()
    val seen = ConcurrentLinkedQueue<Seen>()
    /** Handshakes begun at each server. */
    val dialed = ConcurrentLinkedQueue<String>()
    /** ms before any answer but hello's: a hub busy with a big one */
    @Volatile var slow = 0L
    /** ms the hub takes for every hello and handshake: a hub with no processor time */
    @Volatile var loaded = 0L
    /** ms a module's answer (/mod/…, /api/mod/…, /made) stops halfway, at any server: it is making the rest */
    @Volatile var thinks = 0L
    private val sockets = ConcurrentLinkedQueue<Socket>()
    private val door = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
    private val port = door.localPort
    private val tls: SSLContext
    val channel: Channel

    init {
        val ks = KeyStore.getInstance("PKCS12").apply { store.inputStream().use { load(it, PASS) } }
        val k = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm()).apply { init(ks, PASS) }
        tls = SSLContext.getInstance("TLSv1.3").apply { init(k.keyManagers, null, null) }
        channel = Channel(route, s1, spkiPin(ks.getCertificate("hub") as X509Certificate), InetSocketAddress("127.0.0.1", port))
        thread {
            while (true) {
                val c = try { door.accept() } catch (e: Exception) { break }
                sockets.add(c)
                thread { try { serve(c) } catch (e: Exception) { /* the phone left */ } finally { c.close() } }
            }
        }
    }

    private fun thread(work: () -> Unit) = Thread(work, "stand").apply { isDaemon = true; start() }

    fun set(server: String, mode: Mode, files: Boolean? = null) {
        for (f in listOf(false, true)) if (files == null || files == f) modes["$server $f"] = mode
    }

    private fun mode(server: String, files: Boolean) = modes["$server $files"] ?: Mode.UP

    private fun hold(server: String, files: Boolean, m: Mode, c: Socket) {
        while (mode(server, files) == m && !c.isClosed) Thread.sleep(10)
    }

    private fun serve(c: Socket) {
        val t = tls.socketFactory.createSocket(c, null, port, true) as SSLSocket
        t.useClientMode = false
        var files = false
        var server = ""
        val by = object : SNIMatcher(0) {
            override fun matches(name: SNIServerName): Boolean {
                val said = String(name.encoded)
                files = said.startsWith("$route-f.")
                server = said.substringAfter('.')
                dialed.add(server)
                if (loaded > 0) Thread.sleep(loaded)
                hold(server, files, Mode.HANG, c)
                if (mode(server, files) == Mode.DOWN) c.close()
                return true
            }
        }
        t.sslParameters = t.sslParameters.apply { sniMatchers = listOf(by) }
        t.startHandshake()
        val inp = t.inputStream.buffered()
        val out = t.outputStream
        while (answer(inp, out, server, files, c)) { /* the next one on this connection */ }
    }

    private fun line(i: InputStream): String? {
        val b = StringBuilder()
        while (true) {
            val x = i.read()
            if (x < 0) return null
            if (x == '\n'.code) return b.toString().trimEnd('\r')
            b.append(x.toChar())
        }
    }

    private fun answer(inp: InputStream, out: OutputStream, server: String, files: Boolean, c: Socket): Boolean {
        val req = line(inp) ?: return false
        val h = HashMap<String, String>()
        while (true) {
            val l = line(inp) ?: return false
            if (l.isEmpty()) break
            h[l.substringBefore(':').lowercase()] = l.substringAfter(':').trim()
        }
        var left = h["content-length"]?.toLong() ?: 0
        while (left > 0) { val n = inp.skip(left); if (n <= 0) { if (inp.read() < 0) return false; left-- } else left -= n }
        val what = req.substringBeforeLast(' ')
        seen.add(Seen(server, files, what, h["host"] ?: "", h["cookie"] ?: "", c.port))
        val hello = what == "GET /api/app/hello"
        val m = mode(server, files)
        if (m == Mode.MUTE) { hold(server, files, m, c); return false }
        if (m == Mode.LOSE && !hello) return false
        if (hello) Thread.sleep(loaded) else Thread.sleep(slow)
        if (what.startsWith("GET /events")) return events(out, c)
        val body = if (hello) """{"v":1,"name":"h","version":"1"}""" else if (what.endsWith("/big") || what == "GET /page") BIG else "ok"
        val cookie = if (hello) "" else "Set-Cookie: by=$server; Path=/; Max-Age=600; Secure\r\n"
        val type = if (what == "GET /page") "Content-Type: text/html; charset=utf-8\r\n" else ""
        val head = "HTTP/1.1 200 OK\r\nContent-Length: ${body.length}\r\n$type$cookie\r\n"
        if (m in HALF && !hello) {
            out.write((head + body.take(1000)).toByteArray())
            out.flush()
            if (m == Mode.STALL) hold(server, files, m, c)
            // (a server has no key of the hub: what it says itself comes outside TLS)
            if (m == Mode.REFUSE) c.outputStream.write("HTTP/1.1 400 Bad Request\r\nContent-Length: 11\r\n\r\nBad Request".toByteArray())
            return false
        }
        val module = Regex("^GET /(api/mod/|mod/[^/]+/view/)|^GET /made").containsMatchIn(what)
        if (module) {
            out.write((if (what == "GET /made") head.dropLast(2) + "X-Hub-Module: reports\r\n\r\n" else head).toByteArray() + body.take(1).toByteArray())
            out.flush()
            Thread.sleep(thinks)
        }
        out.write((if (module) body.drop(1) else head + body).toByteArray())
        out.flush()
        return true
    }

    /** /events: one event, then silence, then half of another one and silence, as `say` tells it. */
    val say = java.util.concurrent.LinkedBlockingQueue<String>()
    private fun events(out: OutputStream, c: Socket): Boolean {
        out.write("HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n".toByteArray())
        out.flush()
        while (!c.isClosed) {
            val s = say.take()
            if (s.isEmpty()) return false
            out.write(s.toByteArray())
            out.flush()
        }
        return false
    }

    /** Every connection open now ends without a word, as when what stands before the hub is started again. */
    fun drop() { for (s in sockets) s.close() }

    val jar = HubCookies(null)

    fun client(cookies: CookieJar = jar): OkHttpClient = HubClient.build(channel, null, cookies)

    fun lines(server: String? = null) = seen.filter { server == null || it.server == server }.map { it.line }

    override fun close() {
        door.close()
        drop()
    }

    companion object {
        val BIG = "x".repeat(200_000)
        private val HALF = setOf(Mode.STALL, Mode.BREAK, Mode.REFUSE)
        private val PASS = "stand-only".toCharArray()
        /** The stand's key, made once a run by the JDK that runs the tests. */
        private val store: File by lazy {
            val f = File.createTempFile("hub-stand", ".p12").apply { delete(); deleteOnExit() }
            val p = ProcessBuilder(File(System.getProperty("java.home"), "bin/keytool").path, "-genkeypair", "-alias", "hub", "-keyalg", "EC",
                "-groupname", "secp256r1", "-dname", "CN=hub", "-validity", "30", "-storetype", "PKCS12", "-keystore", f.path,
                "-storepass", String(PASS)).redirectErrorStream(true).start()
            val said = p.inputStream.bufferedReader().readText()
            check(p.waitFor() == 0) { said }
            f
        }
    }
}
