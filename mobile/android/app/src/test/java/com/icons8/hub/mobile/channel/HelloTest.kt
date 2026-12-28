package com.icons8.hub.mobile.channel

import java.io.IOException
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.assertEquals
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The hub's hello as the window reads it (tests/test_connect_page.py holds the hub's side of the contract). */
class HelloTest {
    private fun answer(code: Int, body: String): Hello.Answer = Hello.ask({ req: Request ->
        Response.Builder().request(req).protocol(Protocol.HTTP_1_1).code(code).message("x")
            .body(body.toResponseBody("application/json".toMediaType())).build()
    }, "https://hub.example.test", "0.1.0")

    @Test
    fun `a hub with a password asks for its sign-in - not a break of the channel`() {
        assertEquals(Hello.Answer.SignIn, answer(401, """{"error":"Sign in to the hub","code":"signin"}"""))
    }

    @Test
    fun `any other refusal is still a break the window says with Try again`() {
        assertThrows(IOException::class.java) { answer(401, """{"error":"x"}""") }
        assertThrows(IOException::class.java) { answer(401, "<html>") }
        assertThrows(IOException::class.java) { answer(403, """{"error":"x","code":"signin"}""") }
        assertThrows(IOException::class.java) { answer(502, "") }
    }

    @Test
    fun `a hello nobody answers has an end of its own`() {
        var asked: Request? = null
        assertThrows(IOException::class.java) { Hello.ask({ asked = it; throw IOException("no answer") }, "https://hub.example.test", "0.1.0") }
        assertEquals(Hello.MOST, asked!!.tag(Silence::class.java)!!.seconds)
    }

    @Test
    fun `the answers it knew before stay`() {
        assertEquals(Hello.Answer.Revoked, answer(403, """{"code":"device_revoked"}"""))
        assertEquals(Hello.Answer.HubTooOld, answer(404, ""))
        val ok = answer(200, """{"v":1,"name":"h","version":"1.9","mobile_min":"0.2"}""")
        assertTrue(ok is Hello.Answer.Ok && ok.name == "h" && ok.updateApp)
    }

    @org.junit.Test fun aHubShownAgainIsAskedUntilItAnswers() {
        fun run(answers: List<Boolean>, still: () -> Boolean = { true }): Pair<Boolean, List<Long>> {
            val left = answers.toMutableList()
            val slept = ArrayList<Long>()
            return Hello.again(longArrayOf(1, 3, 8), still, { slept.add(it) }) { left.removeAt(0) } to slept
        }
        assertEquals(true to emptyList<Long>(), run(listOf(true)))
        assertEquals("the network came a moment later", true to listOf(1L, 3L), run(listOf(false, false, true)))
        assertEquals(false to listOf(1L, 3L, 8L), run(listOf(false, false, false, false)))
        assertEquals("the hub left the screen", false to listOf(1L), run(listOf(false), { false }))
    }
}
