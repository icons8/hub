package com.icons8.hub.mobile.proxy

import java.io.File
import java.nio.file.Files
import javax.crypto.KeyGenerator
import org.json.JSONObject
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * The owner's words kept on the phone until the hub answers (spec d3626933 §2.4): which requests the outbox takes, what
 * the hub's status makes of an entry, what is sent again and when it stops — by the cases iOS checks too — and the
 * page's /__app/outbox answers.
 */
class OutboxTest {
    private val dir: File = Files.createTempDirectory("hub-outbox").toFile()
    private val key = KeyGenerator.getInstance("AES").apply { init(256) }.generateKey()
    private var clock = 1000L
    private val outbox = Outbox(DataStore(dir, key)) { clock }

    @After fun clean() { dir.deleteRecursively() }

    @Test fun bySharedCases() {
        val f = listOf("../../test/outbox.json", "../test/outbox.json").map { File(it) }.first { it.exists() }
        val steps = JSONObject(f.readText()).getJSONArray("steps")
        for (i in 0 until steps.length()) {
            val st = steps.getJSONObject(i)
            val what = "step $i: $st"
            when (st.getString("do")) {
                "admit" -> {
                    val headers = listOf(Outbox.HEADER to "header", "x-hub-order" to "order").filter { st.has(it.second) }.map { it.first to st.getString(it.second) }
                    val e = outbox.admit(st.getString("method"), st.getString("target"), headers, st.getString("body").toByteArray())
                    if (st.isNull("want")) assertNull(what, e) else assertEquals(what, st.getString("want"), e?.state)
                }
                "settle" -> assertEquals(what, st.getString("want"), outbox.settle(st.getString("id"), st.getInt("status"), "{}".toByteArray())?.state)
                "due" -> assertEquals(what, ids(st), outbox.due().map { it.id })
                "list" -> assertEquals(what, ids(st), outbox.list().map { it.id })
                "state" -> assertEquals(what, if (st.isNull("want")) null else st.getString("want"), outbox.get(st.getString("id"))?.state)
                "again" -> assertEquals(what, st.getString("want"), outbox.again(st.getString("id"))?.state)
                "drop" -> outbox.drop(st.getString("id"))
                "clock" -> clock += st.getLong("ms")
                else -> throw AssertionError(what)
            }
        }
    }

    private fun ids(st: JSONObject) = st.getJSONArray("want").let { a -> (0 until a.length()).map { a.getString(it) } }

    @Test fun anEntryKeepsItsBytesAndTheHubsAnswer() {
        val body = "{\"session\":\"maps\",\"text\":\"half a phrase\",\"client_id\":\"0123456789abcdef\"}".toByteArray()
        val e = outbox.admit("POST", "/api/send", listOf("x-hub-client-id" to "0123456789abcdef", "Content-Type" to "application/json"), body)!!
        assertTrue(e.body.contentEquals(body))
        outbox.settle(e.id, 202, "{\"ok\":true,\"receipt\":\"queued\"}".toByteArray())
        val again = Outbox(DataStore(dir, key)) { clock }.get(e.id)!!   // read back from the disk
        assertEquals("answered", again.state)
        assertEquals(202, again.status)
        assertEquals("{\"ok\":true,\"receipt\":\"queued\"}", String(again.answer))
        assertTrue(again.body.contentEquals(body))
        // a try that got no answer keeps the earlier answer as it was (none here: the hub said nothing)
        val f = outbox.admit("POST", "/api/send", listOf(Outbox.HEADER to "fedcba9876543210"), "{\"client_id\":\"fedcba9876543210\"}".toByteArray())!!
        outbox.settle(f.id, 0, "ignored".toByteArray())
        assertEquals(0, outbox.get(f.id)!!.answer.size)
    }

    @Test fun aDiskThatTakesNothingThrowsNothing() {
        val blocked = File(dir, "a-file").apply { writeText("x") }   // its folder cannot be made: every write fails
        val o = Outbox(DataStore(File(blocked, "outbox"), key)) { clock }
        assertNull(o.admit("POST", "/api/send", listOf(Outbox.HEADER to "0123456789abcdef"),
            "{\"client_id\":\"0123456789abcdef\"}".toByteArray()))   // not kept: it goes as any request
        assertNull(o.settle("outbox.0123456789abcdef", 200, ByteArray(0)))
        assertEquals(404, AppRoutes.answer(null, o, "POST", "/__app/outbox/outbox.0123456789abcdef/again", null, true).status)
        o.drop("outbox.0123456789abcdef")
        assertTrue(o.due().isEmpty())
    }

    @Test fun anEntryKeptOnADiskThatStoppedTakingWritesIs507NotGone() {
        val box = File(dir, "outbox")
        val o = Outbox(DataStore(box, key)) { clock }
        val e = o.admit("POST", "/api/send", listOf(Outbox.HEADER to "0123456789abcdef"), "{\"client_id\":\"0123456789abcdef\"}".toByteArray())!!
        o.settle(e.id, 409, ByteArray(0))
        assertTrue(box.setWritable(false))   // the folder takes no write and no removal now
        try {
            assertEquals(507, AppRoutes.answer(null, o, "POST", "/__app/outbox/${e.id}/again", null, true).status)
            assertEquals(507, AppRoutes.answer(null, o, "DELETE", "/__app/outbox/${e.id}", null, true).status)
            assertEquals("refused", o.get(e.id)!!.state)   // as it was: nothing said otherwise
        } finally {
            box.setWritable(true)
        }
        assertEquals(204, AppRoutes.answer(null, o, "DELETE", "/__app/outbox/${e.id}", null, true).status)
        assertNull(o.get(e.id))
    }

