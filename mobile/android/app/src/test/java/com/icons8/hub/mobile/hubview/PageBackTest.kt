package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The system's back gesture as the page gets it: what is called, in what order, and what is left to the app's own back. */
class PageBackTest {
    /** A page that answers [says] to every call, and the calls it got. */
    private class Page(var says: String? = "true") {
        val calls = mutableListOf<String>()
        val run: (String, (String?) -> Unit) -> Unit = { script, answer -> calls += script; answer(says) }
    }

    @Test
    fun aPulledGestureTellsThePageEachStepAndGoesBackWithItsLastPlace() {
        val page = Page()
        val back = PageBack(page.run)
        var rest = false
        back.start(1)
        back.progress(0.25f)
        back.progress(0.5f)
        back.commit { rest = true }
        assertEquals(listOf(
            "(window.__hubBack?window.__hubBack.started(1):false)",
            "(window.__hubBack?window.__hubBack.pulled(0.250):false)",
            "(window.__hubBack?window.__hubBack.pulled(0.500):false)",
            "(window.__hubBack?window.__hubBack.ended(true,0.500):false)",
        ), page.calls)
        assertFalse(rest)   // the page took it: the app does nothing of its own
    }

    @Test
    fun theRightEdgeIsToldAsMinusOneAndTheNumbersAreWrittenTheSameInEveryLocale() {
        assertEquals("(window.__hubBack?window.__hubBack.started(-1):false)", PageBack.started(-1))
        assertEquals("(window.__hubBack?window.__hubBack.pulled(0.333):false)", PageBack.pulled(1f / 3))
        assertEquals("(window.__hubBack?window.__hubBack.pulled(1.000):false)", PageBack.pulled(7f))   // never past the end
        assertEquals("(window.__hubBack?window.__hubBack.pulled(0.000):false)", PageBack.pulled(-1f))
    }

    @Test
    fun aGestureLetGoShortBringsTheScreenBackAndLeavesTheAppAlone() {
        val page = Page()
        val back = PageBack(page.run)
        back.start(1)
        back.progress(0.3f)
        back.cancel()
        assertEquals("(window.__hubBack?window.__hubBack.ended(false,0.300):false)", page.calls.last())
        back.cancel()   // a second one has nothing to cancel
        assertEquals(3, page.calls.size)
    }

    @Test
    fun aPageThatDoesNotTakeTheGestureLeavesTheBackToTheApp() {
        val page = Page(says = "false")
        val back = PageBack(page.run)
        var rest = 0
        back.start(1)
        back.progress(0.6f)
        back.commit { rest++ }
        assertEquals(1, rest)
        // an earlier hub's page has no hook at all: the script gives null
        page.says = null
        back.commit { rest++ }
        assertEquals(2, rest)
    }

    @Test
    fun aBackWithNoGestureAsksThePageForItsOwnMotionAndFallsBackTheSameWay() {
        val page = Page()
        val back = PageBack(page.run)
        var rest = 0
        back.commit { rest++ }
        assertEquals(listOf("(window.__hubBack?window.__hubBack.back():false)"), page.calls)
        assertEquals(0, rest)
        page.says = "false"
        back.commit { rest++ }
        assertEquals(1, rest)
    }

    @Test
    fun aSecondBackWhileThePageIsStillMovingTheScreenIsTakenAndTheAppDoesNotLeave() {
        // the page answers true to every call of a motion that is on its way (swipeback.js): a double press, or a gesture that
        // begins right after the one before, reaches the app's own back never
        val page = Page()
        val back = PageBack(page.run)
        var rest = 0
        back.commit { rest++ }
        back.commit { rest++ }
        back.start(1)
        back.progress(0.4f)
        back.cancel()
        back.start(1)
        back.commit { rest++ }
        assertEquals(0, rest)
        assertEquals(7, page.calls.size)
    }

    @Test
    fun progressWithoutAStartTellsThePageNothing() {
        val page = Page()
        val back = PageBack(page.run)
        back.progress(0.5f)
        assertTrue(page.calls.isEmpty())
    }

    @Test
    fun theScriptsOnlyAskAndNameNothingOfTheApp() {
        for (js in listOf(PageBack.started(1), PageBack.pulled(0.5f), PageBack.ended(true, 0.5f), PageBack.back())) {
            for (bad in listOf("postMessage", "Capacitor", "messageHandlers", "androidBridge", "globalThis")) assertFalse("$bad in $js", js.contains(bad))
        }
    }
}
