package com.icons8.hub.mobile.hubview

import org.junit.Assert.assertEquals
import org.junit.Test

/** What a finished document of the hub's origin does to the strip and the loading screen. */
class PageProbeTest {
    @Test
    fun aHubPageAfterASignInTheWindowAlreadyShowsStillDecidesTheStrip() {
        // a hub behind a sign-in on another origin: the window is ready (the sign-in page shown) before the hub's own page;
        // that page takes the strip away though nothing loads any more: with "Hubs" in its menu on a one-hub phone, with its
        // own switcher on a phone with several
        assertEquals(PageProbe.Steps(stripGone = true, waits = false),
            PageProbe.steps("\"12,true,page\"", loading = false, hubs = 1, listener = true, documentStart = true))
        assertEquals(PageProbe.Steps(stripGone = true, waits = false),
            PageProbe.steps("\"12,true,page\"", loading = false, hubs = 2, listener = true, documentStart = true))
        // an earlier page without the switcher's mark keeps the strip of a phone with several hubs
        assertEquals(PageProbe.Steps(stripGone = false, waits = false),
            PageProbe.steps("\"12,true,\"", loading = false, hubs = 2, listener = true, documentStart = true))
    }

    @Test
    fun whileLoadingTheHubPageDecidesTheStripAndMovesOn() {
        assertEquals(PageProbe.Steps(stripGone = true, waits = true), PageProbe.steps("12,true,page", loading = true, hubs = 3, listener = true, documentStart = true))
    }

    @Test
    fun withoutTheListenerOnlyHubsInTheMenuCounts() {
        assertEquals(PageProbe.Steps(stripGone = false, waits = true), PageProbe.steps("12,true,page", loading = true, hubs = 3, listener = false, documentStart = true))
        assertEquals(PageProbe.Steps(stripGone = true, waits = true), PageProbe.steps("12,true,page", loading = true, hubs = 1, listener = false, documentStart = true))
    }

    @Test
    fun anEarlierHubsPageKeepsTheStrip() {
        assertEquals(PageProbe.Steps(stripGone = false, waits = true), PageProbe.steps("12,false,", loading = true, hubs = 1, listener = true, documentStart = true))
    }

    @Test
    fun aDocumentWithNoStylesIsNotTheHubsPageYet() {
        assertEquals(PageProbe.Steps(stripGone = null, waits = false), PageProbe.steps("0,false,", loading = true, hubs = 1, listener = true, documentStart = true))
        assertEquals(PageProbe.Steps(stripGone = null, waits = false), PageProbe.steps(null, loading = true, hubs = 1, listener = true, documentStart = true))
    }

    @Test
    fun withOneHubThePagesSwitcherMarkDoesNotTakeTheStripAway() {
        // one hub: the page draws no switcher of its own (nothing to switch to), so its mark alone decides nothing — "Hubs"
        // in ☰ does, as on a page without the mark
        assertEquals(PageProbe.Steps(stripGone = false, waits = true), PageProbe.steps("12,false,page", loading = true, hubs = 1, listener = true, documentStart = true))
        assertEquals(PageProbe.Steps(stripGone = true, waits = true), PageProbe.steps("12,true,page", loading = true, hubs = 1, listener = true, documentStart = true))
    }

    @Test
    fun withSeveralHubsThePagesSwitcherDecidesNotHubsInTheMenu() {
        assertEquals(PageProbe.Steps(stripGone = true, waits = true), PageProbe.steps("12,true,page", loading = true, hubs = 2, listener = true, documentStart = true))
        assertEquals(PageProbe.Steps(stripGone = false, waits = true), PageProbe.steps("12,true,", loading = true, hubs = 2, listener = true, documentStart = true))
    }

    @Test
    fun aWebViewThatCannotTellThePageTheNumberOfHubsKeepsTheStrip() {
        // the message listener (WebView 82) without the document-start script (androidx.webkit 1.9): the page is not told
        // __hubAppHubs and draws no switcher, so the strip stays on a phone with several hubs — the quick way is not lost
        assertEquals(PageProbe.Steps(stripGone = false, waits = true),
            PageProbe.steps("12,true,page", loading = true, hubs = 2, listener = true, documentStart = false))
        // with one hub "Hubs" in ☰ decides, as before
        assertEquals(PageProbe.Steps(stripGone = true, waits = true),
            PageProbe.steps("12,true,page", loading = true, hubs = 1, listener = true, documentStart = false))
    }
}
