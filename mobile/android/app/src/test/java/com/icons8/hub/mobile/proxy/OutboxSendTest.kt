package com.icons8.hub.mobile.proxy

import java.io.File
import java.io.IOException
import java.nio.file.Files
import javax.crypto.KeyGenerator
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import okio.Buffer
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The outbox's words sent again (OutboxSend): the same bytes and client_id, in order, one at a time; a try the hub
 *  does not take ends the pass and the next answer of the hub starts another; nothing goes when nothing may wait. */
class OutboxSendTest {
    private val dir: File = Files.createTempDirectory("hub-outbox-send").toFile()
    private val key = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()
    private var clock = 1000L
    private val outbox = Outbox(DataStore(dir, key)) { clock }
    private val sent = mutableListOf<String>()
    private var answer: (Request) -> Int = { 202 }
    private var down = false
    private val send = OutboxSend(outbox, "https://hub.example.test", { r ->
        if (down) throw IOException("no network")
        val body = Buffer().also { r.body!!.writeTo(it) }.readUtf8()
        sent += "${r.method} ${r.url.encodedPath} ${r.header(Outbox.HEADER)} ${r.header("X-Hub")} $body"
        Response.Builder().request(r).protocol(Protocol.HTTP_1_1).code(answer(r)).message("-")
            .body("{\"ok\":true,\"receipt\":\"accepted\",\"seq\":7}".toResponseBody()).build()
    }, { it.run() }, { ms, r -> planned += ms to r }, { clock })
    private val planned = mutableListOf<Pair<Long, Runnable>>()

    @After fun clean() { dir.deleteRecursively() }

    private fun admit(cid: String, text: String) = outbox.admit("POST", "/api/send", listOf(Outbox.HEADER to cid),
        "{\"session\":\"maps\",\"text\":\"$text\",\"client_id\":\"$cid\"}".toByteArray())!!

    @Test fun whatWaitsGoesInOrderWithItsOwnBytesAndClientId() {
        admit("aaaaaaaa01", "first"); clock++
        admit("aaaaaaaa02", "second")
        send.kick()
        assertEquals(listOf(
            "POST /api/send aaaaaaaa01 1 {\"session\":\"maps\",\"text\":\"first\",\"client_id\":\"aaaaaaaa01\"}",
            "POST /api/send aaaaaaaa02 1 {\"session\":\"maps\",\"text\":\"second\",\"client_id\":\"aaaaaaaa02\"}"), sent)
        assertEquals(listOf("answered", "answered"), outbox.list().map { it.state })
        assertEquals("{\"ok\":true,\"receipt\":\"accepted\",\"seq\":7}", String(outbox.list()[0].answer))
        send.kick()   // nothing may wait now: no pass, nothing read
        assertEquals(2, sent.size)
    }

    /** The one written before "third" comes to the app while the pass is at "first": it goes before "third". The one written
     *  after "third" goes by its own request. */
    @Test fun oneWrittenEarlierThatCameDuringThePassKeepsItsPlace() {
        fun numbered(cid: String, order: Long) = outbox.admit("POST", "/api/send", listOf(Outbox.HEADER to cid, AppRoutes.ORDER to "$order"),
            "{\"session\":\"maps\",\"text\":\"t\",\"client_id\":\"$cid\"}".toByteArray())
        numbered("first00001", 5_000_001)
        numbered("third00003", 5_000_003)
        answer = { r -> if (r.header(Outbox.HEADER) == "first00001") { numbered("fourth0004", 5_000_004); numbered("second0002", 5_000_002) }; 202 }
        send.kick()
        assertEquals(listOf("first00001", "second0002", "third00003"), sent.map { it.split(" ")[2] })
    }

