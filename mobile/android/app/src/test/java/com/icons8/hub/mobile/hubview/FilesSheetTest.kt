package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Files' page that broke off is loaded anew only while it is the one on the screen. */
class FilesSheetTest {
    @Test
    fun `the page asked for is the one there`() {
        val a = "http://127.0.0.1:4100/open?path=%2Fa%20b"
        assertTrue(FilesSheet.at(a, "/open?path=%2Fa%20b"))
        assertTrue(FilesSheet.at("$a#L10", "/open?path=%2Fa%20b"))
        assertTrue(FilesSheet.at("http://127.0.0.1:4100/", "/"))
        assertFalse(FilesSheet.at("http://127.0.0.1:4100/open?path=%2Fc", "/open?path=%2Fa%20b"))
        assertFalse(FilesSheet.at("about:blank", "/"))
    }
}
