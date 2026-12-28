package com.icons8.hub.mobile.channel

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Which servers of a hub the app takes, and what it remembers of them (hub spec d4690251 §2). */
class ServersTest {
    private val main = "s1.connect.example.test"
    private val near = "e1.connect.example.test"

    @Test
    fun `only a neighbour in the domain of the pairing is a server of the hub`() {
        for (ok in listOf(main, near, "eu-2.connect.example.test")) assertTrue(ok, Servers.near(main, ok))
        for (no in listOf("connect.example.test", "a.e1.connect.example.test", "e1.connect.example.test.evil.test", "e1.example.test",
            "e1.xconnect.example.test", ".connect.example.test", "-e1.connect.example.test", "E1.connect.example.test",
            "e1/.connect.example.test", "e1:443.connect.example.test", "", "203.0.113.5")) assertFalse(no, Servers.near(main, no))
        assertFalse("a pairing with no domain of its own has no neighbours", Servers.near("s1.test", "e1.test"))
        assertTrue(Servers.near("s1.test", "s1.test"))
    }

    @Test
    fun `the chosen one first, the server of the pairing behind it`() {
        assertEquals(listOf(near, main), Servers.pair(main, listOf(near, main)))
        assertEquals(listOf(main, near), Servers.pair(main, listOf(main, near)))
        assertEquals(listOf(near, main), Servers.pair(main, listOf(near, "e2.connect.example.test")))
        assertNull(Servers.pair(main, null))
        assertNull(Servers.pair(main, listOf(main)))
        assertNull(Servers.pair(main, listOf(near)))
        assertNull(Servers.pair(main, listOf(main, main, "e1.evil.test")))
    }

    @Test
    fun `hello names them or not`() {
        assertEquals(listOf(near, main), Servers.names(JSONObject("""{"servers":["$near","$main"]}""")))
        assertNull(Servers.names(JSONObject("{}")))
        assertNull(Servers.names(JSONObject("""{"servers":"$near"}""")))
        assertNull(Servers.names(JSONObject("""{"servers":null}""")))
        assertEquals(listOf(main), Servers.names(JSONObject("""{"servers":[7,null,"$main",{}]}""")))
    }

    @Test
    fun `what is remembered is of one pairing`() {
        val k = Servers.Kept(main, listOf(near, main), near, main)
        assertEquals(k, Servers.Kept.read(main, k.write()))
        assertNull("the hub was paired anew at another server", Servers.Kept.read("s2.connect.example.test", k.write()))
        assertNull(Servers.Kept.read(main, null))
        assertNull(Servers.Kept.read(main, "{"))
        // a server that is none of the two is not gone by
        assertEquals(main, Servers.Kept.read(main, k.copy(web = "e9.connect.example.test").write())!!.web)
    }

    @Test
    fun `a hub's name at another server is the name of its pairing`() {
        val r = "abcdefghijklmnopqrstuvwxyz"
        val c = Channel(r, main, "A".repeat(43))
        assertEquals("$r.$main", c.home("$r.$near"))
        assertEquals("$r-f.$main", c.home("$r-f.$near"))
        assertEquals("$r.$main", c.home("$r.$main"))
        assertNull(c.home("$r.e1.evil.test"))
        assertNull(c.home("${"b".repeat(26)}.$near"))
        assertNull(c.home("$r-x.$near"))
        assertNull(c.home(r))
    }
}