    @Test fun noNetworkOrABusyHubEndsThePassAndTheNextAnswerGoesOn() {
        admit("bbbbbbbb01", "first"); clock++
        admit("bbbbbbbb02", "second")
        down = true
        assertFalse(send.pass())
        assertEquals(listOf("waiting", "waiting"), outbox.list().map { it.state })
        down = false
        answer = { 503 }
        assertFalse(send.pass())
        assertEquals(1, sent.size)                         // the second waits behind the first: the order holds
        answer = { 202 }
        send.kick()                                        // the hub answered again at once: the pause holds it
        send.kick()
        assertEquals(1, sent.size)
        assertEquals(1, planned.size)                      // one kick set for the pause's end, however many came
        assertEquals(OutboxSend.PAUSE_MS, planned[0].first)
        // the second untaken pass in a row doubled the pause: the kick at the first one's end sets the rest
        clock += OutboxSend.PAUSE_MS
        planned.removeAt(0).second.run()
        assertEquals(1, sent.size)
        clock += planned.single().first
        planned.removeAt(0).second.run()                   // the pause ends: it goes with no other answer of the hub
        assertEquals(listOf("answered", "answered"), outbox.list().map { it.state })
    }

    @Test fun aQuietPageGetsItsWordsSentByThemselvesWithAPauseThatGrows() {
        // review of the layer: an untaken try waited for some other answer of the hub — a quiet page, its stream kept by
        // the app's keeper, asks none, and the words went stale with the hub there all along
        admit("eeeeeeee01", "quiet")
        down = true
        send.waiting()                                     // the page's try failed: kept, waiting
        assertEquals(OutboxSend.PAUSE_MS, planned.single().first)
        for (want in listOf(6000L, 12000L, 24000L, 48000L, 60000L, 60000L)) {
            val (ms, r) = planned.removeAt(0)
            clock += ms
            r.run()                                        // by itself: no other request to the hub
            assertEquals(want, planned.single().first)
        }
        down = false
        val (ms, r) = planned.removeAt(0)
        clock += ms
        r.run()
        assertEquals("answered", outbox.list().single().state)
        assertTrue(planned.isEmpty())
        assertEquals(OutboxSend.PAUSE_MS, OutboxSend.pause(1))   // taken: the next failure starts from the first pause
    }

    @Test fun anUntakenTryWaitsItsPauseAndAnAnswerOfTheHubStartsThePauseOver() {
        // review: waiting() sent the same words again at once (a 429 answered twice); and a pause grown in an outage
        // stayed long after the hub was back
        admit("gggggggg01", "first")
        send.waiting()                                     // the page's try was not taken
        assertEquals(emptyList<String>(), sent)            // not again at once
        assertEquals(OutboxSend.PAUSE_MS, planned.single().first)
        down = true
        repeat(4) { val (ms, r) = planned.removeAt(0); clock += ms; r.run() }
        assertEquals(OutboxSend.pause(5), planned.single().first)   // grown in the outage
        down = false
        send.heard()                                       // the hub took a request of the page's
        assertEquals("answered", outbox.list().single().state)
        admit("gggggggg02", "second")
        down = true
        send.waiting()
        assertEquals(OutboxSend.PAUSE_MS, planned.last().first)   // from the first pause again
        down = false
        send.again()                                       // the person's "send again": not before the pause's end
        assertEquals(1, sent.size)
        clock += OutboxSend.PAUSE_MS
        planned.removeAt(planned.size - 1).second.run()
        assertEquals(2, sent.size)
    }

    @Test fun aRefusalIsKeptForThePageAndTheRestGoOn() {
        admit("cccccccc01", "first"); clock++
        admit("cccccccc02", "second")
        answer = { r -> if (Buffer().also { r.body!!.writeTo(it) }.readUtf8().contains("first")) 409 else 202 }
        assertTrue(send.pass())
        assertEquals(listOf("refused", "answered"), outbox.list().map { it.state })
    }

    @Test fun pastTenMinutesNothingGoesByItself() {
        admit("dddddddd01", "old")
        clock += Outbox.RETRY_MS + 1
        send.kick()
        assertEquals(emptyList<String>(), sent)
        assertEquals("stale", outbox.list().single().state)
    }
}
