package com.icons8.hub.mobile.hubview

import org.json.JSONTokener
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A hub's name in the window's script for the page is one string literal, whatever it carries. */
class PageScriptTest {
    @Test
    fun aNameWithALineBreakAQuoteAndABackslashIsOneLiteralOfTheSameText() {
        val name = "Home \"hub\"\nsecond line \\ end"
        val q = PageScript.string(name)
        assertFalse("a raw line break ends the script's line", q.contains('\n'))
        assertEquals('"', q.first())
        assertEquals('"', q.last())
        assertEquals(name, JSONTokener(q).nextValue())
    }

    @Test
    fun aLineSeparatorIsWrittenEscaped() {
        val q = PageScript.string("a b c")
        assertFalse(q.contains(' ') || q.contains(' '))
        assertEquals("a b c", JSONTokener(q).nextValue())
    }

    @Test
    fun thePageIsToldTheNameAndTheNumberOfHubs() {
        // the page draws its own switcher only for two hubs or more: the window passes the number it knows
        val s = PageScript.app("Home \"hub\"", 2)
        assertTrue(s.contains("'__hubAppName',{value:${PageScript.string("Home \"hub\"")},writable:false}"))
        assertTrue(s.contains("'__hubAppHubs',{value:2,writable:false}"))
        assertTrue(PageScript.app("Home", 1).contains("'__hubAppHubs',{value:1,writable:false}"))
        assertTrue(PageScript.app("Home", -1).contains("'__hubAppHubs',{value:0,writable:false}"))
    }
}