    @Test fun nothingOfTheWordsOnTheDisk() {
        outbox.admit("POST", "/api/send", listOf(Outbox.HEADER to "0123456789abcdef"),
            "{\"text\":\"the words of the owner\",\"client_id\":\"0123456789abcdef\"}".toByteArray())
        for (f in dir.listFiles()!!) assertTrue(!String(f.readBytes(), Charsets.ISO_8859_1).contains("the words"))
    }

    @Test fun pageRoutes() {
        val e = outbox.admit("POST", "/api/send", listOf(Outbox.HEADER to "0123456789abcdef"),
            "{\"text\":\"hi\",\"client_id\":\"0123456789abcdef\"}".toByteArray())!!
        val kept = AppRoutes.kept(e)
        assertEquals(503, kept.status)
        assertEquals(listOf(Outbox.KEPT_HEADER to "kept"), kept.headers)
        outbox.settle(e.id, 409, "{\"error\":\"answered_other\"}".toByteArray())
        val list = JSONObject(String(AppRoutes.answer(null, outbox, "GET", "/__app/outbox", null, true).body)).getJSONArray("entries")
        assertEquals(1, list.length())
        val one = list.getJSONObject(0)
        assertEquals(e.id, one.getString("id"))
        assertEquals("refused", one.getString("state"))
        assertEquals("{\"text\":\"hi\",\"client_id\":\"0123456789abcdef\"}", one.getString("body"))
        assertEquals("{\"error\":\"answered_other\"}", one.getString("answer"))
        val again = AppRoutes.answer(null, outbox, "POST", "/__app/outbox/${e.id}/again", null, true)
        assertEquals(200, again.status)
        assertEquals("waiting", JSONObject(String(again.body)).getJSONObject("entry").getString("state"))
        assertEquals(400, AppRoutes.answer(null, outbox, "DELETE", "/__app/outbox/..%2Fkv", null, true).status)
        assertEquals(404, AppRoutes.answer(null, outbox, "POST", "/__app/outbox/outbox.0000000000000000/again", null, true).status)
        assertEquals(405, AppRoutes.answer(null, outbox, "PUT", "/__app/outbox", null, true).status)
        assertEquals(204, AppRoutes.answer(null, outbox, "DELETE", "/__app/outbox/${e.id}", null, true).status)
        assertEquals(0, JSONObject(String(AppRoutes.answer(null, outbox, "GET", "/__app/outbox", null, true).body)).getJSONArray("entries").length())
        assertEquals(404, AppRoutes.answer(null, null, "GET", "/__app/outbox", null, true).status)
    }

    private fun send(id: String, session: String, target: String = "/api/send", order: Long = 0): Outbox.Entry {
        clock++
        val cid = id.padEnd(32, '0')
        return outbox.admit("POST", target, listOf(Outbox.HEADER to cid, AppRoutes.ORDER to "$order"),
            """{"session":"$session","text":"t","client_id":"$cid"}""".toByteArray())!!
    }

    @Test fun twoThatCameTheOtherWayRoundGoAsWritten() {
        val second = send("a1", "maps", order = 5_000_002)
        val first = send("a2", "maps", order = 5_000_001)
        assertEquals(listOf(true, false), listOf(second, first).map { outbox.behind(it) })
        assertEquals("read back from the disk", listOf(first.id, second.id), Outbox(DataStore(dir, key)) { clock }.due().map { it.id })
    }

    /** One whose earlier one is still on its way is on the disk, but not sent again before it; the window closed meanwhile —
     *  the next one's outbox sends it. */
    @Test fun oneThatWaitsForTheOneBeforeItIsKeptAndNotDue() {
        val e = outbox.admit("POST", "/api/send", listOf(Outbox.HEADER to "b200000000", AppRoutes.ORDER to "5000002", AppRoutes.AFTER to "5000001"),
            """{"session":"maps","text":"t","client_id":"b200000000"}""".toByteArray())!!
        assertEquals("waiting", outbox.get(e.id)!!.state)
        assertTrue(outbox.due().isEmpty())
        assertEquals(listOf(e.id), Outbox(DataStore(dir, key)) { clock }.due().map { it.id })
        outbox.joins(e.id)
        assertEquals(listOf(e.id), outbox.due().map { it.id })
    }

    /** An app of before wrote no order:its entry stands by its time among the numbered ones. */
    @Test fun anEntryOfAnAppOfBefore() {
        val body = """{"session":"maps","text":"t","client_id":"b200000000"}"""
        DataStore(dir, key).put("outbox.b200000000", JSONObject().put("at", clock + 1).put("target", "/api/send").put("type", "application/json")
            .put("body", java.util.Base64.getEncoder().encodeToString(body.toByteArray())).put("state", "waiting").put("status", 0).put("answer", "").toString().toByteArray())
        clock += 5
        val later = send("a1", "maps", order = clock * 1000)
        val earlier = send("a2", "maps", order = 1_000_000)
        assertEquals(listOf(earlier.id, "outbox.b200000000", later.id), outbox.due().map { it.id })
    }

    @Test fun aMessageWaitsBehindAnEarlierOneOfItsSession() {
        val one = send("a1", "maps")
        val other = send("a2", "tiles")
        val two = send("a3", "maps")
        assertEquals(listOf(false, false, true), listOf(one, other, two).map { outbox.behind(it) })
        assertEquals("a card's answer stands for itself", false, outbox.behind(send("a4", "maps", "/api/answer")))
        outbox.settle(one.id, 503, ByteArray(0))
        assertTrue("the hub did not take it: still before", outbox.behind(two))
        outbox.settle(one.id, 200, ByteArray(0))
        assertEquals(false, outbox.behind(two))
    }
}
