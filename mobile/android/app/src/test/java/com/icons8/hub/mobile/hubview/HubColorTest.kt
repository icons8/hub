package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** The colour of a hub from the shell: only "#rrggbb" is a colour - the same cases as the iOS side's HubColorTests. */
class HubColorTest {
    @Test
    fun onlyAHexColourIsTaken() {
        assertEquals(HubColor.parse("#0A8A78"), HubColor.parse("#0a8a78"))
        assertEquals(0xFFD0489C.toInt(), HubColor.parse("#d0489c"))
        assertEquals("#d0489c", HubColor.hex(HubColor.parse("#d0489c")!!))
        assertEquals("#0a8a78", HubColor.hex(HubColor.parse("#0A8A78")!!))   // the page gets it in lower case
        assertEquals("#000001", HubColor.hex(HubColor.parse("#000001")!!))
        for (bad in listOf(null, "", "#", "0a8a78", "#0a8a7", "#0a8a788", "#0a8a7g", "red", "#+a8a78", "#0a8a78 ", "url(//x.test/a)",
            "#0a8a78\n", "#١a8a78")) {
            assertNull(bad ?: "null", HubColor.parse(bad))
        }
    }
}
