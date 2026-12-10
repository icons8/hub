package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Test

/** What a finished document of the hub's origin does to the strip and the loading screen. */
class PageProbeTest {
    @Test
    fun aHubPageAfterASignInTheWindowAlreadyShowsStillDecidesTheStrip() {
        // a hub behind a sign-in on another origin: the window is ready (the sign-in page shown) before the hub's own page;
        // that page, with its own switcher, takes the strip away though nothing loads any more
        assertEquals(PageProbe.Steps(stripGone = true, waits = false),
            PageProbe.steps("\"12,true,page\"", loading = false, hubs = 2, listener = true))
        // an earlier page without the switcher: "Hubs" in its menu takes a one-hub phone's strip away there too (PR #113)
        assertEquals(PageProbe.Steps(stripGone = true, waits = false),
            PageProbe.steps("\"12,true,\"", loading = false, hubs = 1, listener = true))
    }

    @Test
    fun whileLoadingTheHubPageDecidesTheStripAndMovesOn() {
        assertEquals(PageProbe.Steps(stripGone = true, waits = true), PageProbe.steps("12,true,page", loading = true, hubs = 3, listener = true))
    }

    @Test
    fun withoutTheListenerOnlyHubsInTheMenuCounts() {
        assertEquals(PageProbe.Steps(stripGone = false, waits = true), PageProbe.steps("12,true,page", loading = true, hubs = 3, listener = false))
        assertEquals(PageProbe.Steps(stripGone = true, waits = true), PageProbe.steps("12,true,page", loading = true, hubs = 1, listener = false))
    }

    @Test
    fun anEarlierHubsPageKeepsTheStrip() {
        assertEquals(PageProbe.Steps(stripGone = false, waits = true), PageProbe.steps("12,false,", loading = true, hubs = 1, listener = true))
    }

    @Test
    fun aDocumentWithNoStylesIsNotTheHubsPageYet() {
        assertEquals(PageProbe.Steps(stripGone = null, waits = false), PageProbe.steps("0,false,", loading = true, hubs = 1, listener = true))
        assertEquals(PageProbe.Steps(stripGone = null, waits = false), PageProbe.steps(null, loading = true, hubs = 1, listener = true))
    }

    @Test
    fun withTheListenerThePagesSwitcherTakesTheStripAwayWhateverTheDocumentStartScript() {
        // the listener without the document-start script (androidx.webkit 1.9): the page still draws "Hub ▾" (with its own
        // name for the hub, not the phone's), so the strip goes — kept, it would be a second switcher over the page's
        assertEquals(PageProbe.Steps(stripGone = true, waits = true),
            PageProbe.steps("12,false,page", loading = true, hubs = 2, listener = true))
    }

    @Test
    fun withOneHubThePagesSwitcherTakesTheStripAwayToo() {
        // the owner: "Hub ▾" heads the list with one hub as well (its menu: the hub and "Add a hub")
        assertEquals(PageProbe.Steps(stripGone = true, waits = true),
            PageProbe.steps("12,false,page", loading = true, hubs = 1, listener = true))
    }
}
