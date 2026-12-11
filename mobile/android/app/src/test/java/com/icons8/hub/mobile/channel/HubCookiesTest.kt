package com.icons8.hub.mobile.channel

import java.io.File
import java.nio.file.Files
import okhttp3.Cookie
import okhttp3.HttpUrl.Companion.toHttpUrl
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** The hub's jar as the window keeps it, and the push token's reader of the same file (Pushes.register). */
class HubCookiesTest {
    private val url = "https://abcdefghijklmnopqrstuvwxyz.s1.example.test/".toHttpUrl()
    private fun cookie(v: String) = Cookie.parse(url, "hub_pass=$v; Path=/; Max-Age=2592000; HttpOnly")!!

    @Test
    fun `the reader sends the window's cookie and never writes or deletes the window's file`() {
        val dir = Files.createTempDirectory("jar").toFile()
        val f = File(dir, "cookies.bin")
        HubCookies(f).saveFromResponse(url, listOf(cookie("signed")))
        val before = f.readBytes()
        val reader = HubCookies(f, writes = false)
        assertEquals(listOf("signed"), reader.loadForRequest(url).map { it.value })
        reader.saveFromResponse(url, listOf(cookie("other")))
        reader.clear()
        assertTrue(f.exists())
        assertArrayEquals(before, f.readBytes())
        assertEquals(listOf("signed"), HubCookies(f).loadForRequest(url).map { it.value })
        dir.deleteRecursively()
    }
}
