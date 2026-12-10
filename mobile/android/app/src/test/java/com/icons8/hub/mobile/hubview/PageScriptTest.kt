package com.icons8.hub.mobile.hubview

import org.json.JSONTokener
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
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
}
