package com.icons8.hub.mobile.proxy

import com.sun.net.httpserver.HttpServer
import java.io.File
import java.net.HttpURLConnection
import java.net.InetSocketAddress
import java.net.URL
import java.nio.file.Files
import java.util.concurrent.ConcurrentLinkedQueue
import okhttp3.OkHttpClient
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The page's document and strings kept on the phone (PageStore through LoopbackProxy), against a stand-in hub on this
 * machine (plain HTTP: the channel's TLS is its own tests'): a window's first ask comes from the phone at once and is
 * asked of the hub beside; what the hub says then decides the next start's copy.
 */
class PageStoreTest {
    private val dir: File = Files.createTempDirectory("hub-page").toFile()
    private val asked = ConcurrentLinkedQueue<String>()   // "path If-None-Match" of each request the hub got
    @Volatile private var doc = "<html>one</html>"
    @Volatile private var status = 200
    @Volatile private var up = true
    private val hub = HttpServer.create(InetSocketAddress("127.0.0.1", 0), 0).apply {
        createContext("/") { x ->
            asked.add(x.requestURI.path + " " + (x.requestHeaders.getFirst("If-None-Match") ?: "-"))
            val etag = "W/\"" + doc.hashCode() + "\""
            x.responseHeaders.add("ETag", etag)
            x.responseHeaders.add("Content-Type", if (x.requestURI.path == "/") "text/html; charset=utf-8" else "application/json")
            x.responseHeaders.add("Cache-Control", "no-cache")
            x.responseHeaders.add("Set-Cookie", "s=1")
            when {
                status != 200 -> x.sendResponseHeaders(status, -1)
                x.requestHeaders.getFirst("If-None-Match") == etag -> x.sendResponseHeaders(304, -1)
                else -> {
                    val b = (if (x.requestURI.path == "/") doc else "{\"lang\":\"en\"}").toByteArray()
                    x.sendResponseHeaders(200, b.size.toLong())
                    x.responseBody.write(b)
                }
            }
            x.close()
        }
        start()
    }
    private val hubUrl get() = "http://127.0.0.1:" + hub.address.port
    private val proxies = mutableListOf<LoopbackProxy>()

    @After
    fun stop() {
        proxies.forEach { it.stop() }
        hub.stop(0)
        dir.deleteRecursively()
    }

    private val client = OkHttpClient.Builder().addInterceptor { chain ->
        if (!up) throw java.net.ConnectException("no hub")
        chain.proceed(chain.request())
    }.build()

    /** A window's proxy (a new one: a new window, its first asks). */
    private fun window(): LoopbackProxy = LoopbackProxy(client, hubUrl, hubUrl, object : LoopbackProxy.Events {
        override fun failed(reason: String) {}
        override fun revoked() {}
    }, store = PageStore(dir)).also { it.start(); proxies.add(it) }

    private fun get(p: LoopbackProxy, path: String, lang: String = "en", etag: String? = null): Pair<Int, String> {
        val c = URL("http://127.0.0.1:${p.webPort}$path").openConnection() as HttpURLConnection
        c.setRequestProperty("Cookie", "hub_launch=" + p.secret)
        c.setRequestProperty("Accept-Language", lang)
        c.setRequestProperty("Sec-Fetch-Dest", "document")
        etag?.let { c.setRequestProperty("If-None-Match", it) }
        val code = c.responseCode
        val body = if (code == 200) c.inputStream.readBytes().decodeToString() else ""
        return code to body
    }

    private fun settle() = Thread.sleep(400)   // the ask beside the answer from the phone

    @Test
    fun theFirstStartKeepsTheWholeDocumentEvenWhenTheWebViewHasItsOwnCopy() {
        val (code, body) = get(window(), "/", etag = "W/\"old\"")
        assertEquals(200, code)
        assertEquals("<html>one</html>", body)
        assertEquals("/ -", asked.single())   // the WebView's own validator is not passed on: the whole answer, to keep
        assertTrue(PageStore(dir).has("doc"))
        assertFalse(File(dir, "doc.json").readText().contains("Set-Cookie"))   // no cookie is kept to be replayed
    }

    @Test
    fun theNextWindowGetsItFromThePhoneWithNoHubAndKeepsItThroughUnchangedAnswers() {
        get(window(), "/")
        up = false
        assertEquals(200 to "<html>one</html>", get(window(), "/"))   // no hub: the page starts all the same
        settle()
        assertTrue(PageStore(dir).has("doc"))                       // no network: the copy stays
        up = true
        asked.clear()
        assertEquals(200 to "<html>one</html>", get(window(), "/"))
        settle()
        assertEquals(listOf("/ W/\"" + doc.hashCode() + "\""), asked.toList())   // asked beside, with the copy's validator
        assertEquals(200 to "<html>one</html>", get(window(), "/"))   // unchanged twice: still kept
    }

    @Test
    fun aHubThatWantsItsSignInIsAskedEvenForTheWindowsFirstStart() {
        get(window(), "/")
        doc = "<html>the form</html>"   // the hub's "/" now: its sign-in form
        val w = window()
        w.answerFromHub()   // hello said "sign in" before the page's first ask (a fast hello)
        asked.clear()
        assertEquals(200 to "<html>the form</html>", get(w, "/"))   // not the copy of the hub as last seen
        assertEquals("/ -", asked.single())
    }

    @Test
    fun aNewDocumentOfTheHubIsTheNextStartsAndTheSameWindowAsksTheHubAgain() {
        get(window(), "/")
        doc = "<html>two</html>"
        val w = window()
        assertEquals(200 to "<html>one</html>", get(w, "/"))   // at once: the copy
        settle()
        assertEquals(200 to "<html>two</html>", get(w, "/"))   // the page reloading itself: the hub, not the copy
        assertEquals(200 to "<html>two</html>", get(window(), "/"))   // the next start: the new copy
    }

    @Test
    fun aRefusalDropsTheCopyAndAnotherLanguageIsNotServedFromIt() {
        get(window(), "/")
        asked.clear()
        val (_, body) = get(window(), "/", lang = "de")
        assertEquals("<html>one</html>", body)
        assertEquals(1, asked.size)                            // another language: asked of the hub, not the copy
        status = 401
        get(window(), "/")
        settle()
        assertNull(PageStore(dir).get("doc", "en"))           // a sign-in now: nothing of before is shown
    }

    @Test
    fun onlyTheDocumentAndTheStringsAreKept() {
        assertEquals("doc", PageStore.name("/"))
        assertEquals("i18n", PageStore.name("/i18n.json"))
        for (t in listOf("/?x=1", "/api/stream", "/api/timeline?session=a", "/static/v/1/js/main.js", "/ext/a/main.js", "/i18n.json?x")) {
            assertNull(t, PageStore.name(t))
        }
        get(window(), "/i18n.json")
        get(window(), "/api/timeline")
        assertTrue(PageStore(dir).has("i18n"))
        assertEquals(setOf("doc", "i18n").map { "$it.json" }.filter { File(dir, it).exists() }, listOf("i18n.json"))
    }
}
