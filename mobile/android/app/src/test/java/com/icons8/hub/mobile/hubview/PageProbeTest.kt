package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Test

/** What a finished document of the hub's origin does to the strip and the loading screen. */
class PageProbeTest {
    @Test
    fun aHubPageAfterASignInTheWindowAlreadyShowsStillDecidesTheStrip() {
        // a hub behind a sign-in on another origin: the window is ready (the sign-in page shown) before the hub's own page;
        // that page, with "Hubs" in its menu, takes the strip of a one-hub phone away though nothing loads any more
        assertEquals(PageProbe.Steps(stripGone = true, waits = false), PageProbe.steps("\"12,true\"", loading = false, hubs = 1))
    }

    @Test
    fun whileLoadingTheHubPageDecidesTheStripAndMovesOn() {
        assertEquals(PageProbe.Steps(stripGone = true, waits = true), PageProbe.steps("12,true", loading = true, hubs = 1))
    }

    @Test
    fun withSeveralHubsTheStripStays() {
        assertEquals(PageProbe.Steps(stripGone = false, waits = true), PageProbe.steps("12,true", loading = true, hubs = 2))
        assertEquals(PageProbe.Steps(stripGone = false, waits = false), PageProbe.steps("12,true", loading = false, hubs = 2))
    }

    @Test
    fun anEarlierHubsPageKeepsTheStrip() {
        assertEquals(PageProbe.Steps(stripGone = false, waits = true), PageProbe.steps("12,false", loading = true, hubs = 1))
    }

    @Test
    fun aDocumentWithNoStylesIsNotTheHubsPageYet() {
        assertEquals(PageProbe.Steps(stripGone = null, waits = false), PageProbe.steps("0,false", loading = true, hubs = 1))
        assertEquals(PageProbe.Steps(stripGone = null, waits = false), PageProbe.steps(null, loading = false, hubs = 1))
    }
}
